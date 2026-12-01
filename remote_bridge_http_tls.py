"""TLS primitives for the independent HTTP distribution bridge."""
import ipaddress
import re
import datetime
import socket
import ssl
import threading
from pathlib import Path


def normalize_host(host):
    host = host.strip().rstrip(".")
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        name = host.encode("idna").decode("ascii").lower()
        if len(name) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in name.split(".")):
            raise ValueError("Invalid domain or IP address")
        return name


class CertificateRegistry:
    """Atomically replace TLS contexts without closing existing connections."""

    def __init__(self):
        self._lock = threading.RLock()
        self._contexts = {}
        self._default = None
        self._validity = {}

    def replace(self, entries, default_host=None):
        contexts = {}
        validity = {}
        for entry in entries:
            host = normalize_host(entry["host"])
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(str(Path(entry["certificate"])),
                                    str(Path(entry["key"])))
            context.set_servername_callback(self._select)
            contexts[host] = context
            from cryptography import x509
            cert = x509.load_pem_x509_certificate(Path(entry["certificate"]).read_bytes())
            san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            names = [n.lower().rstrip(".") for n in san.get_values_for_type(x509.DNSName)]
            names += [str(n) for n in san.get_values_for_type(x509.IPAddress)]
            matched = host in names or any(n.startswith("*.") and host.count(".") == n.count(".") and host.endswith(n[1:]) for n in names)
            if not matched:
                raise ValueError("Certificate does not match configured host: " + host)
            validity[host] = (cert.not_valid_before_utc, cert.not_valid_after_utc)
        default = contexts.get(normalize_host(default_host)) if default_host else None
        if default is None:
            for host, context in contexts.items():
                try:
                    ipaddress.ip_address(host)
                except ValueError:
                    continue
                default = context
                break
        if default is None and contexts:
            default = next(iter(contexts.values()))
        with self._lock:
            self._contexts = contexts
            self._default = default
            self._validity = validity

    def valid_for(self, host):
        with self._lock:
            dates = self._validity.get(normalize_host(host))
        now = datetime.datetime.now(datetime.timezone.utc)
        return bool(dates and dates[0] <= now < dates[1])

    def _select(self, connection, server_name, initial_context):
        if server_name:
            with self._lock:
                context = self._contexts.get(normalize_host(server_name))
            if context is None:
                return ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME
            connection.context = context

    def wrap(self, connection):
        with self._lock:
            context = self._default
        if context is None:
            raise ssl.SSLError("No TLS certificate configured")
        return context.wrap_socket(connection, server_side=True)


def detect_tls(connection, timeout=10):
    """Peek at the first byte without consuming the HTTP or TLS handshake."""
    previous = connection.gettimeout()
    try:
        connection.settimeout(timeout)
        first = connection.recv(1, socket.MSG_PEEK)
        if not first:
            raise EOFError("Empty connection")
        return first == b"\x16"
    finally:
        connection.settimeout(previous)
