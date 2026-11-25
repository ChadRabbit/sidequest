"""Localhost authentication, trusted-host, and same-origin protection for Sidequest v2."""

from __future__ import annotations

import hmac
import re
import secrets
from urllib.parse import urlparse

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

COOKIE_NAME = "sq_session"
_STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_LOCAL_HOST_RE = re.compile(r"^(?:127\.0\.0\.1|localhost)(?::\d+)?$", re.IGNORECASE)


class AuthManager:
    """Manages per-launch session token and request validation."""

    def __init__(self, *, token: str | None = None, port: int | None = None) -> None:
        self.token: str = token or secrets.token_urlsafe(32)
        self.port: int | None = port

    def verify_token(self, candidate: str | None) -> bool:
        """Return True iff `candidate` matches the launch token in constant time."""
        if not candidate:
            return False
        return hmac.compare_digest(candidate, self.token)

    def is_allowed_host(self, host_header: str | None) -> bool:
        """Allow only local loopback host headers matching the configured port."""
        if not host_header:
            return False
        host = host_header.strip().lower()
        if self.port is not None:
            allowed = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
            if self.port == 80:
                allowed.update({"127.0.0.1", "localhost"})
            return host in allowed
        return bool(_LOCAL_HOST_RE.match(host)) or host == "testserver"

    def is_same_origin(self, origin_header: str, host_header: str, scheme: str) -> bool:
        """Validate that an Origin header matches the request's scheme and Host."""
        parsed = urlparse(origin_header.strip())
        if not parsed.scheme or not parsed.netloc:
            return False
        return (
            parsed.scheme.lower() == scheme.lower()
            and parsed.netloc.lower() == host_header.strip().lower()
        )

    def requires_session(self, path: str) -> bool:
        """Return True for routes that must present a valid session cookie."""
        if path == "/openapi.json" or path == "/docs" or path == "/redoc":
            return True
        return path == "/api" or path.startswith("/api/")


class LocalAuthMiddleware(BaseHTTPMiddleware):
    """Enforces TrustedHost, same-origin on writes, and session cookie on API/OpenAPI."""

    def __init__(self, app, auth: AuthManager) -> None:
        super().__init__(app)
        self.auth = auth

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        host = request.headers.get("host")
        if not self.auth.is_allowed_host(host):
            return JSONResponse({"detail": "Invalid Host header"}, status_code=403)

        if request.method.upper() in _STATE_CHANGING_METHODS:
            origin = request.headers.get("origin")
            if origin is not None:
                if not host or not self.auth.is_same_origin(origin, host, request.url.scheme):
                    return JSONResponse({"detail": "Cross-origin request rejected"}, status_code=403)

        if self.auth.requires_session(request.url.path):
            cookie_val = request.cookies.get(COOKIE_NAME)
            if not self.auth.verify_token(cookie_val):
                return JSONResponse({"detail": "Authentication required"}, status_code=401)

        return await call_next(request)


def create_auth_router(auth: AuthManager) -> APIRouter:
    """Create the `/auth` route that exchanges the launch token for an HttpOnly cookie."""
    router = APIRouter()

    @router.get("/auth", include_in_schema=False)
    def authenticate(token: str = "") -> Response:
        if not auth.verify_token(token):
            return JSONResponse({"detail": "Invalid authentication token"}, status_code=403)
        resp = RedirectResponse(url="/", status_code=303)
        resp.set_cookie(
            key=COOKIE_NAME,
            value=auth.token,
            httponly=True,
            samesite="strict",
            path="/",
        )
        return resp

    return router
