"""Public port (only /v1 and /health) and internal port (everything)."""
from __future__ import annotations

import asyncio
import logging
import os
import re

log = logging.getLogger("speaking.public")

PUBLIC_EXACT = frozenset({"/health"})
PUBLIC_PREFIXES = ("/v1/",)
LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})

# Allowed websites (ALLOWED_ORIGINS)
ORIGIN_SHAPE = re.compile(r"^(https?)://([a-z0-9]([a-z0-9.-]*[a-z0-9])?|\[[0-9a-f:]+\])(:\d{1,5})?$")


def parse_origins(value: str) -> frozenset[str]:
    """Parse the allowed origins; raise ValueError if invalid."""
    found = set()
    for raw in value.split(","):
        text = raw.strip().lower()
        if not text:
            continue
        match = ORIGIN_SHAPE.match(text)
        if not match:
            raise ValueError(f"ALLOWED_ORIGINS: {raw.strip()!r} is not an origin like https://example.org (no wildcard, path or trailing slash)")
        scheme, host, _, port = match.groups()
        if scheme == "http" and host not in LOOPBACK:
            raise ValueError(f"ALLOWED_ORIGINS: {raw.strip()!r} is plain http; only localhost may use http")
        if port == (":443" if scheme == "https" else ":80"):
            text = f"{scheme}://{host}"
        found.add(text)
    return frozenset(found)


def allowed_origins() -> frozenset[str]:
    try:
        return parse_origins(os.getenv("ALLOWED_ORIGINS", ""))
    except ValueError:
        return frozenset()


def origin_allowed(origin: str | None) -> bool:
    """True for listed websites and non-browser callers."""
    return origin is None or origin.strip().lower() in allowed_origins()


def cors_headers(origin: str | None) -> list[tuple[bytes, bytes]]:
    """Headers that let a listed website read the response."""
    if origin is None or origin.strip().lower() not in allowed_origins():
        return [(b"vary", b"Origin")]
    return [(b"access-control-allow-origin", origin.strip().lower().encode()), (b"vary", b"Origin")]


TOKEN_IN_URL = re.compile(r"([?&]token=)[^\s&\"']+")


class RedactTokens(logging.Filter):
    """Keep tokens out of the logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        if "token=" in message:
            record.msg, record.args = TOKEN_IN_URL.sub(r"\g<1>REDACTED", message), ()
        return True


def redact_tokens_in_logs() -> None:
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        if not any(isinstance(f, RedactTokens) for f in logger.filters):
            logger.addFilter(RedactTokens())


def is_public(path: str) -> bool:
    """True if the path is public."""
    if "\\" in path or "//" in path or "/../" in path + "/" or path.endswith("/.."):
        return False
    return path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIXES)


# Security headers
SECURITY_HEADERS = ((b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer"),
                    (b"strict-transport-security", b"max-age=15552000"))
NO_STORE = (b"cache-control", b"no-store")
PUBLIC_MARK = "speaking_public"


def hardened(send):
    """Add security headers to a response."""
    async def wrapped(message):
        if message["type"] == "http.response.start":
            headers = list(message.get("headers", []))
            present = {name.lower() for name, _ in headers}
            headers += [(n, v) for n, v in (*SECURITY_HEADERS, NO_STORE) if n not in present]
            message = {**message, "headers": headers}
        await send(message)
    return wrapped


class PublicGate:
    """Answers 404 for anything not public."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        if kind == "lifespan":
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if kind == "http":
            send = hardened(send)
        if is_public(scope.get("path", "")):
            scope = {**scope, PUBLIC_MARK: True}
            if kind == "http" and scope.get("path") == "/health":
                return await self._health(scope, receive, send)
            return await self.inner(scope, receive, send)
        if kind == "websocket":
            await receive()
            return await send({"type": "websocket.close", "code": 1008})
        body = b'{"error":{"code":"not_found","message":"Not found"}}'
        await send({"type": "http.response.start", "status": 404,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})

    async def _health(self, scope, receive, send):
        origin = next((v.decode("latin-1") for k, v in scope.get("headers", []) if k == b"origin"), None)
        extra = cors_headers(origin)
        if scope.get("method") == "OPTIONS":
            await send({"type": "http.response.start", "status": 204, "headers": [*extra, (b"access-control-allow-methods", b"GET"),
                                                                                  (b"access-control-max-age", b"600")]})
            return await send({"type": "http.response.body", "body": b""})

        async def with_cors(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        await self.inner(scope, receive, with_cors)


def internal_address() -> tuple[str, int]:
    """Internal address; loopback only unless INTERNAL_ALLOW_REMOTE=1."""
    host = os.getenv("INTERNAL_HOST", "127.0.0.1")
    port = int(os.getenv("INTERNAL_PORT", "8081"))
    if host not in LOOPBACK and os.getenv("INTERNAL_ALLOW_REMOTE") != "1":
        raise SystemExit(f"Refusing to start: INTERNAL_HOST={host} would put the monitor and test bench on the network. "
                         "Use 127.0.0.1 and an SSH tunnel, or set INTERNAL_ALLOW_REMOTE=1 if you really mean it.")
    return host, port


def serve_single(app, *, host: str, port: int) -> None:
    """One-port mode for development."""
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port))
    redact_tokens_in_logs()
    server.run()


async def serve_both(app, *, public_host: str, public_port: int, internal_host: str, internal_port: int) -> int:
    """Run both ports until one stops."""
    import uvicorn

    if (public_host, public_port) == (internal_host, internal_port) or public_port == internal_port:
        raise SystemExit(f"Refusing to start: PORT and INTERNAL_PORT are both {public_port}; they must differ.")
    internal = uvicorn.Server(uvicorn.Config(app, host=internal_host, port=internal_port))
    public = uvicorn.Server(uvicorn.Config(PublicGate(app), host=public_host, port=public_port,
                                          access_log=False))  # the access log would show tokens
    redact_tokens_in_logs()
    log.info("public  http://%s:%s  (only /v1 and /health)", public_host, public_port)
    log.info("internal http://%s:%s  (test bench, monitor, logs)", internal_host, internal_port)
    tasks = [asyncio.create_task(internal.serve()), asyncio.create_task(public.serve())]
    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for server in (internal, public):
        server.should_exit = True
    await asyncio.gather(*tasks, return_exceptions=True)
    return 0 if internal.started else 3
