"""PostgreSQL Session, Lock, Deadlock & SQLAlchemy Pool Instrumentation (M6.3D).

Provides:
1. Fail-closed performance sandbox target guard (unconditionally refuses `127.0.0.1:5433`,
   `mip_platform`, `mip_platform_test`, `mip_platform_upgrade_test`, `mip_platform_migration_test`).
2. SQLAlchemy pool checkout latency tracker (p50/p95/p99, pool timeouts).
3. Read-only PostgreSQL telemetry snapshot (`pg_stat_activity`, `pg_locks`, `pg_stat_database`).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import sys
import threading
import time
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, event, text
from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.db_ownership import assert_owned_database
from app.core.db_safety import (  # noqa: E402
    PROTECTED_POSTGRES_DATABASES,
    redact_database_url,
)

BLOCKED_PERF_PORTS: frozenset[int] = frozenset({5432, 5433})
ALLOWED_PERF_DB_PREFIXES: tuple[str, ...] = ("mip_perf_", "mip_sandbox_")


class PerformanceSafetyError(PermissionError):
    """Raised when performance tooling is pointed at a protected or non-sandbox PostgreSQL target."""


def assert_isolated_perf_sandbox_url(database_url: str, *, expected_port: int | None = None) -> dict[str, Any]:
    """Fail-closed static guard preventing performance scripts from ever contacting port 5433 or protected DBs."""
    if not database_url or not database_url.strip():
        raise PerformanceSafetyError(
            "SAFETY GUARD BLOCKED: Explicit isolated sandbox PostgreSQL URL is required (no implicit fallback)."
        )
    redacted = redact_database_url(database_url)
    parsed = make_url(database_url)
    if not parsed.drivername.startswith("postgresql"):
        raise PerformanceSafetyError(f"SAFETY GUARD BLOCKED: Non-PostgreSQL URL rejected ({redacted}).")

    db_name = (parsed.database or "").strip()
    host = (parsed.host or "").strip().lower()
    port = parsed.port

    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise PerformanceSafetyError(
            f"SAFETY GUARD BLOCKED: Performance sandbox host must be loopback, got '{host}' ({redacted})."
        )
    if port in BLOCKED_PERF_PORTS or port is None:
        raise PerformanceSafetyError(
            f"SAFETY GUARD BLOCKED: Port {port} is reserved/out-of-scope (5432/5433 prohibited) ({redacted})."
        )
    if expected_port is not None and port != expected_port:
        raise PerformanceSafetyError(
            f"SAFETY GUARD BLOCKED: Port {port} does not match expected approved sandbox port {expected_port}."
        )
    if db_name.lower() in PROTECTED_POSTGRES_DATABASES:
        raise PerformanceSafetyError(
            f"SAFETY GUARD BLOCKED: Protected/shared database '{db_name}' is prohibited for load testing."
        )
    if not db_name.lower().startswith(ALLOWED_PERF_DB_PREFIXES):
        raise PerformanceSafetyError(
            f"SAFETY GUARD BLOCKED: Performance database '{db_name}' must start with {ALLOWED_PERF_DB_PREFIXES}."
        )
    return {"host": host, "port": port, "database": db_name, "redacted_url": redacted}


def compute_percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    k = (len(ordered) - 1) * (pct / 100.0)
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return round(ordered[lo], 3)
    val = ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)
    return round(val, 3)


class PoolCheckoutTracker:
    """Thread-safe tracker measuring SQLAlchemy connection checkout wait times and pool timeouts."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._checkout_ms: list[float] = []
        self._pool_timeouts: int = 0

    def record_checkout_ms(self, elapsed_ms: float) -> None:
        with self._lock:
            self._checkout_ms.append(elapsed_ms)

    def record_pool_timeout(self) -> None:
        with self._lock:
            self._pool_timeouts += 1

    def reset(self) -> None:
        with self._lock:
            self._checkout_ms.clear()
            self._pool_timeouts = 0

    def summary(self) -> dict[str, Any]:
        with self._lock:
            vals = list(self._checkout_ms)
            timeouts = self._pool_timeouts
        return {
            "checkout_count": len(vals),
            "checkout_p50_ms": compute_percentile(vals, 50.0),
            "checkout_p95_ms": compute_percentile(vals, 95.0),
            "checkout_p99_ms": compute_percentile(vals, 99.0) if len(vals) >= 100 else None,
            "checkout_max_ms": round(max(vals), 3) if vals else None,
            "pool_timeouts": timeouts,
        }


def attach_pool_timing_hooks(engine: Engine, tracker: PoolCheckoutTracker) -> None:
    """Instrument `engine.pool` checkout/connect wait without altering SQLAlchemy behavior."""
    assert_owned_database(engine, operational=True)
    local = threading.local()

    @event.listens_for(engine, "before_cursor_execute")
    def _before_exec(*_args, **_kwargs):
        pass

    orig_connect = engine.pool.connect

    def _timed_connect(*args, **kwargs):
        t0 = time.perf_counter()
        try:
            return orig_connect(*args, **kwargs)
        except Exception as exc:
            if "timeout" in type(exc).__name__.lower() or "queuepool limit" in str(exc).lower():
                tracker.record_pool_timeout()
            raise
        finally:
            tracker.record_checkout_ms((time.perf_counter() - t0) * 1000.0)

    local.attached = True
    engine.pool.connect = _timed_connect  # type: ignore[method-assign]


@dataclass(frozen=True)
class PostgresTelemetrySnapshot:
    total_connections: int
    active_connections: int
    idle_connections: int
    idle_in_transaction: int
    lock_wait_count: int
    deadlocks_total: int
    xact_commit_total: int
    xact_rollback_total: int
    blks_hit_total: int
    blks_read_total: int
    cache_hit_ratio_pct: float | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def collect_postgres_telemetry(engine: Engine, database_name: str) -> PostgresTelemetrySnapshot:
    """Read-only query against pg_stat_activity, pg_locks, and pg_stat_database for the target sandbox DB."""
    assert_owned_database(engine, operational=True)
    with engine.connect() as conn:
        act = conn.execute(
            text(
                """
                SELECT
                    COUNT(*) AS total_conns,
                    COUNT(*) FILTER (WHERE state = 'active') AS active_conns,
                    COUNT(*) FILTER (WHERE state = 'idle') AS idle_conns,
                    COUNT(*) FILTER (WHERE state LIKE 'idle in transaction%') AS idle_in_tx
                FROM pg_stat_activity
                WHERE datname = :db
                """
            ),
            {"db": database_name},
        ).one()

        lock_waits = int(
            conn.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM pg_locks l
                    JOIN pg_database d ON d.oid = l.database
                    WHERE d.datname = :db AND NOT l.granted
                    """
                ),
                {"db": database_name},
            ).scalar()
            or 0
        )

        db_stats = conn.execute(
            text(
                """
                SELECT deadlocks, xact_commit, xact_rollback, blks_hit, blks_read
                FROM pg_stat_database
                WHERE datname = :db
                """
            ),
            {"db": database_name},
        ).one()

    hits = int(db_stats[3] or 0)
    reads = int(db_stats[4] or 0)
    ratio = round(100.0 * hits / (hits + reads), 2) if (hits + reads) > 0 else None

    return PostgresTelemetrySnapshot(
        total_connections=int(act[0] or 0),
        active_connections=int(act[1] or 0),
        idle_connections=int(act[2] or 0),
        idle_in_transaction=int(act[3] or 0),
        lock_wait_count=lock_waits,
        deadlocks_total=int(db_stats[0] or 0),
        xact_commit_total=int(db_stats[1] or 0),
        xact_rollback_total=int(db_stats[2] or 0),
        blks_hit_total=hits,
        blks_read_total=reads,
        cache_hit_ratio_pct=ratio,
    )


__all__ = [
    "ALLOWED_PERF_DB_PREFIXES",
    "BLOCKED_PERF_PORTS",
    "PerformanceSafetyError",
    "PoolCheckoutTracker",
    "PostgresTelemetrySnapshot",
    "assert_isolated_perf_sandbox_url",
    "attach_pool_timing_hooks",
    "collect_postgres_telemetry",
    "compute_percentile",
]
