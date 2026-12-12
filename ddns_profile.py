"""Profile data for the trial DDNS manager. Secrets are Windows-user DPAPI blobs."""
import base64
import sys
import uuid

from ddns_plan import DYNDNS_ENDPOINTS, SUPPORTED, build_request, parse_interval_minutes


def protect_secret(value):
    if sys.platform != "win32":
        raise ValueError("Guardar credenciales de DNS dinámico requiere la protección de Windows")
    import win32crypt
    return base64.b64encode(win32crypt.CryptProtectData(
        value.encode("utf-8"), "SRB dynamic DNS", None, None, None, 1)).decode("ascii")


def reveal_secret(blob):
    if sys.platform != "win32":
        raise ValueError("Esta credencial solo se puede abrir en Windows")
    import win32crypt
    _, raw = win32crypt.CryptUnprotectData(base64.b64decode(blob, validate=True), None, None, None, 1)
    return raw.decode("utf-8")


def make_provider(values, existing=None, *, protect=None):
    """Validate before writing settings; a blank edit never reveals a saved secret."""
    existing = {} if existing is None else existing
    protect = protect_secret if protect is None else protect
    kind = values.get("kind")
    name = values.get("name", "").strip()
    if kind not in SUPPORTED or not name:
        raise ValueError("Indica un nombre y un proveedor disponibles")
    out = {"id": existing.get("id") or uuid.uuid4().hex,
           "name": name, "kind": kind,
           "minutes": parse_interval_minutes(values.get("minutes")),
           "enabled": values.get("enabled") is True}
    if kind in DYNDNS_ENDPOINTS:
        out["host"] = values.get("host", "").strip()
        out["username"] = values.get("username", "").strip()
    secret = values.get("secret", "")
    old_blob = existing.get("secret_dpapi", "") if kind == existing.get("kind") else ""
    if not secret and not old_blob:
        raise ValueError("Indica la contraseña o la URL de actualización que pide el proveedor")
    # Validate visible fields even when reusing an existing encrypted value.
    placeholder = "fixture" if kind in DYNDNS_ENDPOINTS else "https://fixture.invalid/cpanelwebcall/fixture"
    build_request(kind, "198.51.100.1", host=out.get("host", ""),
                  username=out.get("username", ""), secret=secret or placeholder)
    if secret:
        try:
            out["secret_dpapi"] = protect(secret)
        except Exception:
            raise ValueError("No se pudo proteger la credencial. No se guardó.") from None
    else:
        out["secret_dpapi"] = old_blob
    return out
