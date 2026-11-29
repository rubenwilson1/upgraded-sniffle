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
        return any(item.get("enabled") and hmac.compare_digest(digest, item["digest"])
                   for item in self.read().values())
