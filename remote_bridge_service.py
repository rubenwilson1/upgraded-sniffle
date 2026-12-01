"""Windows SCM host for Servicios Radio Bridge."""
import asyncio
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import ssl
import threading
import win32service
import win32serviceutil
import servicemanager
from remote_bridge import Bridge
from remote_bridge_credentials import Credentials

ROOT = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "ServiciosRadioBridge"

class RadioBridgeService(win32serviceutil.ServiceFramework):
    _svc_name_ = "ServiciosRadioBridge"
    _svc_display_name_ = "Servicios Radio Bridge"
    _svc_description_ = "Transporte cifrado de audio remoto entre emisoras."

    def __init__(self, args):
        super().__init__(args)
        self.stopping = threading.Event()
        self.loop = None
        self.stop_async = None

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        self.stopping.set()
        if self.loop and self.stop_async:
            try:
                self.loop.call_soon_threadsafe(self.stop_async.set)
            except RuntimeError:
                pass

    async def serve(self):
        self.loop = asyncio.get_running_loop()
        self.stop_async = asyncio.Event()
        if self.stopping.is_set():
            return
        config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(str(ROOT / "remote-cert.pem"), str(ROOT / "remote-key.pem"))
        credentials = Credentials(ROOT)
        bridge = Bridge("", authorize_user=credentials.authorize_user)
        clients = set()
        async def handle(reader, writer):
            task = asyncio.current_task()
            clients.add(task)
            try:
                await bridge.handle(reader, writer)
            finally:
                clients.discard(task)
        server = await asyncio.start_server(handle, config.get("host", "0.0.0.0"),
            int(config.get("port", 8766)), ssl=context, limit=4096, ssl_handshake_timeout=10)
        distribution = None
        if config.get("distribution", {}).get("enabled", False):
            try:
                from remote_bridge_http_service import DistributionService
                distribution = DistributionService(config["distribution"], credentials)
                distribution.start()
            except Exception:
                logging.exception("No se pudo iniciar la distribución HTTP independiente")
                distribution = None
        logging.info("Servidor puente iniciado")
        async def publish_status():
            while True:
                try:
                    requests = ROOT / "disconnect"
                    requests.mkdir(exist_ok=True)
                    for request in requests.glob('*.request'):
                        ident = request.stem
                        if len(ident) == 32 and all(c in '0123456789abcdef' for c in ident):
                            bridge.disconnect(ident)
                        request.unlink(missing_ok=True)
                    temporary = ROOT / "status.tmp"
                    temporary.write_text(json.dumps(bridge.snapshot()), encoding="utf-8")
                    os.replace(temporary, ROOT / "status.json")
                except OSError:
                    logging.exception("Error al publicar estado del puente")
                await asyncio.sleep(2)
        status_task = asyncio.create_task(publish_status())
        try:
            async with server:
                await self.stop_async.wait()
        finally:
            if distribution is not None:
                await asyncio.to_thread(distribution.stop)
            status_task.cancel()
            await asyncio.gather(status_task, return_exceptions=True)
            (ROOT / "status.json").unlink(missing_ok=True)
            server.close()
            tasks = list(clients)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await server.wait_closed()
            logging.info("Servidor puente detenido")

    def SvcDoRun(self):
        try:
            ROOT.mkdir(parents=True, exist_ok=True)
            logging.basicConfig(level=logging.INFO, handlers=[RotatingFileHandler(
                ROOT / "error.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8")],
                format="%(asctime)s %(levelname)s %(message)s", force=True)
            asyncio.run(self.serve())
        except Exception:
            logging.exception("Fallo del servicio puente")
            servicemanager.LogErrorMsg("Servicios Radio Bridge: fallo del servicio")
            raise

if __name__ == "__main__":
    import sys
    if len(sys.argv) == 1:
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(RadioBridgeService)
        servicemanager.StartServiceCtrlDispatcher()
    else:
        win32serviceutil.HandleCommandLine(RadioBridgeService)
