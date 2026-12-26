"""Sandbox-Only PostgreSQL `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` Runner (M6.3D).

Evaluates all 7 critical MIP query classes strictly inside an explicitly validated
isolated performance sandbox (fail-closed refusal of port 5433 and `mip_platform*`).
Extracts planning time, execution time, actual vs estimated rows, scan types, index usage,
shared buffer hits/reads, sort operations, temporary disk spill, and join strategies.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, text

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.session import build_engine  # noqa: E402
from scripts.performance.postgres_metrics import assert_isolated_perf_sandbox_url  # noqa: E402


@dataclass(frozen=True)
class CriticalQuerySpec:
    query_id: str
    category: str
    description: str
    sql: str
    default_params: dict[str, Any]


CRITICAL_QUERY_SPECS: tuple[CriticalQuerySpec, ...] = (
    CriticalQuerySpec(
        query_id="Q1_auth_user_lookup",
        category="Authentication",
        description="User lookup by email during login / auth token verification",
        sql="SELECT id, email, password_hash, role_id, role_code, is_active, locked_until, token_version FROM users WHERE email = :email",
        default_params={"email": "synth.admin@perf-m63d.invalid"},
    ),
    CriticalQuerySpec(
        query_id="Q2_crm_leads_owner_paginated",
        category="CRM Lead Retrieval",
        description="Paginated non-archived leads filtered by owner and ordered by created_at DESC",
        sql=(
            "SELECT id, lead_code, title, current_stage_code, estimated_value, created_at "
            "FROM leads WHERE is_archived = FALSE AND lead_owner_employee_id = :owner_id "
            "ORDER BY created_at DESC, id DESC LIMIT 20 OFFSET 0"
        ),
        default_params={"owner_id": 1},
    ),
    CriticalQuerySpec(
        query_id="Q3_crm_dashboard_stage_agg",
        category="CRM Pipeline/Dashboard",
        description="CRM dashboard stage distribution & open/won pipeline value aggregation",
        sql=(
            "SELECT current_stage_code, COUNT(id) AS cnt, COALESCE(SUM(estimated_value), 0) AS total_val "
            "FROM leads WHERE is_archived = FALSE GROUP BY current_stage_code"
        ),
        default_params={},
    ),
    CriticalQuerySpec(
        query_id="Q4_analytics_active_campaign_agg",
        category="Campaign Analytics",
        description="Active dataset campaign KPI aggregation (Spend, Conversions, Derived Revenue, AVG CTR)",
        sql=(
            "SELECT c.funnel, COUNT(m.id) AS rec_cnt, SUM(m.spend) AS spend, SUM(m.conversions) AS conv, "
            "SUM(m.spend * m.roas) AS derived_rev, AVG(m.ctr) AS avg_ctr "
            "FROM campaign_weekly_metrics m JOIN campaigns c ON c.id = m.campaign_id_ref "
            "WHERE c.dataset_import_id = :ds_id GROUP BY c.funnel ORDER BY c.funnel"
        ),
        default_params={"ds_id": 1},
    ),
    CriticalQuerySpec(
        query_id="Q5_dataset_active_lookup",
        category="Dataset Retrieval",
        description="Active DatasetImport lineage lookup",
        sql="SELECT id, dataset_version, dataset_name, source_sha256, is_active FROM dataset_imports WHERE is_active = TRUE ORDER BY id DESC LIMIT 1",
        default_params={},
    ),
    CriticalQuerySpec(
        query_id="Q6_audit_logs_recent_page",
        category="Audit Logs",
        description="Recent 50 immutable audit log entries ordered by id DESC",
        sql="SELECT id, actor_user_id, actor_role, action, entity_type, entity_id, created_at FROM audit_logs ORDER BY id DESC LIMIT 50 OFFSET 0",
        default_params={},
    ),
    CriticalQuerySpec(
        query_id="Q7_public_rate_limit_window",
        category="Public Rate Limiting",
        description="Active rate-limit window hit count by endpoint_scope + bucket_key + expires_at",
        sql=(
            "SELECT COUNT(id) FROM public_rate_limit_events "
            "WHERE endpoint_scope = :endpoint_scope AND bucket_key = :bucket_key AND expires_at > NOW()"
        ),
        default_params={"endpoint_scope": "contact_inquiry", "bucket_key": "0" * 64},
    ),
)


@dataclass(frozen=True)
class ParsedExplainPlan:
    query_id: str
    category: str
    planning_time_ms: float
    execution_time_ms: float
    plan_rows_estimated: int
    actual_rows: int
    scan_types: list[str]
    indexes_used: list[str]
    join_types: list[str]
    sort_methods: list[str]
    shared_hit_blocks: int
    shared_read_blocks: int
    temp_read_blocks: int
    temp_written_blocks: int
    uses_disk_sort: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _walk_plan_nodes(node: dict[str, Any], acc: dict[str, Any]) -> None:
    ntype = str(node.get("Node Type", ""))
    if "Scan" in ntype:
        rel = node.get("Relation Name")
        label = f"{ntype}({rel})" if rel else ntype
        acc["scan_types"].append(label)
    if node.get("Index Name"):
        acc["indexes_used"].append(str(node["Index Name"]))
    if "Join" in ntype or ntype == "Nested Loop":
        acc["join_types"].append(ntype)
    if node.get("Sort Method"):
        sm = str(node["Sort Method"])
        acc["sort_methods"].append(sm)
        if "external" in sm.lower() or "disk" in sm.lower():
            acc["uses_disk_sort"] = True

    acc["temp_read_blocks"] += int(node.get("Temp Read Blocks", 0) or 0)
    acc["temp_written_blocks"] += int(node.get("Temp Written Blocks", 0) or 0)

    for child in node.get("Plans", []) or []:
        _walk_plan_nodes(child, acc)


def parse_explain_json_plan(query_id: str, category: str, explain_payload: list[dict[str, Any]]) -> ParsedExplainPlan:
    """Parse PostgreSQL `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` output deterministically."""
    if not explain_payload or not isinstance(explain_payload, list):
        raise ValueError(f"Empty or invalid EXPLAIN JSON payload for {query_id}")
    root_entry = explain_payload[0]
    root_plan = root_entry.get("Plan", {})

    acc: dict[str, Any] = {
        "scan_types": [],
        "indexes_used": [],
        "join_types": [],
        "sort_methods": [],
        "temp_read_blocks": 0,
        "temp_written_blocks": 0,
        "uses_disk_sort": False,
    }
    _walk_plan_nodes(root_plan, acc)

    return ParsedExplainPlan(
        query_id=query_id,
        category=category,
        planning_time_ms=round(float(root_entry.get("Planning Time", 0.0)), 3),
        execution_time_ms=round(float(root_entry.get("Execution Time", 0.0)), 3),
        plan_rows_estimated=int(root_plan.get("Plan Rows", 0) or 0),
        actual_rows=int(root_plan.get("Actual Rows", 0) or 0),
        scan_types=acc["scan_types"],
        indexes_used=sorted(set(acc["indexes_used"])),
        join_types=sorted(set(acc["join_types"])),
        sort_methods=sorted(set(acc["sort_methods"])),
        shared_hit_blocks=int(root_plan.get("Shared Hit Blocks", 0) or 0),
        shared_read_blocks=int(root_plan.get("Shared Read Blocks", 0) or 0),
        temp_read_blocks=acc["temp_read_blocks"],
        temp_written_blocks=acc["temp_written_blocks"],
        uses_disk_sort=acc["uses_disk_sort"],
    )


def run_explain_analyze_suite(
    sandbox_url: str,
    *,
    expected_port: int | None = None,
    param_overrides: dict[str, dict[str, Any]] | None = None,
    specs: tuple[CriticalQuerySpec, ...] = CRITICAL_QUERY_SPECS,
) -> list[ParsedExplainPlan]:
    """Execute read-only EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) strictly inside an isolated sandbox."""
    assert_isolated_perf_sandbox_url(sandbox_url, expected_port=expected_port)
    overrides = param_overrides or {}
    eng: Engine = build_engine(sandbox_url, require_postgresql=True)
    results: list[ParsedExplainPlan] = []
    try:
        with eng.connect() as conn:
            for spec in specs:
                params = dict(spec.default_params)
                params.update(overrides.get(spec.query_id, {}))
                raw = conn.execute(
                    text(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {spec.sql}"),
                    params,
                ).scalar_one()
                results.append(parse_explain_json_plan(spec.query_id, spec.category, raw))
        return results
    finally:
        eng.dispose()


__all__ = [
    "CRITICAL_QUERY_SPECS",
    "CriticalQuerySpec",
    "ParsedExplainPlan",
    "parse_explain_json_plan",
    "run_explain_analyze_suite",
]
