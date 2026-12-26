"""— Multi-Worker Safe Rate Limiting, Atomic Idempotency & Sequence Code Service.

Production Concurrency & Privacy Guarantees:
1. PostgreSQL-Backed Shared Rate Limiting (`public_rate_limit_events`):
 - Zero Python in-memory dictionaries; state is shared across all Uvicorn/Gunicorn workers.
 - Executes inside an independent short transaction (`engine.begin()`) decoupled from the
 caller's business transaction so rollbacks never erase consumed rate-limit hits.
 - Uses per-bucket PostgreSQL transaction-scoped advisory locks (`pg_advisory_xact_lock`)
 so concurrent workers hitting the same IP serialize atomically without blocking other IPs.
 - Fail-closed: if the rate-limiter DB operation fails, raises HTTP 503 (`RATE_LIMITER_UNAVAILABLE`)
 and NEVER silently falls back to in-memory state or fail-open behavior.
 - Stores strictly a keyed HMAC-SHA256 `bucket_key` (NEVER raw IPv4/IPv6 or PII).
 - Bounded opportunistic retention cleanup (`LIMIT 200` per cleanup pass; never full-table DELETE).
2. Trusted Proxy Client IP Resolution:
 - Never blindly trusts `X-Forwarded-For` or `X-Real-IP`.
 - Forwarded headers are honored ONLY when the TCP peer (`request.client.host`) matches an
 explicitly configured IP/CIDR in `MIP_TRUSTED_PROXIES` (or synthetic Starlette `testclient`
 in `testing` mode when `mip_trust_testclient_forwarded_headers=True`).
3. Atomic PostgreSQL Idempotency Claims (`public_intake_idempotency`):
 - Uses keyed HMAC-SHA256 hashes (NEVER stores raw email, phone, message, or idempotency keys).
 - Acquires per-key transaction-scoped advisory lock (`pg_advisory_xact_lock`) inside the
 business transaction + `UNIQUE (scope, dedup_key_hash)` constraint:
 * First request commits -> concurrent competitor immediately observes committed row -> HTTP 409.
 * First request rolls back -> claim rolls back and lock releases -> retry succeeds cleanly.
 * Explicit keys remain permanently deduplicated (`expires_at IS NULL`).
 * Automatic fingerprints expire cleanly after 60 seconds and can be reused thereafter.
 - Preserves backward compatibility with legacy `idempotency_fingerprint` rows during rollout.
4. Atomic Sequence Business Code Generation (`next_atomic_code`):
 - Replaces `MAX(id)` with dedicated PostgreSQL sequences (`nextval`) for `CrmAccount`, `Lead`,
 `ConsultationRequest`, and `ContactInquiry`, eliminating duplicate code races across workers.
"""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

from datetime import datetime, timedelta
import hashlib
import hmac
import ipaddress
import logging
import os
import random
from typing import Any, Optional

from fastapi import HTTPException, Request, status
from sqlalchemy import Engine, delete, func, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.db_preconnect import PreconnectSafetyError
from app.core.config import (
    Settings,
    resolve_app_environment,
    settings,
)
from app.core.security import (
    _resolve_and_validate_jwt_secret,
    ensure_utc,
    resolve_optional_intake_hmac_secret,
    utc_now,
)
from app.models.crm import PublicIntakeIdempotency, PublicRateLimitEvent

logger = logging.getLogger("mip.public_intake_guard")

PUBLIC_INTAKE_RATE_LIMIT_MAX = 5
PUBLIC_INTAKE_RATE_LIMIT_WINDOW_SECONDS = 15 * 60  # 15 minutes
PUBLIC_INTAKE_IDEMPOTENCY_WINDOW_SECONDS = 60
_CLEANUP_BATCH_LIMIT = 200

_TABLE_TO_PG_SEQUENCE: dict[str, str] = {
    "crm_accounts": "seq_crm_account_code",
    "leads": "seq_crm_lead_code",
    "consultation_requests": "seq_consultation_request_code",
    "contact_inquiries": "seq_contact_inquiry_code",
}


# 1. Keyed HMAC & IPv4/IPv6 Canonicalization (Zero Raw IP / PII Storage)


def _get_hmac_key_bytes() -> bytes:
    """Resolve HMAC signing key from config/env/file or JWT secret (never static in production)."""
    explicit = resolve_optional_intake_hmac_secret()
    if explicit is not None:
        return explicit.encode("utf-8")
    return _resolve_and_validate_jwt_secret().encode("utf-8")


def compute_keyed_hmac(namespace: str, raw_value: str) -> str:
    """Compute a 64-character keyed HMAC-SHA256 digest without storing raw input."""
    key = _get_hmac_key_bytes()
    msg = f"mip-m6.1c:{namespace}:{raw_value}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def normalize_client_ip(ip_address: Optional[str]) -> Optional[str]:
    """Canonicalize IPv4 / IPv6 / IPv4-mapped IPv6 addresses consistently."""
    if not ip_address:
        return None
    cleaned = ip_address.strip()
    if not cleaned:
        return None
    # Strip brackets around IPv6 literal with optional port, e.g. '[2001:db8::1]:443'
    if cleaned.startswith("[") and "]" in cleaned:
        cleaned = cleaned[1 : cleaned.index("]")]
    elif cleaned.count(":") == 1 and "." in cleaned:
        # IPv4 with port, e.g. '203.0.113.10:54321'
        cleaned = cleaned.split(":", 1)[0]
    try:
        parsed = ipaddress.ip_address(cleaned)
        if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
            return str(parsed.ipv4_mapped)
        return parsed.compressed
    except ValueError:
        return cleaned[:45]


def hash_client_ip(ip_address: Optional[str]) -> Optional[str]:
    """Return keyed HMAC-SHA256 identifier for a canonicalized client IP (never raw IP)."""
    norm = normalize_client_ip(ip_address)
    if not norm:
        return None
    return compute_keyed_hmac("public-ip", norm)


# 2. Trusted Proxy Client IP Extraction (Anti-Spoofing)


def _parse_trusted_proxy_networks(raw_config: Optional[str]) -> list[ipaddress._BaseNetwork]:
    raw = raw_config if raw_config is not None else (os.environ.get("MIP_TRUSTED_PROXIES") or settings.mip_trusted_proxies)
    if not raw or not raw.strip():
        return []
    networks: list[ipaddress._BaseNetwork] = []
    for token in raw.split(","):
        item = token.strip()
        if not item:
            continue
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            logger.warning("Ignoring invalid MIP_TRUSTED_PROXIES entry")
    return networks


def _is_trusted_proxy_peer(peer_host: Optional[str]) -> bool:
    if not peer_host:
        return False
    cleaned_peer = peer_host.strip()
    # Allow Starlette's synthetic 'testclient' peer ONLY in testing when explicitly enabled
    if (
        cleaned_peer == "testclient"
        and resolve_app_environment() == "testing"
        and bool(settings.mip_trust_testclient_forwarded_headers)
    ):
        return True
    norm_peer = normalize_client_ip(cleaned_peer)
    if not norm_peer:
        return False
    try:
        peer_addr = ipaddress.ip_address(norm_peer)
    except ValueError:
        return False
    for net in _parse_trusted_proxy_networks(None):
        if peer_addr in net:
            return True
    return False


def resolve_trusted_client_ip(request: Optional[Request]) -> Optional[str]:
    """Extract client IP safely without blindly trusting spoofable forwarded headers.

    - Only inspects `X-Forwarded-For` / `X-Real-IP` if the immediate TCP peer is a configured
      trusted proxy (`MIP_TRUSTED_PROXIES`).
    - Otherwise always uses `request.client.host`.
    """
    if request is None:
        return None
    peer_host = request.client.host if (request.client and request.client.host) else None

    if _is_trusted_proxy_peer(peer_host):
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for and forwarded_for.strip():
            # Walk right-to-left skipping known trusted proxy hops; fallback to left-most client IP
            hops = [h.strip() for h in forwarded_for.split(",") if h.strip()]
            trusted_nets = _parse_trusted_proxy_networks(None)
            if trusted_nets:
                for hop in reversed(hops):
                    norm_hop = normalize_client_ip(hop)
                    try:
                        hop_addr = ipaddress.ip_address(norm_hop or "")
                        if any(hop_addr in net for net in trusted_nets):
                            continue
                    except ValueError:
                        pass
                    return normalize_client_ip(hop)
            if hops:
                return normalize_client_ip(hops[0])

        real_ip = request.headers.get("x-real-ip")
        if real_ip and real_ip.strip():
            return normalize_client_ip(real_ip)

    return normalize_client_ip(peer_host)


# 3. PostgreSQL-Backed Multi-Worker Rate Limiter (Fail-Closed)


def _resolve_engine_from_session(db: Session) -> Engine:
    assert_owned_database(db)
    bind = db.get_bind()
    if isinstance(bind, Engine):
        return bind
    # SQLAlchemy Connection -> underlying Engine
    return bind.engine


def enforce_public_rate_limit(
    db: Session,
    ip_address: Optional[str],
    *,
    endpoint_scope: str = "public_intake",
    max_requests: int = PUBLIC_INTAKE_RATE_LIMIT_MAX,
    window_seconds: int = PUBLIC_INTAKE_RATE_LIMIT_WINDOW_SECONDS,
) -> None:
    """Enforce multi-worker shared sliding-window rate limiting in an independent DB transaction.

    - Default policy: 5 requests / 15 minutes / client IP bucket.
    - Independent short transaction: survives caller business rollbacks.
    - Per-bucket advisory lock on PostgreSQL: zero cross-worker race conditions, zero global lock.
    - Fail-closed: DB failure raises HTTP 503 (`RATE_LIMITER_UNAVAILABLE`), never fails open.
    """
    assert_owned_database(db)
    bucket_key = hash_client_ip(ip_address) or compute_keyed_hmac("public-ip", "anonymous-local")
    now = utc_now()
    window_start = now - timedelta(seconds=window_seconds)
    expires_at = now + timedelta(seconds=window_seconds)

    try:
        eng = _resolve_engine_from_session(db)
        dialect_name = eng.dialect.name

        with eng.begin() as rl_conn:
            if dialect_name == "postgresql":
                # Serialize ONLY concurrent requests sharing the same `(endpoint_scope, bucket_key)`
                lock_key = f"mip_rl:{endpoint_scope}:{bucket_key}"
                rl_conn.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                    {"lock_key": lock_key},
                )

            current_count = int(
                rl_conn.execute(
                    select(func.count(PublicRateLimitEvent.id)).where(
                        PublicRateLimitEvent.bucket_key == bucket_key,
                        PublicRateLimitEvent.endpoint_scope == endpoint_scope,
                        PublicRateLimitEvent.created_at > window_start,
                    )
                ).scalar()
                or 0
            )

            if current_count >= max_requests:
                logger.warning(
                    "Public intake rate limit exceeded",
                    extra={
                        "event_type": "rate_limit_denied",
                        "endpoint_scope": endpoint_scope,
                        "bucket_prefix": bucket_key[:12],
                        "window_count": current_count,
                        "limit": max_requests,
                    },
                )
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Bạn đã gửi quá nhiều yêu cầu trong thời gian ngắn. Vui lòng thử lại sau 15 phút.",
                )

            rl_conn.execute(
                PublicRateLimitEvent.__table__.insert().values(
                    bucket_key=bucket_key,
                    endpoint_scope=endpoint_scope,
                    created_at=now,
                    expires_at=expires_at,
                )
            )

            # Opportunistic bounded retention cleanup (never unbounded full-table DELETE)
            if random.randint(1, 20) == 1:
                expired_ids = list(
                    rl_conn.execute(
                        select(PublicRateLimitEvent.id)
                        .where(PublicRateLimitEvent.expires_at < now)
                        .order_by(PublicRateLimitEvent.expires_at.asc())
                        .limit(_CLEANUP_BATCH_LIMIT)
                    ).scalars()
                )
                if expired_ids:
                    rl_conn.execute(
                        delete(PublicRateLimitEvent).where(PublicRateLimitEvent.id.in_(expired_ids))
                    )
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        logger.error(
            "PostgreSQL rate limiter unavailable — failing closed",
            extra={
                "event_type": "rate_limit_db_error",
                "endpoint_scope": endpoint_scope,
                "safe_error_code": "RATE_LIMITER_UNAVAILABLE",
                "error_class": type(exc).__name__,
            },
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dịch vụ kiểm soát lưu lượng tạm thời không khả dụng. Vui lòng thử lại sau.",
        ) from None


def cleanup_expired_rate_limit_events(db: Session, *, batch_size: int = _CLEANUP_BATCH_LIMIT) -> int:
    """Explicit bounded cleanup helper for maintenance or automated retention verification."""
    assert_owned_database(db)
    now = utc_now()
    eng = _resolve_engine_from_session(db)
    with eng.begin() as conn:
        expired_ids = list(
            conn.execute(
                select(PublicRateLimitEvent.id)
                .where(PublicRateLimitEvent.expires_at < now)
                .order_by(PublicRateLimitEvent.expires_at.asc())
                .limit(batch_size)
            ).scalars()
        )
        if not expired_ids:
            return 0
        res = conn.execute(
            delete(PublicRateLimitEvent).where(PublicRateLimitEvent.id.in_(expired_ids))
        )
        return int(res.rowcount or 0)


def clear_public_intake_rate_limits(
    db_or_engine: Optional[Session | Engine] = None,
    *,
    clear_idempotency: bool = False,
) -> None:
    """Clear rate-limit events on an isolated test database (strictly test-guarded).

    PostgreSQL cleanup (including supplied engines/sessions) is blocked before
    connection. Legacy SQLite fixture cleanup remains explicit and isolated.
    """
    assert_owned_database(db_or_engine)
    eng: Optional[Engine] = None
    owned_engine = False

    if isinstance(db_or_engine, Session):
        eng = _resolve_engine_from_session(db_or_engine)
    elif isinstance(db_or_engine, Engine):
        eng = db_or_engine
    elif os.environ.get("PYTEST_CURRENT_TEST"):
        s = Settings()
        if s.mip_test_database_url:
            raise PreconnectSafetyError("PostgreSQL rate-limit test cleanup is blocked before connection.")

    if eng is None:
        return

    if eng.dialect.name == "postgresql":
        raise PreconnectSafetyError("Supplied PostgreSQL cleanup engine is unverified and blocked.")

    try:
        with eng.begin() as conn:
            # Verify table exists before deleting (safe during early M1/M2 schema tests)
            if eng.dialect.name == "postgresql":
                has_tbl = conn.execute(
                    text("SELECT to_regclass('public.public_rate_limit_events')")
                ).scalar()
                if has_tbl is None:
                    return
            conn.execute(delete(PublicRateLimitEvent))
            if clear_idempotency:
                if eng.dialect.name == "postgresql":
                    has_idem = conn.execute(
                        text("SELECT to_regclass('public.public_intake_idempotency')")
                    ).scalar()
                    if has_idem is not None:
                        conn.execute(delete(PublicIntakeIdempotency))
                else:
                    conn.execute(delete(PublicIntakeIdempotency))
    except SQLAlchemyError:
        # Ignore cleanly if called against a pre-0005 disposable SQLite schema in legacy tests
        return
    finally:
        if owned_engine and eng is not None:
            eng.dispose()


# 4. Atomic Multi-Worker Idempotency Claim (Transaction-Coupled + Advisory Lock)


def claim_public_intake_idempotency(
    db: Session,
    *,
    scope: str,
    explicit_key: Optional[str],
    auto_fingerprint_raw: str,
    legacy_model: Any,
    legacy_fingerprint: str,
    now: datetime,
    window_seconds: int = PUBLIC_INTAKE_IDEMPOTENCY_WINDOW_SECONDS,
    conflict_detail_explicit: str,
    conflict_detail_auto: str,
) -> PublicIntakeIdempotency:
    """Atomically claim an idempotency key/fingerprint inside the caller's business transaction.

    Concurrency & Rollback Semantics:
    - On PostgreSQL, acquires `pg_advisory_xact_lock` scoped to `(scope, dedup_key_hash)` so
      competing workers serialize cleanly:
        * If Worker 1 commits -> Worker 2 sees committed row -> HTTP 409 Conflict.
        * If Worker 1 rolls back -> claim rolls back and lock releases -> Worker 2 succeeds.
    - Explicit keys never expire (`expires_at IS NULL`).
    - Auto fingerprints expire after `window_seconds` (60s) and can be cleanly reclaimed afterward.
    - Checks legacy `legacy_model.idempotency_fingerprint` for zero-gap rolling upgrade compatibility.
    """
    assert_owned_database(db)
    is_explicit = bool(explicit_key and explicit_key.strip())
    if is_explicit:
        key_type = "explicit_key"
        dedup_key_hash = compute_keyed_hmac(f"idem:{scope}:key", explicit_key.strip())
        expires_at: Optional[datetime] = None
        conflict_detail = conflict_detail_explicit
    else:
        key_type = "auto_fingerprint"
        dedup_key_hash = compute_keyed_hmac(f"idem:{scope}:auto", auto_fingerprint_raw)
        expires_at = ensure_utc(now) + timedelta(seconds=window_seconds)
        conflict_detail = conflict_detail_auto

    bind = db.get_bind()
    dialect_name = bind.dialect.name if bind is not None else ""
    if dialect_name == "postgresql":
        lock_key = f"mip_idem:{scope}:{dedup_key_hash}"
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
            {"lock_key": lock_key},
        )

    existing_claim = db.scalar(
        select(PublicIntakeIdempotency).where(
            PublicIntakeIdempotency.scope == scope,
            PublicIntakeIdempotency.dedup_key_hash == dedup_key_hash,
        )
    )
    if existing_claim is not None:
        still_active = (
            is_explicit
            or existing_claim.expires_at is None
            or ensure_utc(existing_claim.expires_at) > ensure_utc(now)
        )
        if still_active:
            logger.info(
                "Duplicate public intake rejected by atomic idempotency guard",
                extra={
                    "event_type": "idempotency_conflict",
                    "scope": scope,
                    "key_type": key_type,
                    "hash_prefix": dedup_key_hash[:12],
                },
            )
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=conflict_detail)

        # Auto fingerprint window expired -> reclaim row atomically inside current transaction
        existing_claim.key_type = key_type
        existing_claim.status = "CLAIMED"
        existing_claim.resource_code = None
        existing_claim.created_at = ensure_utc(now)
        existing_claim.expires_at = expires_at
        db.flush()
        return existing_claim

    # Rolling-upgrade compatibility: inspect legacy fingerprint column if no M6.1C claim row exists
    if legacy_model is not None and legacy_fingerprint:
        if is_explicit:
            legacy_hit = db.scalar(
                select(legacy_model.id).where(legacy_model.idempotency_fingerprint == legacy_fingerprint).limit(1)
            )
            if legacy_hit is not None:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=conflict_detail)
        else:
            legacy_recent = db.scalar(
                select(legacy_model)
                .where(legacy_model.idempotency_fingerprint == legacy_fingerprint)
                .order_by(legacy_model.id.desc())
                .limit(1)
            )
            if legacy_recent is not None and legacy_recent.created_at is not None:
                delta_sec = (ensure_utc(now) - ensure_utc(legacy_recent.created_at)).total_seconds()
                if delta_sec <= window_seconds:
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=conflict_detail)

    claim = PublicIntakeIdempotency(
        scope=scope,
        key_type=key_type,
        dedup_key_hash=dedup_key_hash,
        status="CLAIMED",
        resource_code=None,
        created_at=ensure_utc(now),
        expires_at=expires_at,
    )
    db.add(claim)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=conflict_detail) from exc
    return claim


# 5. Atomic Business Code Generation via PostgreSQL Sequences (No MAX(id) Race)


def next_atomic_code(
    db: Session,
    model_cls: Any,
    code_attr: Any,
    prefix: str,
    start: int = 1001,
) -> str:
    """Generate a collision-free business code atomically.

    - On PostgreSQL: uses dedicated sequence (`SELECT nextval(...)`) created in migration 0005,
      completely eliminating `MAX(id)` race conditions across concurrent workers while preserving
      the exact legacy code format (`ACC-0001`, `LEAD-1001`, `REQ-1001`, `INQ-1001`).
    - On SQLite (disposable unit tests only): falls back to sequential probe.
    """
    assert_owned_database(db)
    bind = db.get_bind()
    dialect_name = bind.dialect.name if bind is not None else ""
    table_name = getattr(model_cls, "__tablename__", "")
    seq_name = _TABLE_TO_PG_SEQUENCE.get(table_name)

    if dialect_name == "postgresql" and seq_name:
        while True:
            seq_val = int(db.execute(text(f"SELECT nextval('{seq_name}')")).scalar())
            candidate = f"{prefix}-{seq_val:04d}" if start < 100 else f"{prefix}-{seq_val}"
            exists = db.scalar(select(model_cls.id).where(code_attr == candidate))
            if exists is None:
                return candidate

    # Non-PostgreSQL fallback (isolated SQLite unit tests only)
    max_id = int(db.scalar(select(func.coalesce(func.max(model_cls.id), 0))) or 0)
    seq = start + max_id
    while True:
        candidate = f"{prefix}-{seq:04d}" if start < 100 else f"{prefix}-{seq}"
        exists = db.scalar(select(model_cls.id).where(code_attr == candidate))
        if exists is None:
            return candidate
        seq += 1
