"""Deterministic Synthetic Benchmark Dataset Profiles & Workload Definitions (M6.3D).

Generates 100% fabricated, clearly marked `[SYNTH-PERF-M63D]` campaign, weekly metric,
CRM, public intake, and audit records using fixed random seeds.
NEVER imports real customer data, SQLite data, or existing PostgreSQL records.
NEVER modifies protected CSVs or ML v2.0.0 artifacts.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
import random
from typing import Any

ALLOWED_FUNNELS: tuple[str, ...] = ("TOFU", "MOFU", "BOFU")
ALLOWED_RETARGETING: tuple[str, ...] = ("Standard", "Dynamic")
ALLOWED_AUDIENCES: tuple[str, ...] = ("Custom", "Lookalike_1%", "Lookalike_5%")
ALLOWED_CREATIVES: tuple[str, ...] = ("Low", "High")
ALLOWED_LEAD_STAGES: tuple[str, ...] = (
    "NEW_LEAD",
    "CONTACTED",
    "QUALIFIED",
    "CONSULTATION",
    "PROPOSAL",
    "NEGOTIATION",
    "WON",
    "LOST",
)


@dataclass(frozen=True)
class ScaleProfile:
    """Controlled synthetic benchmark dataset scale matching actual MIP schema."""

    name: str
    campaign_configurations: int
    weeks_per_campaign: int
    weekly_metric_rows: int
    crm_accounts: int
    crm_leads: int
    crm_interactions: int
    crm_follow_ups: int
    crm_appointments: int
    consultation_requests: int
    contact_inquiries: int
    audit_logs: int
    estimated_pg_size_mb: float
    description: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


SCALE_PROFILES: dict[str, ScaleProfile] = {
    "base": ScaleProfile(
        name="base",
        campaign_configurations=36,
        weeks_per_campaign=52,
        weekly_metric_rows=1_872,
        crm_accounts=50,
        crm_leads=100,
        crm_interactions=200,
        crm_follow_ups=150,
        crm_appointments=80,
        consultation_requests=60,
        contact_inquiries=40,
        audit_logs=500,
        estimated_pg_size_mb=25.0,
        description="Matches baseline 36x52 campaign structure with moderate synthetic CRM volume.",
    ),
    "10x": ScaleProfile(
        name="10x",
        campaign_configurations=360,
        weeks_per_campaign=52,
        weekly_metric_rows=18_720,
        crm_accounts=500,
        crm_leads=1_000,
        crm_interactions=2_000,
        crm_follow_ups=1_500,
        crm_appointments=800,
        consultation_requests=400,
        contact_inquiries=300,
        audit_logs=5_000,
        estimated_pg_size_mb=95.0,
        description="10x agency portfolio scale (360 campaigns / 18,720 weekly rows / 1,000 leads / 5,000 audit rows).",
    ),
    "50x": ScaleProfile(
        name="50x",
        campaign_configurations=1_800,
        weeks_per_campaign=52,
        weekly_metric_rows=93_600,
        crm_accounts=2_500,
        crm_leads=5_000,
        crm_interactions=10_000,
        crm_follow_ups=7_500,
        crm_appointments=4_000,
        consultation_requests=2_000,
        contact_inquiries=1_500,
        audit_logs=25_000,
        estimated_pg_size_mb=320.0,
        description="50x high-volume stress profile (1,800 campaigns / 93,600 weekly rows / 5,000 leads / 25,000 audit rows).",
    ),
}

# Separated benchmark layers required by Part 6.1
BENCHMARK_LAYERS: tuple[str, ...] = (
    "raw_sql",
    "sqlalchemy_service",
    "fastapi_api",
    "mixed_workload",
)

# Default concurrency levels required by Part 6.3
DEFAULT_CONCURRENCY_LEVELS: tuple[int, ...] = (1, 5, 10, 25)
DEFAULT_TARGET_OPS_PER_LEVEL: int = 1_000
DEFAULT_MEASUREMENT_ROUNDS: int = 3
DEFAULT_WARMUP_OPS: int = 40

# Weighted mixed application workload composition (actual existing MIP endpoints)
MIXED_WORKLOAD_OPERATIONS: tuple[dict[str, Any], ...] = (
    {"name": "crm_leads_list", "method": "GET", "path": "/api/v1/crm/leads?page=1&page_size=20", "role": "manager", "weight": 20},
    {"name": "crm_accounts_list", "method": "GET", "path": "/api/v1/crm/accounts?page=1&page_size=20", "role": "manager", "weight": 15},
    {"name": "crm_dashboard_summary", "method": "GET", "path": "/api/v1/crm/dashboard/summary", "role": "manager", "weight": 15},
    {"name": "analytics_summary", "method": "GET", "path": "/api/v1/analytics/summary", "role": "analyst", "weight": 15},
    {"name": "analytics_funnel", "method": "GET", "path": "/api/v1/analytics/funnel", "role": "analyst", "weight": 10},
    {"name": "audit_logs_list", "method": "GET", "path": "/api/v1/admin/audit-logs?limit=50&offset=0", "role": "admin", "weight": 10},
    {"name": "ml_predict_v2", "method": "POST", "path": "/api/v1/ml/predict", "role": "analyst", "weight": 10},
    {"name": "public_intake_write", "method": "POST", "path": "/api/v1/public/contact-inquiries", "role": "public", "weight": 5},
)


def get_scale_profile(name: str) -> ScaleProfile:
    key = name.strip().lower()
    if key not in SCALE_PROFILES:
        raise ValueError(f"Unknown scale profile '{name}'. Available: {sorted(SCALE_PROFILES.keys())}")
    return SCALE_PROFILES[key]


def generate_synthetic_campaigns_and_metrics(
    profile_name: str,
    *,
    seed: int = 6301,
    start_date: date = date(2025, 1, 6),
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministically generate synthetic campaign configurations and weekly metrics.

    Returns (campaigns, weekly_metrics) dictionaries compliant with MIP ORM constraints.
    """
    prof = get_scale_profile(profile_name)
    rng = random.Random(seed)

    combos = [
        (f, r, a, c)
        for f in ALLOWED_FUNNELS
        for r in ALLOWED_RETARGETING
        for a in ALLOWED_AUDIENCES
        for c in ALLOWED_CREATIVES
    ]  # 3 * 2 * 3 * 2 = 36 canonical combinations

    campaigns: list[dict[str, Any]] = []
    metrics: list[dict[str, Any]] = []

    for idx in range(prof.campaign_configurations):
        funnel, retargeting, audience, creative = combos[idx % len(combos)]
        camp_code = f"SYNTH_M63D_{prof.name.upper()}_{idx + 1:04d}"
        campaigns.append(
            {
                "campaign_id": camp_code,
                "funnel": funnel,
                "retargeting": retargeting,
                "audience": audience,
                "creative": creative,
            }
        )

        # Realistic synthetic distributions within historical MIP bounds ($82-$446 spend)
        base_spend = rng.uniform(110.0, 380.0)
        base_aud = rng.randint(850, 1450)
        base_ctr = rng.uniform(1.1, 3.4)
        base_roas = rng.uniform(1.6, 4.4)
        base_conv = rng.randint(2, 18)

        for w in range(prof.weeks_per_campaign):
            rec_date = start_date + timedelta(days=7 * w)
            spend = round(max(85.0, min(445.0, base_spend + rng.uniform(-25.0, 25.0))), 2)
            aud_size = max(800, min(1499, base_aud + rng.randint(-60, 60)))
            ctr = round(max(0.5, min(6.0, base_ctr + rng.uniform(-0.3, 0.3))), 2)
            roas = round(max(0.5, min(6.5, base_roas + rng.uniform(-0.35, 0.35))), 2)
            conv = max(1, base_conv + rng.randint(-2, 3))
            metrics.append(
                {
                    "campaign_id": camp_code,
                    "record_date": rec_date,
                    "audience_size": aud_size,
                    "ctr": ctr,
                    "conversions": conv,
                    "roas": roas,
                    "spend": spend,
                }
            )

    return campaigns, metrics


def generate_synthetic_crm_plan(profile_name: str, *, seed: int = 6301) -> dict[str, Any]:
    """Generate deterministic synthetic CRM account/lead blueprints (zero real PII)."""
    prof = get_scale_profile(profile_name)
    rng = random.Random(seed + 100)
    base_ts = datetime(2026, 1, 1, 8, 0, 0, tzinfo=timezone.utc)

    accounts = [
        {
            "account_code": f"ACC-SYNTH-{i + 1:05d}",
            "account_name": f"Synthetic Agency Client {i + 1:05d} [SYNTH-PERF-M63D]",
            "account_type": "BUSINESS" if i % 4 != 0 else "INDIVIDUAL",
            "industry": rng.choice(["F&B", "Retail", "SaaS", "Education", "Healthcare"]),
            "normalized_primary_email": f"synth.acct.{i + 1:05d}@perf-m63d.invalid",
            "normalized_primary_phone": f"0901{i + 1:06d}",
            "created_at": base_ts + timedelta(minutes=i * 7),
        }
        for i in range(prof.crm_accounts)
    ]

    leads = [
        {
            "lead_code": f"LEAD-SYNTH-{i + 1:05d}",
            "title": f"Synthetic Growth Opportunity {i + 1:05d} [SYNTH-PERF-M63D]",
            "account_index": i % prof.crm_accounts,
            "current_stage_code": ALLOWED_LEAD_STAGES[i % len(ALLOWED_LEAD_STAGES)],
            "estimated_value": round(rng.uniform(1200.0, 25000.0), 2),
            "created_at": base_ts + timedelta(minutes=i * 5),
        }
        for i in range(prof.crm_leads)
    ]

    return {
        "profile": prof.to_dict(),
        "seed": seed,
        "accounts": accounts,
        "leads": leads,
    }


__all__ = [
    "ALLOWED_AUDIENCES",
    "ALLOWED_CREATIVES",
    "ALLOWED_FUNNELS",
    "ALLOWED_LEAD_STAGES",
    "ALLOWED_RETARGETING",
    "BENCHMARK_LAYERS",
    "DEFAULT_CONCURRENCY_LEVELS",
    "DEFAULT_MEASUREMENT_ROUNDS",
    "DEFAULT_TARGET_OPS_PER_LEVEL",
    "DEFAULT_WARMUP_OPS",
    "MIXED_WORKLOAD_OPERATIONS",
    "SCALE_PROFILES",
    "ScaleProfile",
    "generate_synthetic_campaigns_and_metrics",
    "generate_synthetic_crm_plan",
    "get_scale_profile",
]
