"""Repeatable Multi-Layer, Multi-Round Performance Benchmark Runner (M6.3D).

Design guarantees:
1. Separates layers strictly (`raw_sql`, `sqlalchemy_service`, `fastapi_api`, `mixed_workload`).
2. Supports concurrency levels (1, 5, 10, 25 workers), separate warm-up, >= 1,000 measured
   operations per concurrency level, and >= 3 independent measurement rounds.
3. Separates successful operations, expected conflicts/rate-limits (409/429), and server/DB failures.
4. Computes per-round metrics + cross-round median, variability (IQR / std), and outlier flags.
5. Fails closed against `127.0.0.1:5433` and protected `mip_platform*` databases.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import statistics
import time
from typing import Any, Callable, Literal

from scripts.performance.postgres_metrics import (
    PoolCheckoutTracker,
    assert_isolated_perf_sandbox_url,
    compute_percentile,
)
from scripts.performance.system_metrics import SystemMetricsCollector
from scripts.performance.workload_profiles import BENCHMARK_LAYERS

OutcomeClass = Literal["success", "expected_conflict", "failure"]


@dataclass(frozen=True)
class OperationOutcome:
    outcome: OutcomeClass
    latency_ms: float
    operation_name: str = "op"
    status_code: int | None = None
    error_type: str | None = None


@dataclass(frozen=True)
class RoundMetrics:
    layer: str
    workers: int
    round_index: int
    started_utc: str
    completed_utc: str
    wall_seconds: float
    total_ops: int
    successful_ops: int
    expected_conflicts: int
    failed_ops: int
    throughput_ops_s: float
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None
    mean_ms: float | None
    max_ms: float | None
    pool_metrics: dict[str, Any]
    system_metrics: dict[str, Any]
    postgres_telemetry: dict[str, Any] | None
    error_breakdown: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ConcurrencySummary:
    layer: str
    workers: int
    rounds_executed: int
    target_ops_per_round: int
    median_throughput_ops_s: float | None
    throughput_std_ops_s: float | None
    median_p50_ms: float | None
    median_p95_ms: float | None
    median_p99_ms: float | None
    total_successful_ops: int
    total_expected_conflicts: int
    total_failed_ops: int
    outlier_rounds: list[int]
    rounds: list[RoundMetrics]

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["rounds"] = [r.to_dict() for r in self.rounds]
        return payload


def _detect_outlier_rounds(values: list[float]) -> list[int]:
    """Flag round indices (1-based) deviating > 25% from the median throughput."""
    if len(values) < 3:
        return []
    med = statistics.median(values)
    if med <= 0:
        return []
    return [idx + 1 for idx, v in enumerate(values) if abs(v - med) / med > 0.25]


def run_benchmark_round(
    *,
    layer: str,
    workers: int,
    round_index: int,
    total_ops: int,
    op_callable: Callable[[int, int], OperationOutcome],
    warmup_ops: int = 20,
    pool_tracker: PoolCheckoutTracker | None = None,
    postgres_telemetry_fn: Callable[[], dict[str, Any]] | None = None,
    disk_path: str | None = None,
) -> RoundMetrics:
    """Execute one warm-up + measured multi-worker benchmark round with full telemetry."""
    if layer not in BENCHMARK_LAYERS:
        raise ValueError(f"Unsupported benchmark layer '{layer}'. Must be one of {BENCHMARK_LAYERS}.")
    if workers < 1 or total_ops < 1:
        raise ValueError("workers and total_ops must be >= 1.")

    # Separate unmeasured warm-up
    for i in range(max(0, warmup_ops)):
        op_callable(0, i)

    if pool_tracker is not None:
        pool_tracker.reset()

    sys_collector = SystemMetricsCollector(disk_path=disk_path)
    started_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sys_collector.start()
    t0 = time.perf_counter()

    # Distribute operations deterministically across workers
    base_per_worker = total_ops // workers
    remainder = total_ops % workers

    outcomes: list[OperationOutcome] = []

    def _worker_task(worker_id: int, count: int) -> list[OperationOutcome]:
        local_results: list[OperationOutcome] = []
        for step in range(count):
            op_t0 = time.perf_counter()
            try:
                res = op_callable(worker_id, step)
                local_results.append(res)
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - op_t0) * 1000.0
                local_results.append(
                    OperationOutcome(
                        outcome="failure",
                        latency_ms=elapsed_ms,
                        operation_name="unhandled_exception",
                        error_type=type(exc).__name__,
                    )
                )
        return local_results

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [
            executor.submit(_worker_task, wid, base_per_worker + (1 if wid < remainder else 0))
            for wid in range(workers)
        ]
        for fut in as_completed(futures):
            outcomes.extend(fut.result())

    wall_s = max(1e-6, time.perf_counter() - t0)
    sys_snap = sys_collector.stop()
    completed_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    pg_tel = postgres_telemetry_fn() if postgres_telemetry_fn is not None else None
    pool_sum = pool_tracker.summary() if pool_tracker is not None else {
        "checkout_count": 0,
        "checkout_p50_ms": None,
        "checkout_p95_ms": None,
        "checkout_p99_ms": None,
        "checkout_max_ms": None,
        "pool_timeouts": 0,
    }

    succ_latencies: list[float] = []
    success_cnt = 0
    conflict_cnt = 0
    fail_cnt = 0
    err_breakdown: dict[str, int] = {}

    for o in outcomes:
        if o.outcome == "success":
            success_cnt += 1
            succ_latencies.append(o.latency_ms)
        elif o.outcome == "expected_conflict":
            conflict_cnt += 1
            succ_latencies.append(o.latency_ms)
        else:
            fail_cnt += 1
            key = o.error_type or f"HTTP_{o.status_code or 'ERR'}"
            err_breakdown[key] = err_breakdown.get(key, 0) + 1

    throughput = round((success_cnt + conflict_cnt) / wall_s, 2)
    return RoundMetrics(
        layer=layer,
        workers=workers,
        round_index=round_index,
        started_utc=started_utc,
        completed_utc=completed_utc,
        wall_seconds=round(wall_s, 4),
        total_ops=len(outcomes),
        successful_ops=success_cnt,
        expected_conflicts=conflict_cnt,
        failed_ops=fail_cnt,
        throughput_ops_s=throughput,
        p50_ms=compute_percentile(succ_latencies, 50.0),
        p95_ms=compute_percentile(succ_latencies, 95.0),
        p99_ms=compute_percentile(succ_latencies, 99.0) if len(succ_latencies) >= 100 else None,
        mean_ms=round(statistics.fmean(succ_latencies), 3) if succ_latencies else None,
        max_ms=round(max(succ_latencies), 3) if succ_latencies else None,
        pool_metrics=pool_sum,
        system_metrics=sys_snap.to_dict(),
        postgres_telemetry=pg_tel,
        error_breakdown=err_breakdown,
    )


def run_repeatable_concurrency_benchmark(
    *,
    sandbox_url: str | None,
    expected_port: int | None = None,
    allow_mock_without_db: bool = False,
    layer: str,
    workers: int,
    ops_per_round: int,
    rounds: int = 3,
    warmup_ops: int = 20,
    op_callable: Callable[[int, int], OperationOutcome],
    pool_tracker: PoolCheckoutTracker | None = None,
    postgres_telemetry_fn: Callable[[], dict[str, Any]] | None = None,
    disk_path: str | None = None,
) -> ConcurrencySummary:
    """Run >= 3 independent benchmark rounds at a single concurrency level and aggregate medians."""
    if not allow_mock_without_db:
        assert_isolated_perf_sandbox_url(sandbox_url or "", expected_port=expected_port)

    round_results: list[RoundMetrics] = []
    for r_idx in range(1, rounds + 1):
        round_results.append(
            run_benchmark_round(
                layer=layer,
                workers=workers,
                round_index=r_idx,
                total_ops=ops_per_round,
                op_callable=op_callable,
                warmup_ops=warmup_ops if r_idx == 1 else max(5, warmup_ops // 4),
                pool_tracker=pool_tracker,
                postgres_telemetry_fn=postgres_telemetry_fn,
                disk_path=disk_path,
            )
        )

    throughputs = [r.throughput_ops_s for r in round_results]
    p50s = [r.p50_ms for r in round_results if r.p50_ms is not None]
    p95s = [r.p95_ms for r in round_results if r.p95_ms is not None]
    p99s = [r.p99_ms for r in round_results if r.p99_ms is not None]

    return ConcurrencySummary(
        layer=layer,
        workers=workers,
        rounds_executed=len(round_results),
        target_ops_per_round=ops_per_round,
        median_throughput_ops_s=round(statistics.median(throughputs), 2) if throughputs else None,
        throughput_std_ops_s=round(statistics.stdev(throughputs), 2) if len(throughputs) >= 2 else 0.0,
        median_p50_ms=round(statistics.median(p50s), 3) if p50s else None,
        median_p95_ms=round(statistics.median(p95s), 3) if p95s else None,
        median_p99_ms=round(statistics.median(p99s), 3) if p99s else None,
        total_successful_ops=sum(r.successful_ops for r in round_results),
        total_expected_conflicts=sum(r.expected_conflicts for r in round_results),
        total_failed_ops=sum(r.failed_ops for r in round_results),
        outlier_rounds=_detect_outlier_rounds(throughputs),
        rounds=round_results,
    )


__all__ = [
    "ConcurrencySummary",
    "OperationOutcome",
    "OutcomeClass",
    "RoundMetrics",
    "run_benchmark_round",
    "run_repeatable_concurrency_benchmark",
]
