"""Streamable HTTP transport with a bearer token (ARCHIVIST_HTTP_TOKEN), optional only on localhost."""
from __future__ import annotations

import hmac

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from .config import Settings

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
MIN_TOKEN_LENGTH = 32
PLACEHOLDER_TOKENS = {"change-me", "changeme", "secret", "token", "password", "test", "example"}
GENERATE_TOKEN = 'python -c "import secrets; print(secrets.token_urlsafe(32))"'


def check_token(token: str, host: str) -> None:
    """Raise ValueError if serving on `host` with `token` would leave the server open or easy to guess."""
    if not token:
        if host not in LOCAL_HOSTS:
            raise ValueError(f"ARCHIVIST_HTTP_TOKEN is required to listen on {host}. Generate one with: {GENERATE_TOKEN}")
        return
    if token.lower() in PLACEHOLDER_TOKENS or len(token) < MIN_TOKEN_LENGTH:
        raise ValueError(
            f"ARCHIVIST_HTTP_TOKEN must be a random value of at least {MIN_TOKEN_LENGTH} characters, "
            f"not a placeholder. Generate one with: {GENERATE_TOKEN}"
        )


class BearerToken(BaseHTTPMiddleware):
    def __init__(self, app, token: str) -> None:
        super().__init__(app)
        self.expected = f"Bearer {token}".encode()

    async def dispatch(self, request: Request, call_next):
        if request.url.path == "/health":
            return await call_next(request)
        given = request.headers.get("authorization", "").encode()
        if not hmac.compare_digest(given, self.expected):
            return JSONResponse({"error": "unauthorized"}, status_code=401, headers={"WWW-Authenticate": "Bearer"})
        return await call_next(request)


def build_http_app(server: MCPServer, settings: Settings, host: str = "127.0.0.1") -> Starlette:
    check_token(settings.http_token, host)

    @server.custom_route("/health", methods=["GET"])
    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "role": settings.role})

    # Bound to all interfaces (e.g. in Docker), the Host header can't be pinned to localhost, so the
    # token is what protects the server; on localhost the SDK's DNS-rebinding protection stays on.
    security = None
    if host not in LOCAL_HOSTS:
        security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    app = server.streamable_http_app(host=host, transport_security=security)
    if settings.http_token:
        app.add_middleware(BearerToken, token=settings.http_token)
    return app
