"""Offline training script for external KAG Facebook Ads and UCI Bank Marketing benchmarks."""

from __future__ import annotations

import hashlib
import json
import pathlib
from datetime import datetime, timezone
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import (
    GradientBoostingRegressor,
    HistGradientBoostingClassifier,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.linear_model import LogisticRegression, PoissonRegressor, Ridge
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    davies_bouldin_score,
    mean_absolute_error,
    mean_squared_error,
    r2_score,
    roc_auc_score,
    silhouette_score,
)
from sklearn.model_selection import KFold, StratifiedKFold, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
EXTERNAL_DATA_DIR = REPO_ROOT / "data" / "raw" / "external"
EXTERNAL_ARTIFACT_DIR = REPO_ROOT / "backend" / "artifacts" / "ml" / "external"
KAG_CSV = EXTERNAL_DATA_DIR / "KAG_conversion_data.csv"
UCI_CSV = EXTERNAL_DATA_DIR / "bank_additional_full.csv"


def _sha256_file(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def _reg_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    y_pred = np.clip(np.asarray(y_pred, dtype=float), 0.0, None)
    y_true = np.asarray(y_true, dtype=float)
    mae = float(mean_absolute_error(y_true, y_pred))
    mse = float(mean_squared_error(y_true, y_pred))
    rmse = float(np.sqrt(mse))
    r2 = float(r2_score(y_true, y_pred))
    denom = float(np.sum(np.abs(y_true)))
    wape = float(np.sum(np.abs(y_true - y_pred)) / denom * 100.0) if denom > 0 else 0.0
    return {
        "mae": round(mae, 4),
        "rmse": round(rmse, 4),
        "r2": round(r2, 4),
        "wape_pct": round(wape, 2),
    }


def _cls_metrics(y_true: np.ndarray, y_prob: np.ndarray) -> dict[str, float]:
    y_true = np.asarray(y_true, dtype=int)
    y_prob = np.clip(np.asarray(y_prob, dtype=float), 0.0, 1.0)
    roc = float(roc_auc_score(y_true, y_prob))
    pr = float(average_precision_score(y_true, y_prob))
    brier = float(brier_score_loss(y_true, y_prob))
    base_rate = float(np.mean(y_true))
    order = np.argsort(-y_prob)
    n10 = max(1, int(len(y_true) * 0.10))
    n20 = max(1, int(len(y_true) * 0.20))
    top10_rate = float(np.mean(y_true[order[:n10]]))
    top20_capture = float(np.sum(y_true[order[:n20]]) / max(1, int(np.sum(y_true))))
    lift10 = top10_rate / base_rate if base_rate > 0 else 0.0
    return {
        "roc_auc": round(roc, 4),
        "pr_auc": round(pr, 4),
        "brier_score": round(brier, 4),
        "base_positive_rate_pct": round(base_rate * 100.0, 2),
        "top_10pct_conversion_rate_pct": round(top10_rate * 100.0, 2),
        "lift_at_10pct": round(lift10, 2),
        "top_20pct_lead_capture_pct": round(top20_capture * 100.0, 2),
    }


def train_kag_benchmark() -> dict[str, Any]:
    df = pd.read_csv(KAG_CSV)
    df["xyz_campaign_id"] = df["xyz_campaign_id"].astype(str)
    df["interest"] = df["interest"].astype(str)

    tot_imp = int(df["Impressions"].sum())
    tot_clk = int(df["Clicks"].sum())
    tot_spend = float(df["Spent"].sum())
    tot_enq = int(df["Total_Conversion"].sum())
    tot_app = int(df["Approved_Conversion"].sum())

    kpis = {
        "row_count": int(len(df)),
        "unique_campaigns": int(df["xyz_campaign_id"].nunique()),
        "unique_ad_sets": int(df["fb_campaign_id"].nunique()),
        "unique_interests": int(df["interest"].nunique()),
        "total_impressions": tot_imp,
        "total_clicks": tot_clk,
        "total_spent_usd": round(tot_spend, 2),
        "total_conversions_enquiries": tot_enq,
        "approved_conversions_sales": tot_app,
        "weighted_ctr_pct": round((tot_clk / tot_imp) * 100.0, 4) if tot_imp > 0 else 0.0,
        "click_to_enquiry_cvr_pct": round((tot_enq / tot_clk) * 100.0, 2) if tot_clk > 0 else 0.0,
        "enquiry_to_approved_rate_pct": round((tot_app / tot_enq) * 100.0, 2) if tot_enq > 0 else 0.0,
        "blended_cpc_usd": round(tot_spend / tot_clk, 4) if tot_clk > 0 else 0.0,
        "blended_cpm_usd": round((tot_spend / tot_imp) * 1000.0, 4) if tot_imp > 0 else 0.0,
        "blended_cpa_enquiry_usd": round(tot_spend / tot_enq, 2) if tot_enq > 0 else 0.0,
        "blended_cpa_approved_usd": round(tot_spend / tot_app, 2) if tot_app > 0 else 0.0,
    }

    def _agg_breakdown(group_col: str, top_n: int | None = None) -> list[dict[str, Any]]:
        g = (
            df.groupby(group_col, as_index=False)
            .agg(
                ads=("ad_id", "count"),
                impressions=("Impressions", "sum"),
                clicks=("Clicks", "sum"),
                spent=("Spent", "sum"),
                total_conv=("Total_Conversion", "sum"),
                approved_conv=("Approved_Conversion", "sum"),
            )
            .sort_values("spent", ascending=False)
        )
        if top_n is not None:
            g = g.head(top_n)
        rows = []
        for _, r in g.iterrows():
            imp = int(r["impressions"])
            clk = int(r["clicks"])
            sp = float(r["spent"])
            tc = int(r["total_conv"])
            ac = int(r["approved_conv"])
            rows.append(
                {
                    "segment": str(r[group_col]),
                    "ads": int(r["ads"]),
                    "impressions": imp,
                    "clicks": clk,
                    "spent_usd": round(sp, 2),
                    "total_conversions": tc,
                    "approved_conversions": ac,
                    "weighted_ctr_pct": round((clk / imp) * 100.0, 4) if imp > 0 else 0.0,
                    "cvr_pct": round((tc / clk) * 100.0, 2) if clk > 0 else 0.0,
                    "approval_rate_pct": round((ac / tc) * 100.0, 2) if tc > 0 else 0.0,
                    "cpc_usd": round(sp / clk, 3) if clk > 0 else None,
                    "cpa_approved_usd": round(sp / ac, 2) if ac > 0 else None,
                }
            )
        return rows

    # K-Means on (xyz_campaign_id, age, gender) segments (24 segments)
    seg = (
        df.groupby(["xyz_campaign_id", "age", "gender"], as_index=False)
        .agg(
            impressions=("Impressions", "sum"),
            clicks=("Clicks", "sum"),
            spent=("Spent", "sum"),
            total_conv=("Total_Conversion", "sum"),
            approved_conv=("Approved_Conversion", "sum"),
        )
    )
    seg["ctr"] = np.where(seg["impressions"] > 0, seg["clicks"] / seg["impressions"] * 100.0, 0.0)
    seg["cvr"] = np.where(seg["clicks"] > 0, seg["total_conv"] / seg["clicks"] * 100.0, 0.0)
    seg["approval_rate"] = np.where(seg["total_conv"] > 0, seg["approved_conv"] / seg["total_conv"] * 100.0, 0.0)
    X_km = StandardScaler().fit_transform(
        seg[["spent", "ctr", "cvr", "approval_rate", "approved_conv"]].to_numpy(dtype=float)
    )
    km_scores = []
    for k in range(2, 6):
        km = KMeans(n_clusters=k, random_state=42, n_init=10)
        lbls = km.fit_predict(X_km)
        km_scores.append(
            {
                "k": k,
                "silhouette": round(float(silhouette_score(X_km, lbls)), 4),
                "davies_bouldin": round(float(davies_bouldin_score(X_km, lbls)), 4),
                "inertia": round(float(km.inertia_), 2),
            }
        )

    # Leakage-free ML comparison: pre-delivery/plan features ONLY (exclude Impressions & Clicks)
    cat_cols = ["xyz_campaign_id", "age", "gender", "interest"]
    num_cols = ["Spent"]
    feats = cat_cols + num_cols

    def _make_prep() -> ColumnTransformer:
        return ColumnTransformer(
            [
                ("cat", OneHotEncoder(drop="first", handle_unknown="ignore"), cat_cols),
                ("num", StandardScaler(), num_cols),
            ]
        )

    def _make_candidates(include_poisson: bool = True) -> dict[str, Pipeline]:
        cands: dict[str, Pipeline] = {
            "ridge_alpha_1": Pipeline([("prep", _make_prep()), ("model", Ridge(alpha=1.0))]),
            "ridge_alpha_10": Pipeline([("prep", _make_prep()), ("model", Ridge(alpha=10.0))]),
            "random_forest": Pipeline(
                [("prep", _make_prep()), ("model", RandomForestRegressor(n_estimators=120, max_depth=6, random_state=42))]
            ),
            "gradient_boosting": Pipeline(
                [
                    ("prep", _make_prep()),
                    ("model", GradientBoostingRegressor(n_estimators=80, max_depth=3, learning_rate=0.05, random_state=42)),
                ]
            ),
        }
        if include_poisson:
            cands["poisson_alpha_0_1"] = Pipeline(
                [("prep", _make_prep()), ("model", PoissonRegressor(alpha=0.1, max_iter=500))]
            )
        return cands

    X = df[feats]
    idx_all = np.arange(len(df))
    tr_idx, te_idx = train_test_split(idx_all, test_size=0.20, random_state=42, stratify=df["xyz_campaign_id"])
    X_tr, X_te = X.iloc[tr_idx], X.iloc[te_idx]

    ml_results: dict[str, Any] = {}
    fitted_best: dict[str, Pipeline] = {}
    kf5 = KFold(n_splits=5, shuffle=True, random_state=42)

    for tgt_key, tgt_col in [
        ("total_conversion", "Total_Conversion"),
        ("approved_conversion", "Approved_Conversion"),
    ]:
        y = df[tgt_col].to_numpy(dtype=float)
        y_tr, y_te = y[tr_idx], y[te_idx]

        cv_eval: dict[str, dict[str, float]] = {}
        ho_eval: dict[str, dict[str, float]] = {}

        # Global mean baseline
        oof_base = np.zeros(len(y_tr), dtype=float)
        for f_tr, f_va in kf5.split(X_tr):
            oof_base[f_va] = float(np.mean(y_tr[f_tr]))
        cv_eval["baseline_global_mean"] = _reg_metrics(y_tr, oof_base)
        ho_eval["baseline_global_mean"] = _reg_metrics(y_te, np.full_like(y_te, float(np.mean(y_tr))))

        best_name = "ridge_alpha_1"
        best_cv_rmse = float("inf")
        for name in _make_candidates().keys():
            oof = np.zeros(len(y_tr), dtype=float)
            for f_tr, f_va in kf5.split(X_tr):
                p_fold = _make_candidates()[name]
                p_fold.fit(X_tr.iloc[f_tr], y_tr[f_tr])
                oof[f_va] = np.clip(p_fold.predict(X_tr.iloc[f_va]), 0.0, None)
            cv_m = _reg_metrics(y_tr, oof)
            cv_eval[name] = cv_m

            p_full = _make_candidates()[name]
            p_full.fit(X_tr, y_tr)
            preds_te = np.clip(p_full.predict(X_te), 0.0, None)
            ho_eval[name] = _reg_metrics(y_te, preds_te)

            if cv_m["rmse"] < best_cv_rmse:
                best_cv_rmse = cv_m["rmse"]
                best_name = name

        # Refit winner on full dataset for runtime inference / demo exploration
        winner_pipe = _make_candidates()[best_name]
        winner_pipe.fit(X, y)
        fitted_best[tgt_key] = winner_pipe

        ml_results[tgt_key] = {
            "target_column": tgt_col,
            "selected_by_5fold_cv_rmse": best_name,
            "cv_5fold_train80": cv_eval,
            "holdout_test20": ho_eval,
        }

    meta = {
        "benchmark_id": "kag_facebook_ads_v1",
        "dataset_name": "Sales Conversion Optimization (KAG Facebook Ads)",
        "source_file": "data/raw/external/KAG_conversion_data.csv",
        "source_sha256": _sha256_file(KAG_CSV),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "anti_leakage_policy": "Impressions and Clicks strictly excluded from pre-delivery prediction features (only campaign_id, age, gender, interest, Spent).",
        "kpis": kpis,
        "breakdowns": {
            "by_campaign": _agg_breakdown("xyz_campaign_id"),
            "by_age": _agg_breakdown("age"),
            "by_gender": _agg_breakdown("gender"),
            "top_interests": _agg_breakdown("interest", top_n=10),
        },
        "kmeans_segments_24": km_scores,
        "ml_benchmark": ml_results,
    }

    EXTERNAL_ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump({"models": fitted_best, "metadata": meta}, EXTERNAL_ARTIFACT_DIR / "kag_benchmark_bundle.joblib")
    (EXTERNAL_ARTIFACT_DIR / "kag_benchmark_metadata.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return meta


def train_uci_lead_scoring() -> dict[str, Any]:
    df = pd.read_csv(UCI_CSV, sep=";")
    y = (df["y"].astype(str).str.lower() == "yes").astype(int).to_numpy()

    # STRICT ANTI-LEAKAGE: Drop `duration` before any split (per Moro et al., 2014)
    dropped_leakage_cols = ["duration", "y"]
    feature_cols = [c for c in df.columns if c not in dropped_leakage_cols]
    cat_cols = [c for c in feature_cols if not pd.api.types.is_numeric_dtype(df[c])]
    num_cols = [c for c in feature_cols if c not in cat_cols]

    X = df[feature_cols].copy()

    def _make_prep(dense: bool = False) -> ColumnTransformer:
        ohe = OneHotEncoder(handle_unknown="ignore", sparse_output=not dense)
        return ColumnTransformer([("cat", ohe, cat_cols), ("num", StandardScaler(), num_cols)])

    def _make_models() -> dict[str, Pipeline]:
        return {
            "logistic_regression_balanced": Pipeline(
                [
                    ("prep", _make_prep(dense=False)),
                    ("model", LogisticRegression(max_iter=1000, class_weight="balanced", random_state=42)),
                ]
            ),
            "random_forest_balanced": Pipeline(
                [
                    ("prep", _make_prep(dense=False)),
                    (
                        "model",
                        RandomForestClassifier(
                            n_estimators=120, max_depth=8, min_samples_leaf=20, class_weight="balanced", random_state=42, n_jobs=1
                        ),
                    ),
                ]
            ),
            "hist_gradient_boosting": Pipeline(
                [
                    ("prep", _make_prep(dense=True)),
                    (
                        "model",
                        HistGradientBoostingClassifier(
                            max_depth=5, learning_rate=0.05, max_iter=120, random_state=42
                        ),
                    ),
                ]
            ),
        }

    # Evaluation 1: Stratified 80/20 split (standard cross-sectional benchmark)
    X_tr_s, X_te_s, y_tr_s, y_te_s = train_test_split(X, y, test_size=0.20, random_state=42, stratify=y)
    strat_eval: dict[str, dict[str, float]] = {}
    for name, pipe in _make_models().items():
        pipe.fit(X_tr_s, y_tr_s)
        probs = pipe.predict_proba(X_te_s)[:, 1]
        strat_eval[name] = _cls_metrics(y_te_s, probs)

    # Evaluation 2: Chronological Temporal 80/20 split (ordered May 2008 -> Nov 2010)
    cut = int(len(df) * 0.80)
    X_tr_t, X_te_t = X.iloc[:cut], X.iloc[cut:]
    y_tr_t, y_te_t = y[:cut], y[cut:]
    temp_eval: dict[str, dict[str, float]] = {}
    for name, pipe in _make_models().items():
        pipe.fit(X_tr_t, y_tr_t)
        probs = pipe.predict_proba(X_te_t)[:, 1]
        temp_eval[name] = _cls_metrics(y_te_t, probs)

    # Fit interpretable Logistic Regression on full data for transparent CRM scoring reference
    lr_full = _make_models()["logistic_regression_balanced"]
    lr_full.fit(X, y)
    feat_names = [str(f) for f in lr_full.named_steps["prep"].get_feature_names_out()]
    coefs = lr_full.named_steps["model"].coef_.ravel()
    top_pos = sorted(
        [{"feature": fn, "coef": round(float(c), 4)} for fn, c in zip(feat_names, coefs)],
        key=lambda x: x["coef"],
        reverse=True,
    )[:8]
    top_neg = sorted(
        [{"feature": fn, "coef": round(float(c), 4)} for fn, c in zip(feat_names, coefs)],
        key=lambda x: x["coef"],
    )[:8]

    # Empirical conversion rates by key CRM-mappable signals from UCI
    emp_signals = {
        "by_poutcome": {
            str(k): round(float(v) * 100.0, 2)
            for k, v in df.assign(target=y).groupby("poutcome")["target"].mean().items()
        },
        "by_contact": {
            str(k): round(float(v) * 100.0, 2)
            for k, v in df.assign(target=y).groupby("contact")["target"].mean().items()
        },
        "by_campaign_touches_bucket": {
            "1_touch": round(float(y[df["campaign"] == 1].mean()) * 100.0, 2),
            "2_to_3_touches": round(float(y[df["campaign"].between(2, 3)].mean()) * 100.0, 2),
            "4_to_6_touches": round(float(y[df["campaign"].between(4, 6)].mean()) * 100.0, 2),
            "7_plus_touches": round(float(y[df["campaign"] >= 7].mean()) * 100.0, 2),
        },
    }

    meta = {
        "benchmark_id": "uci_bank_marketing_lead_scoring_v1",
        "dataset_name": "UCI Bank Marketing (bank-additional-full, Moro et al. 2014)",
        "source_file": "data/raw/external/bank_additional_full.csv",
        "source_sha256": _sha256_file(UCI_CSV),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "row_count": int(len(df)),
        "positive_count": int(np.sum(y)),
        "positive_rate_pct": round(float(np.mean(y)) * 100.0, 2),
        "dropped_leakage_columns": ["duration"],
        "features_used_count": len(feature_cols),
        "stratified_80_20_evaluation": strat_eval,
        "chronological_temporal_80_20_evaluation": temp_eval,
        "empirical_crm_transfer_signals": emp_signals,
        "top_positive_lr_coefficients": top_pos,
        "top_negative_lr_coefficients": top_neg,
    }

    EXTERNAL_ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": lr_full, "metadata": meta}, EXTERNAL_ARTIFACT_DIR / "lead_scoring_uci_bundle.joblib")
    (EXTERNAL_ARTIFACT_DIR / "lead_scoring_uci_metadata.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return meta


def main() -> None:
    kag_meta = train_kag_benchmark()
    uci_meta = train_uci_lead_scoring()
    print("=== KAG KPIs ===")
    print(json.dumps(kag_meta["kpis"], indent=2))
    print("=== KAG ML Holdout (Approved Conversion) ===")
    print(json.dumps(kag_meta["ml_benchmark"]["approved_conversion"]["holdout_test20"], indent=2))
    print("=== KAG ML Holdout (Total Conversion) ===")
    print(json.dumps(kag_meta["ml_benchmark"]["total_conversion"]["holdout_test20"], indent=2))
    print("=== UCI Lead Scoring (Stratified 80/20) ===")
    print(json.dumps(uci_meta["stratified_80_20_evaluation"], indent=2))
    print("=== UCI Lead Scoring (Chronological Temporal 80/20) ===")
    print(json.dumps(uci_meta["chronological_temporal_80_20_evaluation"], indent=2))
    print("=== UCI Empirical CRM Transfer Signals ===")
    print(json.dumps(uci_meta["empirical_crm_transfer_signals"], indent=2))


if __name__ == "__main__":
    main()
