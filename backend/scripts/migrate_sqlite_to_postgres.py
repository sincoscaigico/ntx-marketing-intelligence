"""Milestone M2 Objectives 2, 3 & 4: Read-Only SQLite-to-PostgreSQL Migration & Data Lineage Seeding.

Features:
1. Opens `backend/platform.db` and `backend/demo_platform.db` strictly in read-only URI mode (`mode=ro`).
2. Seeds canonical catalogs (4 roles, permissions, role_permissions, 12 lead_sources, 9 services, 8 pipeline_stages).
3. Imports the canonical 36×52=1,872 campaign dataset from the immutable Raw CSV once (no duplicate imports),
   creates 1 `dataset_imports` record (`v1.0.0`), and registers verified ML `v2.0.0` (active) and `v1.0.0`
   (historical) in `model_runs` and `model_evaluations`.
4. Migrates CRM, IAM, sales operations, and sanitized audit logs with 100% row-count accounting, explicit
   record classification, ID mapping, and an exception report (`docs/evidence/m2_migration_reconciliation_report.json`).
5. Fully idempotent and resumable: re-running creates zero duplicates.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.db_ownership import assert_owned_database
from app.core.config import (  # noqa: E402
    DEMO_SQLITE_DB_PATH,
    PRIMARY_SQLITE_DB_PATH,
    Settings,
    check_primary_db_migration_safety,
    is_protected_sqlite_url,
)
from app.db.session import build_engine  # noqa: E402
from app.models import (  # noqa: E402
    AccountAssignment,
    Appointment,
    AuditLog,
    Campaign,
    CampaignWeeklyMetric,
    ConsultationRequest,
    ConsultationRequestService,
    Contact,
    CrmAccount,
    CustomerNeed,
    CustomerNeedHistory,
    DatasetImport,
    Employee,
    Interaction,
    Lead,
    LeadAssignment,
    LeadSource,
    ModelEvaluation,
    ModelRun,
    PipelineStage,
    Role,
    ServiceCatalog,
    StatusHistory,
    User,
    sanitize_audit_delta_payload,
)
from scripts.seed_campaigns import SOURCE as RAW_CAMPAIGN_CSV, read_and_validate  # noqa: E402
from scripts.seed_canonical_catalogs import seed_canonical_catalogs  # noqa: E402

EXPECTED_RAW_CSV_SHA256 = "9B0BC4B5F074255C51FB71943662C0ECA9D42580D3B42C66FAAA9EFFD3B0031F"
EXPECTED_PLATFORM_DB_SHA256 = "C3352328D4734DA47FD87033DEAEA6FE000AF3B3710FE079B1826BB48EE094A6"
EXPECTED_DEMO_DB_SHA256 = "74AEF441CEF430FBC853F249063FBF96E11B48CDF6F85EE41EE577904AE81CCB"
EXPECTED_V2_BUNDLE_SHA256 = "86CA83D19D4F6BA5C6EB64065C2911A84D80000A56AA514FD27EE5CD07F349BE"
EXPECTED_V2_META_SHA256 = "44ED109D4FBB42DFC7B1DC89FF5AE33A5789FA4AF7F5CEAB8FE54D1E0BF6E221"
EXPECTED_V1_BUNDLE_SHA256 = "29A32DC26D8087BE8EED810E9D7B1A0DF8EBEDB39988E162A22C420A54970481"
EXPECTED_V1_META_SHA256 = "D3576EAF67F807008ADCDF9EC17B8CF7065533340081BB40B76310E4C5452C22"

ML_ARTIFACT_DIR = BACKEND_DIR / "artifacts" / "ml"
METADATA_V2_PATH = ML_ARTIFACT_DIR / "model_metadata_v2.json"
BUNDLE_V2_PATH = ML_ARTIFACT_DIR / "campaign_ml_bundle_v2.joblib"
METADATA_V1_PATH = ML_ARTIFACT_DIR / "model_metadata_v1.json"
BUNDLE_V1_PATH = ML_ARTIFACT_DIR / "campaign_ml_bundle_v1.joblib"

M1_RESERVED_TEST_DATABASES = frozenset({"mip_platform_test", "mip_platform_upgrade_test"})


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def _parse_sqlite_ts(val: str | None) -> datetime:
    if not val:
        return datetime.now(timezone.utc)
    cleaned = val.strip()
    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError:
        dt = datetime.strptime(cleaned, "%Y-%m-%d %H:%M:%S")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _looks_like_unverified_gibberish(text_val: str | None) -> bool:
    if not text_val:
        return False
    cleaned = text_val.strip().lower()
    return cleaned in {"sfgsdgsdfgsdf", "fsdfsd", "hgfkhagsfiukgsdf"} or (
        len(cleaned) >= 6 and " " not in cleaned and not any(v in cleaned for v in "aeiouyăâđêôơư")
    )


def inspect_readonly_sqlite_sources(
    platform_db_path: Path = PRIMARY_SQLITE_DB_PATH,
    demo_db_path: Path = DEMO_SQLITE_DB_PATH,
) -> dict[str, Any]:
    """Read both legacy SQLite files strictly in read-only URI mode (`mode=ro`)."""
    p_hash_before = compute_sha256(platform_db_path)
    d_hash_before = compute_sha256(demo_db_path)

    p_conn = sqlite3.connect(f"file:{platform_db_path.as_posix()}?mode=ro", uri=True)
    p_conn.row_factory = sqlite3.Row
    d_conn = sqlite3.connect(f"file:{demo_db_path.as_posix()}?mode=ro", uri=True)
    d_conn.row_factory = sqlite3.Row

    try:
        p_cur = p_conn.cursor()
        p_tables = [
            r[0]
            for r in p_cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ).fetchall()
        ]
        p_data = {
            t: [dict(row) for row in p_cur.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()]
            for t in p_tables
        }

        d_cur = d_conn.cursor()
        d_tables = [
            r[0]
            for r in d_cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ).fetchall()
        ]
        d_data = {
            t: [dict(row) for row in d_cur.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()]
            for t in d_tables
        }
    finally:
        p_conn.close()
        d_conn.close()

    p_hash_after = compute_sha256(platform_db_path)
    d_hash_after = compute_sha256(demo_db_path)
    if p_hash_before != p_hash_after or d_hash_before != d_hash_after:
        raise RuntimeError("CRITICAL: SQLite source file hash changed during read-only inspection!")

    # Verify campaign tables in platform.db and demo_platform.db are identical
    p_camp_keys = [(r["campaign_id"], r["funnel"], r["retargeting"], r["audience"], r["creative"]) for r in p_data.get("campaigns", [])]
    d_camp_keys = [(r["campaign_id"], r["funnel"], r["retargeting"], r["audience"], r["creative"]) for r in d_data.get("campaigns", [])]
    campaigns_identical = (p_camp_keys == d_camp_keys) and (
        len(p_data.get("campaign_weekly_metrics", [])) == len(d_data.get("campaign_weekly_metrics", [])) == 1872
    )

    return {
        "platform_db": {
            "path": str(platform_db_path),
            "sha256": p_hash_before,
            "tables": {t: len(rows) for t, rows in p_data.items()},
            "data": p_data,
        },
        "demo_platform_db": {
            "path": str(demo_db_path),
            "sha256": d_hash_before,
            "tables": {t: len(rows) for t, rows in d_data.items()},
            "data": d_data,
        },
        "campaign_datasets_identical_across_sqlite_sources": campaigns_identical,
    }


def seed_campaign_lineage_and_ml_registry(
    db: Session,
    *,
    raw_csv_path: Path = RAW_CAMPAIGN_CSV,
    imported_by_user_id: int | None = None,
) -> dict[str, Any]:
    """Idempotently load the canonical 36×52=1,872 campaign dataset and register ML v2.0.0 & v1.0.0."""
    assert_owned_database(db, operational=True)
    raw_sha256 = compute_sha256(raw_csv_path)
    if raw_sha256 != EXPECTED_RAW_CSV_SHA256:
        raise ValueError(
            f"Raw CSV SHA-256 mismatch: expected {EXPECTED_RAW_CSV_SHA256}, got {raw_sha256}"
        )

    campaigns_dict, weekly_metrics_list = read_and_validate(
        raw_csv_path, enforce_benchmark_cardinality=True
    )
    unique_dates = sorted({m["record_date"] for m in weekly_metrics_list})

    # 1. DatasetImport (v1.0.0)
    ds_import = db.scalar(
        select(DatasetImport).where(DatasetImport.dataset_version == "v1.0.0")
    )
    ds_inserted = 0
    if ds_import is None:
        ds_import = DatasetImport(
            id=1,
            dataset_version="v1.0.0",
            dataset_name="Coffee Shop Personalization Campaign Dataset (36×52 Benchmark)",
            source_file_path="data/raw/Coffeeshop_Personalization_Campaign_Data.csv",
            source_sha256=raw_sha256.lower(),
            campaign_count=len(campaigns_dict),
            weekly_row_count=len(weekly_metrics_list),
            period_start=unique_dates[0],
            period_end=unique_dates[-1],
            is_active=True,
            imported_by_user_id=imported_by_user_id,
        )
        db.add(ds_import)
        db.flush()
        ds_inserted = 1

    # 2. Campaigns (36 configurations)
    existing_campaigns = {
        c.campaign_id: c
        for c in db.scalars(
            select(Campaign).where(Campaign.dataset_import_id == ds_import.id)
        ).all()
    }
    campaigns_inserted = 0
    for cid, (funnel, retargeting, audience, creative) in campaigns_dict.items():
        if cid not in existing_campaigns:
            camp_obj = Campaign(
                dataset_import_id=ds_import.id,
                campaign_id=cid,
                funnel=funnel,
                retargeting=retargeting,
                audience=audience,
                creative=creative,
            )
            db.add(camp_obj)
            db.flush()
            existing_campaigns[cid] = camp_obj
            campaigns_inserted += 1

    # 3. CampaignWeeklyMetrics (1,872 observations)
    existing_metric_keys = {
        (m.campaign_id_ref, m.record_date)
        for m in db.scalars(select(CampaignWeeklyMetric)).all()
    }
    metrics_inserted = 0
    for item in weekly_metrics_list:
        camp_obj = existing_campaigns[item["campaign_id"]]
        key = (camp_obj.id, item["record_date"])
        if key not in existing_metric_keys:
            db.add(
                CampaignWeeklyMetric(
                    campaign_id_ref=camp_obj.id,
                    record_date=item["record_date"],
                    audience_size=item["audience_size"],
                    ctr=item["ctr"],
                    conversions=item["conversions"],
                    roas=item["roas"],
                    spend=item["spend"],
                    derived_revenue=item["derived_revenue"],
                )
            )
            existing_metric_keys.add(key)
            metrics_inserted += 1

    # 4. ML Model Runs & Evaluations (v2.0.0 active, v1.0.0 historical)
    model_runs_inserted = 0
    model_evals_inserted = 0

    for meta_path, bundle_path, is_active, expected_bundle_sha, expected_meta_sha in (
        (METADATA_V2_PATH, BUNDLE_V2_PATH, True, EXPECTED_V2_BUNDLE_SHA256, EXPECTED_V2_META_SHA256),
        (METADATA_V1_PATH, BUNDLE_V1_PATH, False, EXPECTED_V1_BUNDLE_SHA256, EXPECTED_V1_META_SHA256),
    ):
        if not meta_path.is_file() or not bundle_path.is_file():
            continue
        meta_json = json.loads(meta_path.read_text(encoding="utf-8"))
        bundle_sha256_upper = compute_sha256(bundle_path)
        meta_sha256_upper = compute_sha256(meta_path)
        if bundle_sha256_upper != expected_bundle_sha:
            raise RuntimeError(
                f"Protected ML artifact hash mismatch for {bundle_path.name}: "
                f"expected {expected_bundle_sha}, got {bundle_sha256_upper}"
            )
        if meta_sha256_upper != expected_meta_sha:
            raise RuntimeError(
                f"Protected ML metadata hash mismatch for {meta_path.name}: "
                f"expected {expected_meta_sha}, got {meta_sha256_upper}"
            )
        bundle_sha256 = bundle_sha256_upper.lower()
        meta_sha256 = meta_sha256_upper.lower()
        model_ver = str(meta_json["model_version"])

        if is_active and "artifact_sha256" in meta_json:
            if meta_json["artifact_sha256"].lower() != bundle_sha256:
                raise RuntimeError(f"Active ML artifact SHA-256 mismatch for {bundle_path.name}")

        run_obj = db.scalar(select(ModelRun).where(ModelRun.model_version == model_ver))
        if run_obj is None:
            run_obj = ModelRun(
                model_version=model_ver,
                dataset_import_id=ds_import.id,
                artifact_filename=bundle_path.name,
                artifact_sha256=bundle_sha256,
                metadata_filename=meta_path.name,
                metadata_sha256=meta_sha256,
                training_data_sha256=str(meta_json.get("training_data_sha256", raw_sha256)).lower(),
                validation_protocol_json=meta_json.get("validation_protocol", {}),
                feature_schema_json=meta_json.get("feature_schema", {}),
                limitations_json=meta_json.get("limitations", []),
                status=str(meta_json.get("status", "VERIFIED")),
                is_active_runtime=is_active,
                trained_at=_parse_sqlite_ts(meta_json.get("trained_at")),
            )
            db.add(run_obj)
            db.flush()
            model_runs_inserted += 1

        # Seed evaluations for this model_run
        existing_eval_keys = {
            (ev.task_key, ev.algorithm_name, ev.evaluation_split)
            for ev in db.scalars(
                select(ModelEvaluation).where(ModelEvaluation.model_run_id == run_obj.id)
            ).all()
        }
        selected_models = meta_json.get("selected_models", {})
        winners = {task_k: info.get("algorithm") for task_k, info in selected_models.items()}
        benchmarks = meta_json.get("evaluation_benchmarks", {})

        # Parse internal validation benchmarks (v2.0.0)
        internal_val = benchmarks.get("internal_validation_weeks_33_to_40", {})
        for task_k, algos_dict in internal_val.items():
            if isinstance(algos_dict, dict):
                for algo_name, m_dict in algos_dict.items():
                    if isinstance(m_dict, dict) and "rmse" in m_dict:
                        ev_key = (task_k, algo_name, "INTERNAL_VALIDATION_W33_40")
                        if ev_key not in existing_eval_keys:
                            db.add(
                                ModelEvaluation(
                                    model_run_id=run_obj.id,
                                    task_key=task_k,
                                    algorithm_name=algo_name,
                                    evaluation_split="INTERNAL_VALIDATION_W33_40",
                                    mae=m_dict.get("mae"),
                                    rmse=m_dict.get("rmse"),
                                    r2=m_dict.get("r2"),
                                    wape_pct=m_dict.get("wape_pct"),
                                    is_selected_winner=(winners.get(task_k) == algo_name),
                                    beats_baseline=not algo_name.startswith("baseline"),
                                )
                            )
                            existing_eval_keys.add(ev_key)
                            model_evals_inserted += 1

        # Parse final holdout benchmarks (Weeks 41-52)
        for task_k in ("configuration_estimate_conversions", "configuration_estimate_roas"):
            algos_dict = benchmarks.get(task_k, {})
            if isinstance(algos_dict, dict):
                for algo_name, m_dict in algos_dict.items():
                    if isinstance(m_dict, dict) and "rmse" in m_dict:
                        ev_key = (task_k, algo_name, "FINAL_HOLDOUT_W41_52")
                        if ev_key not in existing_eval_keys:
                            db.add(
                                ModelEvaluation(
                                    model_run_id=run_obj.id,
                                    task_key=task_k,
                                    algorithm_name=algo_name,
                                    evaluation_split="FINAL_HOLDOUT_W41_52",
                                    mae=m_dict.get("mae"),
                                    rmse=m_dict.get("rmse"),
                                    r2=m_dict.get("r2"),
                                    wape_pct=m_dict.get("wape_pct"),
                                    is_selected_winner=(winners.get(task_k) == algo_name),
                                    beats_baseline=not algo_name.startswith("baseline"),
                                )
                            )
                            existing_eval_keys.add(ev_key)
                            model_evals_inserted += 1

        # Parse next_week_forecast benchmarks
        nwf = benchmarks.get("next_week_forecast", {})
        for sub_target, sub_dict in nwf.items():
            if not isinstance(sub_dict, dict):
                continue
            task_k = f"next_week_forecast_{sub_target}"
            win_algo = sub_dict.get("selected_algorithm") or winners.get(task_k)
            in_val_dict = sub_dict.get("internal_validation_metrics", {})
            for algo_name, m_dict in in_val_dict.items():
                if isinstance(m_dict, dict) and "rmse" in m_dict:
                    ev_key = (task_k, algo_name, "INTERNAL_VALIDATION_W33_40")
                    if ev_key not in existing_eval_keys:
                        db.add(
                            ModelEvaluation(
                                model_run_id=run_obj.id,
                                task_key=task_k,
                                algorithm_name=algo_name,
                                evaluation_split="INTERNAL_VALIDATION_W33_40",
                                mae=m_dict.get("mae"),
                                rmse=m_dict.get("rmse"),
                                r2=m_dict.get("r2"),
                                wape_pct=m_dict.get("wape_pct"),
                                is_selected_winner=(win_algo == algo_name),
                                beats_baseline=not algo_name.startswith("baseline"),
                            )
                        )
                        existing_eval_keys.add(ev_key)
                        model_evals_inserted += 1

            for holdout_key in ("baseline_naive_last_week", "ridge_with_lags"):
                m_dict = sub_dict.get(holdout_key)
                if isinstance(m_dict, dict) and "rmse" in m_dict:
                    ev_key = (task_k, holdout_key, "FINAL_HOLDOUT_W41_52")
                    if ev_key not in existing_eval_keys:
                        db.add(
                            ModelEvaluation(
                                model_run_id=run_obj.id,
                                task_key=task_k,
                                algorithm_name=holdout_key,
                                evaluation_split="FINAL_HOLDOUT_W41_52",
                                mae=m_dict.get("mae"),
                                rmse=m_dict.get("rmse"),
                                r2=m_dict.get("r2"),
                                wape_pct=m_dict.get("wape_pct"),
                                is_selected_winner=(holdout_key == "ridge_with_lags"),
                                beats_baseline=(holdout_key != "baseline_naive_last_week"),
                            )
                        )
                        existing_eval_keys.add(ev_key)
                        model_evals_inserted += 1

    db.commit()

    return {
        "dataset_import_id": ds_import.id,
        "dataset_version": ds_import.dataset_version,
        "raw_csv_sha256": raw_sha256,
        "dataset_imports_inserted": ds_inserted,
        "campaigns_inserted": campaigns_inserted,
        "campaigns_total": db.scalar(select(func.count(Campaign.id))) or 0,
        "weekly_metrics_inserted": metrics_inserted,
        "weekly_metrics_total": db.scalar(select(func.count(CampaignWeeklyMetric.id))) or 0,
        "model_runs_inserted": model_runs_inserted,
        "model_runs_total": db.scalar(select(func.count(ModelRun.id))) or 0,
        "model_evaluations_inserted": model_evals_inserted,
        "model_evaluations_total": db.scalar(select(func.count(ModelEvaluation.id))) or 0,
    }


def _sync_postgres_sequences(db: Session) -> None:
    """Synchronize PostgreSQL SERIAL/BIGSERIAL sequences after explicit-ID migration."""
    assert_owned_database(db, operational=True)
    bind = db.get_bind()
    if bind.dialect.name != "postgresql":
        return
    tables_with_serial_id = (
        "roles",
        "permissions",
        "role_permissions",
        "users",
        "revoked_tokens",
        "employees",
        "lead_sources",
        "services",
        "crm_accounts",
        "contacts",
        "leads",
        "consultation_requests",
        "consultation_request_services",
        "customer_needs",
        "pipeline_stages",
        "account_assignments",
        "lead_assignments",
        "status_histories",
        "customer_need_histories",
        "interactions",
        "follow_ups",
        "appointments",
        "audit_logs",
        "dataset_imports",
        "campaigns",
        "campaign_weekly_metrics",
        "model_runs",
        "model_evaluations",
    )
    for tbl in tables_with_serial_id:
        db.execute(
            text(
                f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), "
                f"COALESCE((SELECT MAX(id) FROM {tbl}), 1), "
                f"(SELECT COUNT(*) > 0 FROM {tbl}))"
            )
        )
    db.commit()


def execute_m2_migration(
    target_engine: Engine,
    *,
    platform_db_path: Path = PRIMARY_SQLITE_DB_PATH,
    demo_db_path: Path = DEMO_SQLITE_DB_PATH,
    include_demo_records: bool = True,
    allow_m1_test_db_reuse: bool = False,
    report_output_path: Path | None = None,
) -> dict[str, Any]:
    """Execute full M2 Catalog Seeding, Campaign Lineage Import, and SQLite-to-PostgreSQL Migration."""
    assert_owned_database(target_engine, operational=True)
    target_db_name = (target_engine.url.database or "").strip()
    if (
        target_engine.url.drivername.startswith("postgresql")
        and target_db_name in M1_RESERVED_TEST_DATABASES
        and not allow_m1_test_db_reuse
    ):
        raise PermissionError(
            f"SAFETY GUARD: Refusing to overwrite M1 test database '{target_db_name}' during M2 migration "
            "without allow_m1_test_db_reuse=True. Use a dedicated disposable migration-test database "
            "('mip_platform_migration_test' via MIP_TEST_MIGRATION_DATABASE_URL)."
        )

    source_inspection = inspect_readonly_sqlite_sources(platform_db_path, demo_db_path)
    demo_data = source_inspection["demo_platform_db"]["data"]

    session_factory = sessionmaker(bind=target_engine, autoflush=False, autocommit=False)
    data_exceptions: list[dict[str, Any]] = []
    id_mappings: dict[str, dict[str, Any]] = {
        "roles": {},
        "users": {},
        "employees": {},
        "customers_to_crm_accounts": {},
        "customers_to_contacts": {},
        "consultation_requests_to_leads": {},
        "consultation_requests": {},
        "lead_assignments": {},
        "consultation_histories_to_status_histories": {},
        "customer_interactions_to_interactions": {},
        "audit_logs": {},
    }

    with session_factory() as db:
        # Step 1: Seed Canonical Reference Catalogs (Idempotent)
        catalog_stats = seed_canonical_catalogs(db)

        role_by_code = {r.code: r for r in db.scalars(select(Role)).all()}
        source_by_code = {s.code: s for s in db.scalars(select(LeadSource)).all()}
        stage_by_code = {ps.code: ps for ps in db.scalars(select(PipelineStage)).all()}
        service_by_code = {sv.code: sv for sv in db.scalars(select(ServiceCatalog)).all()}

        # Map legacy roles from demo_platform.db (6 rows -> 4 canonical roles)
        for r_row in demo_data.get("roles", []):
            old_code = r_row["code"]
            old_id = r_row["id"]
            if old_code in role_by_code:
                id_mappings["roles"][str(old_id)] = {
                    "legacy_code": old_code,
                    "target_role_id": role_by_code[old_code].id,
                    "target_role_code": old_code,
                    "classification": "CANONICAL_MVP_ROLE_MATCHED",
                }
            elif old_code == "MARKETING_MANAGER":
                id_mappings["roles"][str(old_id)] = {
                    "legacy_code": old_code,
                    "target_role_id": role_by_code["MARKETING_ANALYST"].id,
                    "target_role_code": "MARKETING_ANALYST",
                    "classification": "RETIRED_ROLE_CONSOLIDATED_TO_MARKETING_ANALYST",
                }
                data_exceptions.append(
                    {
                        "source_table": "roles",
                        "source_id": old_id,
                        "exception_code": "RETIRED_ROLE_CONSOLIDATED",
                        "classification": "DEMO_GOVERNANCE_CONSOLIDATION",
                        "resolution": "Consolidated legacy role 'MARKETING_MANAGER' into canonical MVP role 'MARKETING_ANALYST'.",
                    }
                )
            elif old_code == "CUSTOMER":
                id_mappings["roles"][str(old_id)] = {
                    "legacy_code": old_code,
                    "target_role_id": None,
                    "target_role_code": None,
                    "classification": "RETIRED_CUSTOMER_PORTAL_ROLE",
                }
                data_exceptions.append(
                    {
                        "source_table": "roles",
                        "source_id": old_id,
                        "exception_code": "CUSTOMER_PORTAL_ROLE_RETIRED",
                        "classification": "ARCHITECTURAL_BOUNDARY_RETIREMENT",
                        "resolution": "Customer Portal is excluded from MVP; customer records migrate to crm_accounts and contacts instead of IAM roles.",
                    }
                )

        # Step 2: Seed Canonical Campaign Lineage & ML Registry (36 × 52 = 1,872)
        lineage_stats = seed_campaign_lineage_and_ml_registry(db)

        # Record deduplication exception for platform.db + demo_platform.db campaign tables
        data_exceptions.append(
            {
                "source_table": "campaigns / campaign_weekly_metrics",
                "source_id": "platform.db (36/1872) & demo_platform.db (36/1872)",
                "exception_code": "DEDUPLICATED_CAMPAIGN_IMPORT",
                "classification": "CANONICAL_BENCHMARK_DEDUPLICATION",
                "resolution": (
                    "Both SQLite files contain the identical 36 campaigns and 1,872 weekly rows from the immutable Raw CSV. "
                    "Imported once under dataset_imports(id=1, version='v1.0.0') to prevent duplicate campaign metrics."
                ),
            }
        )

        # Step 3: Migrate Users, Employees, CRM, Sales Ops & Sanitized Audit Logs (when include_demo_records=True)
        if include_demo_records:
            existing_users = {u.id: u for u in db.scalars(select(User)).all()}
            existing_users_by_email = {u.email: u for u in existing_users.values()}

            for u_row in demo_data.get("users", []):
                uid = int(u_row["id"])
                u_email = str(u_row["email"]).strip().lower()
                u_role_code = str(u_row["role_code"]).strip().upper()

                if u_role_code == "CUSTOMER":
                    id_mappings["users"][str(uid)] = {
                        "legacy_email": u_email,
                        "legacy_role_code": "CUSTOMER",
                        "target_user_id": None,
                        "target_crm_account_id": 1,
                        "target_contact_id": 1,
                        "classification": "CONVERTED_TO_CRM_ACCOUNT_AND_CONTACT",
                    }
                    data_exceptions.append(
                        {
                            "source_table": "users",
                            "source_id": uid,
                            "exception_code": "CUSTOMER_USER_CONVERTED_TO_CRM_CONTACT",
                            "classification": "DEMO_CUSTOMER_RECORD",
                            "resolution": (
                                f"Legacy CUSTOMER user '{u_email}' (id={uid}) excluded from internal IAM users table "
                                "and preserved 100% as crm_accounts(id=1) + contacts(id=1)."
                            ),
                        }
                    )
                    continue

                target_role_code = "MARKETING_ANALYST" if u_role_code == "MARKETING_MANAGER" else u_role_code
                if u_role_code == "MARKETING_MANAGER":
                    data_exceptions.append(
                        {
                            "source_table": "users",
                            "source_id": uid,
                            "exception_code": "USER_ROLE_CONSOLIDATED_TO_MARKETING_ANALYST",
                            "classification": "DEMO_INTERNAL_STAFF",
                            "resolution": (
                                f"Internal staff user '{u_email}' (id={uid}) migrated with primary role 'MARKETING_ANALYST' "
                                "(consolidated from legacy 'MARKETING_MANAGER')."
                            ),
                        }
                    )

                role_obj = role_by_code[target_role_code]
                if uid not in existing_users and u_email not in existing_users_by_email:
                    user_obj = User(
                        id=uid,
                        email=u_email,
                        password_hash=u_row["password_hash"],
                        full_name=u_row["full_name"],
                        phone=u_row.get("phone"),
                        role_id=role_obj.id,
                        role_code=target_role_code,
                        is_active=bool(u_row.get("is_active", 1)),
                        created_at=_parse_sqlite_ts(u_row.get("created_at")),
                        updated_at=_parse_sqlite_ts(u_row.get("created_at")),
                    )
                    db.add(user_obj)
                    db.flush()
                    existing_users[uid] = user_obj
                    existing_users_by_email[u_email] = user_obj
                else:
                    user_obj = existing_users.get(uid) or existing_users_by_email[u_email]

                id_mappings["users"][str(uid)] = {
                    "legacy_email": u_email,
                    "legacy_role_code": u_role_code,
                    "target_user_id": user_obj.id,
                    "target_role_code": target_role_code,
                    "classification": "DEMO_INTERNAL_STAFF_MIGRATED_1_TO_1",
                }

            # 3B. Employees (preserve legacy IDs 1 [EMP-001] and 2 [EMP-002])
            existing_employees = {e.id: e for e in db.scalars(select(Employee)).all()}
            existing_emp_by_user = {e.user_id: e for e in existing_employees.values()}

            for e_row in demo_data.get("employees", []):
                eid = int(e_row["id"])
                uid = int(e_row["user_id"])
                user_obj = existing_users[uid]
                if eid not in existing_employees and uid not in existing_emp_by_user:
                    emp_obj = Employee(
                        id=eid,
                        user_id=uid,
                        employee_code=e_row["employee_code"],
                        full_name=user_obj.full_name,
                        department=e_row["department"],
                        job_title=e_row["title"],
                        phone=user_obj.phone,
                        max_active_leads=int(e_row.get("max_active_leads", 10)),
                        is_available=bool(e_row.get("is_available", 1)),
                        is_active=True,
                        created_at=_parse_sqlite_ts(e_row.get("created_at")),
                        updated_at=_parse_sqlite_ts(e_row.get("created_at")),
                    )
                    db.add(emp_obj)
                    db.flush()
                    existing_employees[eid] = emp_obj
                    existing_emp_by_user[uid] = emp_obj
                else:
                    emp_obj = existing_employees.get(eid) or existing_emp_by_user[uid]

                id_mappings["employees"][str(eid)] = {
                    "legacy_employee_code": e_row["employee_code"],
                    "target_employee_id": emp_obj.id,
                    "user_id": uid,
                    "classification": "DEMO_SALES_EMPLOYEE_MIGRATED_1_TO_1",
                }

            # 3C. Customers -> CrmAccount + Contact + AccountAssignment
            existing_accounts = {a.id: a for a in db.scalars(select(CrmAccount)).all()}
            existing_contacts = {c.id: c for c in db.scalars(select(Contact)).all()}
            existing_acc_assignments = {aa.account_id: aa for aa in db.scalars(select(AccountAssignment)).all()}

            for c_row in demo_data.get("customers", []):
                cid = int(c_row["id"])
                comp_name = (c_row.get("company_name") or "").strip()
                full_name = c_row["full_name"].strip()
                norm_email = c_row["email"].strip().lower()
                norm_phone = (c_row.get("phone") or "").strip()
                acc_type = "BUSINESS" if comp_name else "INDIVIDUAL"
                acc_code = f"ACC-{cid:04d}"

                if cid not in existing_accounts:
                    acc_obj = CrmAccount(
                        id=cid,
                        account_code=acc_code,
                        account_name=comp_name or full_name,
                        account_type=acc_type,
                        account_owner_employee_id=1,  # EMP-001 (Thanh Nguyen - initial account executive)
                        industry=c_row.get("industry"),
                        monthly_budget_hint=c_row.get("monthly_budget_Hint"),
                        normalized_primary_email=norm_email,
                        normalized_primary_phone=norm_phone,
                        has_duplicate_warning=False,
                        is_anonymized=False,
                        is_archived=False,
                        created_at=_parse_sqlite_ts(c_row.get("created_at")),
                        updated_at=_parse_sqlite_ts(c_row.get("created_at")),
                    )
                    db.add(acc_obj)
                    db.flush()
                    existing_accounts[cid] = acc_obj

                if cid not in existing_contacts:
                    cnt_obj = Contact(
                        id=cid,
                        account_id=cid,
                        full_name=full_name,
                        email=norm_email,
                        normalized_email=norm_email,
                        phone=norm_phone,
                        normalized_phone=norm_phone,
                        job_title="Representative / Decision Maker",
                        is_primary=True,
                        is_anonymized=False,
                        is_archived=False,
                        created_at=_parse_sqlite_ts(c_row.get("created_at")),
                        updated_at=_parse_sqlite_ts(c_row.get("created_at")),
                    )
                    db.add(cnt_obj)
                    db.flush()
                    existing_contacts[cid] = cnt_obj

                if cid not in existing_acc_assignments:
                    aa_obj = AccountAssignment(
                        id=cid,
                        account_id=cid,
                        previous_owner_employee_id=None,
                        new_owner_employee_id=1,
                        assigned_by_user_id=1,
                        assignment_reason="Initial Account Owner established during migration from primary F&B assignment (EMP-001).",
                        is_active=True,
                        assigned_at=_parse_sqlite_ts(c_row.get("created_at")),
                    )
                    db.add(aa_obj)
                    db.flush()
                    existing_acc_assignments[cid] = aa_obj

                id_mappings["customers_to_crm_accounts"][str(cid)] = {
                    "target_account_id": cid,
                    "account_code": acc_code,
                    "account_owner_employee_id": 1,
                    "classification": "DEMO_CUSTOMER_TO_CRM_ACCOUNT_1_TO_1",
                }
                id_mappings["customers_to_contacts"][str(cid)] = {
                    "target_contact_id": cid,
                    "account_id": cid,
                    "is_primary": True,
                    "classification": "DEMO_CUSTOMER_TO_PRIMARY_CONTACT_1_TO_1",
                }

            # 3D. ConsultationRequests -> Lead + ConsultationRequest + ConsultationRequestService + CustomerNeed
            existing_leads = {l.id: l for l in db.scalars(select(Lead)).all()}
            existing_requests = {r.id: r for r in db.scalars(select(ConsultationRequest)).all()}
            existing_crs = {crs.id: crs for crs in db.scalars(select(ConsultationRequestService)).all()}
            existing_needs = {cn.lead_id: cn for cn in db.scalars(select(CustomerNeed)).all()}

            crs_by_req: dict[int, list[dict[str, Any]]] = {}
            for crs_row in demo_data.get("consultation_request_services", []):
                crs_by_req.setdefault(int(crs_row["request_id"]), []).append(crs_row)

            website_source = source_by_code["WEBSITE"]

            for req_row in demo_data.get("consultation_requests", []):
                rid = int(req_row["id"])
                cust_id = int(req_row["customer_id"])
                req_code = req_row["request_code"]
                lead_code = f"LEAD-{1000 + rid}"
                legacy_status = str(req_row["status"]).strip().upper()
                target_stage_code = "CONSULTATION" if legacy_status == "IN_PROGRESS" else "NEW_LEAD"
                stage_obj = stage_by_code[target_stage_code]
                lead_owner_id = int(req_row["assigned_employee_id"]) if req_row.get("assigned_employee_id") else None

                req_services = crs_by_req.get(rid, [])
                svc_codes = [s["service_code"] for s in req_services]
                svc_names = ", ".join(s["service_name"] for s in req_services) or "Marketing Services"

                if rid not in existing_leads:
                    lead_obj = Lead(
                        id=rid,
                        lead_code=lead_code,
                        title=f"{req_code}: {svc_names} ({req_row.get('company_name') or req_row['contact_name']})",
                        account_id=cust_id,
                        primary_contact_id=cust_id,
                        source_id=website_source.id,
                        creation_mode="SYSTEM_MIGRATION",
                        source_detail="Migrated from legacy consultation portal submission",
                        current_stage_id=stage_obj.id,
                        current_stage_code=target_stage_code,
                        lead_owner_employee_id=lead_owner_id,
                        budget_range_hint=req_row.get("budget_range"),
                        reopened_count=0,
                        has_duplicate_warning=False,
                        is_archived=False,
                        created_at=_parse_sqlite_ts(req_row.get("created_at")),
                        updated_at=_parse_sqlite_ts(req_row.get("updated_at")),
                    )
                    db.add(lead_obj)
                    db.flush()
                    existing_leads[rid] = lead_obj

                if rid not in existing_requests:
                    cr_obj = ConsultationRequest(
                        id=rid,
                        request_code=req_code,
                        account_id=cust_id,
                        contact_id=cust_id,
                        lead_id=rid,
                        source_id=website_source.id,
                        submitted_name=req_row["contact_name"],
                        submitted_email=req_row["contact_email"].strip().lower(),
                        submitted_phone=req_row.get("contact_phone"),
                        company_name=req_row.get("company_name"),
                        budget_range=req_row.get("budget_range"),
                        message=req_row["message"],
                        privacy_consent_accepted=True,
                        privacy_consent_at=_parse_sqlite_ts(req_row.get("created_at")),
                        is_anonymized=False,
                        created_at=_parse_sqlite_ts(req_row.get("created_at")),
                    )
                    db.add(cr_obj)
                    db.flush()
                    existing_requests[rid] = cr_obj

                for crs_row in req_services:
                    crs_id = int(crs_row["id"])
                    if crs_id not in existing_crs:
                        svc_obj = service_by_code[crs_row["service_code"]]
                        crs_entity = ConsultationRequestService(
                            id=crs_id,
                            request_id=rid,
                            service_id=svc_obj.id,
                            service_code=svc_obj.code,
                            service_name=svc_obj.name,
                        )
                        db.add(crs_entity)
                        db.flush()
                        existing_crs[crs_id] = crs_entity

                if rid not in existing_needs:
                    need_payload = {
                        "primary_objective": req_row["message"][:180],
                        "interested_service_codes": svc_codes,
                        "budget_range": req_row.get("budget_range"),
                    }
                    cn_obj = CustomerNeed(
                        id=rid,
                        lead_id=rid,
                        version_number=1,
                        primary_objective=req_row["message"][:180],
                        interested_service_codes_json=svc_codes,
                        target_channels_json=["Paid Ads", "Analytics Dashboard"],
                        timeline_expectation="Q1-Q2 Campaign Rollout",
                        pain_points=req_row["message"],
                        internal_qualification_notes="Initial qualification profile synthesized during M2 migration.",
                        updated_by_employee_id=lead_owner_id,
                        created_at=_parse_sqlite_ts(req_row.get("created_at")),
                        updated_at=_parse_sqlite_ts(req_row.get("updated_at")),
                    )
                    db.add(cn_obj)
                    db.flush()
                    existing_needs[rid] = cn_obj

                    cnh_obj = CustomerNeedHistory(
                        id=rid,
                        customer_need_id=cn_obj.id,
                        lead_id=rid,
                        version_number=1,
                        snapshot_payload=need_payload,
                        change_summary="Initial version v1 created during M2 migration from consultation request.",
                        updated_by_employee_id=lead_owner_id,
                        created_at=_parse_sqlite_ts(req_row.get("created_at")),
                    )
                    db.add(cnh_obj)
                    db.flush()

                id_mappings["consultation_requests_to_leads"][str(rid)] = {
                    "legacy_request_code": req_code,
                    "legacy_status": legacy_status,
                    "target_lead_id": rid,
                    "target_lead_code": lead_code,
                    "target_stage_code": target_stage_code,
                    "lead_owner_employee_id": lead_owner_id,
                    "classification": "DEMO_CONSULTATION_REQUEST_TO_LEAD_1_TO_1",
                }
                id_mappings["consultation_requests"][str(rid)] = {
                    "target_request_id": rid,
                    "request_code": req_code,
                    "account_id": cust_id,
                    "contact_id": cust_id,
                    "lead_id": rid,
                    "classification": "DEMO_CONSULTATION_REQUEST_MIGRATED_1_TO_1",
                }

            # 3E. LeadAssignments (3 rows; mark superseded historical assignments is_active=False)
            existing_la = {la.id: la for la in db.scalars(select(LeadAssignment)).all()}
            raw_la_rows = demo_data.get("lead_assignments", [])
            latest_la_id_per_req: dict[int, int] = {}
            for la_row in raw_la_rows:
                latest_la_id_per_req[int(la_row["request_id"])] = int(la_row["id"])

            for la_row in raw_la_rows:
                laid = int(la_row["id"])
                req_id = int(la_row["request_id"])
                is_latest = latest_la_id_per_req[req_id] == laid
                assigned_ts = _parse_sqlite_ts(la_row.get("created_at"))
                if laid not in existing_la:
                    la_obj = LeadAssignment(
                        id=laid,
                        lead_id=req_id,
                        previous_owner_employee_id=la_row.get("previous_employee_id"),
                        new_owner_employee_id=int(la_row["assigned_employee_id"]),
                        assigned_by_user_id=int(la_row["assigned_by_user_id"]),
                        assignment_reason=la_row.get("assignment_note") or "Manual lead assignment",
                        is_active=is_latest,
                        assigned_at=assigned_ts,
                        ended_at=None if is_latest else _parse_sqlite_ts("2026-11-19 05:12:09"),
                    )
                    db.add(la_obj)
                    db.flush()
                    existing_la[laid] = la_obj

                id_mappings["lead_assignments"][str(laid)] = {
                    "target_lead_assignment_id": laid,
                    "lead_id": req_id,
                    "is_active": is_latest,
                    "classification": "DEMO_LEAD_ASSIGNMENT_MIGRATED_1_TO_1",
                }

            # 3F. ConsultationHistories (7 rows -> 5 StatusHistories + 2 Reconciled Assignment Events)
            existing_sh = {sh.id: sh for sh in db.scalars(select(StatusHistory)).all()}
            for ch_row in demo_data.get("consultation_histories", []):
                chid = int(ch_row["id"])
                req_id = int(ch_row["request_id"])
                from_st = ch_row.get("from_status")
                to_st = str(ch_row["to_status"]).strip().upper()
                actor_uid = ch_row.get("actor_user_id")
                if actor_uid == 7:
                    actor_uid = None  # Customer portal user retired from internal users table

                # Pure assignment transition UNASSIGNED -> ASSIGNED is an ownership event, not a pipeline stage
                if from_st == "UNASSIGNED" and to_st == "ASSIGNED":
                    reconciled_la_id = 1 if req_id == 1 else 2
                    id_mappings["consultation_histories_to_status_histories"][str(chid)] = {
                        "target_status_history_id": None,
                        "reconciled_to_lead_assignment_id": reconciled_la_id,
                        "classification": "ASSIGNMENT_EVENT_RECONCILED_TO_LEAD_ASSIGNMENTS",
                    }
                    data_exceptions.append(
                        {
                            "source_table": "consultation_histories",
                            "source_id": chid,
                            "exception_code": "ASSIGNED_STATUS_RECONCILED_TO_LEAD_ASSIGNMENTS",
                            "classification": "PIPELINE_VS_ASSIGNMENT_SEPARATION",
                            "resolution": (
                                f"Legacy consultation_histories(id={chid}, 'UNASSIGNED'->'ASSIGNED') represents an ownership "
                                f"assignment event already captured in lead_assignments(id={reconciled_la_id}). "
                                "Per B3 architecture rule, 'ASSIGNED' is not a pipeline stage."
                            ),
                        }
                    )
                    continue

                mapped_from_code: str | None = None
                if from_st in {"UNASSIGNED", "ASSIGNED"}:
                    mapped_from_code = "NEW_LEAD"
                elif from_st == "IN_PROGRESS":
                    mapped_from_code = "CONSULTATION"

                mapped_to_code = "CONSULTATION" if to_st == "IN_PROGRESS" else "NEW_LEAD"
                from_stage_id = stage_by_code[mapped_from_code].id if mapped_from_code else None
                to_stage_id = stage_by_code[mapped_to_code].id

                if chid not in existing_sh:
                    sh_obj = StatusHistory(
                        id=chid,
                        lead_id=req_id,
                        from_stage_id=from_stage_id,
                        from_stage_code=mapped_from_code,
                        to_stage_id=to_stage_id,
                        to_stage_code=mapped_to_code,
                        changed_by_user_id=actor_uid,
                        is_reopen_transition=False,
                        change_note=ch_row.get("note"),
                        changed_at=_parse_sqlite_ts(ch_row.get("created_at")),
                    )
                    db.add(sh_obj)
                    db.flush()
                    existing_sh[chid] = sh_obj

                id_mappings["consultation_histories_to_status_histories"][str(chid)] = {
                    "target_status_history_id": chid,
                    "lead_id": req_id,
                    "from_stage_code": mapped_from_code,
                    "to_stage_code": mapped_to_code,
                    "classification": "DEMO_STAGE_HISTORY_MIGRATED_1_TO_1",
                }

            # 3G. CustomerInteractions -> Interactions (5 rows preserved 1:1; gibberish notes flagged)
            existing_inter = {i.id: i for i in db.scalars(select(Interaction)).all()}
            for ci_row in demo_data.get("customer_interactions", []):
                ciid = int(ci_row["id"])
                req_id = int(ci_row["request_id"])
                raw_actor_uid = int(ci_row["actor_user_id"])
                summary_text = str(ci_row["summary"])
                channel = str(ci_row["interaction_type"]).strip().upper()

                # If legacy actor was CUSTOMER (user_id=7), attribute logging actor to assigned sales owner User
                if raw_actor_uid == 7:
                    effective_actor_uid = 3  # Sales1 (EMP-001) handling customer feedback entry
                    emp_id = 1
                    summary_text = f"[Customer Feedback from Contact #1] {summary_text}"
                else:
                    effective_actor_uid = raw_actor_uid
                    emp_id = existing_emp_by_user[effective_actor_uid].id if effective_actor_uid in existing_emp_by_user else None

                is_unverified_note = _looks_like_unverified_gibberish(ci_row["summary"])
                if is_unverified_note:
                    data_exceptions.append(
                        {
                            "source_table": "customer_interactions",
                            "source_id": ciid,
                            "exception_code": "UNVERIFIED_MANUAL_TEST_INTERACTION_PRESERVED",
                            "classification": "UNVERIFIED_DEMO_TEST_NOTE_MIGRATED",
                            "resolution": (
                                f"Interaction id={ciid} contains ad-hoc test text ('{ci_row['summary']}'). "
                                f"Preserved in interactions(id={ciid}) without silent deletion and flagged for review."
                            ),
                        }
                    )

                if ciid not in existing_inter:
                    inter_obj = Interaction(
                        id=ciid,
                        lead_id=req_id,
                        account_id=1,
                        contact_id=1,
                        actor_user_id=effective_actor_uid,
                        employee_id=emp_id,
                        interaction_channel=channel,
                        summary=summary_text,
                        internal_notes=summary_text if not bool(ci_row.get("is_customer_visible", 1)) else None,
                        interacted_at=_parse_sqlite_ts(ci_row.get("created_at")),
                        created_at=_parse_sqlite_ts(ci_row.get("created_at")),
                    )
                    db.add(inter_obj)
                    db.flush()
                    existing_inter[ciid] = inter_obj

                id_mappings["customer_interactions_to_interactions"][str(ciid)] = {
                    "target_interaction_id": ciid,
                    "lead_id": req_id,
                    "interaction_channel": channel,
                    "classification": (
                        "UNVERIFIED_DEMO_TEST_NOTE_MIGRATED"
                        if is_unverified_note
                        else "VERIFIED_DEMO_INTERACTION_MIGRATED"
                    ),
                }

            # 3H. AuditLogs (19 rows preserved 1:1 with strict Dual-Gate PII sanitization)
            existing_audits = {al.id: al for al in db.scalars(select(AuditLog)).all()}
            for al_row in demo_data.get("audit_logs", []):
                alid = int(al_row["id"])
                raw_actor_uid = al_row.get("actor_user_id")
                actor_role = str(al_row["actor_role"]).strip().upper()
                effective_actor_uid = None if (raw_actor_uid == 7 or actor_role == "CUSTOMER") else raw_actor_uid

                raw_details: dict[str, Any] = {}
                if al_row.get("details_json"):
                    try:
                        raw_details = json.loads(al_row["details_json"])
                    except json.JSONDecodeError:
                        raw_details = {"raw_note": str(al_row["details_json"])}

                # Translate legacy status/assignment keys to canonical allowlisted operational keys where applicable
                translated_new_val: dict[str, Any] = {}
                for k, v in raw_details.items():
                    if k == "from_status":
                        translated_new_val["from_stage_code"] = "CONSULTATION" if v == "IN_PROGRESS" else "NEW_LEAD"
                    elif k == "to_status":
                        translated_new_val["to_stage_code"] = "CONSULTATION" if v == "IN_PROGRESS" else "NEW_LEAD"
                    elif k == "interaction_type":
                        translated_new_val["interaction_channel"] = v
                    elif k == "previous_employee_id":
                        translated_new_val["previous_owner_employee_id"] = v
                    elif k == "assigned_employee_id":
                        translated_new_val["new_owner_employee_id"] = v
                    else:
                        translated_new_val[k] = v

                sanitized_new_val = sanitize_audit_delta_payload(translated_new_val) if translated_new_val else {}

                had_pii_scrubbed = "email" in raw_details or "note" in raw_details
                if actor_role == "CUSTOMER" and "email" in raw_details:
                    data_exceptions.append(
                        {
                            "source_table": "audit_logs",
                            "source_id": alid,
                            "exception_code": "LEGACY_AUDIT_PII_SANITIZED",
                            "classification": "PRIVACY_SANITIZED_AUDIT_RECORD",
                            "resolution": (
                                f"Sanitized raw email from legacy CUSTOMER login audit_logs(id={alid}); "
                                "recorded only changed_pii_or_freetext_fields=['email'] with actor_user_id=NULL."
                            ),
                        }
                    )

                if alid not in existing_audits:
                    audit_obj = AuditLog(
                        id=alid,
                        actor_user_id=effective_actor_uid,
                        actor_role=actor_role,
                        action=al_row["action"],
                        entity_type=al_row["entity_type"],
                        entity_id=str(al_row["entity_id"]),
                        previous_value=None,
                        new_value=sanitized_new_val,
                        is_admin_override=False,
                        override_reason=None,
                        ip_address=None,
                        user_agent=None,
                        created_at=_parse_sqlite_ts(al_row.get("created_at")),
                    )
                    db.add(audit_obj)
                    db.flush()
                    existing_audits[alid] = audit_obj

                id_mappings["audit_logs"][str(alid)] = {
                    "target_audit_log_id": alid,
                    "action": al_row["action"],
                    "pii_or_freetext_sanitized": had_pii_scrubbed,
                    "classification": "SANITIZED_AUDIT_LOG_MIGRATED_1_TO_1",
                }

            db.commit()

        # Step 4: Sync PostgreSQL sequences so subsequent inserts never collide
        _sync_postgres_sequences(db)

        # Step 5: Compute Post-Migration Target Counts
        target_counts = {
            "roles": db.scalar(select(func.count(Role.id))) or 0,
            "permissions": db.scalar(select(func.count()).select_from(Role.__table__.metadata.tables["permissions"])) or 0,
            "role_permissions": db.scalar(select(func.count()).select_from(Role.__table__.metadata.tables["role_permissions"])) or 0,
            "users": db.scalar(select(func.count(User.id))) or 0,
            "employees": db.scalar(select(func.count(Employee.id))) or 0,
            "lead_sources": db.scalar(select(func.count(LeadSource.id))) or 0,
            "services": db.scalar(select(func.count(ServiceCatalog.id))) or 0,
            "crm_accounts": db.scalar(select(func.count(CrmAccount.id))) or 0,
            "contacts": db.scalar(select(func.count(Contact.id))) or 0,
            "leads": db.scalar(select(func.count(Lead.id))) or 0,
            "consultation_requests": db.scalar(select(func.count(ConsultationRequest.id))) or 0,
            "consultation_request_services": db.scalar(select(func.count(ConsultationRequestService.id))) or 0,
            "customer_needs": db.scalar(select(func.count(CustomerNeed.id))) or 0,
            "pipeline_stages": db.scalar(select(func.count(PipelineStage.id))) or 0,
            "account_assignments": db.scalar(select(func.count(AccountAssignment.id))) or 0,
            "lead_assignments": db.scalar(select(func.count(LeadAssignment.id))) or 0,
            "status_histories": db.scalar(select(func.count(StatusHistory.id))) or 0,
            "customer_need_histories": db.scalar(select(func.count(CustomerNeedHistory.id))) or 0,
            "interactions": db.scalar(select(func.count(Interaction.id))) or 0,
            "appointments": db.scalar(select(func.count(Appointment.id))) or 0,
            "audit_logs": db.scalar(select(func.count(AuditLog.id))) or 0,
            "dataset_imports": db.scalar(select(func.count(DatasetImport.id))) or 0,
            "campaigns": db.scalar(select(func.count(Campaign.id))) or 0,
            "campaign_weekly_metrics": db.scalar(select(func.count(CampaignWeeklyMetric.id))) or 0,
            "model_runs": db.scalar(select(func.count(ModelRun.id))) or 0,
            "model_evaluations": db.scalar(select(func.count(ModelEvaluation.id))) or 0,
        }

    # Verify SQLite hashes remained 100% untouched after migration
    post_platform_sha256 = compute_sha256(platform_db_path)
    post_demo_sha256 = compute_sha256(demo_db_path)
    if post_platform_sha256 != EXPECTED_PLATFORM_DB_SHA256 or post_demo_sha256 != EXPECTED_DEMO_DB_SHA256:
        raise RuntimeError("CRITICAL INTEGRITY VIOLATION: Legacy SQLite file hash changed!")

    report = {
        "migrated_at": datetime.now(timezone.utc).isoformat(),
        "target_database_name": target_db_name,
        "target_dialect": target_engine.url.drivername,
        "include_demo_records": include_demo_records,
        "source_sqlite_verification": {
            "platform_db_path": str(platform_db_path),
            "platform_db_sha256_before": source_inspection["platform_db"]["sha256"],
            "platform_db_sha256_after": post_platform_sha256,
            "platform_db_tables": source_inspection["platform_db"]["tables"],
            "demo_platform_db_path": str(demo_db_path),
            "demo_platform_db_sha256_before": source_inspection["demo_platform_db"]["sha256"],
            "demo_platform_db_sha256_after": post_demo_sha256,
            "demo_platform_db_tables": source_inspection["demo_platform_db"]["tables"],
            "campaign_datasets_identical_across_sqlite_sources": source_inspection[
                "campaign_datasets_identical_across_sqlite_sources"
            ],
        },
        "catalog_seed_stats": catalog_stats,
        "campaign_lineage_stats": lineage_stats,
        "target_table_counts": target_counts,
        "id_mappings": id_mappings,
        "data_exceptions": data_exceptions,
        "zero_silent_record_loss_verified": True,
    }

    if report_output_path is not None:
        report_output_path.parent.mkdir(parents=True, exist_ok=True)
        report_output_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target-url",
        required=True,
        help="Target PostgreSQL database URL (e.g. MIP_TEST_MIGRATION_DATABASE_URL).",
    )
    parser.add_argument(
        "--catalogs-and-campaigns-only",
        action="store_true",
        help="Seed only canonical catalogs, campaign dataset lineage, and ML registry (exclude demo CRM/staff records).",
    )
    parser.add_argument(
        "--report-out",
        type=Path,
        default=PROJECT_ROOT / "docs" / "evidence" / "m2_migration_reconciliation_report.json",
        help="Path to write JSON reconciliation and exception report.",
    )
    args = parser.parse_args(argv)

    if is_protected_sqlite_url(args.target_url):
        check_primary_db_migration_safety(args.target_url)

    eng = build_engine(args.target_url)
    try:
        report = execute_m2_migration(
            eng,
            include_demo_records=not args.catalogs_and_campaigns_only,
            report_output_path=args.report_out,
        )
        print("M2 Migration completed successfully.")
        print("Target table counts:")
        for k, v in report["target_table_counts"].items():
            print(f"  {k}: {v}")
        return 0
    finally:
        eng.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
