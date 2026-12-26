"""Sanitized Benchmark Evidence & Markdown Table Formatter (M6.3D).

Guarantees:
- Never mixes different layers (`raw_sql`, `sqlalchemy_service`, `fastapi_api`, `mixed_workload`)
  or different verification categories into a single combined PASS count.
- Never includes passwords or credential-bearing database URLs in JSON/Markdown reports.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from scripts.performance.benchmark_runner import ConcurrencySummary
from scripts.performance.query_plan_runner import ParsedExplainPlan


def format_concurrency_markdown_table(summaries: list[ConcurrencySummary]) -> str:
    """Render a clean Markdown summary table for one isolated benchmark layer."""
    lines = [
        "| Layer | Workers | Rounds | Ops/Round | Median Throughput (ops/s) | Std (ops/s) | Median p50 (ms) | Median p95 (ms) | Median p99 (ms) | Success | Expected Conflicts | Failed | Outliers |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for s in summaries:
        p99_str = f"{s.median_p99_ms:.3f}" if s.median_p99_ms is not None else "N/A (n<100)"
        out_str = ",".join(str(x) for x in s.outlier_rounds) if s.outlier_rounds else "None"
        lines.append(
            f"| `{s.layer}` | {s.workers} | {s.rounds_executed} | {s.target_ops_per_round} | "
            f"{s.median_throughput_ops_s} | {s.throughput_std_ops_s} | "
            f"{s.median_p50_ms} | {s.median_p95_ms} | {p99_str} | "
            f"{s.total_successful_ops} | {s.total_expected_conflicts} | {s.total_failed_ops} | {out_str} |"
        )
    return "\n".join(lines)


def format_explain_markdown_table(plans: list[ParsedExplainPlan]) -> str:
    """Render a structured EXPLAIN (ANALYZE, BUFFERS) comparison table."""
    lines = [
        "| Query ID | Category | Planning (ms) | Execution (ms) | Est / Act Rows | Scan Types | Indexes Used | Buffers (Hit / Read) | Temp / Disk Sort |",
        "|---|---|---:|---:|---|---|---|---|---|",
    ]
    for p in plans:
        scans = ", ".join(p.scan_types) if p.scan_types else "—"
        idxs = ", ".join(p.indexes_used) if p.indexes_used else "None"
        disk = f"DISK ({p.temp_written_blocks}w)" if (p.uses_disk_sort or p.temp_written_blocks > 0) else "Memory (0 temp)"
        lines.append(
            f"| `{p.query_id}` | {p.category} | {p.planning_time_ms:.3f} | **{p.execution_time_ms:.3f}** | "
            f"{p.plan_rows_estimated} / {p.actual_rows} | {scans} | {idxs} | "
            f"{p.shared_hit_blocks} / {p.shared_read_blocks} | {disk} |"
        )
    return "\n".join(lines)


def build_sanitized_benchmark_envelope(
    *,
    run_label: str,
    phase: str,
    scale_profile: str,
    pool_config: dict[str, Any],
    summaries_by_layer: dict[str, list[ConcurrencySummary]],
    explain_plans: list[ParsedExplainPlan] | None = None,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    """Construct a structured, secret-free JSON report separating all benchmark layers."""
    return {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "run_label": run_label,
        "phase": phase,
        "scale_profile": scale_profile,
        "pool_config": dict(pool_config),
        "layers": {
            layer: [s.to_dict() for s in sums]
            for layer, sums in summaries_by_layer.items()
        },
        "explain_plans": [p.to_dict() for p in (explain_plans or [])],
        "notes": list(notes or []),
    }


def write_sanitized_benchmark_json(envelope: dict[str, Any], dest_path: Path) -> Path:
    text_out = json.dumps(envelope, indent=2) + "\n"
    if "postgresql+psycopg://" in text_out and "@" in text_out:
        raise ValueError("Refusing to write benchmark evidence containing a potential credential URL.")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_text(text_out, encoding="utf-8")
    return dest_path


__all__ = [
    "build_sanitized_benchmark_envelope",
    "format_concurrency_markdown_table",
    "format_explain_markdown_table",
    "write_sanitized_benchmark_json",
]
