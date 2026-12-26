"""Minimal Pure-ASGI HTTP Security Response Headers Middleware.

Applies baseline security headers on every HTTP response using set-if-absent
semantics (never overwriting explicit endpoint headers) and `Cache-Control: no-store`
strictly on sensitive authentication, CRM, admin, metrics, and health probe routes.

Content-Security-Policy is intentionally deferred until the M7 frontend architecture
is finalized.
"""

from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

BASELINE_SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
)

_BASELINE_SECURITY_HEADERS_BYTES: tuple[tuple[bytes, bytes], ...] = tuple(
    (name.lower().encode("ascii"), value.encode("ascii"))
    for name, value in BASELINE_SECURITY_HEADERS
)

_NO_STORE_PREFIXES: tuple[str, ...] = (
    "/api/v1/auth",
    "/api/v1/crm",
    "/api/v1/admin",
)

_NO_STORE_EXACT_PATHS: frozenset[str] = frozenset(
    {
        "/metrics",
        "/health",
        "/health/live",
        "/health/ready",
    }
)


def should_apply_no_store(path: str | None) -> bool:
    """Return True when `Cache-Control: no-store` should be applied using exact path boundaries.

    Matches `/api/v1/auth`, `/api/v1/crm`, `/api/v1/admin` and their descendants,
    plus `/metrics`, `/health`, `/health/live`, and `/health/ready`.
    Never matches unrelated sibling prefixes such as `/api/v1/crm-public`.
    """
    if not path or not isinstance(path, str):
        return False
    normalized = path.rstrip("/") or "/"
    if normalized in _NO_STORE_EXACT_PATHS:
        return True
    for prefix in _NO_STORE_PREFIXES:
        if normalized == prefix or normalized.startswith(prefix + "/"):
            return True
    return False


def apply_security_headers(headers: dict[str, str], path: str | None) -> dict[str, str]:
    """Return a copy of `headers` with baseline security headers (and optional no-store) set if absent.

    Used by the global unhandled-500 exception handler so server-generated HTTP 500
    responses emitted by Starlette's outer `ServerErrorMiddleware` receive the exact
    same security headers as responses passing through `SecurityHeadersMiddleware`.
    """
    updated = dict(headers)
    existing_lower = {k.lower() for k in updated}
    for name, value in BASELINE_SECURITY_HEADERS:
        if name.lower() not in existing_lower:
            updated[name] = value
            existing_lower.add(name.lower())
    if should_apply_no_store(path) and "cache-control" not in existing_lower:
        updated["Cache-Control"] = "no-store"
    return updated


class SecurityHeadersMiddleware:
    """Pure-ASGI middleware attaching baseline security headers without buffering responses."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        apply_no_store = should_apply_no_store(scope.get("path"))

        async def send_with_security_headers(message: Message) -> None:
            if message.get("type") == "http.response.start":
                headers = list(message.get("headers", []))
                existing_names = {k.lower() for k, _ in headers}
                for name_bytes, value_bytes in _BASELINE_SECURITY_HEADERS_BYTES:
                    if name_bytes not in existing_names:
                        headers.append((name_bytes, value_bytes))
                        existing_names.add(name_bytes)
                if apply_no_store and b"cache-control" not in existing_names:
                    headers.append((b"cache-control", b"no-store"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_security_headers)
