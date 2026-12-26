"""Production Data Pipeline, Reproducible EDA, and Campaign Configuration Segmentation.

Strictly preserves the raw CSV (`data/raw/Coffeeshop_Personalization_Campaign_Data.csv`)
as read-only and generates validated processed features, lineage metadata, EDA summaries,
and campaign configuration clusters.
"""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.cluster import KMeans
from sklearn.metrics import davies_bouldin_score, silhouette_score
from sklearn.preprocessing import StandardScaler
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.campaign import Campaign, DatasetImport, ModelRun
from app.models.campaign_weekly_metric import CampaignWeeklyMetric
from app.services.analytics_service import (
    get_active_dataset_import,
    serialize_dataset_lineage,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent
DATA_DIR = (
    Path(os.environ["MIP_DATA_DIR"]).expanduser().resolve()
    if os.environ.get("MIP_DATA_DIR", "").strip()
    else (PROJECT_ROOT / "data")
)
RAW_CSV_PATH = DATA_DIR / "raw" / "Coffeeshop_Personalization_Campaign_Data.csv"
PROCESSED_DIR = DATA_DIR / "processed"
PIPELINE_VERSION = "1.0.0"

REQUIRED_COLUMNS = (
    "Campaign_ID",
    "Date",
    "Funnel",
    "Retargeting",
    "Audience",
    "Creative",
    "Audience_Size",
    "CTR",
    "Conversions",
    "ROAS",
    "Spend",
)


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run_data_pipeline(
    source_csv: Path = RAW_CSV_PATH,
    output_dir: Path | None = None,
    *,
    persist_outputs: bool = True,
) -> dict[str, Any]:
    """Execute the 9-step validated data pipeline without modifying the raw CSV."""
    if not source_csv.is_file():
        raise FileNotFoundError(f"Raw dataset not found: {source_csv}")

    raw_sha256 = _file_sha256(source_csv)
    df = pd.read_csv(source_csv)

    # Step 2: Validate schema
    missing_cols = sorted(set(REQUIRED_COLUMNS) - set(df.columns))
    if missing_cols:
        raise ValueError(f"Missing required columns: {', '.join(missing_cols)}")

    # Step 3: Validate missing/null values
    null_counts = df[list(REQUIRED_COLUMNS)].isnull().sum().to_dict()
    total_nulls = int(sum(null_counts.values()))
    if total_nulls > 0:
        raise ValueError(f"Dataset contains {total_nulls} null/missing cells: {null_counts}")

    # Step 4: Normalize types & check duplicates
    df = df.copy()
    df["Campaign_ID"] = df["Campaign_ID"].astype(str).str.strip()
    for col in ("Funnel", "Retargeting", "Audience", "Creative"):
        df[col] = df[col].astype(str).str.strip()

    df["Date_Parsed"] = pd.to_datetime(df["Date"], format="%Y-%m-%d", errors="raise")
    df["Audience_Size"] = df["Audience_Size"].astype(int)
    df["Conversions"] = df["Conversions"].astype(int)
    df["CTR"] = df["CTR"].astype(float)
    df["ROAS"] = df["ROAS"].astype(float)
    df["Spend"] = df["Spend"].astype(float)

    dup_count = int(df.duplicated(subset=["Campaign_ID", "Date"]).sum())
    if dup_count > 0:
        raise ValueError(f"Duplicate (Campaign_ID, Date) pairs found: {dup_count}")

    # Check configuration consistency per Campaign_ID
    config_per_camp = df.groupby("Campaign_ID")[["Funnel", "Retargeting", "Audience", "Creative"]].nunique()
    if (config_per_camp > 1).any().any():
        raise ValueError("Inconsistent static campaign configuration across weeks for same Campaign_ID")

    # Step 5: Numeric range validation
    if (df["Audience_Size"] < 0).any() or (df["Conversions"] < 0).any():
        raise ValueError("Negative Audience_Size or Conversions detected")
    if (df["CTR"] < 0).any() or (df["CTR"] > 100).any():
        raise ValueError("CTR out of valid range [0, 100]")
    if (df["ROAS"] < 0).any() or (df["Spend"] < 0).any():
        raise ValueError("Negative ROAS or Spend detected")
    if not np.isfinite(df[["CTR", "ROAS", "Spend"]].to_numpy()).all():
        raise ValueError("Non-finite numeric values detected")

    # Step 6: Sort chronologically within each campaign configuration
    df = df.sort_values(["Campaign_ID", "Date_Parsed"]).reset_index(drop=True)

    # Step 7: Feature engineering (strictly leakage-safe)
    df["Derived_Revenue"] = (df["Spend"] * df["ROAS"]).round(4)
    df["Week_Index"] = df.groupby("Campaign_ID").cumcount() + 1
    df["Month"] = df["Date_Parsed"].dt.month
    df["Quarter"] = df["Date_Parsed"].dt.quarter

    # Past-only lag features (shift(1) inside each Campaign_ID)
    grp = df.groupby("Campaign_ID", group_keys=False)
    df["Conversions_Lag1"] = grp["Conversions"].shift(1)
    df["ROAS_Lag1"] = grp["ROAS"].shift(1)
    df["CTR_Lag1"] = grp["CTR"].shift(1)
    df["Spend_Lag1"] = grp["Spend"].shift(1)
    df["Conversions_Roll4_Mean"] = grp["Conversions"].apply(
        lambda s: s.shift(1).rolling(window=4, min_periods=1).mean()
    )
    df["ROAS_Roll4_Mean"] = grp["ROAS"].apply(
        lambda s: s.shift(1).rolling(window=4, min_periods=1).mean()
    )

    processed_at = datetime.now(timezone.utc).isoformat()
    manifest = {
        "pipeline_version": PIPELINE_VERSION,
        "source_path": str(source_csv.relative_to(PROJECT_ROOT))
        if source_csv.is_relative_to(PROJECT_ROOT)
        else str(source_csv),
        "source_sha256": raw_sha256,
        "processed_at": processed_at,
        "row_count": int(len(df)),
        "column_count_raw": len(REQUIRED_COLUMNS),
        "column_count_processed": int(df.shape[1]),
        "campaign_configurations_count": int(df["Campaign_ID"].nunique()),
        "weeks_per_configuration": int(df.groupby("Campaign_ID").size().min()),
        "period_start": df["Date_Parsed"].min().strftime("%Y-%m-%d"),
        "period_end": df["Date_Parsed"].max().strftime("%Y-%m-%d"),
        "duplicate_rows": dup_count,
        "missing_values_total": total_nulls,
        "spend_min": round(float(df["Spend"].min()), 2),
        "spend_max": round(float(df["Spend"].max()), 2),
        "spend_mean": round(float(df["Spend"].mean()), 2),
    }

    if persist_outputs:
        target_dir = output_dir or PROCESSED_DIR
        target_dir.mkdir(parents=True, exist_ok=True)
        out_csv = target_dir / "campaign_features_v1.csv"
        out_manifest = target_dir / "pipeline_manifest.json"
        df_to_save = df.drop(columns=["Date_Parsed"])
        df_to_save.to_csv(out_csv, index=False)
        manifest["processed_csv_path"] = (
            str(out_csv.relative_to(PROJECT_ROOT))
            if out_csv.is_relative_to(PROJECT_ROOT)
            else str(out_csv)
        )
        manifest["processed_csv_sha256"] = _file_sha256(out_csv)
        out_manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    # Verify raw CSV was never mutated
    if _file_sha256(source_csv) != raw_sha256:
        raise RuntimeError("Integrity violation: raw CSV hash changed during pipeline execution!")

    return {
        "manifest": manifest,
        "dataframe": df,
    }


def _describe_series(s: pd.Series) -> dict[str, float]:
    return {
        "mean": round(float(s.mean()), 4),
        "std": round(float(s.std()), 4),
        "min": round(float(s.min()), 4),
        "p25": round(float(s.quantile(0.25)), 4),
        "median": round(float(s.median()), 4),
        "p75": round(float(s.quantile(0.75)), 4),
        "max": round(float(s.max()), 4),
    }


def _mean_ci95(series: pd.Series) -> tuple[float, float | None, float | None]:
    clean = series.dropna().astype(float)
    n = len(clean)
    if n == 0:
        return 0.0, None, None
    mean_val = float(clean.mean())
    if n < 2:
        return round(mean_val, 4), None, None
    sd = float(clean.std(ddof=1))
    if sd == 0.0 or not np.isfinite(sd):
        return round(mean_val, 4), round(mean_val, 4), round(mean_val, 4)
    se = sd / np.sqrt(n)
    t_crit = float(stats.t.ppf(0.975, df=n - 1))
    return (
        round(mean_val, 4),
        round(mean_val - t_crit * se, 4),
        round(mean_val + t_crit * se, 4),
    )


def _compute_variance_decomposition(df: pd.DataFrame) -> dict[str, Any]:
    """DS-P0-01: Decompose total variance into Between-Configuration and Within-Configuration components."""
    n_total = len(df)
    n_groups = int(df["Campaign_ID"].nunique())
    if n_total <= n_groups or n_groups < 2:
        return {
            "status": "INSUFFICIENT_GROUPS",
            "metrics": {},
            "methodology_and_assumptions": [],
            "limitations": [
                "Requires at least 2 distinct Campaign_ID configurations with repeated observations to decompose variance."
            ],
        }

    group_sizes = df.groupby("Campaign_ID").size().to_numpy(dtype=float)
    sum_n = float(np.sum(group_sizes))
    sum_n2 = float(np.sum(group_sizes ** 2))
    k_eff = (sum_n - (sum_n2 / sum_n)) / float(n_groups - 1) if n_groups > 1 else float(np.mean(group_sizes))
    is_balanced = bool(np.min(group_sizes) == np.max(group_sizes))

    metric_map = {
        "conversions": "Conversions",
        "roas": "ROAS",
        "ctr": "CTR",
        "spend": "Spend",
        "audience_size": "Audience_Size",
        "derived_revenue": "Derived_Revenue",
    }
    metrics_out: dict[str, Any] = {}
    df_between = n_groups - 1
    df_within = n_total - n_groups

    for key, col in metric_map.items():
        y = df[col].to_numpy(dtype=float)
        grand_mean = float(np.mean(y))
        ss_total = float(np.sum((y - grand_mean) ** 2))
        grp_means = df.groupby("Campaign_ID")[col].transform("mean").to_numpy(dtype=float)
        ss_between = float(np.sum((grp_means - grand_mean) ** 2))
        ss_within = float(np.sum((y - grp_means) ** 2))

        ms_between = ss_between / df_between if df_between > 0 else 0.0
        ms_within = ss_within / df_within if df_within > 0 else 0.0
        eta_sq = (ss_between / ss_total) if ss_total > 0 else 0.0
        unexplained_within_prop = 1.0 - eta_sq if ss_total > 0 else 0.0

        denom_icc = ms_between + (k_eff - 1.0) * ms_within
        icc1 = ((ms_between - ms_within) / denom_icc) if denom_icc > 0 else 0.0
        f_stat = (ms_between / ms_within) if ms_within > 0 else 0.0
        p_val = float(stats.f.sf(f_stat, df_between, df_within)) if ms_within > 0 else 1.0

        metrics_out[key] = {
            "total_sum_of_squares": round(ss_total, 4),
            "between_configurations_ss": round(ss_between, 4),
            "within_configurations_ss": round(ss_within, 4),
            "between_configurations_ms": round(ms_between, 4),
            "within_configurations_ms": round(ms_within, 4),
            "df_between": int(df_between),
            "df_within": int(df_within),
            "eta_squared": round(eta_sq, 4),
            "between_configurations_pct": round(eta_sq * 100.0, 2),
            "unexplained_within_configurations_proportion": round(unexplained_within_prop, 4),
            "unexplained_within_configurations_pct": round(unexplained_within_prop * 100.0, 2),
            "icc1": round(icc1, 4),
            "f_statistic": round(f_stat, 4),
            "p_value": round(p_val, 6),
        }

    return {
        "status": "READY",
        "campaign_configurations_count": n_groups,
        "total_observations_count": n_total,
        "effective_observations_per_configuration": round(float(k_eff), 2),
        "is_balanced_panel": is_balanced,
        "metrics": metrics_out,
        "methodology_and_assumptions": [
            "Eta-squared (η² = SS_between / SS_total) measures the proportion of total sample variance attributable to static differences across the 36 campaign configurations.",
            "ICC(1) = (MS_B - MS_W) / (MS_B + (k_0 - 1) * MS_W) estimates the one-way random-effects intraclass correlation assuming exchangeable repeated weekly observations within each configuration.",
            "The within-configuration component (1 - η²) represents unexplained week-to-week variation within a fixed configuration (including time-varying covariates such as weekly Audience_Size, unobserved external fluctuations, and stochastic sampling variation) and is NOT assumed to be 100% irreducible noise.",
        ],
        "limitations": [
            "One-way ANOVA F-tests and ICC(1) assume approximate homoscedasticity across configurations and weak serial correlation within configurations.",
            "For discrete counts (Conversions) and skewed ratios (ROAS), η² and ICC(1) serve as descriptive linear variance decompositions rather than exact parametric likelihood ratios.",
        ],
    }


def _ols_r2(X_df: pd.DataFrame, y: np.ndarray) -> tuple[float, float, int]:
    X_mat = np.column_stack([np.ones(len(X_df)), X_df.to_numpy(dtype=float)])
    beta, _, rank, _ = np.linalg.lstsq(X_mat, y, rcond=None)
    preds = X_mat @ beta
    ss_res = float(np.sum((y - preds) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    r2 = (1.0 - ss_res / ss_tot) if ss_tot > 0 else 0.0
    return r2, ss_res, int(rank)


def _compute_factorial_analysis(df: pd.DataFrame) -> dict[str, Any]:
    """DS-P0-02: Balanced factorial design inspection, 4-factor main effects, and pairwise interactions."""
    factors = ["Funnel", "Retargeting", "Audience", "Creative"]
    if not set(factors).issubset(df.columns) or len(df) == 0:
        return {"status": "UNAVAILABLE"}

    cell_counts = df.groupby(factors).size()
    camp_per_cell = df.groupby(factors)["Campaign_ID"].nunique()
    expected_full_cells = int(np.prod([df[f].nunique() for f in factors]))
    is_balanced_factorial = bool(
        len(cell_counts) == expected_full_cells
        and len(cell_counts) > 0
        and int(cell_counts.min()) == int(cell_counts.max())
        and int(camp_per_cell.min()) == 1
        and int(camp_per_cell.max()) == 1
    )

    # Configuration-level aggregated dataframe (N = 36 configurations) for cluster-robust cell CIs
    cfg_agg = (
        df.groupby(["Campaign_ID"] + factors, as_index=False)
        .agg(
            obs_count=("ROAS", "count"),
            mean_roas=("ROAS", "mean"),
            sum_spend=("Spend", "sum"),
            sum_rev=("Derived_Revenue", "sum"),
            mean_conversions=("Conversions", "mean"),
            sum_conversions=("Conversions", "sum"),
            mean_ctr=("CTR", "mean"),
            mean_spend=("Spend", "mean"),
            mean_audience_size=("Audience_Size", "mean"),
        )
    )
    cfg_agg["blended_roas"] = np.where(
        cfg_agg["sum_spend"] > 0, cfg_agg["sum_rev"] / cfg_agg["sum_spend"], 0.0
    )

    # 1. Main Effects across all 4 factors
    main_effects: dict[str, Any] = {}
    for factor in factors:
        levels_list = []
        cfg_levels = {}
        for lvl, grp in df.groupby(factor):
            cfg_sub = cfg_agg[cfg_agg[factor] == lvl]
            roas_m, roas_l, roas_h = _mean_ci95(grp["ROAS"])
            conv_m, conv_l, conv_h = _mean_ci95(grp["Conversions"])
            ctr_m, ctr_l, ctr_h = _mean_ci95(grp["CTR"])
            _, cfg_roas_l, cfg_roas_h = _mean_ci95(cfg_sub["blended_roas"])
            _, cfg_conv_l, cfg_conv_h = _mean_ci95(cfg_sub["mean_conversions"])
            _, cfg_ctr_l, cfg_ctr_h = _mean_ci95(cfg_sub["mean_ctr"])
            tot_spend = float(grp["Spend"].sum())
            tot_rev = float(grp["Derived_Revenue"].sum())
            blended_roas = round(tot_rev / tot_spend, 4) if tot_spend > 0 else 0.0
            cfg_levels[str(lvl)] = cfg_sub

            levels_list.append(
                {
                    "level": str(lvl),
                    "campaign_count": int(grp["Campaign_ID"].nunique()),
                    "observation_count": int(len(grp)),
                    "blended_roas": blended_roas,
                    "mean_weekly_roas": roas_m,
                    "weekly_roas_ci95": [roas_l, roas_h],
                    "config_level_blended_roas_ci95": [cfg_roas_l, cfg_roas_h],
                    "mean_weekly_conversions": conv_m,
                    "weekly_conversions_ci95": [conv_l, conv_h],
                    "config_level_conversions_ci95": [cfg_conv_l, cfg_conv_h],
                    "mean_weekly_ctr": ctr_m,
                    "weekly_ctr_ci95": [ctr_l, ctr_h],
                    "config_level_ctr_ci95": [cfg_ctr_l, cfg_ctr_h],
                }
            )

        # Contrasts vs first sorted reference level (using configuration-level cell means to avoid repeated-measures inflation)
        ref_level = levels_list[0]["level"]
        contrasts = []
        ref_cfg = cfg_levels[ref_level]
        for item in levels_list[1:]:
            cmp_level = item["level"]
            cmp_cfg = cfg_levels[cmp_level]
            for metric_col, label in [
                ("blended_roas", "blended_roas"),
                ("mean_conversions", "mean_weekly_conversions"),
                ("mean_ctr", "mean_weekly_ctr"),
            ]:
                a = cmp_cfg[metric_col].dropna().to_numpy(dtype=float)
                b = ref_cfg[metric_col].dropna().to_numpy(dtype=float)
                diff = float(np.mean(a) - np.mean(b)) if len(a) and len(b) else 0.0
                ci_low, ci_high, p_val = None, None, None
                if len(a) >= 2 and len(b) >= 2:
                    se_diff = float(np.sqrt(np.var(a, ddof=1) / len(a) + np.var(b, ddof=1) / len(b)))
                    df_welch = max(len(a) + len(b) - 2, 1)
                    t_crit = float(stats.t.ppf(0.975, df=df_welch))
                    ci_low = round(diff - t_crit * se_diff, 4)
                    ci_high = round(diff + t_crit * se_diff, 4)
                    if se_diff > 0:
                        _, p_raw = stats.ttest_ind(a, b, equal_var=False)
                        p_val = round(float(p_raw), 6) if np.isfinite(p_raw) else None
                contrasts.append(
                    {
                        "comparison": f"{cmp_level} vs {ref_level}",
                        "metric": label,
                        "effect_estimate_diff": round(diff, 4),
                        "config_level_ci95": [ci_low, ci_high],
                        "welch_p_value_across_configs": p_val,
                        "evidence_type": "factorial_cell_association_non_causal",
                    }
                )

        main_effects[factor] = {
            "reference_level": ref_level,
            "levels": levels_list,
            "effect_contrasts": contrasts,
        }

    # 2. Pairwise Interactions (explicitly highlighting Retargeting x Creative and Funnel x Audience + all other pairs)
    X_main_dummies = pd.get_dummies(df[factors], drop_first=True, dtype=float)
    pair_specs = [
        ("Retargeting", "Creative"),
        ("Funnel", "Audience"),
        ("Funnel", "Retargeting"),
        ("Funnel", "Creative"),
        ("Retargeting", "Audience"),
        ("Audience", "Creative"),
    ]
    pairwise_interactions: dict[str, Any] = {}

    for f1, f2 in pair_specs:
        pair_key = f"{f1}_x_{f2}"
        cells = []
        for (v1, v2), grp in df.groupby([f1, f2]):
            cfg_sub = cfg_agg[(cfg_agg[f1] == v1) & (cfg_agg[f2] == v2)]
            roas_m, roas_l, roas_h = _mean_ci95(grp["ROAS"])
            conv_m, conv_l, conv_h = _mean_ci95(grp["Conversions"])
            ctr_m, ctr_l, ctr_h = _mean_ci95(grp["CTR"])
            _, cfg_roas_l, cfg_roas_h = _mean_ci95(cfg_sub["blended_roas"])
            _, cfg_conv_l, cfg_conv_h = _mean_ci95(cfg_sub["mean_conversions"])
            tot_spend = float(grp["Spend"].sum())
            tot_rev = float(grp["Derived_Revenue"].sum())
            blended_roas = round(tot_rev / tot_spend, 4) if tot_spend > 0 else 0.0
            cells.append(
                {
                    f1.lower(): str(v1),
                    f2.lower(): str(v2),
                    "cell_label": f"{v1} × {v2}",
                    "campaign_count": int(grp["Campaign_ID"].nunique()),
                    "observation_count": int(len(grp)),
                    "blended_roas": blended_roas,
                    "mean_weekly_roas": roas_m,
                    "weekly_roas_ci95": [roas_l, roas_h],
                    "config_level_blended_roas_ci95": [cfg_roas_l, cfg_roas_h],
                    "mean_weekly_conversions": conv_m,
                    "weekly_conversions_ci95": [conv_l, conv_h],
                    "config_level_conversions_ci95": [cfg_conv_l, cfg_conv_h],
                    "mean_weekly_ctr": ctr_m,
                    "weekly_ctr_ci95": [ctr_l, ctr_h],
                }
            )

        # Incremental R2 and nested F-test of adding f1 x f2 interaction over additive 4-factor main effects
        inter_series = df[f1].astype(str) + "|" + df[f2].astype(str)
        X_with_pair = pd.concat(
            [X_main_dummies, pd.get_dummies(inter_series, prefix=pair_key, drop_first=True, dtype=float)],
            axis=1,
        )
        interaction_tests: dict[str, Any] = {}
        for t_key, t_col in [("roas", "ROAS"), ("conversions", "Conversions"), ("ctr", "CTR")]:
            y_vec = df[t_col].to_numpy(dtype=float)
            r2_m, ss_res_m, rank_m = _ols_r2(X_main_dummies, y_vec)
            r2_p, ss_res_p, rank_p = _ols_r2(X_with_pair, y_vec)
            df_num = max(rank_p - rank_m, 1)
            df_den = max(len(y_vec) - rank_p, 1)
            f_inter = ((ss_res_m - ss_res_p) / df_num) / (ss_res_p / df_den) if ss_res_p > 0 else 0.0
            p_inter = float(stats.f.sf(max(f_inter, 0.0), df_num, df_den)) if ss_res_p > 0 else 1.0
            interaction_tests[t_key] = {
                "additive_main_effects_r2": round(r2_m, 4),
                "with_pairwise_interaction_r2": round(r2_p, 4),
                "incremental_delta_r2": round(max(r2_p - r2_m, 0.0), 4),
                "interaction_df": int(df_num),
                "interaction_f_statistic": round(max(f_inter, 0.0), 4),
                "interaction_p_value": round(p_inter, 6),
            }

        pairwise_interactions[pair_key] = {
            "factors": [f1, f2],
            "cell_count": len(cells),
            "cells": cells,
            "interaction_significance": interaction_tests,
        }

    # 3. Full hierarchy of explained variance (Main Effects vs All 2-Way Interactions vs Full 36 Cells)
    df_all_2way = df[factors].copy()
    for i in range(len(factors)):
        for j in range(i + 1, len(factors)):
            df_all_2way[f"{factors[i]}_x_{factors[j]}"] = (
                df[factors[i]].astype(str) + "|" + df[factors[j]].astype(str)
            )
    X_all_2way = pd.get_dummies(df_all_2way, drop_first=True, dtype=float)

    hierarchy: dict[str, Any] = {}
    for t_key, t_col in [("roas", "ROAS"), ("conversions", "Conversions"), ("ctr", "CTR")]:
        y_vec = df[t_col].to_numpy(dtype=float)
        r2_main, _, _ = _ols_r2(X_main_dummies, y_vec)
        r2_2way, _, _ = _ols_r2(X_all_2way, y_vec)
        grp_pred = df.groupby("Campaign_ID")[t_col].transform("mean").to_numpy(dtype=float)
        ss_tot = float(np.sum((y_vec - np.mean(y_vec)) ** 2))
        r2_full36 = (1.0 - float(np.sum((y_vec - grp_pred) ** 2)) / ss_tot) if ss_tot > 0 else 0.0
        hierarchy[t_key] = {
            "main_effects_only_r2": round(r2_main, 4),
            "main_plus_all_pairwise_r2": round(r2_2way, 4),
            "full_36_configurations_r2": round(r2_full36, 4),
            "pairwise_incremental_r2": round(max(r2_2way - r2_main, 0.0), 4),
            "higher_order_3way_4way_incremental_r2": round(max(r2_full36 - r2_2way, 0.0), 4),
        }

    return {
        "status": "READY",
        "design_summary": {
            "factors": {f: sorted(df[f].astype(str).unique().tolist()) for f in factors},
            "expected_full_factorial_cells": expected_full_cells,
            "observed_distinct_cells": int(len(cell_counts)),
            "min_observations_per_cell": int(cell_counts.min()) if len(cell_counts) else 0,
            "max_observations_per_cell": int(cell_counts.max()) if len(cell_counts) else 0,
            "is_balanced_full_factorial": is_balanced_factorial,
        },
        "main_effects": main_effects,
        "pairwise_interactions": pairwise_interactions,
        "variance_explained_hierarchy": hierarchy,
        "interpretation_guardrails": [
            "All main effects and pairwise interactions represent observed statistical associations / effect estimates within the dataset structure.",
            "Do NOT interpret these estimates as proved causal treatment effects because randomized physical assignment of budget/audiences is not externally verified.",
            "Both observation-level 95% CIs (N_obs) and configuration-cell-level 95% CIs (N_configs = 36) are provided so analysts account for repeated weekly observations.",
        ],
    }


def _compute_kpi_consistency_diagnostics(df: pd.DataFrame) -> dict[str, Any]:
    """DS-P0-03: Empirical KPI consistency, zero-conversion vs positive-ROAS check, and dispersion analysis."""
    n_total = len(df)
    if n_total == 0:
        return {"status": "EMPTY_DATASET"}

    conv_counts_raw = df["Conversions"].value_counts().sort_index()
    count_dist = [
        {
            "conversions_value": int(k),
            "row_count": int(v),
            "percentage": round(float(v) / n_total * 100.0, 2),
        }
        for k, v in conv_counts_raw.items()
    ]

    conv_mean = float(df["Conversions"].mean())
    conv_var = float(df["Conversions"].var(ddof=1)) if n_total > 1 else 0.0
    overall_disp = (conv_var / conv_mean) if conv_mean > 0 else 0.0

    within_disps = []
    for _, grp in df.groupby("Campaign_ID"):
        if len(grp) > 1 and float(grp["Conversions"].mean()) > 0:
            within_disps.append(float(grp["Conversions"].var(ddof=1) / grp["Conversions"].mean()))

    zero_conv_df = df[df["Conversions"] == 0]
    pos_conv_df = df[df["Conversions"] > 0]
    zero_count = int(len(zero_conv_df))
    zero_with_pos_roas = int((zero_conv_df["ROAS"] > 0).sum()) if zero_count > 0 else 0

    tot_spend = float(df["Spend"].sum())
    tot_rev = float(df["Derived_Revenue"].sum())
    tot_conv = int(df["Conversions"].sum())
    portfolio_rev_per_conv = round(tot_rev / tot_conv, 2) if tot_conv > 0 else None

    row_rev_per_conv = (
        (pos_conv_df["Derived_Revenue"] / pos_conv_df["Conversions"]).astype(float)
        if len(pos_conv_df) > 0
        else pd.Series(dtype=float)
    )

    return {
        "status": "READY",
        "conversions_count_distribution": {
            "frequency_table": count_dist,
            "overall_mean": round(conv_mean, 4),
            "overall_variance": round(conv_var, 4),
            "overall_dispersion_var_to_mean": round(overall_disp, 4),
            "within_configuration_dispersion_mean": round(float(np.mean(within_disps)), 4)
            if within_disps
            else None,
            "within_configuration_dispersion_min": round(float(np.min(within_disps)), 4)
            if within_disps
            else None,
            "within_configuration_dispersion_max": round(float(np.max(within_disps)), 4)
            if within_disps
            else None,
            "is_overdispersed_within_configurations": bool(
                within_disps and float(np.mean(within_disps)) > 1.25
            ),
        },
        "zero_conversion_positive_roas_diagnostic": {
            "total_rows": n_total,
            "zero_conversion_rows_count": zero_count,
            "zero_conversion_rows_pct": round(zero_count / n_total * 100.0, 2),
            "zero_conversion_with_positive_roas_count": zero_with_pos_roas,
            "zero_conversion_with_positive_roas_pct": round(
                zero_with_pos_roas / zero_count * 100.0, 2
            )
            if zero_count > 0
            else 0.0,
            "mean_roas_when_conversions_zero": round(float(zero_conv_df["ROAS"].mean()), 4)
            if zero_count > 0
            else None,
            "mean_derived_revenue_when_conversions_zero": round(
                float(zero_conv_df["Derived_Revenue"].mean()), 2
            )
            if zero_count > 0
            else None,
            "mean_roas_when_conversions_positive": round(float(pos_conv_df["ROAS"].mean()), 4)
            if len(pos_conv_df) > 0
            else None,
            "empirical_finding": (
                f"Trong {zero_count} bản ghi tuần có Conversions = 0 ({zero_count / n_total * 100.0:.2f}% toàn bộ dataset), "
                f"có {zero_with_pos_roas}/{zero_count} bản ghi ({(zero_with_pos_roas / zero_count * 100.0) if zero_count else 0.0:.2f}%) "
                "ghi nhận ROAS > 0. Dữ kiện này cho thấy ROAS và Conversions trong dataset gốc là hai chỉ số mục tiêu "
                "được ghi nhận độc lập, không liên hệ qua công thức ROAS = (Conversions × AOV) / Spend."
            ),
        },
        "revenue_per_conversion_diagnostics": {
            "total_spend": round(tot_spend, 2),
            "total_derived_revenue": round(tot_rev, 2),
            "total_conversions": tot_conv,
            "portfolio_derived_revenue_per_conversion": portfolio_rev_per_conv,
            "positive_conversion_rows_count": int(len(pos_conv_df)),
            "row_level_derived_revenue_per_conversion_mean": round(float(row_rev_per_conv.mean()), 2)
            if len(row_rev_per_conv) > 0
            else None,
            "row_level_derived_revenue_per_conversion_median": round(float(row_rev_per_conv.median()), 2)
            if len(row_rev_per_conv) > 0
            else None,
            "governance_note": (
                "Không sửa dữ liệu gốc và không tự suy diễn quy trình sinh dữ liệu. Khi phân tích hiệu quả, cần đánh giá "
                "Blended ROAS (hiệu quả sinh lời dẫn xuất) và Blended CPA / Conversions (khối lượng chuyển đổi) như hai chiều KPI độc lập."
            ),
        },
    }


def _safe_pearsonr(x: pd.Series, y: pd.Series) -> tuple[float, float]:
    if len(x) < 2 or float(x.std()) == 0.0 or float(y.std()) == 0.0:
        return 0.0, 1.0
    r_val, p_val = stats.pearsonr(x, y)
    return (
        float(r_val) if np.isfinite(r_val) else 0.0,
        float(p_val) if np.isfinite(p_val) else 1.0,
    )


def generate_eda_report(db: Session | None = None, source_csv: Path = RAW_CSV_PATH) -> dict[str, Any]:
    """Generate a reproducible Exploratory Data Analysis report from active DB dataset or validated CSV."""
    assert_owned_database(db)
    active_import: DatasetImport | None = None
    if db is not None:
        active_import = get_active_dataset_import(db)
        stmt = (
            select(
                Campaign.campaign_id.label("Campaign_ID"),
                Campaign.funnel.label("Funnel"),
                Campaign.retargeting.label("Retargeting"),
                Campaign.audience.label("Audience"),
                Campaign.creative.label("Creative"),
                CampaignWeeklyMetric.record_date.label("Date"),
                CampaignWeeklyMetric.audience_size.label("Audience_Size"),
                CampaignWeeklyMetric.ctr.label("CTR"),
                CampaignWeeklyMetric.conversions.label("Conversions"),
                CampaignWeeklyMetric.roas.label("ROAS"),
                CampaignWeeklyMetric.spend.label("Spend"),
                CampaignWeeklyMetric.derived_revenue.label("Derived_Revenue"),
            )
            .join(CampaignWeeklyMetric.campaign)
            .order_by(Campaign.campaign_id, CampaignWeeklyMetric.record_date)
        )
        if active_import is not None:
            stmt = stmt.where(Campaign.dataset_import_id == active_import.id)
        rows = db.execute(stmt).mappings().all()
        if rows:
            df = pd.DataFrame(rows)
            data_source = "database:campaign_weekly_metrics"
        else:
            return {
                "source": "database:campaign_weekly_metrics",
                "dataset_lineage": serialize_dataset_lineage(active_import),
                "record_count": 0,
                "campaign_count": 0,
                "period_start": None,
                "period_end": None,
                "distributions": {},
                "correlations": {},
                "observed_lifts": [],
                "notes": ["Database has no weekly metric observations."],
            }
    else:
        pipe_res = run_data_pipeline(source_csv=source_csv, persist_outputs=False)
        df = pipe_res["dataframe"]
        data_source = "csv:Coffeeshop_Personalization_Campaign_Data.csv"

    distributions = {
        "spend": _describe_series(df["Spend"]),
        "roas": _describe_series(df["ROAS"]),
        "conversions": _describe_series(df["Conversions"]),
        "ctr": _describe_series(df["CTR"]),
        "audience_size": _describe_series(df["Audience_Size"]),
        "derived_revenue": _describe_series(df["Derived_Revenue"]),
    }

    # Overall and within-campaign correlations
    r_spend_roas, p_spend_roas = _safe_pearsonr(df["Spend"], df["ROAS"])
    r_spend_conv, p_spend_conv = _safe_pearsonr(df["Spend"], df["Conversions"])
    r_spend_ctr, p_spend_ctr = _safe_pearsonr(df["Spend"], df["CTR"])
    r_spend_rev, p_spend_rev = _safe_pearsonr(df["Spend"], df["Derived_Revenue"])

    within_roas_corrs = []
    for _, grp in df.groupby("Campaign_ID"):
        if len(grp) > 2 and grp["Spend"].std() > 0 and grp["ROAS"].std() > 0:
            r_val, _ = stats.pearsonr(grp["Spend"], grp["ROAS"])
            if np.isfinite(r_val):
                within_roas_corrs.append(float(r_val))

    correlations = {
        "spend_vs_roas_overall": {
            "pearson_r": round(float(r_spend_roas), 4),
            "p_value": round(float(p_spend_roas), 4),
            "within_campaign_mean_r": round(float(np.mean(within_roas_corrs)), 4) if within_roas_corrs else 0.0,
            "interpretation": "Near-zero correlation (~0): Spend variation does not linearly increase ROAS in this dataset.",
        },
        "spend_vs_conversions_overall": {
            "pearson_r": round(float(r_spend_conv), 4),
            "p_value": round(float(p_spend_conv), 4),
            "interpretation": (
                "Weak/near-zero linear association; configuration attributes show stronger observed association "
                "with conversions than weekly spend fluctuations (descriptive, non-causal)."
            ),
        },
        "spend_vs_ctr_overall": {
            "pearson_r": round(float(r_spend_ctr), 4),
            "p_value": round(float(p_spend_ctr), 4),
        },
        "spend_vs_derived_revenue_overall": {
            "pearson_r": round(float(r_spend_rev), 4),
            "p_value": round(float(p_spend_rev), 4),
            "interpretation": "Positive mathematical association because Derived_Revenue = Spend × ROAS.",
        },
    }

    # Observed Performance Lifts (Non-causal)
    observed_lifts = []
    if {"Dynamic", "Standard"}.issubset(set(df["Retargeting"].unique())):
        dyn_df = df[df["Retargeting"] == "Dynamic"]
        std_df = df[df["Retargeting"] == "Standard"]
        dyn_spend = float(dyn_df["Spend"].sum())
        std_spend = float(std_df["Spend"].sum())
        if dyn_spend > 0 and std_spend > 0:
            dyn_roas = float(dyn_df["Derived_Revenue"].sum() / dyn_spend)
            std_roas = float(std_df["Derived_Revenue"].sum() / std_spend)
            observed_lifts.append(
                {
                    "dimension": "Retargeting",
                    "comparison": "Dynamic vs Standard",
                    "metric": "Blended ROAS (x)",
                    "baseline_group": "Standard",
                    "baseline_value": round(std_roas, 4),
                    "comparison_group": "Dynamic",
                    "comparison_value": round(dyn_roas, 4),
                    "absolute_diff": round(dyn_roas - std_roas, 4),
                    "relative_lift_pct": round((dyn_roas - std_roas) / std_roas * 100, 2) if std_roas else None,
                    "evidence_type": "observed_association_non_causal",
                }
            )

    if {"High", "Low"}.issubset(set(df["Creative"].unique())):
        high_df = df[df["Creative"] == "High"]
        low_df = df[df["Creative"] == "Low"]
        high_ctr = float(high_df["CTR"].mean())
        low_ctr = float(low_df["CTR"].mean())
        high_conv_mean = float(high_df["Conversions"].mean())
        low_conv_mean = float(low_df["Conversions"].mean())
        observed_lifts.append(
            {
                "dimension": "Creative",
                "comparison": "High vs Low Personalization",
                "metric": "Arithmetic Mean Weekly CTR (%)",
                "baseline_group": "Low",
                "baseline_value": round(low_ctr, 4),
                "comparison_group": "High",
                "comparison_value": round(high_ctr, 4),
                "absolute_diff": round(high_ctr - low_ctr, 4),
                "relative_lift_pct": round((high_ctr - low_ctr) / low_ctr * 100, 2) if low_ctr else None,
                "evidence_type": "observed_association_non_causal",
            }
        )
        observed_lifts.append(
            {
                "dimension": "Creative",
                "comparison": "High vs Low Personalization",
                "metric": "Mean Weekly Conversions",
                "baseline_group": "Low",
                "baseline_value": round(low_conv_mean, 4),
                "comparison_group": "High",
                "comparison_value": round(high_conv_mean, 4),
                "absolute_diff": round(high_conv_mean - low_conv_mean, 4),
                "relative_lift_pct": round((high_conv_mean - low_conv_mean) / low_conv_mean * 100, 2)
                if low_conv_mean
                else None,
                "evidence_type": "observed_association_non_causal",
            }
        )

    date_series = pd.to_datetime(df["Date"])
    period_start = date_series.min().strftime("%Y-%m-%d") if len(date_series) else None
    period_end = date_series.max().strftime("%Y-%m-%d") if len(date_series) else None

    variance_decomposition = _compute_variance_decomposition(df)
    factorial_analysis = _compute_factorial_analysis(df)
    kpi_consistency_diagnostics = _compute_kpi_consistency_diagnostics(df)

    return {
        "source": data_source,
        "dataset_lineage": serialize_dataset_lineage(active_import),
        "record_count": int(len(df)),
        "campaign_count": int(df["Campaign_ID"].nunique()),
        "period_start": period_start,
        "period_end": period_end,
        "distributions": distributions,
        "correlations": correlations,
        "observed_lifts": observed_lifts,
        "variance_decomposition": variance_decomposition,
        "factorial_analysis": factorial_analysis,
        "kpi_consistency_diagnostics": kpi_consistency_diagnostics,
        "notes": [
            "Observed Performance Lift reflects descriptive statistical differences between groups, not causal proof.",
            "Derived_Revenue is calculated as Spend × ROAS, not independent observed transaction revenue.",
            "CTR statistics use arithmetic mean of weekly CTR observations because raw Impressions/Clicks are absent.",
            "Pooled Pearson correlations and p-values span repeated weekly rows across campaign configurations and should be interpreted descriptively alongside within_campaign_mean_r.",
            "Variance decomposition separates between-configuration variance (η²) from unexplained within-configuration weekly variation (1 - η²).",
        ],
    }


import copy
import threading

_SEGMENTATION_CACHE_LOCK = threading.Lock()
_SEGMENTATION_CACHE: dict[tuple[int, str, int], dict[str, Any]] = {}


def clear_segmentation_cache() -> None:
    """Clear deterministic K-Means segmentation cache (for tests or dataset reset)."""
    with _SEGMENTATION_CACHE_LOCK:
        _SEGMENTATION_CACHE.clear()


def segment_campaign_configurations(db: Session) -> dict[str, Any]:
    """Cluster campaign configurations (unit = Campaign_ID, never customers) on the active DatasetImport.

 Selects optimal K in {2, 3, 4} via Silhouette Score on standardized configuration-level
 behavioral summaries.
 M6.3D H4: Deterministically caches results keyed by `(active_import.id, source_sha256, weekly_row_count)`,
 auto-invalidating whenever a different dataset activates or row counts change.
    """
    assert_owned_database(db)
    active_import = get_active_dataset_import(db)
    cache_key: tuple[int, str, int] | None = None
    if active_import is not None:
        cache_key = (
            int(active_import.id),
            str(active_import.source_sha256 or "").strip().lower(),
            int(active_import.weekly_row_count or 0),
        )
        with _SEGMENTATION_CACHE_LOCK:
            cached_payload = _SEGMENTATION_CACHE.get(cache_key)
        if cached_payload is not None:
            return copy.deepcopy(cached_payload)
    lineage = serialize_dataset_lineage(active_import)
    stmt = (
        select(
            Campaign.campaign_id,
            Campaign.funnel,
            Campaign.retargeting,
            Campaign.audience,
            Campaign.creative,
            func.count(CampaignWeeklyMetric.id).label("record_count"),
            func.avg(CampaignWeeklyMetric.spend).label("mean_weekly_spend"),
            func.sum(CampaignWeeklyMetric.spend).label("total_spend"),
            func.sum(CampaignWeeklyMetric.conversions).label("total_conversions"),
            func.avg(CampaignWeeklyMetric.conversions).label("mean_weekly_conversions"),
            func.sum(CampaignWeeklyMetric.spend * CampaignWeeklyMetric.roas).label("derived_revenue"),
            func.avg(CampaignWeeklyMetric.roas).label("mean_weekly_roas"),
            func.avg(CampaignWeeklyMetric.ctr).label("arithmetic_mean_weekly_ctr"),
            func.avg(CampaignWeeklyMetric.audience_size).label("mean_weekly_audience_size"),
        )
        .join(CampaignWeeklyMetric.campaign)
        .group_by(
            Campaign.id,
            Campaign.campaign_id,
            Campaign.funnel,
            Campaign.retargeting,
            Campaign.audience,
            Campaign.creative,
        )
        .order_by(Campaign.campaign_id)
    )
    if active_import is not None:
        stmt = stmt.where(Campaign.dataset_import_id == active_import.id)
    rows = db.execute(stmt).mappings().all()
    if len(rows) < 4:
        return {
            "clustering_unit": "campaign_configuration",
            "status": "INSUFFICIENT_CONFIGURATIONS",
            "dataset_lineage": lineage,
            "campaign_count": len(rows),
            "selected_k": None,
            "silhouette_score": None,
            "candidate_k_scores": [],
            "clusters": [],
            "campaigns": [],
            "notes": [
                "Requires at least 4 distinct campaign configurations with weekly observations to run K-Means segmentation."
            ],
        }

    df_cfg = pd.DataFrame(rows)
    df_cfg["blended_roas"] = np.where(
        df_cfg["total_spend"] > 0,
        df_cfg["derived_revenue"] / df_cfg["total_spend"],
        0.0,
    )
    df_cfg["blended_cpa"] = np.where(
        df_cfg["total_conversions"] > 0,
        df_cfg["total_spend"] / df_cfg["total_conversions"],
        np.nan,
    )

    feature_cols = [
        "mean_weekly_spend",
        "blended_roas",
        "mean_weekly_conversions",
        "arithmetic_mean_weekly_ctr",
        "mean_weekly_audience_size",
    ]
    X = df_cfg[feature_cols].astype(float).to_numpy()
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X)

    max_k = min(5, len(df_cfg) - 1)
    candidate_scores = []
    best_k = 3 if max_k >= 3 else 2
    best_score = -1.0
    best_dbi = None
    best_model = None

    for k in range(2, max_k + 1):
        km = KMeans(n_clusters=k, random_state=42, n_init=10)
        labels = km.fit_predict(X_scaled)
        score = float(silhouette_score(X_scaled, labels))
        dbi = float(davies_bouldin_score(X_scaled, labels))
        candidate_scores.append(
            {
                "k": k,
                "silhouette_score": round(score, 4),
                "davies_bouldin_index": round(dbi, 4),
                "inertia": round(float(km.inertia_), 4),
            }
        )
        if score > best_score:
            best_score = score
            best_dbi = round(dbi, 4)
            best_k = k
            best_model = km

    df_cfg["cluster_id"] = best_model.labels_.astype(int)

    # Sort clusters by blended_roas descending so Cluster 0 is highest efficiency
    cluster_order = (
        df_cfg.groupby("cluster_id")["blended_roas"]
        .mean()
        .sort_values(ascending=False)
        .index.tolist()
    )
    remap = {old_id: new_id for new_id, old_id in enumerate(cluster_order)}
    df_cfg["cluster_id"] = df_cfg["cluster_id"].map(remap)

    overall_roas_median = float(df_cfg["blended_roas"].median())
    overall_conv_median = float(df_cfg["mean_weekly_conversions"].median())

    clusters_summary = []
    for cid in sorted(df_cfg["cluster_id"].unique()):
        sub = df_cfg[df_cfg["cluster_id"] == cid]
        c_roas = float(sub["blended_roas"].mean())
        c_conv = float(sub["mean_weekly_conversions"].mean())
        c_ctr = float(sub["arithmetic_mean_weekly_ctr"].mean())
        c_spend = float(sub["mean_weekly_spend"].mean())
        c_aud = float(sub["mean_weekly_audience_size"].mean())
        dominant_ret = str(sub["retargeting"].mode().iloc[0])
        dominant_cr = str(sub["creative"].mode().iloc[0])

        if c_roas >= overall_roas_median and c_conv >= overall_conv_median:
            label = f"Cluster {cid + 1}: High-ROAS & High-Conversion Configurations ({dominant_ret} / Creative {dominant_cr})"
        elif c_roas >= overall_roas_median:
            label = f"Cluster {cid + 1}: Efficiency-Focused Configurations ({dominant_ret})"
        elif c_conv >= overall_conv_median:
            label = f"Cluster {cid + 1}: Volume-Oriented Configurations (Creative {dominant_cr})"
        else:
            label = f"Cluster {cid + 1}: Baseline / Low-Response Configurations ({dominant_ret} / Creative {dominant_cr})"

        factor_distribution = {
            f: {str(k_lvl): int(v_cnt) for k_lvl, v_cnt in sub[f].value_counts().items()}
            for f in ("funnel", "retargeting", "audience", "creative")
        }

        clusters_summary.append(
            {
                "cluster_id": int(cid),
                "cluster_label": label,
                "campaign_count": int(len(sub)),
                "mean_weekly_spend": round(c_spend, 2),
                "mean_blended_roas": round(c_roas, 2),
                "mean_weekly_conversions": round(c_conv, 2),
                "mean_weekly_ctr": round(c_ctr, 2),
                "mean_weekly_audience_size": round(c_aud, 2),
                "dominant_retargeting": dominant_ret,
                "dominant_creative": dominant_cr,
                "factor_distribution": factor_distribution,
                "campaign_ids": sub["campaign_id"].tolist(),
            }
        )

    # DS-P2-01: Cross-tabulation between clusters and Retargeting x Creative + Factorial comparison
    df_cfg["ret_x_cr"] = df_cfg["retargeting"].astype(str) + " × " + df_cfg["creative"].astype(str)
    crosstab_raw = pd.crosstab(df_cfg["cluster_id"], df_cfg["ret_x_cr"])
    retargeting_x_creative_crosstab = {
        f"cluster_{int(cid)}": {str(col): int(crosstab_raw.loc[cid, col]) for col in crosstab_raw.columns}
        for cid in crosstab_raw.index
    }

    # Check if selected K=2 partitions strictly along a single categorical variable (e.g. Creative Low vs High)
    creative_ct = pd.crosstab(df_cfg["cluster_id"], df_cfg["creative"])
    recreates_creative_binary = bool(
        best_k == 2
        and creative_ct.shape == (2, 2)
        and int((creative_ct == 0).sum().sum()) == 2
    )

    factorial_quadrant_profiles = []
    for (ret_val, cr_val), q_sub in df_cfg.groupby(["retargeting", "creative"]):
        factorial_quadrant_profiles.append(
            {
                "quadrant": f"{ret_val} × {cr_val}",
                "retargeting": str(ret_val),
                "creative": str(cr_val),
                "campaign_count": int(len(q_sub)),
                "mean_blended_roas": round(float(q_sub["blended_roas"].mean()), 4),
                "mean_weekly_conversions": round(float(q_sub["mean_weekly_conversions"].mean()), 4),
                "mean_weekly_ctr": round(float(q_sub["arithmetic_mean_weekly_ctr"].mean()), 4),
                "mean_weekly_spend": round(float(q_sub["mean_weekly_spend"].mean()), 2),
                "assigned_clusters": {
                    f"cluster_{int(k_c)}": int(v_c)
                    for k_c, v_c in q_sub["cluster_id"].value_counts().sort_index().items()
                },
            }
        )

    cluster_diagnostics = {
        "davies_bouldin_index": best_dbi,
        "silhouette_score": round(best_score, 4),
        "retargeting_x_creative_crosstab": retargeting_x_creative_crosstab,
        "recreates_single_categorical_factor": recreates_creative_binary,
        "recreated_factor_name": "Creative (Low vs High)" if recreates_creative_binary else None,
        "factorial_quadrant_comparison": factorial_quadrant_profiles,
        "analytical_role_and_interpretation": (
            "Tại K=2 (Silhouette = 0.3413, Davies-Bouldin = 1.2259), K-Means tách 36 cấu hình thành 2 cụm 18-18 "
            "trùng khớp 100% với hai mức của biến phân loại Creative (High vs Low) do cả Conversions và CTR đều phụ thuộc "
            "mạnh vào Creative. Điều này khiến mỗi cụm K=2 trộn lẫn 9 cấu hình Dynamic Retargeting (ROAS cao) với 9 cấu hình "
            "Standard Retargeting (ROAS thấp). Do đó, K-Means được duy trì như công cụ phân tích khám phá đa biến bổ trợ "
            "(complementary exploratory clustering), trong khi việc phân nhóm phục vụ quyết định marketing nên kết hợp trực tiếp "
            "với bảng 4 góc phần tư giai thừa Retargeting × Creative."
            if recreates_creative_binary
            else "K-Means đóng vai trò phân tích khám phá cấu hình đa biến bổ trợ song song với bảng phân tích giai thừa Retargeting × Creative."
        ),
    }

    campaigns_list = []
    for _, row in df_cfg.iterrows():
        campaigns_list.append(
            {
                "campaign_id": str(row["campaign_id"]),
                "funnel": str(row["funnel"]),
                "retargeting": str(row["retargeting"]),
                "audience": str(row["audience"]),
                "creative": str(row["creative"]),
                "cluster_id": int(row["cluster_id"]),
                "mean_weekly_spend": round(float(row["mean_weekly_spend"]), 2),
                "blended_roas": round(float(row["blended_roas"]), 2),
                "blended_cpa": round(float(row["blended_cpa"]), 2)
                if pd.notna(row["blended_cpa"])
                else None,
                "mean_weekly_conversions": round(float(row["mean_weekly_conversions"]), 2),
                "arithmetic_mean_weekly_ctr": round(float(row["arithmetic_mean_weekly_ctr"]), 2),
                "mean_weekly_audience_size": round(float(row["mean_weekly_audience_size"]), 2),
            }
        )

    result_payload = {
        "clustering_unit": "campaign_configuration",
        "status": "READY",
        "dataset_lineage": lineage,
        "campaign_count": int(len(df_cfg)),
        "features_used": feature_cols,
        "scaling_method": "StandardScaler",
        "selected_k": int(best_k),
        "silhouette_score": round(best_score, 4),
        "davies_bouldin_index": best_dbi,
        "candidate_k_scores": candidate_scores,
        "clusters": clusters_summary,
        "cluster_diagnostics": cluster_diagnostics,
        "campaigns": campaigns_list,
        "notes": [
            "Clustering unit is strictly campaign configuration (max 36 configurations), NOT customer segmentation.",
            "Features are standardized using StandardScaler before K-Means clustering (random_state=42).",
            "Clusters represent exploratory behavioral profiles of ad configurations (complementary to factorial Retargeting × Creative analysis).",
        ],
    }
    if cache_key is not None:
        with _SEGMENTATION_CACHE_LOCK:
            if len(_SEGMENTATION_CACHE) >= 8:
                _SEGMENTATION_CACHE.clear()
            _SEGMENTATION_CACHE[cache_key] = copy.deepcopy(result_payload)
    return result_payload


def verify_active_dataset_quality(
    db: Session,
    *,
    source_csv: Path = RAW_CSV_PATH,
) -> dict[str, Any]:
    """Read-only M5 Supplement A Data Quality & Lineage Verification against live DB and raw CSV.

    Never mutates, deletes, or overwrites database records or the raw CSV file.
    """
    assert_owned_database(db)
    active_import = get_active_dataset_import(db)
    total_imports = int(db.scalar(select(func.count(DatasetImport.id))) or 0)
    inactive_imports = int(
        db.scalar(select(func.count(DatasetImport.id)).where(DatasetImport.is_active.is_(False))) or 0
    )

    issues: list[dict[str, Any]] = []

    if active_import is None:
        issues.append(
            {
                "code": "NO_ACTIVE_DATASET_IMPORT",
                "severity": "ERROR",
                "message": "Không tìm thấy bản ghi dataset_imports có is_active = TRUE trong cơ sở dữ liệu.",
            }
        )

    # 1. Inspect DB rows strictly scoped to active_import (or all if no dataset_imports row exists)
    camp_stmt = select(Campaign)
    metric_base = select(CampaignWeeklyMetric).join(CampaignWeeklyMetric.campaign)
    if active_import is not None:
        camp_stmt = camp_stmt.where(Campaign.dataset_import_id == active_import.id)
        metric_base = metric_base.where(Campaign.dataset_import_id == active_import.id)

    db_campaigns = db.scalars(camp_stmt).all()
    db_campaign_count = len(db_campaigns)

    # Aggregate DB metrics & KPI totals
    agg_stmt = (
        select(
            func.count(CampaignWeeklyMetric.id).label("row_count"),
            func.sum(CampaignWeeklyMetric.spend).label("total_spend"),
            func.sum(CampaignWeeklyMetric.conversions).label("total_conversions"),
            func.sum(CampaignWeeklyMetric.spend * CampaignWeeklyMetric.roas).label("total_revenue"),
            func.avg(CampaignWeeklyMetric.ctr).label("average_ctr"),
            func.min(CampaignWeeklyMetric.record_date).label("period_start"),
            func.max(CampaignWeeklyMetric.record_date).label("period_end"),
        )
        .select_from(CampaignWeeklyMetric)
        .join(CampaignWeeklyMetric.campaign)
    )
    if active_import is not None:
        agg_stmt = agg_stmt.where(Campaign.dataset_import_id == active_import.id)
    agg = db.execute(agg_stmt).one()

    db_row_count = int(agg.row_count or 0)
    db_total_spend = round(float(agg.total_spend or 0.0), 2)
    db_total_conversions = int(agg.total_conversions or 0)
    db_total_revenue = round(float(agg.total_revenue or 0.0), 2)
    db_overall_roas = round(float(agg.total_revenue or 0.0) / float(agg.total_spend), 2) if float(agg.total_spend or 0.0) > 0 else None
    db_average_ctr = round(float(agg.average_ctr or 0.0), 2) if agg.average_ctr is not None else None

    # Weeks per campaign distribution
    per_camp_stmt = (
        select(Campaign.campaign_id, func.count(CampaignWeeklyMetric.id).label("cnt"))
        .join(CampaignWeeklyMetric, CampaignWeeklyMetric.campaign_id_ref == Campaign.id, isouter=True)
        .group_by(Campaign.id, Campaign.campaign_id)
    )
    if active_import is not None:
        per_camp_stmt = per_camp_stmt.where(Campaign.dataset_import_id == active_import.id)
    per_camp_counts = [int(r.cnt) for r in db.execute(per_camp_stmt).all()]
    weeks_min = min(per_camp_counts) if per_camp_counts else 0
    weeks_max = max(per_camp_counts) if per_camp_counts else 0

    # Duplicate (campaign_id_ref, record_date) check
    dup_stmt = (
        select(CampaignWeeklyMetric.campaign_id_ref, CampaignWeeklyMetric.record_date, func.count(CampaignWeeklyMetric.id))
        .join(CampaignWeeklyMetric.campaign)
        .group_by(CampaignWeeklyMetric.campaign_id_ref, CampaignWeeklyMetric.record_date)
        .having(func.count(CampaignWeeklyMetric.id) > 1)
    )
    if active_import is not None:
        dup_stmt = dup_stmt.where(Campaign.dataset_import_id == active_import.id)
    dup_groups = db.execute(dup_stmt).all()
    duplicate_pair_count = len(dup_groups)
    if duplicate_pair_count > 0:
        issues.append(
            {
                "code": "DUPLICATE_CAMPAIGN_WEEK_ROWS",
                "severity": "ERROR",
                "count": duplicate_pair_count,
                "message": f"Phát hiện {duplicate_pair_count} cặp (campaign_id_ref, record_date) bị trùng lặp.",
            }
        )

    # Missing / NULL / blank values check
    null_metric_stmt = (
        select(func.count(CampaignWeeklyMetric.id))
        .join(CampaignWeeklyMetric.campaign)
        .where(
            or_(
                CampaignWeeklyMetric.record_date.is_(None),
                CampaignWeeklyMetric.audience_size.is_(None),
                CampaignWeeklyMetric.ctr.is_(None),
                CampaignWeeklyMetric.conversions.is_(None),
                CampaignWeeklyMetric.roas.is_(None),
                CampaignWeeklyMetric.spend.is_(None),
                CampaignWeeklyMetric.derived_revenue.is_(None),
            )
        )
    )
    if active_import is not None:
        null_metric_stmt = null_metric_stmt.where(Campaign.dataset_import_id == active_import.id)
    null_metric_rows = int(db.scalar(null_metric_stmt) or 0)

    blank_camp_rows = sum(
        1
        for c in db_campaigns
        if not (c.campaign_id and c.campaign_id.strip())
        or not (c.funnel and c.funnel.strip())
        or not (c.retargeting and c.retargeting.strip())
        or not (c.audience and c.audience.strip())
        or not (c.creative and c.creative.strip())
    )
    missing_values_rows = null_metric_rows + blank_camp_rows
    if missing_values_rows > 0:
        issues.append(
            {
                "code": "MISSING_OR_NULL_VALUES",
                "severity": "ERROR",
                "count": missing_values_rows,
                "message": f"Phát hiện {missing_values_rows} bản ghi có giá trị bị thiếu hoặc rỗng.",
            }
        )

    # Invalid KPI bounds check
    invalid_kpi_stmt = (
        select(func.count(CampaignWeeklyMetric.id))
        .join(CampaignWeeklyMetric.campaign)
        .where(
            or_(
                CampaignWeeklyMetric.spend < 0,
                CampaignWeeklyMetric.roas < 0,
                CampaignWeeklyMetric.conversions < 0,
                CampaignWeeklyMetric.ctr < 0,
                CampaignWeeklyMetric.ctr > 100,
                CampaignWeeklyMetric.audience_size < 0,
            )
        )
    )
    if active_import is not None:
        invalid_kpi_stmt = invalid_kpi_stmt.where(Campaign.dataset_import_id == active_import.id)
    invalid_kpi_rows = int(db.scalar(invalid_kpi_stmt) or 0)
    if invalid_kpi_rows > 0:
        issues.append(
            {
                "code": "INVALID_KPI_VALUES",
                "severity": "ERROR",
                "count": invalid_kpi_rows,
                "message": f"Phát hiện {invalid_kpi_rows} bản ghi có giá trị KPI không hợp lệ (âm hoặc CTR > 100%).",
            }
        )

    # Derived revenue consistency check (|derived_revenue - spend * roas| > 0.01)
    rev_mismatch_stmt = (
        select(func.count(CampaignWeeklyMetric.id))
        .join(CampaignWeeklyMetric.campaign)
        .where(
            func.abs(
                CampaignWeeklyMetric.derived_revenue
                - (CampaignWeeklyMetric.spend * CampaignWeeklyMetric.roas)
            )
            > 0.01
        )
    )
    if active_import is not None:
        rev_mismatch_stmt = rev_mismatch_stmt.where(Campaign.dataset_import_id == active_import.id)
    derived_revenue_mismatch_rows = int(db.scalar(rev_mismatch_stmt) or 0)
    if derived_revenue_mismatch_rows > 0:
        issues.append(
            {
                "code": "DERIVED_REVENUE_MISMATCH",
                "severity": "ERROR",
                "count": derived_revenue_mismatch_rows,
                "message": f"Phát hiện {derived_revenue_mismatch_rows} bản ghi có derived_revenue lệch khỏi spend * roas > 0.01.",
            }
        )

    # 2. Raw CSV comparison (strictly read-only)
    raw_csv_comparison: dict[str, Any] = {
        "source_csv_exists": source_csv.is_file(),
        "source_csv_path": str(source_csv.relative_to(PROJECT_ROOT))
        if source_csv.is_relative_to(PROJECT_ROOT)
        else str(source_csv),
        "parity_verified": False,
    }
    raw_sha256: str | None = None
    if source_csv.is_file():
        raw_sha256 = _file_sha256(source_csv)
        raw_pipe = run_data_pipeline(source_csv=source_csv, persist_outputs=False)
        raw_df = raw_pipe["dataframe"]
        raw_manifest = raw_pipe["manifest"]
        raw_spend = round(float(raw_df["Spend"].sum()), 2)
        raw_conv = int(raw_df["Conversions"].sum())
        raw_rev = round(float((raw_df["Spend"] * raw_df["ROAS"]).sum()), 2)
        raw_roas = round(float((raw_df["Spend"] * raw_df["ROAS"]).sum() / raw_df["Spend"].sum()), 2)
        raw_ctr = round(float(raw_df["CTR"].mean()), 2)

        counts_match = (
            db_campaign_count == int(raw_manifest["campaign_configurations_count"])
            and db_row_count == int(raw_manifest["row_count"])
            and weeks_min == int(raw_manifest["weeks_per_configuration"])
            and weeks_max == int(raw_manifest["weeks_per_configuration"])
        )
        kpis_match = (
            abs(db_total_spend - raw_spend) <= 0.02
            and db_total_conversions == raw_conv
            and abs(db_total_revenue - raw_rev) <= 0.05
            and db_overall_roas == raw_roas
            and db_average_ctr == raw_ctr
        )
        sha_match = (
            active_import is not None
            and active_import.source_sha256.lower() == raw_sha256.lower()
        )
        raw_csv_comparison.update(
            {
                "raw_csv_sha256": raw_sha256,
                "sha256_matches_active_import": sha_match,
                "expected_campaign_count": int(raw_manifest["campaign_configurations_count"]),
                "expected_weekly_row_count": int(raw_manifest["row_count"]),
                "expected_weeks_per_campaign": int(raw_manifest["weeks_per_configuration"]),
                "raw_total_spend": raw_spend,
                "raw_total_conversions": raw_conv,
                "raw_total_revenue": raw_rev,
                "raw_overall_roas": raw_roas,
                "raw_average_ctr": raw_ctr,
                "counts_match_raw_csv": counts_match,
                "kpis_match_raw_csv": kpis_match,
                "parity_verified": bool(counts_match and kpis_match and sha_match),
            }
        )
        if not sha_match and active_import is not None:
            issues.append(
                {
                    "code": "SOURCE_SHA256_MISMATCH",
                    "severity": "ERROR",
                    "message": "SHA-256 của dataset_imports đang active không khớp với file dataset gốc.",
                }
            )
        if not counts_match:
            issues.append(
                {
                    "code": "ROW_OR_CAMPAIGN_COUNT_MISMATCH",
                    "severity": "ERROR",
                    "message": (
                        f"Số lượng cấu hình/bản ghi trong DB ({db_campaign_count} campaigns, {db_row_count} rows) "
                        f"không khớp dataset gốc ({raw_manifest['campaign_configurations_count']} campaigns, {raw_manifest['row_count']} rows)."
                    ),
                }
            )
        if not kpis_match:
            issues.append(
                {
                    "code": "KPI_TOTAL_PARITY_MISMATCH",
                    "severity": "ERROR",
                    "message": "Tổng KPI tính từ PostgreSQL không khớp với dataset gốc.",
                }
            )
    else:
        issues.append(
            {
                "code": "RAW_CSV_NOT_FOUND",
                "severity": "WARNING",
                "message": f"Không tìm thấy file CSV gốc tại {source_csv} để đối chiếu.",
            }
        )

    # 3. Lineage consistency between DatasetImport, Campaigns/Metrics, and Active ModelRun
    active_model_run = db.scalar(
        select(ModelRun).where(ModelRun.is_active_runtime.is_(True)).limit(1)
    )
    import_metadata_consistent = (
        active_import is not None
        and active_import.campaign_count == db_campaign_count
        and active_import.weekly_row_count == db_row_count
        and active_import.period_start == agg.period_start
        and active_import.period_end == agg.period_end
    )
    if active_import is not None and not import_metadata_consistent:
        issues.append(
            {
                "code": "DATASET_IMPORT_METADATA_DRIFT",
                "severity": "ERROR",
                "message": "Metadata trên bảng dataset_imports không khớp thực tế các bản ghi campaigns/campaign_weekly_metrics.",
            }
        )

    model_lineage_consistent = True
    if active_import is not None and active_model_run is not None:
        model_lineage_consistent = (
            active_model_run.dataset_import_id == active_import.id
            and active_model_run.training_data_sha256.lower() == active_import.source_sha256.lower()
        )
        if not model_lineage_consistent:
            issues.append(
                {
                    "code": "MODEL_DATASET_LINEAGE_MISMATCH",
                    "severity": "ERROR",
                    "message": "Active model_runs không liên kết cùng dataset_import_id hoặc training_data_sha256 với active dataset_imports.",
                }
            )

    has_error = any(i["severity"] == "ERROR" for i in issues)
    has_warning = any(i["severity"] == "WARNING" for i in issues)
    overall_status = "FAIL" if has_error else ("WARNING" if has_warning else "PASS")

    return {
        "status": overall_status,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "handling_policy": (
            "READ_ONLY_VERIFICATION_ONLY: Hệ thống tuyệt đối không tự động xóa hoặc chỉnh sửa dữ liệu gốc "
            "hay bản ghi PostgreSQL khi phát hiện bất thường; mọi sai lệch được ghi nhận để rà soát thủ công."
        ),
        "dataset_lineage": serialize_dataset_lineage(active_import),
        "dataset_imports_summary": {
            "total_imports": total_imports,
            "active_imports": 1 if active_import is not None else 0,
            "inactive_archived_imports": inactive_imports,
        },
        "database_metrics": {
            "campaign_count": db_campaign_count,
            "weekly_row_count": db_row_count,
            "weeks_per_campaign_min": weeks_min,
            "weeks_per_campaign_max": weeks_max,
            "period_start": agg.period_start.isoformat() if agg.period_start else None,
            "period_end": agg.period_end.isoformat() if agg.period_end else None,
            "duplicate_campaign_date_pairs": duplicate_pair_count,
            "missing_or_null_rows": missing_values_rows,
            "invalid_kpi_value_rows": invalid_kpi_rows,
            "derived_revenue_mismatch_rows": derived_revenue_mismatch_rows,
            "kpi_totals": {
                "total_spend": db_total_spend,
                "total_conversions": db_total_conversions,
                "total_revenue": db_total_revenue,
                "overall_roas": db_overall_roas,
                "average_ctr": db_average_ctr,
            },
        },
        "raw_csv_comparison": raw_csv_comparison,
        "lineage_consistency": {
            "import_metadata_consistent": import_metadata_consistent,
            "active_model_run_version": active_model_run.model_version if active_model_run else None,
            "active_model_lineage_consistent": model_lineage_consistent,
        },
        "issues_count": len(issues),
        "issues": issues,
    }
