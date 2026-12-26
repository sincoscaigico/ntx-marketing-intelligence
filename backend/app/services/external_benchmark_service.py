"""Read-only loader and safe inference helpers for external cross-dataset benchmarks."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import joblib
import pandas as pd
from fastapi import HTTPException, status

REPO_ROOT = Path(__file__).resolve().parents[3]
EXTERNAL_ARTIFACT_DIR = REPO_ROOT / "backend" / "artifacts" / "ml" / "external"
KAG_META_PATH = EXTERNAL_ARTIFACT_DIR / "kag_benchmark_metadata.json"
KAG_BUNDLE_PATH = EXTERNAL_ARTIFACT_DIR / "kag_benchmark_bundle.joblib"
UCI_META_PATH = EXTERNAL_ARTIFACT_DIR / "lead_scoring_uci_metadata.json"

_CACHE: dict[str, tuple[float, Any]] = {}

VALID_KAG_CAMPAIGNS = ("916", "936", "1178")
VALID_KAG_AGES = ("30-34", "35-39", "40-44", "45-49")
VALID_KAG_GENDERS = ("F", "M")
# Validated training spent range from KAG_conversion_data.csv (0.0 - 639.95 USD)
KAG_SPENT_TRAIN_MAX = 639.95


def _load_json_cached(path: Path, missing_detail: str) -> dict[str, Any]:
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=missing_detail,
        )
    mtime = path.stat().st_mtime
    key = str(path)
    cached = _CACHE.get(key)
    if cached is not None and cached[0] == mtime:
        return copy.deepcopy(cached[1])
    data = json.loads(path.read_text(encoding="utf-8"))
    _CACHE[key] = (mtime, data)
    return copy.deepcopy(data)


def _load_kag_bundle_cached() -> dict[str, Any]:
    if not KAG_BUNDLE_PATH.is_file():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="External KAG Facebook Ads model bundle is not available.",
        )
    mtime = KAG_BUNDLE_PATH.stat().st_mtime
    key = str(KAG_BUNDLE_PATH)
    cached = _CACHE.get(key)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    bundle = joblib.load(KAG_BUNDLE_PATH)
    _CACHE[key] = (mtime, bundle)
    return bundle


def _get_kag_categories(bundle: dict[str, Any]) -> dict[str, list[str]]:
    pipe = bundle["models"]["total_conversion"]
    ohe = pipe.named_steps["prep"].named_transformers_["cat"]
    names = ["xyz_campaign_id", "age", "gender", "interest"]
    return {name: [str(v) for v in cats] for name, cats in zip(names, ohe.categories_)}


def get_kag_benchmark_report() -> dict[str, Any]:
    """Return verified KAG Facebook Ads (1,143 rows) KPIs, breakdowns, K-Means & ML comparison."""
    return _load_json_cached(
        KAG_META_PATH,
        "External KAG Facebook Ads benchmark metadata is not available.",
    )


def get_uci_lead_scoring_benchmark() -> dict[str, Any]:
    """Return standalone offline UCI Bank Marketing benchmark metrics (41,188 rows, duration excluded; independent of CRM heuristic rules)."""
    return _load_json_cached(
        UCI_META_PATH,
        "Standalone offline UCI Bank Marketing benchmark metadata is not available.",
    )


def get_kag_prediction_options() -> dict[str, Any]:
    """Return valid categorical options learned by the KAG model pipelines."""
    bundle = _load_kag_bundle_cached()
    cats = _get_kag_categories(bundle)
    interests_sorted = sorted(cats["interest"], key=lambda x: int(x) if x.isdigit() else 999999)
    return {
        "campaigns": [c for c in VALID_KAG_CAMPAIGNS if c in cats["xyz_campaign_id"]],
        "ages": [a for a in VALID_KAG_AGES if a in cats["age"]],
        "genders": [g for g in VALID_KAG_GENDERS if g in cats["gender"]],
        "interests": interests_sorted,
        "spent_min_usd": 1.0,
        "spent_max_usd": 640.0,
        "spent_median_usd": 12.37,
    }


def predict_kag_targeting(
    *,
    campaign_id: str,
    age: str,
    gender: str,
    interest: str,
    spent_usd: float,
) -> dict[str, Any]:
    """Predict Total/Approved Conversions for a KAG ad config and rank top 3 targeting segments."""
    bundle = _load_kag_bundle_cached()
    meta = get_kag_benchmark_report()
    cats = _get_kag_categories(bundle)

    camp_s = str(campaign_id).strip()
    age_s = str(age).strip()
    gender_s = str(gender).strip().upper()
    interest_s = str(interest).strip()

    if camp_s not in cats["xyz_campaign_id"]:
        raise HTTPException(status_code=422, detail=f"Invalid campaign_id: {camp_s}")
    if age_s not in cats["age"]:
        raise HTTPException(status_code=422, detail=f"Invalid age group: {age_s}")
    if gender_s not in cats["gender"]:
        raise HTTPException(status_code=422, detail=f"Invalid gender: {gender_s}")
    if interest_s not in cats["interest"]:
        raise HTTPException(status_code=422, detail=f"Invalid interest code: {interest_s}")

    total_pipe = bundle["models"]["total_conversion"]
    approved_pipe = bundle["models"]["approved_conversion"]

    ml_meta = meta["ml_benchmark"]
    tot_winner = ml_meta["total_conversion"]["selected_by_5fold_cv_rmse"]
    app_winner = ml_meta["approved_conversion"]["selected_by_5fold_cv_rmse"]
    tot_rmse = float(ml_meta["total_conversion"]["holdout_test20"][tot_winner]["rmse"])
    app_rmse = float(ml_meta["approved_conversion"]["holdout_test20"][app_winner]["rmse"])

    # Predict selected targeting configuration
    input_df = pd.DataFrame(
        [
            {
                "xyz_campaign_id": camp_s,
                "age": age_s,
                "gender": gender_s,
                "interest": interest_s,
                "Spent": float(spent_usd),
            }
        ]
    )
    tot_pred = max(0.0, float(total_pipe.predict(input_df)[0]))
    app_pred = max(0.0, float(approved_pipe.predict(input_df)[0]))
    app_pred = min(app_pred, tot_pred) if tot_pred > 0 else app_pred

    # Estimate funnel metrics using pooled KAG empirical ratios
    kpis = meta["kpis"]
    cpm = float(kpis["blended_cpm_usd"])
    cpc = float(kpis["blended_cpc_usd"])
    est_impressions = int(round((spent_usd / cpm) * 1000)) if cpm > 0 else 0
    est_clicks = int(round(spent_usd / cpc)) if cpc > 0 else 0
    est_cpa_enquiry = round(spent_usd / tot_pred, 2) if tot_pred >= 0.05 else None
    est_cpa_approved = round(spent_usd / app_pred, 2) if app_pred >= 0.05 else None

    # Vectorized scan across well-supported interests (from metadata top_interests, >=33 ads each)
    # to avoid recommending small-sample outliers while still allowing prediction on all 40 interests.
    top_interest_ads: dict[str, int] = {
        str(row["segment"]): int(row["ads"])
        for row in meta.get("breakdowns", {}).get("top_interests", [])
        if str(row["segment"]) in cats["interest"]
    }
    candidate_interests = list(top_interest_ads.keys()) or cats["interest"]

    grid_rows = [
        {
            "xyz_campaign_id": camp_s,
            "age": a,
            "gender": g,
            "interest": intr,
            "Spent": float(spent_usd),
        }
        for a in VALID_KAG_AGES
        if a in cats["age"]
        for g in VALID_KAG_GENDERS
        if g in cats["gender"]
        for intr in candidate_interests
    ]
    grid_df = pd.DataFrame(grid_rows)
    grid_tot = total_pipe.predict(grid_df)
    grid_app = approved_pipe.predict(grid_df)

    scored: list[dict[str, Any]] = []
    for i, row in enumerate(grid_rows):
        t_val = max(0.0, float(grid_tot[i]))
        a_val = max(0.0, min(float(grid_app[i]), t_val))
        scored.append(
            {
                "campaign_id": camp_s,
                "age": row["age"],
                "gender": row["gender"],
                "interest": row["interest"],
                "historical_interest_ads": top_interest_ads.get(row["interest"], 0),
                "predicted_total_conversion": round(t_val, 2),
                "predicted_approved_conversion": round(a_val, 2),
                "estimated_cpa_approved_usd": round(spent_usd / a_val, 2) if a_val >= 0.05 else None,
                "uplift_approved_vs_selected": round(a_val - app_pred, 2),
                "is_selected": (
                    row["age"] == age_s and row["gender"] == gender_s and row["interest"] == interest_s
                ),
            }
        )

    scored.sort(
        key=lambda item: (item["predicted_approved_conversion"], item["predicted_total_conversion"]),
        reverse=True,
    )
    top_recommendations = scored[:3]

    # Guardrail warnings (extrapolation + KAG observed CPA scaling risk)
    warnings: list[str] = []
    if spent_usd > KAG_SPENT_TRAIN_MAX:
        warnings.append(
            f"Ngân sách ${spent_usd:.2f} vượt biên dữ liệu huấn luyện (tối đa ${KAG_SPENT_TRAIN_MAX:.2f}); kết quả mang tính ngoại suy."
        )
    if camp_s == "1178":
        warnings.append(
            "Chiến dịch 1178 trong lịch sử có CPA đơn duyệt trung bình cao ($63.83) so với 936 ($15.81) và 916 ($6.24)."
        )
    if age_s == "45-49":
        warnings.append(
            "Nhóm tuổi 45-49 có chi phí trên mỗi đơn duyệt cao nhất lịch sử KAG ($99.76). Cân nhắc đối chiếu Top 3 tệp gợi ý."
        )

    return {
        "input": {
            "campaign_id": camp_s,
            "age": age_s,
            "gender": gender_s,
            "interest": interest_s,
            "spent_usd": round(float(spent_usd), 2),
        },
        "models_used": {
            "total_conversion": tot_winner,
            "approved_conversion": app_winner,
        },
        "prediction": {
            "total_conversion": round(tot_pred, 2),
            "total_conversion_interval": {
                "low": round(max(0.0, tot_pred - tot_rmse), 2),
                "high": round(tot_pred + tot_rmse, 2),
                "basis": f"±1 Holdout RMSE ({tot_rmse:.2f})",
            },
            "approved_conversion": round(app_pred, 2),
            "approved_conversion_interval": {
                "low": round(max(0.0, app_pred - app_rmse), 2),
                "high": round(app_pred + app_rmse, 2),
                "basis": f"±1 Holdout RMSE ({app_rmse:.2f})",
            },
            "estimated_cpa_enquiry_usd": est_cpa_enquiry,
            "estimated_cpa_approved_usd": est_cpa_approved,
        },
        "funnel_reference": {
            "estimated_impressions": est_impressions,
            "estimated_clicks": est_clicks,
            "blended_cpm_usd": cpm,
            "blended_cpc_usd": cpc,
            "enquiry_to_approved_rate_pct": float(kpis["enquiry_to_approved_rate_pct"]),
            "note": "Ước lượng phễu tham chiếu từ tỷ lệ gộp tập KAG Facebook Ads (không dùng làm đặc trưng dự báo).",
        },
        "top_recommendations": top_recommendations,
        "combinations_evaluated": len(grid_rows),
        "warnings": warnings,
        "reliability_status": (
            "EXTRAPOLATED_SPEND" if spent_usd > KAG_SPENT_TRAIN_MAX else "IN_DISTRIBUTION"
        ),
    }
