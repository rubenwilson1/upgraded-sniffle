"""Direct TLS transport for remote PCM packets. Bridge signaling is separate."""
import hmac
import hashlib
import logging
import socket
import ssl
import struct
import time
import native_clock
import threading
import queue
from native_mixer import NativeRemotePacketHub, NativeRemotePacketReader, RemoteRetryLoop

LOG = logging.getLogger(__name__)
MAX_PACKET = 4000
from remote_pcm import PCM_FORMATS
from remote_mp3 import MP3_FORMATS
BITRATES = tuple(PCM_FORMATS)

import json

PCM_ORIGIN_OK = b"OK_PCM16"
MP3_ORIGIN_OK = b"OK_MP3_V1"


class RemoteFormatError(RuntimeError):
    pass


def check_origin_reply(reply, expected=PCM_ORIGIN_OK):
    if expected == MP3_ORIGIN_OK:
        if reply != expected:
            raise RemoteFormatError("El origen no aceptó MP3. Comprueba que admita MP3 y que el bitrate esté autorizado.")
        return
    if reply == b"FORMAT_PCM_REQUIRED":
        raise RemoteFormatError("El origen exige PCM. Selecciona un formato PCM compatible.")
    if reply != PCM_ORIGIN_OK:
        raise RemoteFormatError("El origen no aceptó PCM. Comprueba su versión, las credenciales y el límite de bitrate autorizado.")


def authenticate(sock, users, default):
    try:
        data = json.loads(read_packet(sock).decode("utf-8"))
        name, password, rate = data["user"], data["password"], data["bitrate"]
        if not isinstance(name, str) or not isinstance(password, str) or type(rate) is not int:
            raise ValueError("Credenciales inválidas")
        if rate not in BITRATES and not (rate in MP3_FORMATS and data.get("srb_mp3_v1") is True):
            write_packet(sock, b"FORMAT_PCM_REQUIRED")
            raise RemoteFormatError("El origen solo admite PCM")
        if not users.authorize(name, password, rate):
            raise ValueError("Credenciales inválidas")
    except (ValueError, KeyError, TypeError):
        write_packet(sock, b"ERR")
        raise ValueError("Autenticación rechazada") from None
    return rate, name, data.get("srb_clock_v1") is True

def request_token(password, bitrate, username, clock_index=None):
    data = {"user": username, "password": password, "bitrate": bitrate}
    if bitrate in MP3_FORMATS:
        data["srb_mp3_v1"] = True
    if clock_index is not None and native_clock.CHAIN_AVAILABLE:
        data["srb_clock_v1"] = True
    return json.dumps(data).encode()

def read_exact(sock, size):
    data = bytearray()
    while len(data) < size:
        part = sock.recv(size - len(data))
        if not part:
            raise EOFError("Conexión cerrada")
        data.extend(part)
    return bytes(data)

def read_packet(sock):
    size = struct.unpack("!H", read_exact(sock, 2))[0]
    if not 0 < size <= MAX_PACKET:
        raise ValueError("Tamaño de paquete inválido")
    return read_exact(sock, size)

def _packet_reader(connection):
    native = NativeRemotePacketReader.open(connection)
    return native.read if native is not None else lambda: read_packet(connection)


def _receive_audio(receiver, stream):
    receive = _packet_reader(stream)
    session = native_clock.chain_session(receiver.clock_index)
    try:
        while not receiver.stop_event.is_set():
            packet = receive()
            if receiver.stop_event.is_set():
                break
            if not native_clock.chain_accept(receiver.clock_index, session, packet):
                receiver.on_packet(packet)
    finally:
        native_clock.chain_disconnect(receiver.clock_index, session)


def write_packet(sock, packet):
    if not 0 < len(packet) <= MAX_PACKET:
        raise ValueError("Tamaño de paquete inválido")
    sock.sendall(struct.pack("!H", len(packet)) + packet)

class DirectAudioServer:
    def __init__(self, host, port, tls_context, token, bitrate=128000):
        self.host, self.port = host, int(port)
        self.context, self.users = tls_context, token
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.clients = {}
        self.packet_hub = NativeRemotePacketHub.open()
        self.bitrate = bitrate
        self.listener = None

    def serve(self):
        with socket.create_server((self.host, self.port)) as listener:
            self.listener = listener
            listener.settimeout(1)
            while not self.stop_event.is_set():
                try:
                    sock, _ = listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    if self.stop_event.is_set():
                        break
                    raise
                threading.Thread(target=self._client, args=(sock,), daemon=True).start()

    def _register_client(self, connection, rate, name):
        with self.lock:
            pending = self.packet_hub.subscribe(rate) if self.packet_hub is not None else queue.Queue(maxsize=8)
            self.clients[connection] = (rate, pending, name)
            return pending

    def _unregister_client(self, connection):
        with self.lock:
            client = self.clients.pop(connection, None)
            if client is not None and self.packet_hub is not None:
                client[1].close()

    def _send_pending(self, connection, pending, stopped, clock_capable=False):
        next_clock = 0.0
        while not stopped.is_set() and not self.stop_event.is_set():
            if clock_capable:
                now = time.monotonic()
                if now >= next_clock:
                    next_clock = now + 5.0
                    message = native_clock.chain_packet()
                    if message:
                        write_packet(connection, message)
            if self.packet_hub is not None:
                if not pending.send_next(connection, 1000):
                    break
            else:
                with self.lock:
                    if connection not in self.clients:
                        break
                try:
                    packet = pending.get(timeout=1)
                except queue.Empty:
                    continue
                write_packet(connection, packet)

    def _client(self, raw):
        sock = None
        try:
            with raw:
                raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                raw.settimeout(5)
                with self.context.wrap_socket(raw, server_side=True) as sock:
                    rate, name, clock_capable = authenticate(sock, self.users, self.bitrate)
                    pending = self._register_client(sock, rate, name)
                    write_packet(sock, MP3_ORIGIN_OK if rate in MP3_FORMATS else PCM_ORIGIN_OK)
                    self._send_pending(sock, pending, self.stop_event, clock_capable)
        except RemoteFormatError:
            pass
        except (OSError, EOFError, ValueError, KeyError, TypeError):
            if not self.stop_event.is_set():
                LOG.exception("Conexión de audio remoto cerrada")
        finally:
            self._unregister_client(sock)

    def disconnect_user(self, name, maximum=None):
        from remote_pcm import wire_bitrate
        with self.lock:
            sockets = [sock for sock, (rate, _, user) in self.clients.items()
                       if user == name and (maximum is None or wire_bitrate(rate) > wire_bitrate(maximum))]
            for sock in sockets:
                _, pending, _ = self.clients.pop(sock)
                if self.packet_hub is not None:
                    pending.close()
        for sock in sockets:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except (OSError, AttributeError):
                sock.close()

    def disconnect_failed_format(self, bitrate):
        """Make a local codec error visible without stopping other formats."""
        with self.lock:
            sessions = [connection for connection, (rate, _, _) in self.clients.items() if rate == bitrate]
        for connection in sessions:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except (OSError, AttributeError, TypeError):
                connection.close()

    def active_bitrates(self):
        with self.lock:
            return {rate for rate, _, _ in self.clients.values()}

    def publish(self, packet, bitrate):
        if not 0 < len(packet) <= MAX_PACKET:
            raise ValueError("Paquete PCM inválido")
        if self.packet_hub is not None:
            self.packet_hub.publish(bitrate, packet)
            return
        with self.lock:
            for rate, pending, _ in self.clients.values():
                if rate != bitrate:
                    continue
                try:
                    pending.put_nowait(packet)
                except queue.Full:
                    try:
                        pending.get_nowait()
                    except queue.Empty:
                        pass
                    pending.put_nowait(packet)

    def stop(self):
        self.stop_event.set()
        if self.listener:
            self.listener.close()
        with self.lock:
            for sock, (_, pending, _) in self.clients.items():
                if self.packet_hub is not None:
                    pending.close()
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except (OSError, AttributeError):
                    sock.close()

class DirectAudioReceiver:
    def __init__(self, host, port, token, on_packet, tls_context=None, on_state=None, fingerprint=None, single_attempt=False, bitrate=128000, username="", clock_index=None):
        self.single_attempt = single_attempt
        self.host, self.port = host, int(port)
        self.expected_format = MP3_ORIGIN_OK if bitrate in MP3_FORMATS else PCM_ORIGIN_OK
        self.token, self.on_packet = request_token(token, bitrate, username, clock_index), on_packet
        self.clock_index = clock_index
        self.on_state = on_state or (lambda state: None)
        self.fingerprint = fingerprint.replace(":", "").strip().lower() if fingerprint else None
        if self.fingerprint:
            if len(self.fingerprint) != 64 or any(c not in "0123456789abcdef" for c in self.fingerprint):
                raise ValueError("Huella SHA-256 inválida")
            self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            self.context.check_hostname = False
            self.context.verify_mode = ssl.CERT_NONE
        else:
            self.context = tls_context or ssl.create_default_context()
            if not self.context.check_hostname or self.context.verify_mode != ssl.CERT_REQUIRED:
                raise ValueError("Se requiere validación TLS del servidor")
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.stop_event = RemoteRetryLoop()
        self.sock = None

    def run(self):
        def attempt():
            result = RemoteRetryLoop.RETRY
            try:
                self.on_state('conectando')
                with socket.create_connection((self.host, self.port), timeout=5) as raw:
                    raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    with self.context.wrap_socket(raw, server_hostname=self.host) as sock:
                        self.sock = sock
                        if self.stop_event.is_set():
                            return RemoteRetryLoop.STOP
                        if self.fingerprint:
                            actual = hashlib.sha256(sock.getpeercert(binary_form=True)).hexdigest()
                            if not hmac.compare_digest(actual, self.fingerprint):
                                raise ssl.SSLError("La huella del certificado remoto no coincide")
                        write_packet(sock, self.token)
                        check_origin_reply(read_packet(sock), self.expected_format)
                        # Authentication has a deadline; idle audio reception does not.
                        sock.settimeout(None)
                        result = RemoteRetryLoop.CONNECTED
                        self.on_state('conectada')
                        _receive_audio(self, sock)
            except Exception as exc:
                if not self.stop_event.is_set():
                    LOG.exception("Error de recepción remota; reintentando")
                    if isinstance(exc, ssl.SSLCertVerificationError):
                        reason = "certificado TLS no válido: " + str(exc.verify_message)
                        if not self.fingerprint:
                            try:
                                probe = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                                probe.check_hostname = False
                                probe.verify_mode = ssl.CERT_NONE
                                probe.minimum_version = ssl.TLSVersion.TLSv1_2
                                with socket.create_connection((self.host, self.port), timeout=5) as raw:
                                    with probe.wrap_socket(raw, server_hostname=self.host) as peer:
                                        pin = hashlib.sha256(peer.getpeercert(binary_form=True)).hexdigest()
                                if not self.stop_event.is_set():
                                    self.on_state("certificado pendiente:directo:" + pin)
                                    return RemoteRetryLoop.DIRECT_TRUST
                            except Exception:
                                LOG.exception("No se pudo consultar el certificado remoto")
                    elif isinstance(exc, ssl.SSLError):
                        reason = "error TLS: " + str(exc)
                    elif isinstance(exc, ValueError):
                        reason = str(exc)
                    else:
                        reason = str(exc)
                    self.on_state("desconectada, " + reason + ", reintentando")
            finally:
                self.sock = None
            return result

        self.stop_event.run(attempt, single_attempt=self.single_attempt)

    def stop(self):
        self.stop_event.set()
        sock = self.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()


class BridgeAudioReceiver:
    def __init__(self, bridge, token, fingerprint, on_packet, on_state=None, bitrate=128000, username="", clock_index=None):
        self.bridge = dict(bridge)
        self.clock_index = clock_index
        self.expected_format = MP3_ORIGIN_OK if bitrate in MP3_FORMATS else PCM_ORIGIN_OK
        self.token = request_token(token, bitrate, username, clock_index)
        self.fingerprint = fingerprint
        self.on_packet = on_packet
        self.on_state = on_state or (lambda state: None)
        self.stop_event = RemoteRetryLoop()
        self.sock = None

    def run(self):
        from remote_bridge_client import connect_bridge, InnerTLS, CertificateTrustRequired
        def attempt():
            result = RemoteRetryLoop.RETRY
            tunnel = None
            try:
                self.on_state("conectando mediante puente")
                tunnel = connect_bridge(**self.bridge, role="receive", stop_event=self.stop_event)
                self.sock = tunnel
                if self.stop_event.is_set():
                    return RemoteRetryLoop.STOP
                stream = InnerTLS(tunnel, None, fingerprint=self.fingerprint)
                write_packet(stream, self.token)
                check_origin_reply(read_packet(stream), self.expected_format)
                # Keep the authenticated tunnel alive during audio silence.
                stream.settimeout(None)
                result = RemoteRetryLoop.CONNECTED
                self.on_state("conectada mediante puente")
                _receive_audio(self, stream)
            except CertificateTrustRequired as exc:
                if not self.stop_event.is_set():
                    self.on_state("certificado pendiente:" + exc.layer + ":" + exc.fingerprint)
                    result = RemoteRetryLoop.TRUST
            except RemoteFormatError as exc:
                if not self.stop_event.is_set():
                    self.on_state("desconectada, " + str(exc) + ", reintentando")
            except Exception:
                if not self.stop_event.is_set():
                    LOG.exception("Error de recepción mediante puente")
                    self.on_state("desconectada, reintentando")
            finally:
                self.sock = None
                if tunnel is not None:
                    tunnel.close()
            return result

        self.stop_event.run(attempt)

    def stop(self):
        self.stop_event.set()
        sock = self.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()


class BridgeAudioSender:
    """Publish the existing server's encoded packets through one bridge room."""
    def __init__(self, server, bridge, on_trust=None):
        self.on_trust = on_trust
        self.server = server
        self.bridge = dict(bridge)
        self.stop_event = RemoteRetryLoop()
        self.sock = None

    def run(self):
        from remote_bridge_client import connect_bridge, InnerTLS, CertificateTrustRequired
        def attempt():
            if self.server.stop_event.is_set():
                return RemoteRetryLoop.STOP
            result = RemoteRetryLoop.RETRY
            tunnel = stream = None
            try:
                tunnel = connect_bridge(**self.bridge, role="send", stop_event=self.stop_event)
                self.sock = tunnel
                if self.stop_event.is_set() or self.server.stop_event.is_set():
                    return RemoteRetryLoop.STOP
                stream = InnerTLS(tunnel, self.server.context, server_side=True)
                rate, name, clock_capable = authenticate(stream, self.server.users, self.server.bitrate)
                pending = self.server._register_client(stream, rate, name)
                write_packet(stream, MP3_ORIGIN_OK if rate in MP3_FORMATS else PCM_ORIGIN_OK)
                result = RemoteRetryLoop.CONNECTED
                self.server._send_pending(stream, pending, self.stop_event, clock_capable)
            except CertificateTrustRequired as exc:
                if self.on_trust and not self.stop_event.is_set():
                    self.on_trust(exc.fingerprint)
                result = RemoteRetryLoop.TRUST
            except Exception:
                if not self.stop_event.is_set() and not self.server.stop_event.is_set():
                    LOG.exception("Error de emisión mediante puente")
            finally:
                self.server._unregister_client(stream)
                self.sock = None
                if tunnel is not None:
                    tunnel.close()
            return result

        self.stop_event.run(attempt)

    def stop(self):
        self.stop_event.set()
        sock = self.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()


class AutomaticAudioReceiver:
    def __init__(self, direct, bridge):
        self.direct, self.bridge = direct, bridge
        self.stop_event = threading.Event()

    def run(self):
        if not self.stop_event.is_set():
            self.direct.run()
        if not self.stop_event.is_set():
            self.bridge.run()

    def stop(self):
        self.stop_event.set()
        self.direct.stop()
        self.bridge.stop()
