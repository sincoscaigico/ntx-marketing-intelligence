"""Milestone M5 Acceptance Test Suite — PostgreSQL-Backed Marketing Intelligence,
Data Quality, KPI Metric Governance, Anonymous Funnel Summary, Model Registry Governance,
Scenario Reliability & Recommendation Traceability (Baseline TG-12 + M5 Supplements A-F).

Executes directly against live PostgreSQL 16.16:
- Destructive test fixtures target ONLY `mip_platform_test` (`MIP_TEST_DATABASE_URL`)
  after asserting `current_database() == 'mip_platform_test'` and PostgreSQL 16.x.
- Read-only verification test inspects `mip_platform_migration_test` (`MIP_TEST_MIGRATION_DATABASE_URL`)
  without any writes or schema changes.
- NEVER touches `mip_platform` or `mip_platform_upgrade_test`.
"""

from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path
import sys

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.orm import sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(BACKEND_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR / "scripts"))

from app.core.config import (  # noqa: E402
    APPROVED_POSTGRES_TEST_DB_NAME,
    Settings,
    assert_is_safe_test_database_url,
)
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.campaign import Campaign, DatasetImport, ModelRun  # noqa: E402
from app.models.campaign_weekly_metric import CampaignWeeklyMetric  # noqa: E402
from app.models.crm import (  # noqa: E402
    ConsultationRequest,
    ConsultationRequestService,
    Contact,
    CrmAccount,
    Lead,
    LeadSource,
    PipelineStage,
    ServiceCatalog,
)
from app.services.crm_service import provision_controlled_demo_accounts  # noqa: E402
from app.services.data_pipeline_service import verify_active_dataset_quality  # noqa: E402
from app.services.ml_service import (  # noqa: E402
    clear_ml_bundle_cache,
    get_ml_registry_overview,
)
from migrate_sqlite_to_postgres import seed_campaign_lineage_and_ml_registry  # noqa: E402
from seed_canonical_catalogs import seed_canonical_catalogs  # noqa: E402


def _build_alembic_cfg(db_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _login_headers(client: TestClient, email: str, password: str = "Mip@2026") -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert resp.status_code == 200, f"Login failed for {email}: {resp.text}"
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def pg_m5_env():
    """Provision clean disposable PostgreSQL 16.16 sandbox with canonical 36x52 dataset + ML registry + demo CRM.

    Never targets or falls back to shared `mip_platform_test` or runtime `mip_platform`.
    """
    from tests.helpers.pg_sandbox import (
        authorize_destructive_pg_sandbox,
        reset_and_upgrade_authorized_sandbox,
    )

    sandbox_url, authorization, _ = authorize_destructive_pg_sandbox()
    eng = reset_and_upgrade_authorized_sandbox(
        sandbox_url,
        authorization=authorization,
        grant_app_role="mip_app_user",
    )
    try:
        session_factory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        with session_factory() as db:
            seed_canonical_catalogs(db)
            provision_controlled_demo_accounts(db, allow_demo_provisioning=True)
            seed_campaign_lineage_and_ml_registry(db)
            for tbl in ("dataset_imports", "campaigns", "campaign_weekly_metrics", "model_runs", "model_evaluations"):
                db.execute(
                    text(
                        f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), "
                        f"COALESCE((SELECT MAX(id) FROM {tbl}), 1), true)"
                    )
                )
            db.commit()

            # Seed 3 controlled CRM leads with explicit PII for Anonymous Funnel zero-PII verification
            src_web = db.scalar(select(LeadSource).where(LeadSource.code == "WEBSITE"))
            src_fb = db.scalar(select(LeadSource).where(LeadSource.code == "FACEBOOK"))
            src_ref = db.scalar(select(LeadSource).where(LeadSource.code == "REFERRAL"))
            assert src_web and src_fb and src_ref

            stages_by_code = {
                st.code: st for st in db.scalars(select(PipelineStage)).all()
            }
            services_by_code = {
                sv.code: sv for sv in db.scalars(select(ServiceCatalog)).all()
            }

            pii_accounts = [
                ("CÔNG TY TNHH CÀ PHÊ BÍ MẬT ALPHA", "Nguyễn Văn Bảo Mật", "baomat.alpha@secret-coffee.vn", "0901112233", src_web, "NEW_LEAD", "PAID_ADS"),
                ("CÔNG TY CỔ PHẦN ROASTERY BETA", "Trần Thị Riêng Tư", "riengtu.beta@secret-roast.vn", "0904445566", src_fb, "QUALIFIED", "MARKETING_ANALYTICS"),
                ("TẬP ĐOÀN F&B GAMMA", "Lê Hoàng Độc Quyền", "docquyen.gamma@secret-fb.vn", "0907778899", src_ref, "WON", "DIGITAL_MARKETING"),
            ]
            for idx, (comp, person, email, phone, src, stage_code, svc_code) in enumerate(pii_accounts, start=1):
                acc = CrmAccount(
                    account_code=f"ACC-M5-{idx:03d}",
                    account_name=comp,
                    account_type="BUSINESS",
                )
                db.add(acc)
                db.flush()

                contact = Contact(
                    account_id=acc.id,
                    full_name=person,
                    email=email,
                    phone=phone,
                    is_primary=True,
                )
                db.add(contact)
                db.flush()

                lead = Lead(
                    lead_code=f"LD-M5-{idx:03d}",
                    account_id=acc.id,
                    primary_contact_id=contact.id,
                    source_id=src.id,
                    current_stage_id=stages_by_code[stage_code].id,
                    current_stage_code=stage_code,
                    title=f"Lead bí mật {idx}",
                    creation_mode="SALES_MANUAL",
                )
                db.add(lead)
                db.flush()

                cr = ConsultationRequest(
                    request_code=f"CR-M5-{idx:03d}",
                    lead_id=lead.id,
                    account_id=acc.id,
                    contact_id=contact.id,
                    source_id=src.id,
                    submitted_name=person,
                    submitted_phone=phone,
                    submitted_email=email,
                    company_name=comp,
                    message=f"Yêu cầu tư vấn bảo mật {idx}",
                )
                db.add(cr)
                db.flush()

                svc_obj = services_by_code[svc_code]
                db.add(
                    ConsultationRequestService(
                        request_id=cr.id,
                        service_id=svc_obj.id,
                        service_code=svc_obj.code,
                        service_name=svc_obj.name,
                    )
                )
            db.commit()

        def _override_get_db():
            db = session_factory()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = _override_get_db
        clear_ml_bundle_cache()

        with TestClient(app) as client:
            tokens = {
                "admin": _login_headers(client, "admin@mip.vn"),
                "manager": _login_headers(client, "sales.manager@mip.vn"),
                "staff": _login_headers(client, "sales1@mip.vn"),
                "analyst": _login_headers(client, "analyst@mip.vn"),
            }
            yield {
                "client": client,
                "session_factory": session_factory,
                "tokens": tokens,
                "engine": eng,
            }
    finally:
        app.dependency_overrides.pop(get_db, None)
        clear_ml_bundle_cache()
        eng.dispose()


@pytest.mark.destructive_pg_fixture
def test_m5_a_data_quality_and_anti_double_counting(pg_m5_env):
    """Supplement A: Verify 36x52=1,872 parity against raw CSV, zero anomalies, read-only policy, and inactive import isolation."""
    client: TestClient = pg_m5_env["client"]
    analyst = pg_m5_env["tokens"]["analyst"]
    staff = pg_m5_env["tokens"]["staff"]
    session_factory = pg_m5_env["session_factory"]

    # RBAC check: SALES_STAFF denied
    assert client.get("/api/v1/analytics/data-quality", headers=staff).status_code == 403

    # Live data quality audit on canonical 36x52 dataset
    resp = client.get("/api/v1/analytics/data-quality", headers=analyst)
    assert resp.status_code == 200, resp.text
    dq = resp.json()["data"]
    assert dq["status"] == "PASS"
    assert dq["issues_count"] == 0
    assert "READ_ONLY_VERIFICATION_ONLY" in dq["handling_policy"]

    dbm = dq["database_metrics"]
    assert dbm["campaign_count"] == 36
    assert dbm["weekly_row_count"] == 1872
    assert dbm["weeks_per_campaign_min"] == 52
    assert dbm["weeks_per_campaign_max"] == 52
    assert dbm["duplicate_campaign_date_pairs"] == 0
    assert dbm["missing_or_null_rows"] == 0
    assert dbm["invalid_kpi_value_rows"] == 0
    assert dbm["derived_revenue_mismatch_rows"] == 0

    raw_cmp = dq["raw_csv_comparison"]
    assert raw_cmp["source_csv_exists"] is True
    assert raw_cmp["sha256_matches_active_import"] is True
    assert raw_cmp["counts_match_raw_csv"] is True
    assert raw_cmp["kpis_match_raw_csv"] is True
    assert raw_cmp["parity_verified"] is True

    lin = dq["lineage_consistency"]
    assert lin["import_metadata_consistent"] is True
    assert lin["active_model_run_version"] == "2.0.0"
    assert lin["active_model_lineage_consistent"] is True

    # Anti-double-counting check: insert an INACTIVE archived DatasetImport with huge spend/conversions
    with session_factory() as db:
        archived_ds = DatasetImport(
            dataset_version="v0.9.0-archived-m5-test",
            dataset_name="Archived Snapshot Should Never Be Double-Counted",
            source_file_path="data/raw/archived_dummy.csv",
            source_sha256="0" * 64,
            campaign_count=1,
            weekly_row_count=1,
            period_start=date(2024, 1, 1),
            period_end=date(2024, 1, 1),
            is_active=False,
        )
        db.add(archived_ds)
        db.flush()
        archived_camp = Campaign(
            dataset_import_id=archived_ds.id,
            campaign_id="CAMP_ARCHIVE_99",
            funnel="BOFU",
            retargeting="Dynamic",
            audience="Custom",
            creative="High",
        )
        db.add(archived_camp)
        db.flush()
        db.add(
            CampaignWeeklyMetric(
                campaign_id_ref=archived_camp.id,
                record_date=date(2024, 1, 1),
                audience_size=99999,
                ctr=9.9,
                conversions=500,
                roas=9.9,
                spend=99999.0,
                derived_revenue=989990.1,
            )
        )
        db.commit()
        archived_ds_id = archived_ds.id

    try:
        # Verify KPIs, campaigns, EDA, segmentation, and data quality completely exclude the inactive import!
        summary = client.get("/api/v1/analytics/summary", headers=analyst).json()["data"]
        assert summary["total_campaigns"] == 36
        assert summary["total_records"] == 1872
        assert summary["total_spend"] == 433804.48
        assert summary["total_conversions"] == 2237

        camps = client.get("/api/v1/campaigns", headers=analyst).json()
        assert len(camps) == 36

        camp01 = client.get("/api/v1/campaigns/CAMP_01", headers=analyst)
        assert camp01.status_code == 200
        assert len(camp01.json()["weekly_metrics"]) == 52

        eda = client.get("/api/v1/analytics/eda", headers=analyst).json()["data"]
        assert eda["campaign_count"] == 36
        assert eda["record_count"] == 1872

        seg = client.get("/api/v1/analytics/segmentation", headers=analyst).json()["data"]
        assert seg["campaign_count"] == 36

        dq2 = client.get("/api/v1/analytics/data-quality", headers=analyst).json()["data"]
        assert dq2["status"] == "PASS"
        assert dq2["dataset_imports_summary"]["inactive_archived_imports"] == 1
        assert dq2["database_metrics"]["weekly_row_count"] == 1872
    finally:
        with session_factory() as db:
            db.execute(
                delete(CampaignWeeklyMetric).where(
                    CampaignWeeklyMetric.campaign_id_ref.in_(
                        select(Campaign.id).where(Campaign.dataset_import_id == archived_ds_id)
                    )
                )
            )
            db.execute(delete(Campaign).where(Campaign.dataset_import_id == archived_ds_id))
            db.execute(delete(DatasetImport).where(DatasetImport.id == archived_ds_id))
            db.commit()


@pytest.mark.destructive_pg_fixture
def test_m5_b_kpi_metric_governance_and_analytics_consistency(pg_m5_env):
    """Supplement B: Verify unified KPI formulas, exact benchmark figures, and dimensional reconciliation."""
    client: TestClient = pg_m5_env["client"]
    analyst = pg_m5_env["tokens"]["analyst"]

    gov_resp = client.get("/api/v1/analytics/kpi-governance", headers=analyst)
    assert gov_resp.status_code == 200
    gov = gov_resp.json()["data"]
    assert gov["kpi_governance_version"] == "1.0.0"
    assert gov["dataset_lineage"]["dataset_version"] == "v1.0.0"
    for key in ("spend", "conversions", "derived_revenue", "blended_roas", "blended_cpa", "ctr"):
        assert key in gov["definitions"]
    assert gov["definitions"]["blended_roas"]["formula"] == "SUM(spend * roas) / SUM(spend)"
    assert gov["definitions"]["ctr"]["companion_weighted_formula"] == "SUM(ctr * audience_size) / SUM(audience_size)"

    summary_resp = client.get("/api/v1/analytics/summary", headers=analyst)
    assert summary_resp.status_code == 200
    body = summary_resp.json()
    d = body["data"]
    m = body["metadata"]

    assert d["total_campaigns"] == 36
    assert d["total_records"] == 1872
    assert d["total_spend"] == 433804.48
    assert d["total_conversions"] == 2237
    assert d["total_revenue"] == 1050993.21
    assert d["average_ctr"] == 1.19
    assert d["overall_roas"] == 2.42
    assert d["overall_cpa"] == 193.92
    assert m["audience_weighted_weekly_ctr"] is not None
    assert m["dataset_lineage"]["dataset_version"] == "v1.0.0"
    assert "blended_roas" in m["kpi_definitions"]

    # Cross-dimension reconciliation (Spend & Conversions across funnel, audience, retargeting, creative, timeline, campaigns)
    for endpoint in (
        "/api/v1/analytics/funnel",
        "/api/v1/analytics/audience",
        "/api/v1/analytics/retargeting",
        "/api/v1/analytics/creative",
        "/api/v1/analytics/timeline",
        "/api/v1/analytics/campaign-performance",
    ):
        r = client.get(endpoint, headers=analyst)
        assert r.status_code == 200, f"{endpoint}: {r.text}"
        payload = r.json()
        rows = payload["data"]
        assert payload["metadata"]["dataset_lineage"]["dataset_version"] == "v1.0.0"
        assert payload["metadata"]["kpi_governance_version"] == "1.0.0"
        assert abs(sum(item["spend"] for item in rows) - 433804.48) <= 0.10
        assert sum(item["conversions"] for item in rows) == 2237
        assert sum(item["record_count"] for item in rows) == 1872


@pytest.mark.destructive_pg_fixture
def test_m5_anonymous_lead_funnel_summary_rbac_and_zero_pii(pg_m5_env):
    """Baseline Section 17 & TG-12: Anonymous funnel summary returns strictly COUNT(*) with 0% PII & RBAC."""
    client: TestClient = pg_m5_env["client"]
    analyst = pg_m5_env["tokens"]["analyst"]
    manager = pg_m5_env["tokens"]["manager"]
    admin = pg_m5_env["tokens"]["admin"]
    staff = pg_m5_env["tokens"]["staff"]

    # Unauthenticated -> 401; SALES_STAFF -> 403
    assert client.get("/api/v1/analytics/lead-funnel-summary").status_code == 401
    assert client.get("/api/v1/analytics/lead-funnel-summary", headers=staff).status_code == 403

    # Allowed roles -> 200
    for role_headers in (analyst, manager, admin):
        resp = client.get("/api/v1/analytics/lead-funnel-summary", headers=role_headers)
        assert resp.status_code == 200, resp.text

    payload = client.get("/api/v1/analytics/lead-funnel-summary", headers=analyst).json()
    assert payload["privacy_guarantee"] == "AGGREGATE_COUNTS_ONLY_ZERO_PII"
    assert len(payload["by_pipeline_stage"]) == 8
    assert len(payload["by_lead_source"]) == 12
    assert len(payload["by_service"]) == 9

    stage_map = {s["stage_code"]: s["lead_count"] for s in payload["by_pipeline_stage"]}
    assert stage_map["NEW_LEAD"] >= 1
    assert stage_map["QUALIFIED"] >= 1
    assert stage_map["WON"] >= 1

    # Strict 0% PII verification across the entire serialized JSON
    serialized = json.dumps(payload, ensure_ascii=False).lower()
    forbidden_pii_tokens = [
        "nguyễn văn bảo mật",
        "trần thị riêng tư",
        "lê hoàng độc quyền",
        "baomat.alpha@secret-coffee.vn",
        "riengtu.beta@secret-roast.vn",
        "docquyen.gamma@secret-fb.vn",
        "0901112233",
        "0904445566",
        "0907778899",
        "cà phê bí mật alpha",
        "roastery beta",
        "tập đoàn f&b gamma",
        "acc-m5-001",
        "ld-m5-001",
        "cr-m5-001",
    ]
    for token in forbidden_pii_tokens:
        assert token not in serialized, f"PII leak detected in anonymous funnel summary: {token}"


@pytest.mark.destructive_pg_fixture
def test_m5_c_model_governance_postgresql_registry_and_fail_closed(pg_m5_env):
    """Supplement C: PostgreSQL model_runs registry verification, active v2.0.0 vs inactive v1.0.0, fail-closed 503."""
    client: TestClient = pg_m5_env["client"]
    analyst = pg_m5_env["tokens"]["analyst"]
    staff = pg_m5_env["tokens"]["staff"]
    session_factory = pg_m5_env["session_factory"]

    # RBAC: SALES_STAFF denied on ML endpoints
    assert client.get("/api/v1/ml/models", headers=staff).status_code == 403
    assert client.get("/api/v1/ml/registry", headers=staff).status_code == 403

    # 1. Registry endpoint distinguishes active v2.0.0 from inactive v1.0.0
    reg_resp = client.get("/api/v1/ml/registry", headers=analyst)
    assert reg_resp.status_code == 200, reg_resp.text
    reg = reg_resp.json()["data"]
    assert reg["active_model_run"]["model_version"] == "2.0.0"
    assert reg["active_model_run"]["is_active_runtime"] is True
    assert reg["active_model_run"]["live_inference_allowed"] is True
    assert reg["active_model_run"]["evaluation_count"] > 0
    inactive_versions = [r["model_version"] for r in reg["inactive_model_runs"]]
    assert "1.0.0" in inactive_versions
    assert all(r["live_inference_allowed"] is False for r in reg["inactive_model_runs"])
    assert reg["runtime_verification"]["status"] == "VERIFIED"
    assert reg["governance_policy"]["auto_switch_active_model"] is False
    assert reg["governance_policy"]["auto_retrain_on_request"] is False

    # 2. /ml/models AND Baseline alias /ml/metadata
    for path in ("/api/v1/ml/models", "/api/v1/ml/metadata"):
        r = client.get(path, headers=analyst)
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["model_version"] == "2.0.0"
        assert data["registry_lineage"]["registry_verified"] is True
        assert data["registry_lineage"]["model_version"] == "2.0.0"
        assert "1.0.0" in data["registry_lineage"]["inactive_versions_excluded"]

    # 3. /ml/predictions AND Baseline alias /ml/predict
    pred_payload = {
        "funnel": "BOFU",
        "retargeting": "Dynamic",
        "audience": "Custom",
        "creative": "High",
        "spend": 250.0,
        "prediction_mode": "configuration_estimate",
    }
    for path in ("/api/v1/ml/predictions", "/api/v1/ml/predict"):
        r = client.post(path, json=pred_payload, headers=analyst)
        assert r.status_code == 200, r.text
        res = r.json()
        assert res["status"] == "READY"
        assert res["model_info"]["model_version"] == "2.0.0"
        assert res["model_info"]["registry_lineage"]["registry_verified"] is True
        assert res["historical_reference"]["source"] == "postgresql:active_dataset_import"
        assert res["historical_reference"]["observations"] == 52

    # 4. Fail-closed verification when PostgreSQL active model_run SHA-256 is tampered (even with warm cache!)
    with session_factory() as db:
        active_run = db.scalar(select(ModelRun).where(ModelRun.model_version == "2.0.0"))
        assert active_run is not None
        orig_sha = active_run.artifact_sha256
        active_run.artifact_sha256 = "f" * 64
        db.commit()

    try:
        tampered_resp = client.post("/api/v1/ml/predictions", json=pred_payload, headers=analyst)
        assert tampered_resp.status_code == 503
        assert tampered_resp.json()["error_code"] == "REGISTRY_ARTIFACT_HASH_MISMATCH"
    finally:
        with session_factory() as db:
            active_run = db.scalar(select(ModelRun).where(ModelRun.model_version == "2.0.0"))
            active_run.artifact_sha256 = orig_sha
            db.commit()

    # 5. Fail-closed verification when NO model_run is active (must NEVER auto-fallback to inactive v1.0.0!)
    with session_factory() as db:
        active_run = db.scalar(select(ModelRun).where(ModelRun.model_version == "2.0.0"))
        active_run.is_active_runtime = False
        db.commit()

    try:
        no_active_resp = client.post("/api/v1/ml/predictions", json=pred_payload, headers=analyst)
        assert no_active_resp.status_code == 503
        assert no_active_resp.json()["error_code"] == "NO_ACTIVE_MODEL_IN_REGISTRY"
    finally:
        with session_factory() as db:
            active_run = db.scalar(select(ModelRun).where(ModelRun.model_version == "2.0.0"))
            active_run.is_active_runtime = True
            db.commit()


@pytest.mark.destructive_pg_fixture
def test_m5_d_scenario_reliability_extrapolation_and_sparse_history(pg_m5_env):
    """Supplement D: Separate actual vs simulated vs ML, flag extrapolation & <12 sparse obs, never fabricate CIs."""
    client: TestClient = pg_m5_env["client"]
    analyst = pg_m5_env["tokens"]["analyst"]
    session_factory = pg_m5_env["session_factory"]

    # 1. In-range scenario on Baseline alias /api/v1/decision-support/what-if
    in_range_payload = {
        "scenario_name": "In-Range BOFU Dynamic High",
        "funnel": "BOFU",
        "retargeting": "Dynamic",
        "audience": "Custom",
        "creative": "High",
        "spend": 250.0,
    }
    resp = client.post("/api/v1/decision-support/what-if", json=in_range_payload, headers=analyst)
    assert resp.status_code == 200, resp.text
    res = resp.json()
    assert res["readiness_status"] == "READY"
    assert res["historical_observed_baseline"]["data_nature"] == "ACTUAL_HISTORICAL"
    assert res["historical_observed_baseline"]["observations_count"] == 52
    assert res["simulated_reference_math"]["data_nature"] == "SIMULATED_FORMULA_MATH"
    assert res["ml_prediction"]["data_nature"] == "ESTIMATED_ML"
    assert res["ml_prediction"]["model_version"] == "2.0.0"

    rel = res["scenario_reliability"]
    assert rel["historical_observations_count"] == 52
    assert rel["has_sufficient_historical_data"] is True
    assert rel["is_within_global_spend_range"] is True
    assert rel["is_extrapolation"] is False
    assert rel["uncertainty_interval_provided"] is False

    # 2. Out-of-range extrapolation scenario (spend = $900 >> $446.18)
    out_range_payload = {**in_range_payload, "scenario_name": "Extrapolated Spend", "spend": 900.0}
    out_resp = client.post("/api/v1/what-if/scenarios", json=out_range_payload, headers=analyst)
    assert out_resp.status_code == 200
    out_res = out_resp.json()
    assert out_res["readiness_status"] == "OUT_OF_HISTORICAL_RANGE"
    assert out_res["scenario_reliability"]["is_extrapolation"] is True
    assert out_res["scenario_reliability"]["extrapolation_level"] == "GLOBAL"
    assert out_res["decision_engine"]["status"] == "CAUTION"
    assert len(out_res["warnings"]) > 0

    # 3. Sparse-history scenario (< 12 observations) warning verification
    # Temporarily trim one campaign's weekly metrics in mip_platform_test to 5 rows, test, then restore!
    with session_factory() as db:
        camp_sparse = db.scalar(
            select(Campaign).where(
                Campaign.funnel == "TOFU",
                Campaign.retargeting == "Standard",
                Campaign.audience == "Lookalike_5%",
                Campaign.creative == "Low",
            )
        )
        assert camp_sparse is not None
        all_metrics = db.scalars(
            select(CampaignWeeklyMetric)
            .where(CampaignWeeklyMetric.campaign_id_ref == camp_sparse.id)
            .order_by(CampaignWeeklyMetric.record_date)
        ).all()
        backup_rows = [
            {
                "campaign_id_ref": m.campaign_id_ref,
                "record_date": m.record_date,
                "audience_size": m.audience_size,
                "ctr": m.ctr,
                "conversions": m.conversions,
                "roas": m.roas,
                "spend": m.spend,
                "derived_revenue": m.derived_revenue,
            }
            for m in all_metrics[5:]
        ]
        drop_ids = [m.id for m in all_metrics[5:]]
        db.execute(delete(CampaignWeeklyMetric).where(CampaignWeeklyMetric.id.in_(drop_ids)))
        db.commit()

    try:
        sparse_resp = client.post(
            "/api/v1/decision-support/what-if",
            json={
                "scenario_name": "Sparse History Check",
                "funnel": "TOFU",
                "retargeting": "Standard",
                "audience": "Lookalike_5%",
                "creative": "Low",
                "spend": 220.0,
            },
            headers=analyst,
        )
        assert sparse_resp.status_code == 200, sparse_resp.text
        sparse_res = sparse_resp.json()
        assert sparse_res["scenario_reliability"]["historical_observations_count"] == 5
        assert sparse_res["scenario_reliability"]["has_sufficient_historical_data"] is False
        assert any("INSUFFICIENT_HISTORICAL_DATA" in w for w in sparse_res["warnings"])
        rule_ids = [r["rule_id"] for r in sparse_res["decision_engine"]["matched_rules"]]
        assert "DEC-R-001" in rule_ids
    finally:
        with session_factory() as db:
            db.add_all([CampaignWeeklyMetric(**row) for row in backup_rows])
            db.commit()

    # 4. Baseline aliases: compare, evaluate, explain
    cmp_resp = client.post(
        "/api/v1/decision-support/what-if/compare",
        json={"scenarios": [in_range_payload, out_range_payload]},
        headers=analyst,
    )
    assert cmp_resp.status_code == 200
    assert cmp_resp.json()["scenario_count"] == 2

    eval_resp = client.post(
        "/api/v1/decision-support/evaluate",
        json={
            "funnel": "BOFU",
            "retargeting": "Dynamic",
            "audience": "Custom",
            "creative": "High",
            "spend": 250.0,
            "predicted_roas": 3.1,
            "predicted_conversions": 1.8,
        },
        headers=analyst,
    )
    assert eval_resp.status_code == 200
    assert eval_resp.json()["data"]["status"] == "RECOMMEND"

    exp_resp = client.post(
        "/api/v1/decision-support/explain",
        json={"scenario_request": in_range_payload},
        headers=analyst,
    )
    assert exp_resp.status_code == 200
    assert exp_resp.json()["authoritative_decision_status"] == res["decision_engine"]["status"]


@pytest.mark.destructive_pg_fixture
def test_m5_e_recommendation_traceability_and_dynamic_eda_evidence(pg_m5_env):
    """Supplement E: Every recommendation includes ID, campaign configs, live KPI evidence, model version, data_scope, logic & non-causal warnings."""
    client: TestClient = pg_m5_env["client"]
    analyst = pg_m5_env["tokens"]["analyst"]

    eda = client.get("/api/v1/analytics/eda", headers=analyst).json()["data"]

    for path in ("/api/v1/recommendations", "/api/v1/decision-support/recommendations"):
        resp = client.get(path, headers=analyst)
        assert resp.status_code == 200, resp.text
        payload = resp.json()
        assert payload["total_recommendations"] == 4
        assert payload["active_model_version"] == "2.0.0"
        assert payload["data_scope"]["dataset_version"] == "v1.0.0"
        assert payload["data_scope"]["total_campaigns"] == 36
        assert payload["data_scope"]["total_observations"] == 1872

        recs = payload["recommendations"]
        for rec in recs:
            assert rec["recommendation_id"].startswith("REC-")
            assert isinstance(rec["related_campaign_configurations"], list)
            assert len(rec["related_campaign_configurations"]) > 0
            assert all(cid.startswith("CAMP_") for cid in rec["related_campaign_configurations"])
            assert isinstance(rec["supporting_evidence"], dict) and len(rec["supporting_evidence"]) > 0
            assert rec["data_scope"]["dataset_version"] == "v1.0.0"
            assert rec["data_scope"]["source_sha256"]
            assert rec["data_scope"]["period_start"] == "2024-08-04"
            assert rec["data_scope"]["period_end"] == "2025-07-27"
            assert isinstance(rec["logic_explanation"], str) and len(rec["logic_explanation"]) > 20
            assert isinstance(rec["limitations_and_warnings"], list) and len(rec["limitations_and_warnings"]) >= 1
            assert any("non-causal" in w.lower() or "nhân quả" in w.lower() for w in rec["limitations_and_warnings"])
            if rec["model_used"]:
                assert rec["model_version"] == "2.0.0"
            else:
                assert rec["model_version"] is None

        # Verify REC-003 values come dynamically from live PostgreSQL EDA (not stale constants)
        rec3 = next(r for r in recs if r["recommendation_id"] == "REC-003")
        assert rec3["supporting_evidence"]["within_campaign_spend_roas_correlation"] == (
            eda["correlations"]["spend_vs_roas_overall"]["within_campaign_mean_r"]
        )
        assert rec3["supporting_evidence"]["observed_weekly_spend_range_usd"] == [
            round(eda["distributions"]["spend"]["min"], 2),
            round(eda["distributions"]["spend"]["max"], 2),
        ]


@pytest.mark.live_pg
def test_m5_readonly_verification_on_m2_migrated_postgresql_db():
    """Supplement A & C: Strictly read-only audit of the real M2 migrated PostgreSQL 16.16 benchmark DB."""
    s = Settings()
    mig_url = s.mip_test_migration_database_url
    assert mig_url and "postgresql" in mig_url, "MIP_TEST_MIGRATION_DATABASE_URL must be configured"
    eng = create_engine(
        mig_url,
        connect_args={"options": "-c default_transaction_read_only=on -c timezone=UTC"},
    )
    try:
        with eng.connect() as conn:
            assert conn.scalar(text("SHOW transaction_read_only")) == "on"
            db_name, pg_ver = conn.execute(
                text("SELECT current_database(), current_setting('server_version')")
            ).one()
            assert db_name == "mip_platform_migration_test"
            assert str(pg_ver).startswith("16.")

        session_factory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        with session_factory() as db:
            dq = verify_active_dataset_quality(db)
            assert dq["status"] == "PASS", f"M2 DB data quality issues: {dq['issues']}"
            assert dq["database_metrics"]["campaign_count"] == 36
            assert dq["database_metrics"]["weekly_row_count"] == 1872
            assert dq["raw_csv_comparison"]["parity_verified"] is True

            reg = get_ml_registry_overview(db)
            assert reg["active_model_run"]["model_version"] == "2.0.0"
            assert reg["runtime_verification"]["status"] == "VERIFIED"
            assert any(r["model_version"] == "1.0.0" for r in reg["inactive_model_runs"])
    finally:
        eng.dispose()
