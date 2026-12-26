"""Validate and idempotently load the source campaign CSV into SQLite."""

import argparse
import csv
import hashlib
import math
import sys
from datetime import date
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import Engine, create_engine, select  # noqa: E402
from sqlalchemy.engine import URL  # noqa: E402
from sqlalchemy.exc import SQLAlchemyError  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.db_ownership import assert_owned_database
from app.db.base import Base  # noqa: E402
from app.models import Campaign, CampaignWeeklyMetric, DatasetImport  # noqa: E402


SOURCE = PROJECT_ROOT / "data" / "raw" / "Coffeeshop_Personalization_Campaign_Data.csv"
PRIMARY_DATABASE = (BACKEND_DIR / "platform.db").resolve()
REQUIRED = (
    "Campaign_ID", "Date", "Funnel", "Retargeting", "Audience", "Creative",
    "Audience_Size", "CTR", "Conversions", "ROAS", "Spend",
)
CONFIG_COLUMNS = ("Funnel", "Retargeting", "Audience", "Creative")


BENCHMARK_CAMPAIGN_COUNT = 36
BENCHMARK_WEEKS_PER_CAMPAIGN = 52
BENCHMARK_TOTAL_ROWS = BENCHMARK_CAMPAIGN_COUNT * BENCHMARK_WEEKS_PER_CAMPAIGN


def read_and_validate(path: Path, *, enforce_benchmark_cardinality: bool = False):
    if not path.is_file():
        raise ValueError(f"Không tìm thấy CSV nguồn: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        missing_columns = sorted(set(REQUIRED) - set(reader.fieldnames or []))
        if missing_columns:
            raise ValueError(f"Thiếu cột bắt buộc: {', '.join(missing_columns)}")
        campaigns, metrics, seen = {}, [], set()
        for line, raw in enumerate(reader, start=2):
            row = {key: (raw.get(key) or "").strip() for key in REQUIRED}
            empty = [key for key, value in row.items() if not value]
            if empty:
                raise ValueError(f"Dòng {line}: thiếu dữ liệu ở cột {', '.join(empty)}")
            cid = row["Campaign_ID"]
            config = tuple(row[key] for key in CONFIG_COLUMNS)
            if cid in campaigns and campaigns[cid] != config:
                raise ValueError(f"Dòng {line}: cấu hình của {cid} không nhất quán giữa các tuần")
            campaigns[cid] = config
            try:
                record_date = date.fromisoformat(row["Date"])
                audience_size = int(row["Audience_Size"])
                conversions = int(row["Conversions"])
                ctr, roas, spend = (float(row[key]) for key in ("CTR", "ROAS", "Spend"))
            except (ValueError, TypeError) as exc:
                raise ValueError(f"Dòng {line}: sai kiểu hoặc định dạng ngày/số ({exc})") from exc
            if (
                audience_size < 0
                or conversions < 0
                or ctr < 0
                or ctr > 100
                or roas < 0
                or spend < 0
                or any(not math.isfinite(n) for n in (ctr, roas, spend))
            ):
                raise ValueError(f"Dòng {line}: chỉ số âm, vượt miền hợp lệ hoặc không hữu hạn")
            key = (cid, record_date)
            if key in seen:
                raise ValueError(f"Dòng {line}: bản ghi tuần trùng lặp {cid} / {record_date}")
            seen.add(key)
            metrics.append({
                "campaign_id": cid,
                "record_date": record_date,
                "audience_size": audience_size,
                "ctr": ctr,
                "conversions": conversions,
                "roas": roas,
                "spend": spend,
                "derived_revenue": spend * roas,
            })
    if not metrics:
        raise ValueError("CSV không có bản ghi dữ liệu")

    if enforce_benchmark_cardinality:
        if len(campaigns) != BENCHMARK_CAMPAIGN_COUNT:
            raise ValueError(
                f"Benchmark yêu cầu đúng {BENCHMARK_CAMPAIGN_COUNT} cấu hình chiến dịch, nhận được {len(campaigns)}"
            )
        if len(metrics) != BENCHMARK_TOTAL_ROWS:
            raise ValueError(
                f"Benchmark yêu cầu đúng {BENCHMARK_TOTAL_ROWS} bản ghi tuần, nhận được {len(metrics)}"
            )
        counts_by_campaign = {}
        for item in metrics:
            counts_by_campaign[item["campaign_id"]] = counts_by_campaign.get(item["campaign_id"], 0) + 1
        invalid_counts = {
            cid: count for cid, count in counts_by_campaign.items() if count != BENCHMARK_WEEKS_PER_CAMPAIGN
        }
        if invalid_counts:
            raise ValueError(
                f"Benchmark yêu cầu mỗi chiến dịch có đúng {BENCHMARK_WEEKS_PER_CAMPAIGN} tuần; sai lệch: {invalid_counts}"
            )
        unique_dates = sorted({item["record_date"] for item in metrics})
        if len(unique_dates) != BENCHMARK_WEEKS_PER_CAMPAIGN:
            raise ValueError(
                f"Benchmark yêu cầu đúng {BENCHMARK_WEEKS_PER_CAMPAIGN} mốc ngày tuần duy nhất, nhận được {len(unique_dates)}"
            )
        for idx in range(1, len(unique_dates)):
            delta_days = (unique_dates[idx] - unique_dates[idx - 1]).days
            if delta_days != 7:
                raise ValueError(
                    f"Phát hiện khoảng cách ngày không phải 7 ngày giữa {unique_dates[idx - 1]} và {unique_dates[idx]}"
                )

    return campaigns, metrics


def seed(
    path: Path = SOURCE,
    *,
    target_engine: Engine,
    enforce_benchmark_cardinality: bool = False,
) -> dict:
    assert_owned_database(target_engine, operational=True)
    campaigns, metrics = read_and_validate(
        path, enforce_benchmark_cardinality=enforce_benchmark_cardinality
    )
    unique_dates = sorted({item["record_date"] for item in metrics})
    expected_slots = len(campaigns) * len(unique_dates)
    missing_slots = max(0, expected_slots - len(metrics))

    Base.metadata.create_all(bind=target_engine)
    session_factory = sessionmaker(bind=target_engine, autoflush=False, autocommit=False)
    inserted_campaigns = inserted_metrics = 0
    db = session_factory()
    try:
        ds_import = db.scalar(select(DatasetImport).where(DatasetImport.is_active.is_(True)))
        if ds_import is None:
            src_sha = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ("0" * 64)
            ds_import = DatasetImport(
                dataset_version="v1.0.0",
                dataset_name="Campaign CSV Seed Import",
                source_file_path=str(path),
                source_sha256=src_sha,
                campaign_count=len(campaigns),
                weekly_row_count=len(metrics),
                period_start=unique_dates[0] if unique_dates else None,
                period_end=unique_dates[-1] if unique_dates else None,
                is_active=True,
            )
            db.add(ds_import)
            db.flush()

        db_campaigns = {c.campaign_id: c for c in db.scalars(select(Campaign)).all()}
        for cid, config in campaigns.items():
            if cid in db_campaigns:
                existing = db_campaigns[cid]
                actual = (existing.funnel, existing.retargeting, existing.audience, existing.creative)
                if actual != config:
                    raise ValueError(f"Cấu hình {cid} trong database khác CSV; dừng để tránh ghi đè")
            else:
                created = Campaign(
                    dataset_import_id=ds_import.id,
                    campaign_id=cid,
                    funnel=config[0],
                    retargeting=config[1],
                    audience=config[2],
                    creative=config[3],
                )
                db.add(created)
                db.flush()
                db_campaigns[cid] = created
                inserted_campaigns += 1
        for item in metrics:
            campaign = db_campaigns[item["campaign_id"]]
            existing = db.scalar(select(CampaignWeeklyMetric).where(
                CampaignWeeklyMetric.campaign_id_ref == campaign.id,
                CampaignWeeklyMetric.record_date == item["record_date"],
            ))
            values = {key: value for key, value in item.items() if key != "campaign_id"}
            if existing is None:
                db.add(CampaignWeeklyMetric(campaign_id_ref=campaign.id, **values))
                inserted_metrics += 1
            else:
                actual = (existing.audience_size, existing.ctr, existing.conversions, existing.roas, existing.spend, existing.derived_revenue)
                expected = tuple(values[key] for key in ("audience_size", "ctr", "conversions", "roas", "spend", "derived_revenue"))
                if actual != expected:
                    raise ValueError(f"Dữ liệu {item['campaign_id']} / {item['record_date']} trong database khác CSV")
        db.commit()
        total_campaigns = db.query(Campaign).count()
        total_metrics = db.query(CampaignWeeklyMetric).count()
        return {
            "campaigns_in_source": len(campaigns),
            "weekly_rows_in_source": len(metrics),
            "campaigns_inserted": inserted_campaigns,
            "weekly_rows_inserted": inserted_metrics,
            "campaigns_total": total_campaigns,
            "weekly_rows_total": total_metrics,
            "duplicate_source_rows": 0,
            "unique_dates_in_source": len(unique_dates),
            "period_start": unique_dates[0].isoformat() if unique_dates else None,
            "period_end": unique_dates[-1].isoformat() if unique_dates else None,
            "missing_campaign_week_slots": missing_slots,
        }
    except (SQLAlchemyError, ValueError):
        db.rollback()
        raise
    finally:
        db.close()


def _database_target(path_text: str, confirm_primary: bool) -> Path | None:
    if path_text == ":memory:":
        return None
    target = Path(path_text).expanduser().resolve()
    if target == PRIMARY_DATABASE and not confirm_primary:
        raise ValueError(
            f"Refusing to seed the primary database ({PRIMARY_DATABASE}) without "
            "--confirm-primary-database."
        )
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=SOURCE, help="Đường dẫn CSV nguồn (mặc định data/raw/...)")
    parser.add_argument("--database", required=True, help="Explicit SQLite database path, or :memory:")
    parser.add_argument(
        "--confirm-primary-database",
        action="store_true",
        help="Required when --database resolves to backend/platform.db.",
    )
    parser.add_argument(
        "--strict-benchmark",
        action="store_true",
        help="Enforce canonical 36 campaigns × 52 weeks (1,872 rows) benchmark cardinality.",
    )
    args = parser.parse_args(argv)
    try:
        database_path = _database_target(args.database, args.confirm_primary_database)
        database_url = URL.create("sqlite", database=str(database_path))
        database_engine = create_engine(database_url)
        try:
            result = seed(
                args.csv.resolve(),
                target_engine=database_engine,
                enforce_benchmark_cardinality=args.strict_benchmark,
            )
        finally:
            database_engine.dispose()
        print("Seed thành công:")
        for label, value in result.items():
            print(f"  {label}: {value}")
    except (ValueError, SQLAlchemyError) as exc:
        print(f"Seed thất bại: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
