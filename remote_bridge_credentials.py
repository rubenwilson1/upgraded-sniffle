"""Individual bridge credentials, stored as SHA-256 digests."""
import hashlib
import hmac
import json
import secrets
import os
from pathlib import Path

class Credentials:
    def __init__(self, root):
        self.path = Path(root) / "clients.json"

    def read(self):
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def save(self, data):
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(temporary, self.path)

    def create(self, name):
        name = name.strip()
        if not name:
            raise ValueError("Nombre obligatorio")
        data = self.read()
        if name in data:
            raise ValueError("Ya existe esa credencial")
        token = secrets.token_urlsafe(32)
        data[name] = {"digest": hashlib.sha256(token.encode()).hexdigest(), "enabled": True}
        self.save(data)
        return token

    def set_enabled(self, name, enabled):
        data = self.read()
        data[name]["enabled"] = bool(enabled)
        self.save(data)

    def authorize(self, token):
        digest = hashlib.sha256(token).hexdigest()
        return any(item.get("enabled") and item.get("digest") and hmac.compare_digest(digest, item["digest"])
                   for item in self.read().values())

    def put_user(self, name, password):
        name = name.strip()
        if not name or len(name) > 128 or not password:
            raise ValueError("Usuario o contraseña inválidos")
        data = self.read()
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600000)
        data[name] = {"salt": salt.hex(), "password_digest": digest.hex(), "enabled": True}
        self.save(data)

    def authorize_user(self, name, password):
        entry = self.read().get(name, {})
        if not entry.get("enabled") or not entry.get("password_digest"):
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(entry["salt"]), 600000)
        return hmac.compare_digest(digest.hex(), entry["password_digest"])
