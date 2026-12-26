"""M6.3D Stage A — Non-Mutating Performance Benchmark Harness & Safety Tests.

STRICT STAGE A GUARANTEE:
- ZERO live PostgreSQL connections (zero connections to port 5433 or port 5443).
- Verifies fail-closed safety guards, deterministic synthetic dataset profiles
  (Base 36x52, 10x 360x52, 50x 1,800x52), native Windows Win32 resource telemetry,
  EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) plan parsing, multi-round benchmark
  statistics, expected-conflict vs failure separation, and secret-free reporting.
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import time

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from scripts.performance.benchmark_report import (  # noqa: E402
    build_sanitized_benchmark_envelope,
    format_concurrency_markdown_table,
    format_explain_markdown_table,
    write_sanitized_benchmark_json,
)
from scripts.performance.benchmark_runner import (  # noqa: E402
    OperationOutcome,
    run_repeatable_concurrency_benchmark,
)
from scripts.performance.postgres_metrics import (  # noqa: E402
    PerformanceSafetyError,
    PoolCheckoutTracker,
    assert_isolated_perf_sandbox_url,
    compute_percentile,
)
from scripts.performance.query_plan_runner import (  # noqa: E402
    CRITICAL_QUERY_SPECS,
    parse_explain_json_plan,
    run_explain_analyze_suite,
)
from scripts.performance.system_metrics import SystemMetricsCollector  # noqa: E402
from scripts.performance.workload_profiles import (  # noqa: E402
    ALLOWED_AUDIENCES,
    ALLOWED_CREATIVES,
    ALLOWED_FUNNELS,
    ALLOWED_RETARGETING,
    SCALE_PROFILES,
    generate_synthetic_campaigns_and_metrics,
    generate_synthetic_crm_plan,
)

pytestmark = pytest.mark.db_safety_guard


# ---------------------------------------------------------------------------
# 1. Fail-Closed Sandbox Safety Guards
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "sqlite:///backend/platform.db",
        "postgresql+psycopg://mip_app_user:pw@127.0.0.1:5433/mip_platform",
        "postgresql+psycopg://mip_app_user:pw@127.0.0.1:5433/mip_platform_test",
        "postgresql+psycopg://mip_app_user:pw@127.0.0.1:5433/mip_platform_upgrade_test",
        "postgresql+psycopg://mip_app_user:pw@127.0.0.1:5433/mip_platform_migration_test",
        "postgresql+psycopg://mip_app_user:pw@127.0.0.1:5432/mip_perf_m63d01",
        "postgresql+psycopg://mip_app_user:pw@127.0.0.1:5443/mip_platform",
        "postgresql+psycopg://mip_app_user:pw@127.0.0.1:5443/mip_platform_test",
        "postgresql+psycopg://mip_app_user:pw@127.0.0.1:5443/unapproved_db",
        "postgresql+psycopg://mip_app_user:pw@192.168.1.50:5443/mip_perf_m63d01",
    ],
)
def test_01_perf_guard_rejects_port_5433_and_protected_databases(bad_url: str) -> None:
    with pytest.raises(PerformanceSafetyError, match="SAFETY GUARD BLOCKED"):
        assert_isolated_perf_sandbox_url(bad_url)


def test_02_perf_guard_accepts_approved_sandbox_and_blocks_runners_before_connect() -> None:
    ok = assert_isolated_perf_sandbox_url(
        "postgresql+psycopg://mip_app_user:ephemeral@127.0.0.1:5443/mip_perf_m63d01",
        expected_port=5443,
    )
    assert ok["port"] == 5443
    assert ok["database"] == "mip_perf_m63d01"
    assert "ephemeral" not in ok["redacted_url"]

    # Both query_plan_runner and benchmark_runner fail closed BEFORE creating an engine.
    with pytest.raises(PerformanceSafetyError):
        run_explain_analyze_suite("postgresql+psycopg://u:p@127.0.0.1:5433/mip_platform")

    with pytest.raises(PerformanceSafetyError):
        run_repeatable_concurrency_benchmark(
            sandbox_url="postgresql+psycopg://u:p@127.0.0.1:5433/mip_platform_test",
            layer="raw_sql",
            workers=1,
            ops_per_round=10,
            rounds=1,
            op_callable=lambda _w, _s: OperationOutcome("success", 1.0),
        )


# ---------------------------------------------------------------------------
# 2. Deterministic Synthetic Dataset Scale Profiles (Base / 10x / 50x)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "profile_name,exp_camps,exp_rows",
    [
        ("base", 36, 1_872),
        ("10x", 360, 18_720),
        ("50x", 1_800, 93_600),
    ],
)
def test_03_synthetic_campaign_scale_profiles_exact_and_valid(
    profile_name: str,
    exp_camps: int,
    exp_rows: int,
) -> None:
    camps, metrics = generate_synthetic_campaigns_and_metrics(profile_name, seed=6301)
    assert len(camps) == exp_camps
    assert len(metrics) == exp_rows
    assert SCALE_PROFILES[profile_name].weekly_metric_rows == exp_rows

    # Verify strict adherence to canonical MIP categorical domains and synthetic markers
    sample_camp = camps[0]
    assert sample_camp["campaign_id"].startswith("SYNTH_M63D_")
    assert sample_camp["funnel"] in ALLOWED_FUNNELS
    assert sample_camp["retargeting"] in ALLOWED_RETARGETING
    assert sample_camp["audience"] in ALLOWED_AUDIENCES
    assert sample_camp["creative"] in ALLOWED_CREATIVES

    # Fixed seed determinism check (base profile)
    if profile_name == "base":
        camps_2, metrics_2 = generate_synthetic_campaigns_and_metrics(profile_name, seed=6301)
        assert camps == camps_2
        assert metrics == metrics_2


def test_04_synthetic_crm_plan_uses_fabricated_non_pii_identities() -> None:
    plan = generate_synthetic_crm_plan("base", seed=6301)
    assert len(plan["accounts"]) == 50
    assert len(plan["leads"]) == 100
    assert all("[SYNTH-PERF-M63D]" in a["account_name"] for a in plan["accounts"])
    assert all(a["normalized_primary_email"].endswith("@perf-m63d.invalid") for a in plan["accounts"])
    assert all("[SYNTH-PERF-M63D]" in ld["title"] for ld in plan["leads"])


# ---------------------------------------------------------------------------
# 3. Native Windows Resource Telemetry (Zero Third-Party Installs)
# ---------------------------------------------------------------------------
def test_05_native_system_metrics_collector_measures_real_host_and_process_metrics(tmp_path: Path) -> None:
    collector = SystemMetricsCollector(disk_path=tmp_path)
    collector.start()
    time.sleep(0.08)
    _ = sum(i * i for i in range(10_000))
    snap = collector.stop()

    assert snap.logical_cpus is not None and snap.logical_cpus >= 1
    assert isinstance(snap.disk_free_gb, float) and snap.disk_free_gb > 0
    if os.name == "nt":
        assert isinstance(snap.host_cpu_pct, float) and 0.0 <= snap.host_cpu_pct <= 100.0
        assert isinstance(snap.process_rss_mb, float) and snap.process_rss_mb > 0
        assert isinstance(snap.host_total_memory_gb, float) and snap.host_total_memory_gb > 0
        assert isinstance(snap.host_available_memory_gb, float) and snap.host_available_memory_gb >= 0
        assert isinstance(snap.process_io_read_ops_delta, int)


# ---------------------------------------------------------------------------
# 4. EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) Parser
# ---------------------------------------------------------------------------
def test_06_explain_json_plan_parser_extracts_scans_indexes_buffers_and_sorts() -> None:
    assert len(CRITICAL_QUERY_SPECS) == 7
    sample_explain = [
        {
            "Plan": {
                "Node Type": "Limit",
                "Plan Rows": 20,
                "Actual Rows": 20,
                "Shared Hit Blocks": 42,
                "Shared Read Blocks": 3,
                "Plans": [
                    {
                        "Node Type": "Sort",
                        "Sort Method": "external merge Disk",
                        "Temp Read Blocks": 12,
                        "Temp Written Blocks": 15,
                        "Plans": [
                            {
                                "Node Type": "Hash Join",
                                "Plans": [
                                    {
                                        "Node Type": "Index Scan",
                                        "Relation Name": "leads",
                                        "Index Name": "ix_leads_owner_created_at",
                                    },
                                    {
                                        "Node Type": "Seq Scan",
                                        "Relation Name": "crm_accounts",
                                    },
                                ],
                            }
                        ],
                    }
                ],
            },
            "Planning Time": 1.234,
            "Execution Time": 4.567,
        }
    ]
    parsed = parse_explain_json_plan("Q2_crm_leads_owner_paginated", "CRM Lead Retrieval", sample_explain)
    assert parsed.planning_time_ms == 1.234
    assert parsed.execution_time_ms == 4.567
    assert parsed.plan_rows_estimated == 20
    assert parsed.actual_rows == 20
    assert "Index Scan(leads)" in parsed.scan_types
    assert "Seq Scan(crm_accounts)" in parsed.scan_types
    assert parsed.indexes_used == ["ix_leads_owner_created_at"]
    assert parsed.join_types == ["Hash Join"]
    assert parsed.shared_hit_blocks == 42
    assert parsed.shared_read_blocks == 3
    assert parsed.uses_disk_sort is True
    assert parsed.temp_written_blocks == 15


# ---------------------------------------------------------------------------
# 5. Repeatable Multi-Round Benchmark Runner & Report Formatter (Mocked)
# ---------------------------------------------------------------------------
def test_07_repeatable_mock_benchmark_separates_conflicts_failures_and_redacts_reports(tmp_path: Path) -> None:
    tracker = PoolCheckoutTracker()
    for val in [1.0, 2.0, 3.0, 4.0, 5.0]:
        tracker.record_checkout_ms(val)
    assert tracker.summary()["checkout_p50_ms"] == 3.0
    assert compute_percentile([10.0, 20.0, 30.0, 40.0], 95.0) == 38.5

    def fake_op(worker_id: int, step: int) -> OperationOutcome:
        idx = worker_id * 100 + step
        if idx % 20 == 19:
            return OperationOutcome("expected_conflict", 1.5, operation_name="public_intake", status_code=409)
        if idx % 50 == 49:
            return OperationOutcome("failure", 5.0, operation_name="simulated_err", status_code=500, error_type="HTTP_500")
        return OperationOutcome("success", 2.0 + (step % 5) * 0.25, operation_name="crm_read", status_code=200)

    summary = run_repeatable_concurrency_benchmark(
        sandbox_url=None,
        allow_mock_without_db=True,
        layer="mixed_workload",
        workers=2,
        ops_per_round=120,
        rounds=3,
        warmup_ops=10,
        op_callable=fake_op,
        pool_tracker=tracker,
        disk_path=str(tmp_path),
    )

    assert summary.rounds_executed == 3
    assert summary.total_successful_ops > 0
    assert summary.total_expected_conflicts > 0
    assert summary.total_failed_ops > 0
    assert summary.median_p50_ms is not None
    assert summary.median_p95_ms is not None
    assert summary.median_p99_ms is not None

    md = format_concurrency_markdown_table([summary])
    assert "| `mixed_workload` | 2 | 3 | 120 |" in md

    envelope = build_sanitized_benchmark_envelope(
        run_label="stage_a_unit_mock",
        phase="mock_verification",
        scale_profile="base",
        pool_config={"pool_size": 10, "max_overflow": 10},
        summaries_by_layer={"mixed_workload": [summary]},
    )
    out_file = write_sanitized_benchmark_json(envelope, tmp_path / "bench.json")
    assert out_file.is_file()

    # Refuses accidental credential URL in report output
    bad_env = dict(envelope, notes=["postgresql+psycopg://user:secret@127.0.0.1:5443/mip_perf_m63d01"])
    with pytest.raises(ValueError, match="credential URL"):
        write_sanitized_benchmark_json(bad_env, tmp_path / "bad.json")

    plan_md = format_explain_markdown_table([])
    assert "| Query ID | Category |" in plan_md
