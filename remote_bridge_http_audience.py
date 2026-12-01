"""Public listener endpoint for the distribution bridge."""
import queue
from remote_bridge_http_protocol import read_request, route_mount

REASONS = {200:"OK", 400:"Bad Request", 401:"Unauthorized", 403:"Forbidden",
           404:"Not Found", 409:"Conflict", 503:"Service Unavailable"}


def respond(connection, status, headers=None):
    lines = [f"HTTP/1.0 {status} {REASONS.get(status, 'Error')}", "Connection: close"]
    for key, value in (headers or {}).items():
        value = str(value).replace("\r", "").replace("\n", "")
        lines.append(f"{key}: {value}")
    connection.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("utf-8"))


def serve_audience(connection, secure, registry, assigned_user=None):
    try:
        method, target, headers = read_request(connection)
        username, mount = route_mount(target, assigned_user)
    except ValueError:
        respond(connection, 400)
        return
    if not secure and "authorization" in headers:
        respond(connection, 403)
        return
    session = registry.get(username)
    if session is None:
        respond(connection, 503)
        return
    listener = None
    try:
        try:
            result, listener = session.authorize(mount, {
                k: v for k, v in headers.items() if k in ("authorization", "icy-metadata")
            }, secure)
        except (queue.Empty, OSError):
            respond(connection, 503)
            return
        status = result.get("status", 503)
        if status != 200:
            respond(connection, status, {"WWW-Authenticate": 'Basic realm="Radio"'} if status == 401 and secure else {})
            return
        respond(connection, 200, {
            "Content-Type": result.get("content_type", "audio/mpeg"),
            "icy-name": result.get("name", ""),
            "icy-genre": result.get("genre", ""),
            "icy-br": result.get("bitrate", ""),
            "Cache-Control": "no-cache, no-store",
            "Access-Control-Allow-Origin": "*"
        })
        if method == "HEAD":
            return
        connection.settimeout(10)
        while not listener.closed.is_set():
            try:
                chunk = listener.audio.get(timeout=1)
            except queue.Empty:
                continue
            connection.sendall(chunk)
    finally:
        if listener is not None:
            session.release(listener)
