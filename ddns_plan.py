"""Pure request and response logic for the Broadcaster DDNS manager.

No network, persistence or changes to DNS are performed by this module.
"""
import base64
import ipaddress
import re
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

DYNDNS_ENDPOINTS = {
    "noip": "https://dynupdate.no-ip.com/nic/update",
    "dyndns": "https://members.dyndns.org/nic/update",
    "ovh": "https://dns.eu.ovhapis.com/nic/update",
}
SUPPORTED = (*DYNDNS_ENDPOINTS, "cpanel_url", "custom_url")


@dataclass(frozen=True)
class UpdateRequest:
    url: str = field(repr=False)
    authorization: str = field(default="", repr=False)


def _hostname(value):
    try:
        name = value.strip().rstrip(".").encode("idna").decode("ascii")
    except (AttributeError, UnicodeError):
        raise ValueError("Nombre de host no válido") from None
    if len(name) > 253 or not all(re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
                                  for label in name.split(".")):
        raise ValueError("Nombre de host no válido")
    return name


def _callback(value, ip, *, cpanel=False):
    if not isinstance(value, str) or not value or any(c.isspace() or ord(c) < 32 or c == "\\" for c in value):
        raise ValueError("URL de actualización no válida")
    try:
        head = urlsplit(value)
        if head.scheme != "https" or not head.hostname or head.username is not None or head.fragment:
            raise ValueError
        if "{ip}" in head.netloc or (head.port is not None and not 1 <= head.port <= 65535):
            raise ValueError
        if cpanel:
            if not re.fullmatch(r"/cpanelwebcall/[A-Za-z0-9_-]+/?", head.path) or head.query:
                raise ValueError
            return value
        return value.replace("{ip}", ip)
    except ValueError:
        raise ValueError("La URL de actualización debe ser HTTPS, sin credenciales de usuario ni fragmento") from None


def parse_interval_minutes(raw):
    if isinstance(raw, bool) or not re.fullmatch(r"[0-9]{1,6}", str(raw).strip()):
        raise ValueError("Escribe un número entero de minutos")
    minutes = int(raw)
    if not 1 <= minutes <= 525600:
        raise ValueError("Indica una frecuencia de al menos un minuto y como máximo un año")
    return minutes


def build_request(kind, ip, *, host="", username="", secret=""):
    try:
        address = str(ipaddress.IPv4Address(ip))
    except (ValueError, TypeError):
        raise ValueError("No se dispone de una IPv4 válida") from None
    if kind in DYNDNS_ENDPOINTS:
        if not username or ":" in username or not secret or any(ord(c) < 32 for c in username + secret):
            raise ValueError("Usuario o credencial no válidos")
        params = {"hostname": _hostname(host), "myip": address}
        if kind == "ovh":
            params["system"] = "dyndns"
        authorization = "Basic " + base64.b64encode(f"{username}:{secret}".encode("utf-8")).decode("ascii")
        return UpdateRequest(DYNDNS_ENDPOINTS[kind] + "?" + urlencode(params), authorization)
    if kind in ("cpanel_url", "custom_url"):
        return UpdateRequest(_callback(secret, address, cpanel=kind == "cpanel_url"))
    raise ValueError("Tipo de proveedor no disponible")


def classify_result(kind, status, body):
    """Never echo a response body, which may include private account data."""
    if not 200 <= status < 300:
        return "error", f"HTTP {status}"
    if kind in DYNDNS_ENDPOINTS:
        parts = body.split(maxsplit=1)
        code = parts[0] if parts else ""
        if code == "good":
            return "updated", "actualizado"
        if code == "nochg":
            return "unchanged", "sin cambios"
        if code in {"badauth", "badagent", "nohost", "notfqdn", "abuse", "911", "!donator"}:
            return "error", code
        return "error", "respuesta del proveedor no reconocida"
    return "accepted", f"HTTPS {status}; actualización no confirmada por el proveedor"
