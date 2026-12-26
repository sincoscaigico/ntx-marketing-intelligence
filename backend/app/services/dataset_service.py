"""Dataset Management & Validated CSV Import Service.

Security & Data Integrity Guarantees:
- Reuses `data_pipeline_service.run_data_pipeline(persist_outputs=False)` strictly — never creates a
 second divergent ingestion pipeline and never modifies protected raw/processed files.
- Never accepts arbitrary filesystem paths or remote URLs; accepts only sanitized multipart `.csv`
 uploads staged inside an isolated temporary directory cleaned up immediately in `finally`.
- Enforces file size cap (`413`), extension/MIME/UTF-8/header/category/KPI validation (`422`),
 and SHA-256 duplicate detection (`409`).
- Never auto-trains or activates any ML model; active runtime model `v2.0.0` remains untouched.
- Never exposes absolute filesystem paths, SQL queries, or internal tracebacks in API responses.
"""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

import hashlib
from pathlib import Path
import re
import tempfile
from typing import Any, Optional

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import ensure_utc
from app.models.campaign import Campaign, DatasetImport, ModelRun
from app.models.campaign_weekly_metric import CampaignWeeklyMetric
from app.models.crm import User
from app.schemas.common import build_pagination_meta
from app.schemas.ml import ALLOWED_AUDIENCES, ALLOWED_CREATIVES, ALLOWED_FUNNELS, ALLOWED_RETARGETING
from app.services.audit_service import AUDIT_DATASET_IMPORTED, AuditService
from app.services.data_pipeline_service import REQUIRED_COLUMNS, run_data_pipeline

ALLOWED_CSV_MIME_TYPES: frozenset[str] = frozenset(
    {
        "",
        "text/csv",
        "application/csv",
        "text/plain",
        "application/vnd.ms-excel",
        "application/octet-stream",
    }
)
_VALID_DATASET_VERSION_RE = re.compile(r"^[A-Za-z0-9._-]{2,40}$")
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9._ -]{1,120}$")


def _safe_basename(raw_path_or_name: Optional[str]) -> str:
    """Return strictly the sanitized filename basename without any directory components."""
    if not raw_path_or_name:
        return "uploaded_dataset.csv"
    # Handle both POSIX and Windows separators regardless of OS
    normalized = str(raw_path_or_name).replace("\\", "/")
    return normalized.rsplit("/", 1)[-1] or "uploaded_dataset.csv"


def _format_iso_utc(dt: Any) -> Optional[str]:
    if dt is None:
        return None
    norm = ensure_utc(dt)
    return norm.isoformat() if norm is not None else None


def _serialize_dataset_import_item(di: DatasetImport) -> dict[str, Any]:
    return {
        "id": di.id,
        "dataset_version": di.dataset_version,
        "dataset_name": di.dataset_name,
        "source_filename": _safe_basename(di.source_file_path),
        "source_sha256": di.source_sha256,
        "status": "COMPLETED",
        "campaign_count": int(di.campaign_count),
        "weekly_row_count": int(di.weekly_row_count),
        "period_start": di.period_start,
        "period_end": di.period_end,
        "is_active": bool(di.is_active),
        "imported_by_user_id": di.imported_by_user_id,
        "imported_at": _format_iso_utc(di.imported_at),
    }


def _get_active_runtime_model_version(db: Session) -> Optional[str]:
    assert_owned_database(db)
    return db.scalar(
        select(ModelRun.model_version)
        .where(ModelRun.is_active_runtime.is_(True))
        .order_by(ModelRun.id.desc())
        .limit(1)
    )


def list_dataset_imports_paginated(
    db: Session,
    *,
    is_active: Optional[bool] = None,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    sort_by: Optional[str] = None,
    sort_order: str = "desc",
) -> dict[str, Any]:
    assert_owned_database(db)
    stmt = select(DatasetImport)
    if is_active is not None:
        stmt = stmt.where(DatasetImport.is_active.is_(is_active))
    if search and search.strip():
        pat = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            func.lower(DatasetImport.dataset_version).like(pat)
            | func.lower(DatasetImport.dataset_name).like(pat)
        )

    allowlist = {
        "id": DatasetImport.id,
        "imported_at": DatasetImport.imported_at,
        "dataset_version": DatasetImport.dataset_version,
        "weekly_row_count": DatasetImport.weekly_row_count,
        "campaign_count": DatasetImport.campaign_count,
    }
    key = (sort_by or "imported_at").strip().lower()
    if key not in allowlist:
        raise HTTPException(
            status_code=422,
            detail=f"sort_by='{key}' không hợp lệ. Chỉ chấp nhận: {sorted(allowlist.keys())}",
        )
    direction = (sort_order or "desc").strip().lower()
    if direction not in {"asc", "desc"}:
        raise HTTPException(status_code=422, detail="sort_order chỉ chấp nhận 'asc' hoặc 'desc'.")

    col = allowlist[key]
    stmt = stmt.order_by(col.asc(), DatasetImport.id.asc()) if direction == "asc" else stmt.order_by(col.desc(), DatasetImport.id.desc())

    total = int(db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0)
    pagination = build_pagination_meta(page=page, page_size=page_size, total=total)
    rows = list(db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()) if total > 0 else []
    items = [_serialize_dataset_import_item(r) for r in rows]
    return {
        "success": True,
        "data": items,
        "items": items,
        "pagination": pagination,
    }


def get_dataset_import_detail(db: Session, dataset_import_id: int) -> dict[str, Any]:
    assert_owned_database(db)
    di = db.scalar(select(DatasetImport).where(DatasetImport.id == dataset_import_id))
    if di is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy dataset_import_id={dataset_import_id}.",
        )

    related_campaigns = int(
        db.scalar(select(func.count(Campaign.id)).where(Campaign.dataset_import_id == di.id)) or 0
    )
    kpi_row = db.execute(
        select(
            func.coalesce(func.sum(CampaignWeeklyMetric.spend), 0.0),
            func.coalesce(func.sum(CampaignWeeklyMetric.conversions), 0),
            func.coalesce(func.sum(CampaignWeeklyMetric.spend * CampaignWeeklyMetric.roas), 0.0),
            func.avg(CampaignWeeklyMetric.ctr),
        )
        .join(Campaign, CampaignWeeklyMetric.campaign_id_ref == Campaign.id)
        .where(Campaign.dataset_import_id == di.id)
    ).one()

    total_spend = round(float(kpi_row[0] or 0.0), 2)
    total_conv = int(kpi_row[1] or 0)
    derived_rev = round(float(kpi_row[2] or 0.0), 2)
    avg_ctr = round(float(kpi_row[3]), 4) if kpi_row[3] is not None else None
    blended_roas = round(derived_rev / total_spend, 4) if total_spend > 0 else None
    blended_cpa = round(total_spend / total_conv, 2) if total_conv > 0 else None

    base = _serialize_dataset_import_item(di)
    base.update(
        {
            "related_campaigns_count": related_campaigns,
            "validation_status": "VALIDATED",
            "kpi_summary": {
                "total_spend": total_spend,
                "total_conversions": total_conv,
                "derived_revenue": derived_rev,
                "blended_roas": blended_roas,
                "blended_cpa": blended_cpa,
                "average_weekly_ctr": avg_ctr,
            },
            "active_runtime_model_version": _get_active_runtime_model_version(db),
        }
    )
    return {"success": True, "data": base}


async def import_campaign_dataset_csv(
    db: Session,
    *,
    upload_file: UploadFile,
    dataset_name: str,
    dataset_version: Optional[str],
    activate: bool,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    """Validate and import a campaign CSV dataset using `run_data_pipeline(persist_outputs=False)`.

    Never overwrites raw/processed CSV files, never activates on failure, never retrains ML models.
    """
    assert_owned_database(db)
    clean_name = (dataset_name or "").strip()
    if len(clean_name) < 2 or len(clean_name) > 120:
        raise HTTPException(status_code=422, detail="dataset_name phải có độ dài từ 2 đến 120 ký tự.")

    raw_filename = (upload_file.filename or "").strip()
    if not raw_filename:
        raise HTTPException(status_code=422, detail="Thiếu tên file CSV tải lên.")
    # Block path traversal characters strictly
    if ".." in raw_filename or "/" in raw_filename or "\\" in raw_filename:
        raise HTTPException(status_code=422, detail="Tên file không được chứa ký tự đường dẫn (path traversal).")
    if not raw_filename.lower().endswith(".csv"):
        raise HTTPException(status_code=422, detail="Chỉ chấp nhận tệp định dạng .csv.")
    if not _SAFE_FILENAME_RE.match(raw_filename):
        raise HTTPException(status_code=422, detail="Tên file chứa ký tự không hợp lệ.")

    content_type = (upload_file.content_type or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_CSV_MIME_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"MIME type '{content_type}' không hợp lệ cho tệp CSV.",
        )

    # Read bounded bytes to prevent OOM and enforce 413 Payload Too Large
    max_bytes = int(settings.mip_dataset_max_upload_bytes)
    raw_bytes = await upload_file.read(max_bytes + 1)
    if len(raw_bytes) == 0:
        raise HTTPException(status_code=422, detail="Tệp CSV tải lên bị rỗng.")
    if len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Kích thước tệp vượt quá giới hạn cho phép ({max_bytes} bytes).",
        )
    if b"\x00" in raw_bytes:
        raise HTTPException(status_code=422, detail="Tệp tải lên chứa dữ liệu nhị phân không phải CSV văn bản.")

    try:
        raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail="Tệp CSV phải sử dụng mã hóa UTF-8 hợp lệ.") from exc

    checksum = hashlib.sha256(raw_bytes).hexdigest()

    # Check duplicate checksum BEFORE heavy processing
    existing_by_hash = db.scalar(select(DatasetImport).where(DatasetImport.source_sha256 == checksum))
    if existing_by_hash is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Dataset trùng checksum SHA-256 đã tồn tại "
                f"(dataset_import_id={existing_by_hash.id}, dataset_version='{existing_by_hash.dataset_version}')."
            ),
        )

    resolved_version = (dataset_version or f"ds-v-{checksum[:12]}").strip()
    if not _VALID_DATASET_VERSION_RE.match(resolved_version):
        raise HTTPException(
            status_code=422,
            detail="dataset_version chỉ chấp nhận 2-40 ký tự ASCII chữ, số, '.', '_', '-'.",
        )
    if db.scalar(select(DatasetImport.id).where(DatasetImport.dataset_version == resolved_version)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"dataset_version '{resolved_version}' đã tồn tại trong hệ thống.",
        )

    # Stage inside isolated temporary directory and reuse canonical `run_data_pipeline`
    with tempfile.TemporaryDirectory(prefix="mip_ds_import_") as tmp_dir:
        tmp_csv = Path(tmp_dir) / "uploaded.csv"
        tmp_csv.write_bytes(raw_bytes)
        try:
            pipeline_res = run_data_pipeline(source_csv=tmp_csv, persist_outputs=False)
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=422, detail=f"Xác thực dữ liệu CSV thất bại: {exc}") from exc
        except Exception as exc:
            raise HTTPException(status_code=422, detail="Không thể phân tích cú pháp tệp CSV tải lên.") from exc

    df = pipeline_res["dataframe"]
    manifest = pipeline_res["manifest"]

    if len(df) == 0:
        raise HTTPException(status_code=422, detail="Tệp CSV không chứa bản ghi dữ liệu nào.")
    if len(df) > int(settings.mip_dataset_max_rows):
        raise HTTPException(
            status_code=422,
            detail=f"Số dòng ({len(df)}) vượt quá giới hạn cho phép ({settings.mip_dataset_max_rows}).",
        )

    # Validate canonical campaign category domains (prevents garbage categories from polluting analytics)
    invalid_funnels = sorted(set(df["Funnel"].unique()) - ALLOWED_FUNNELS)
    invalid_retargeting = sorted(set(df["Retargeting"].unique()) - ALLOWED_RETARGETING)
    invalid_audiences = sorted(set(df["Audience"].unique()) - ALLOWED_AUDIENCES)
    invalid_creatives = sorted(set(df["Creative"].unique()) - ALLOWED_CREATIVES)
    if invalid_funnels or invalid_retargeting or invalid_audiences or invalid_creatives:
        raise HTTPException(
            status_code=422,
            detail=(
                "Giá trị phân loại không hợp lệ: "
                f"Funnel={invalid_funnels}, Retargeting={invalid_retargeting}, "
                f"Audience={invalid_audiences}, Creative={invalid_creatives}"
            ),
        )

    # Persist atomically inside a single DB transaction (failure rolls back cleanly; active dataset preserved!)
    try:
        if activate:
            active_rows = db.scalars(
                select(DatasetImport).where(DatasetImport.is_active.is_(True)).with_for_update()
            ).all()
            for active_row in active_rows:
                active_row.is_active = False
            db.flush()

        period_start = df["Date_Parsed"].min().date()
        period_end = df["Date_Parsed"].max().date()

        new_import = DatasetImport(
            dataset_version=resolved_version,
            dataset_name=clean_name,
            source_file_path=f"uploads/{raw_filename}",
            source_sha256=checksum,
            campaign_count=int(manifest["campaign_configurations_count"]),
            weekly_row_count=int(manifest["row_count"]),
            period_start=period_start,
            period_end=period_end,
            is_active=bool(activate),
            imported_by_user_id=current_user.id,
        )
        db.add(new_import)
        db.flush()

        # Insert Campaigns scoped to `new_import.id` (relies on DB-04 non-unique ix_campaigns_campaign_id)
        camp_df = (
            df[["Campaign_ID", "Funnel", "Retargeting", "Audience", "Creative"]]
            .drop_duplicates(subset=["Campaign_ID"])
            .sort_values("Campaign_ID")
        )
        camp_id_map: dict[str, int] = {}
        for rec in camp_df.itertuples(index=False):
            camp_obj = Campaign(
                dataset_import_id=new_import.id,
                campaign_id=str(rec.Campaign_ID),
                funnel=str(rec.Funnel),
                retargeting=str(rec.Retargeting),
                audience=str(rec.Audience),
                creative=str(rec.Creative),
            )
            db.add(camp_obj)
            db.flush()
            camp_id_map[str(rec.Campaign_ID)] = camp_obj.id

        # Bulk insert weekly metrics
        metric_rows = [
            CampaignWeeklyMetric(
                campaign_id_ref=camp_id_map[str(rec.Campaign_ID)],
                record_date=rec.Date_Parsed.date(),
                audience_size=int(rec.Audience_Size),
                ctr=float(rec.CTR),
                conversions=int(rec.Conversions),
                roas=float(rec.ROAS),
                spend=float(rec.Spend),
                derived_revenue=float(rec.Derived_Revenue),
            )
            for rec in df.itertuples(index=False)
        ]
        db.add_all(metric_rows)

        AuditService.record_event(
            db,
            actor_user_id=current_user.id,
            actor_role=current_user.role_code,
            action=AUDIT_DATASET_IMPORTED,
            entity_type="DatasetImport",
            entity_id=str(new_import.id),
            new_value={
                "dataset_import_id": new_import.id,
                "dataset_version": new_import.dataset_version,
                "source_sha256": checksum,
                "campaign_count": new_import.campaign_count,
                "weekly_row_count": new_import.weekly_row_count,
                "is_active": new_import.is_active,
            },
            ip_address=ip_address,
            user_agent=user_agent,
        )
        db.commit()
        db.refresh(new_import)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Xung đột dữ liệu khi lưu dataset (phiên bản hoặc cấu hình chiến dịch bị trùng).",
        ) from exc
    except Exception:
        db.rollback()
        raise

    return {
        "success": True,
        "data": {
            "import_id": new_import.id,
            "dataset_version": new_import.dataset_version,
            "dataset_name": new_import.dataset_name,
            "status": "COMPLETED",
            "checksum": checksum,
            "rows_processed": int(new_import.weekly_row_count),
            "campaigns_imported": int(new_import.campaign_count),
            "validation_summary": {
                "pipeline_version": str(manifest["pipeline_version"]),
                "required_columns_verified": len(REQUIRED_COLUMNS),
                "campaign_configurations_count": int(manifest["campaign_configurations_count"]),
                "weeks_per_configuration_min": int(manifest["weeks_per_configuration"]),
                "duplicate_rows": int(manifest["duplicate_rows"]),
                "missing_values_total": int(manifest["missing_values_total"]),
                "period_start": str(manifest["period_start"]),
                "period_end": str(manifest["period_end"]),
            },
            "active_dataset_state": "ACTIVE" if new_import.is_active else "INACTIVE_STAGED",
            "active_runtime_model_version": _get_active_runtime_model_version(db),
            "created_at": _format_iso_utc(new_import.imported_at),
        },
    }
