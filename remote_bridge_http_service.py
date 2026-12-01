"""Independent distribution service composition."""
from remote_bridge_http_listener import DistributionListener
from remote_bridge_http_certwatch import CertificateWatcher
from remote_bridge_http_tls import CertificateRegistry, normalize_host
from remote_bridge_http_sessions import OriginRegistry
from remote_bridge_http_tunnel import receive_origin
from remote_bridge_http_audience import serve_audience


class PrefixedConnection:
    def __init__(self, connection, prefix):
        self.connection = connection
        self.prefix = prefix

    def recv(self, size):
        if self.prefix:
            result = self.prefix[:size]
            self.prefix = self.prefix[size:]
            return result
        return self.connection.recv(size)

    def __getattr__(self, name):
        return getattr(self.connection, name)


class DistributionService:
    def __init__(self, config, credentials):
        self.credentials = credentials
        self.domains = {normalize_host(host): user for host, user in config.get('domains', {}).items()}
        self.registry = OriginRegistry()
        self.certificates = CertificateRegistry()
        self.certificates.replace(config.get("certificates", []), config.get("default_host"))
        self.watcher = CertificateWatcher(self.certificates, config.get('certificates', []), config.get('default_host'))
        self.listener = DistributionListener(config.get("host", "0.0.0.0"),
                                             config.get("port", 8000),
                                             self.certificates, self.handle)

    def handle(self, connection, address, secure):
        first = connection.recv(1)
        if not first:
            return
        stream = PrefixedConnection(connection, first)
        if first == b"S":
            receive_origin(stream, secure, self.credentials, self.registry)
        else:
            serve_audience(stream, secure, self.registry, domains=self.domains,
                           certificates=self.certificates, public_port=self.listener.port)

    def start(self):
        self.listener.start()
        self.watcher.start()

    def stop(self):
        self.watcher.stop()
        self.listener.stop()
