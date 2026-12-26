
from app.core.db_ownership import assert_owned_database
from contextlib import asynccontextmanager
import logging

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.api import api_router
from app.core.config import (
    ALLOWED_CORS_HEADERS,
    ALLOWED_CORS_METHODS,
    EXPOSED_CORS_HEADERS,
    resolve_cors_configuration,
    resolve_docs_configuration,
    resolve_metrics_configuration,
    settings,
    validate_proxy_configuration,
    validate_runtime_database_startup,
)
from app.core.logging_config import (
    REQUEST_ID_HEADER,
    RequestCorrelationMiddleware,
    configure_logging,
    get_request_id,
    resolve_request_id,
)
from app.core.metrics import (
    PROMETHEUS_CONTENT_TYPE,
    HttpMetricsCollector,
    validate_metrics_configuration,
    verify_metrics_bearer_token,
)
from app.core.security import validate_security_startup
from app.core.security_headers import SecurityHeadersMiddleware, apply_security_headers
from app.db.session import engine, get_db

logger = logging.getLogger("mip.app")


def create_app(
    *,
    app_env: str | None = None,
    enable_api_docs: bool | None = None,
    metrics_enabled: bool | None = None,
    metrics_token: str | None = None,
    cors_origins: list[str] | str | None = None,
) -> FastAPI:
    """Build and configure the FastAPI application instance.

 - Initializes stdlib structured logging, RequestCorrelationMiddleware (`X-Request-ID`),
 and server-side exception traceback logging without exposing internals to clients.
 - Disables `/docs`, `/redoc`, and `/openapi.json` by default in `production` while
 preserving OpenAPI/Swagger in `development` and `testing`.
.3E-1 Lite: Initializes process-local HTTP metrics, fail-closed `/metrics` guard,
 and graceful synchronous SQLAlchemy engine disposal during lifespan shutdown.
.3E-2: Enforces production CORS/proxy guardrails, PostgreSQL TLS validation,
 and pure-ASGI HTTP security response headers (including unhandled HTTP 500 responses).
    """
    docs_cfg = resolve_docs_configuration(app_env=app_env, enable_api_docs=enable_api_docs)
    effective_env = str(docs_cfg["app_env"])
    docs_enabled = bool(docs_cfg["docs_enabled"])
    metrics_cfg = resolve_metrics_configuration(
        metrics_enabled=metrics_enabled,
        metrics_token=metrics_token,
    )
    effective_metrics_enabled = bool(metrics_cfg["metrics_enabled"])
    effective_metrics_token = str(metrics_cfg["metrics_token"])
    metrics_collector = HttpMetricsCollector()

    # Resolve CORS origins for middleware wiring; invalid/missing production origins
    # bind fail-closed (`[]`) here and raise RuntimeError during lifespan startup.
    try:
        cors_cfg = resolve_cors_configuration(app_env=effective_env, cors_origins=cors_origins)
        cors_allow_origins: list[str] = list(cors_cfg["allow_origins"])
    except RuntimeError:
        cors_allow_origins = []

    configure_logging(
        app_env=effective_env,
        log_level=settings.mip_log_level,
        log_format=settings.mip_log_format,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            validate_security_startup(app_env=effective_env)
            resolve_cors_configuration(app_env=effective_env, cors_origins=cors_origins)
            validate_proxy_configuration(app_env=effective_env)
            validate_metrics_configuration(
                metrics_enabled=effective_metrics_enabled,
                metrics_token=effective_metrics_token,
            )
            db_identity = validate_runtime_database_startup(app_env=effective_env)
            logger.info(
                "Application startup security, database target, and documentation policy verified",
                extra={
                    "app_env": effective_env,
                    "docs_enabled": docs_enabled,
                    "db_dialect": db_identity["dialect"],
                    "db_host": db_identity["host"],
                    "db_port": db_identity["port"],
                    "db_name": db_identity["database"],
                    "db_sslmode": db_identity["db_sslmode"],
                    "db_explicit": db_identity["configured_explicitly"],
                },
            )
            if (
                effective_env == "production"
                and str(db_identity["dialect"]).startswith("postgresql")
                and not bool(db_identity["db_tls_enforced"])
            ):
                logger.warning(
                    "PostgreSQL TLS encryption is not explicitly enforced in production; "
                    "configure MIP_DB_SSLMODE and MIP_DB_REQUIRE_TLS=true when deploying over untrusted networks",
                    extra={
                        "app_env": effective_env,
                        "db_sslmode": db_identity["db_sslmode"],
                    },
                )
            yield
        finally:
            engine.dispose()
            logger.info("Application shutdown completed", extra={"app_env": effective_env})

    fastapi_app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="RESTful API cho hệ thống phân tích hiệu quả chiến dịch quảng cáo và hỗ trợ ra quyết định marketing bằng Machine Learning.",
        docs_url=docs_cfg["docs_url"],
        redoc_url=docs_cfg["redoc_url"],
        openapi_url=docs_cfg["openapi_url"],
        lifespan=lifespan,
    )
    fastapi_app.state.metrics_collector = metrics_collector

    _HTTP_STATUS_CODES: dict[int, str] = {
        400: "BAD_REQUEST",
        401: "UNAUTHORIZED",
        403: "FORBIDDEN",
        404: "NOT_FOUND",
        405: "METHOD_NOT_ALLOWED",
        409: "CONFLICT",
        413: "PAYLOAD_TOO_LARGE",
        422: "VALIDATION_ERROR",
        429: "RATE_LIMITED",
        500: "INTERNAL_SERVER_ERROR",
        503: "SERVICE_UNAVAILABLE",
    }

    @fastapi_app.exception_handler(StarletteHTTPException)
    async def standardized_http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        """Preserve FastAPI `detail` while emitting unified M6.1B `code`, `message`, and `request_id`."""
        request_id = (
            getattr(request.state, "request_id", None)
            or get_request_id()
            or resolve_request_id(request.headers.get(REQUEST_ID_HEADER))
        )
        code = _HTTP_STATUS_CODES.get(exc.status_code, f"HTTP_{exc.status_code}")
        message = exc.detail if isinstance(exc.detail, str) else "Yêu cầu không hợp lệ."
        headers = dict(exc.headers or {})
        headers[REQUEST_ID_HEADER] = request_id
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "success": False,
                "code": code,
                "message": message,
                "detail": exc.detail,
                "request_id": request_id,
            },
            headers=headers,
        )

    @fastapi_app.exception_handler(RequestValidationError)
    async def standardized_validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """Return safe structured validation errors without reflecting raw password/token input values."""
        request_id = (
            getattr(request.state, "request_id", None)
            or get_request_id()
            or resolve_request_id(request.headers.get(REQUEST_ID_HEADER))
        )
        sensitive_loc_tokens = {"password", "current_password", "new_password", "confirm_new_password", "refresh_token", "access_token", "token", "secret"}
        safe_errors = []
        for err in exc.errors():
            loc = list(err.get("loc", ()))
            sanitized = {
                "type": err.get("type"),
                "loc": loc,
                "msg": err.get("msg"),
            }
            if not any(str(part).lower() in sensitive_loc_tokens for part in loc):
                if "input" in err and not isinstance(err["input"], (bytes, bytearray)):
                    sanitized["input"] = err["input"]
            safe_errors.append(sanitized)
        return JSONResponse(
            status_code=422,
            content={
                "success": False,
                "code": "VALIDATION_ERROR",
                "message": "Dữ liệu đầu vào không hợp lệ.",
                "detail": safe_errors,
                "details": safe_errors,
                "request_id": request_id,
            },
            headers={REQUEST_ID_HEADER: request_id},
        )

    @fastapi_app.exception_handler(Exception)
    async def global_unexpected_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        """Log full server-side exception traceback with request correlation ID while hiding internals from clients."""
        request_id = (
            getattr(request.state, "request_id", None)
            or get_request_id()
            or resolve_request_id(request.headers.get(REQUEST_ID_HEADER))
        )
        logger.error(
            "Unhandled server exception",
            exc_info=(type(exc), exc, exc.__traceback__),
            extra={
                "request_id": request_id,
                "http_method": request.method,
                "http_path": request.url.path,
                "status_code": 500,
                "exception_type": type(exc).__name__,
            },
        )
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "code": "INTERNAL_SERVER_ERROR",
                "message": "Đã xảy ra lỗi hệ thống nội bộ. Vui lòng liên hệ quản trị viên.",
                "detail": "Đã xảy ra lỗi hệ thống nội bộ. Vui lòng liên hệ quản trị viên.",
                "request_id": request_id,
            },
            headers=apply_security_headers({REQUEST_ID_HEADER: request_id}, request.url.path),
        )

    # Middleware order (Starlette wraps last-added outermost):
    # 1. Innermost: CORSMiddleware (explicit methods/headers allowlists)
    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_allow_origins,
        allow_credentials=True,
        allow_methods=list(ALLOWED_CORS_METHODS),
        allow_headers=list(ALLOWED_CORS_HEADERS),
        expose_headers=list(EXPOSED_CORS_HEADERS),
    )

    # 2. Middle: pure-ASGI SecurityHeadersMiddleware (baseline headers + scoped Cache-Control)
    fastapi_app.add_middleware(SecurityHeadersMiddleware)

    # 3. Outermost user middleware: binds X-Request-ID before headers/CORS/routing and records metrics
    fastapi_app.add_middleware(
        RequestCorrelationMiddleware,
        metrics_collector=metrics_collector,
    )

    # Root System Endpoints
    @fastapi_app.get("/", tags=["system"])
    def root():
        payload = {
            "success": True,
            "message": "Marketing Intelligence Platform API is running",
            "version": "1.0.0",
        }
        if docs_enabled:
            payload["docs"] = "/docs"
        return payload

    @fastapi_app.get("/health/live", tags=["system"])
    def health_live():
        """Process liveness probe (zero external DB dependency)."""
        return {
            "status": "alive",
            "app_name": settings.app_name,
        }

    @fastapi_app.get("/health/ready", tags=["system"])
    def health_ready(db: Session = Depends(get_db)):
        """Readiness probe verifying database connectivity and migration state without leaking internals."""
        assert_owned_database(db)
        try:
            db.execute(text("SELECT 1"))
            schema_ready = True
            try:
                rev = db.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).scalar()
                schema_ready = bool(rev)
            except SQLAlchemyError:
                schema_ready = False
        except SQLAlchemyError:
            logger.warning("Readiness check database connectivity failure")
            return JSONResponse(
                status_code=503,
                content={
                    "status": "not_ready",
                    "database": "disconnected",
                    "schema_initialized": False,
                    "app_name": settings.app_name,
                },
            )

        if not schema_ready:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "not_ready",
                    "database": "connected",
                    "schema_initialized": False,
                    "app_name": settings.app_name,
                },
            )

        return {
            "status": "ready",
            "database": "connected",
            "schema_initialized": True,
            "app_name": settings.app_name,
        }

    @fastapi_app.get("/health", tags=["system"])
    def health(db: Session = Depends(get_db)):
        assert_owned_database(db)
        try:
            db.execute(text("SELECT 1"))
        except SQLAlchemyError:
            logger.warning("Health check database connectivity failure")
            return JSONResponse(
                status_code=503,
                content={
                    "status": "unhealthy",
                    "database": "disconnected",
                    "app_name": settings.app_name,
                },
            )

        return {
            "status": "healthy",
            "database": "connected",
            "app_name": settings.app_name,
        }

    @fastapi_app.get("/metrics", include_in_schema=False)
    def metrics_endpoint(request: Request) -> Response:
        """Fail-closed process-local Prometheus metrics endpoint (M6.3E-1 Lite)."""
        if not effective_metrics_enabled:
            raise StarletteHTTPException(status_code=404, detail="Not Found")

        if not verify_metrics_bearer_token(
            request.headers.get("authorization"),
            effective_metrics_token,
        ):
            raise StarletteHTTPException(
                status_code=401,
                detail="Unauthorized",
                headers={"WWW-Authenticate": "Bearer"},
            )

        return Response(
            content=metrics_collector.render_prometheus(),
            media_type=PROMETHEUS_CONTENT_TYPE,
        )

    # Include API v1 Router
    fastapi_app.include_router(api_router, prefix=settings.api_v1_str)

    return fastapi_app


app = create_app()
