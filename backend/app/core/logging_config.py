"""Structured Logging, Request Correlation ID & Secret-Safe Observability.

Uses strictly Python standard library (`logging`, `contextvars`, `json`, `re`, `uuid`)
with zero external dependencies.

Guarantees:
- Every HTTP request receives a validated `X-Request-ID` stored in both `ContextVar` and
 `request.state.request_id`, echoed in the response header, and reset on request exit.
- Client-supplied `X-Request-ID` values are strictly validated (`^[A-Za-z0-9._-]{1,64}$`);
 invalid values (control chars, CRLF, spaces, overly long strings, log injection payloads)
 are rejected and replaced with a fresh UUID4.
- Production environments default to `INFO` (never `DEBUG`) and structured JSON output.
- Defensive secret/credential sanitization prevents Authorization headers, Bearer tokens,
 passwords, or database URL credentials from appearing in server logs.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from datetime import datetime, timezone
import json
import logging
import os
import re
import sys
import time
from typing import Any, Optional
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = "X-Request-ID"
REQUEST_ID_HEADER_BYTES = b"x-request-id"
_VALID_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

_VALID_LOG_LEVELS: dict[str, int] = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "WARN": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}

# Defensive secret scrubbing patterns for log messages and exception strings
_BEARER_TOKEN_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*")
_AUTH_HEADER_RE = re.compile(r"(?i)(authorization\s*[:=]\s*)([^\s,;'\"]+)")
_DB_CRED_RE = re.compile(r"(?i)(postgres(?:ql)?(?:\+\w+)?://[^:\s/@]+:)([^@\s/]+)(@)")
_SECRET_KV_RE = re.compile(
    r"(?i)\b(password|passwd|pwd|access_token|refresh_token|secret_key|mip_jwt_secret_key|mip_intake_hmac_secret|mip_metrics_token|api_key|gemini_api_key|token)\s*([:=])\s*(['\"]?)([^\s,;'\"}]+)\3"
)

_request_id_ctx: ContextVar[Optional[str]] = ContextVar("mip_request_id", default=None)


def get_request_id() -> Optional[str]:
    """Return the active correlation request ID for the current execution context."""
    return _request_id_ctx.get()


def set_request_id(request_id: str) -> Token[Optional[str]]:
    """Bind a request ID to the current context and return the reset token."""
    return _request_id_ctx.set(request_id)


def reset_request_id(token: Token[Optional[str]]) -> None:
    """Restore the previous context state so correlation IDs never leak across requests."""
    _request_id_ctx.reset(token)


def is_valid_request_id(value: Optional[str]) -> bool:
    """Validate client-supplied X-Request-ID against strict length and character policy."""
    if not value or not isinstance(value, str):
        return False
    # Reject leading/trailing whitespace or any control characters explicitly
    if value != value.strip():
        return False
    return bool(_VALID_REQUEST_ID_RE.match(value))


def resolve_request_id(raw_value: Optional[str]) -> str:
    """Preserve a valid client X-Request-ID or generate a fresh UUID4 replacement."""
    if is_valid_request_id(raw_value):
        return raw_value  # type: ignore[return-value]
    return str(uuid.uuid4())


def redact_sensitive_text(text: str) -> str:
    """Scrub credentials, tokens, and connection-string passwords from log text."""
    if not text:
        return text
    cleaned = _BEARER_TOKEN_RE.sub("Bearer [REDACTED]", text)
    cleaned = _AUTH_HEADER_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = _DB_CRED_RE.sub(r"\1[REDACTED]\3", cleaned)
    cleaned = _SECRET_KV_RE.sub(r"\1\2[REDACTED]", cleaned)
    return cleaned


class RequestContextAndSecretFilter(logging.Filter):
    """Attach active `request_id` and redact any accidental secrets from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "request_id", None):
            record.request_id = get_request_id() or "-"

        # Sanitize formatted message safely without mutating non-string args unexpectedly
        try:
            rendered = record.getMessage()
            scrubbed = redact_sensitive_text(rendered)
            if scrubbed != rendered:
                record.msg = scrubbed
                record.args = ()
        except Exception:
            pass

        return True


class StructuredJsonFormatter(logging.Formatter):
    """Emit single-line structured JSON logs with UTC ISO-8601 timestamps and tracebacks."""

    _EXTRA_FIELDS = (
        "request_id",
        "http_method",
        "http_path",
        "status_code",
        "duration_ms",
        "sql_fingerprint",
        "slow_query_threshold_ms",
        "exception_type",
        "app_env",
        "docs_enabled",
        "db_sslmode",
    )

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()
        payload: dict[str, Any] = {
            "timestamp": ts,
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", None) or get_request_id() or "-",
            "message": redact_sensitive_text(record.getMessage()),
        }

        for field in self._EXTRA_FIELDS:
            if field == "request_id":
                continue
            val = getattr(record, field, None)
            if val is not None:
                payload[field] = redact_sensitive_text(val) if isinstance(val, str) else val

        if record.exc_info:
            payload["exception_type"] = (
                getattr(record, "exception_type", None)
                or (record.exc_info[0].__name__ if record.exc_info[0] else "Exception")
            )
            payload["traceback"] = redact_sensitive_text(self.formatException(record.exc_info))

        return json.dumps(payload, ensure_ascii=False, default=str)


class StructuredTextFormatter(logging.Formatter):
    """Readable single-line text formatter with UTC timestamp and request correlation ID."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()
        req_id = getattr(record, "request_id", None) or get_request_id() or "-"
        msg = redact_sensitive_text(record.getMessage())
        base = f"{ts} | {record.levelname:8s} | {record.name} | req={req_id} | {msg}"
        if record.exc_info:
            tb = redact_sensitive_text(self.formatException(record.exc_info))
            return f"{base}\n{tb}"
        return base


def resolve_log_level(app_env: str, configured_level: Optional[str] = None) -> int:
    """Resolve effective log level; production defaults to INFO and ignores unset DEBUG."""
    env_norm = (app_env or "development").strip().lower()
    raw = (configured_level or os.environ.get("MIP_LOG_LEVEL") or "").strip().upper()

    if raw in _VALID_LOG_LEVELS:
        # Guardrail: in production, do not allow accidental default DEBUG unless explicitly valid
        if env_norm in {"prod", "production"} and raw == "DEBUG" and os.environ.get("MIP_ALLOW_PROD_DEBUG_LOGS") != "1":
            return logging.INFO
        return _VALID_LOG_LEVELS[raw]

    return logging.INFO


def configure_logging(
    *,
    app_env: str = "development",
    log_level: Optional[str] = None,
    log_format: Optional[str] = None,
) -> logging.Logger:
    """Configure the `mip` application logger idempotently using Python standard logging."""
    level = resolve_log_level(app_env, log_level)
    fmt_name = (log_format or os.environ.get("MIP_LOG_FORMAT") or "json").strip().lower()
    formatter: logging.Formatter = (
        StructuredTextFormatter() if fmt_name == "text" else StructuredJsonFormatter()
    )

    app_logger = logging.getLogger("mip")
    app_logger.disabled = False
    app_logger.propagate = True
    app_logger.setLevel(level)

    # Re-enable child loggers in case Alembic's fileConfig(disable_existing_loggers=True) ran in-process
    for child_name in ("mip.app", "mip.http", "mip.db"):
        child_logger = logging.getLogger(child_name)
        child_logger.disabled = False
        child_logger.propagate = True

    # Replace only our managed handler so pytest caplog / external handlers remain intact
    managed_handlers = [h for h in app_logger.handlers if getattr(h, "_mip_managed", False)]
    for h in managed_handlers:
        app_logger.removeHandler(h)

    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler._mip_managed = True  # type: ignore[attr-defined]
    stream_handler.setLevel(level)
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(RequestContextAndSecretFilter())
    app_logger.addHandler(stream_handler)

    # Attach request-id/secret filter on logger itself so propagated records (e.g. pytest caplog)
    # also carry `request_id` and sanitized text.
    if not any(isinstance(f, RequestContextAndSecretFilter) for f in app_logger.filters):
        app_logger.addFilter(RequestContextAndSecretFilter())

    return app_logger


class RequestCorrelationMiddleware:
    """Pure ASGI middleware managing `X-Request-ID` correlation and safe HTTP request logging.

    Stores `request_id` in both `scope["state"]["request_id"]` and `ContextVar`, attaches
    `X-Request-ID` to every HTTP response header, logs normal requests (including 4xx) at INFO
    without logging request bodies or Authorization headers, and resets ContextVar strictly in
    `finally` to prevent cross-request leakage.
    """

    def __init__(self, app: ASGIApp, metrics_collector: Any = None) -> None:
        self.app = app
        self.logger = logging.getLogger("mip.http")
        self.metrics_collector = metrics_collector
        self._extract_route_template: Any = None
        self._is_metrics_request: Any = None
        if metrics_collector is not None:
            from app.core.metrics import extract_route_template, is_metrics_request

            self._extract_route_template = extract_route_template
            self._is_metrics_request = is_metrics_request

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        raw_req_id: Optional[str] = None
        for header_name, header_val in scope.get("headers", []):
            if header_name.lower() == REQUEST_ID_HEADER_BYTES:
                try:
                    raw_req_id = header_val.decode("latin-1")
                except Exception:
                    raw_req_id = None
                break

        request_id = resolve_request_id(raw_req_id)
        state = scope.setdefault("state", {})
        state["request_id"] = request_id

        token = set_request_id(request_id)
        start_time = time.perf_counter()
        status_code_holder: dict[str, Optional[int]] = {"code": None}
        unhandled_exception = False

        async def send_with_request_id(message: Message) -> None:
            if message.get("type") == "http.response.start":
                status_code_holder["code"] = int(message.get("status", 200))
                headers = list(message.get("headers", []))
                # Replace any existing X-Request-ID header cleanly
                headers = [
                    (k, v) for (k, v) in headers if k.lower() != REQUEST_ID_HEADER_BYTES
                ]
                headers.append((REQUEST_ID_HEADER_BYTES, request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            try:
                await self.app(scope, receive, send_with_request_id)
            except BaseException:
                unhandled_exception = True
                raise
            finally:
                duration_seconds = max(0.0, time.perf_counter() - start_time)
                duration_ms = round(duration_seconds * 1000.0, 2)
                status_code = status_code_holder["code"]
                if self.metrics_collector is not None:
                    try:
                        effective_status = (
                            status_code
                            if status_code is not None
                            else (500 if unhandled_exception else None)
                        )
                        if (
                            effective_status is not None
                            and self._is_metrics_request is not None
                            and self._extract_route_template is not None
                            and not self._is_metrics_request(scope)
                        ):
                            self.metrics_collector.observe(
                                method=scope.get("method"),
                                route=self._extract_route_template(scope),
                                status_code=effective_status,
                                duration_seconds=duration_seconds,
                            )
                    except Exception:
                        # Observability failures must never mask responses or application exceptions.
                        pass
                # Log normal completions (2xx/3xx/4xx/503 handled by endpoints); unhandled 500
                # exceptions are logged with full traceback in global_unexpected_exception_handler.
                if status_code is not None:
                    self.logger.info(
                        "HTTP request completed",
                        extra={
                            "request_id": request_id,
                            "http_method": scope.get("method", "UNKNOWN"),
                            "http_path": scope.get("path", ""),
                            "status_code": status_code,
                            "duration_ms": duration_ms,
                        },
                    )
        finally:
            reset_request_id(token)
