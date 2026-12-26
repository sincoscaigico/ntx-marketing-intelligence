"""
Dataset Inspection & Audit Script
Project: Marketing Intelligence Platform
File: ml/inspect_dataset.py

Author: Data Analyst & ML Engineer
Description:
    Reads Coffeeshop_Personalization_Campaign_Data.csv using relative paths,
    performs a comprehensive data audit (types, nulls, duplicates, distributions,
    campaign structures, time continuity, cross-tabulations), and exports
    exploratory charts to docs/phase-1/figures/.
"""

import sys
import os
from pathlib import Path
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use("Agg")  # Non-interactive backend for headless execution
import matplotlib.pyplot as plt
import seaborn as sns


def find_dataset_path() -> Path:
    """Locate the dataset file using relative paths from script or project root."""
    possible_paths = [
        Path("data/raw/Coffeeshop_Personalization_Campaign_Data.csv"),
        Path("data/raw/dataset/Coffeeshop_Personalization_Campaign_Data.csv"),
        Path("../data/raw/Coffeeshop_Personalization_Campaign_Data.csv"),
        Path("../data/raw/dataset/Coffeeshop_Personalization_Campaign_Data.csv"),
        Path(__file__).resolve().parent.parent / "data" / "raw" / "Coffeeshop_Personalization_Campaign_Data.csv",
        Path(__file__).resolve().parent.parent / "data" / "raw" / "dataset" / "Coffeeshop_Personalization_Campaign_Data.csv",
    ]

    for p in possible_paths:
        if p.exists() and p.is_file():
            return p.resolve()

    raise FileNotFoundError(
        "Could not find Coffeeshop_Personalization_Campaign_Data.csv in standard locations. "
        "Please ensure the file exists under data/raw/ or data/raw/dataset/."
    )


def audit_dataset(csv_path: Path):
    print("=" * 80)
    print("MARKETING INTELLIGENCE PLATFORM - DATASET AUDIT & EDA")
    print("=" * 80)
    print(f"Dataset path: {csv_path}")
    print(f"File size: {csv_path.stat().st_size:,} bytes")

    df = pd.read_csv(csv_path)

    # 1. Basic Dimensions
    n_rows, n_cols = df.shape
    print(f"\n1. DATA DIMENSIONS:")
    print(f"   - Total rows:    {n_rows:,}")
    print(f"   - Total columns: {n_cols}")

    # 2. Schema and Missing Values
    print(f"\n2. SCHEMA & DATA INTEGRITY:")
    audit_df = pd.DataFrame({
        "Data_Type": df.dtypes.astype(str),
        "Null_Count": df.isnull().sum(),
        "Null_Percent": (df.isnull().sum() / n_rows * 100).round(2),
        "Unique_Values": df.nunique(),
        "Sample_Value": [df[c].iloc[0] for c in df.columns]
    })
    print(audit_df.to_string())

    # 3. Duplicate Rows
    dup_count = df.duplicated().sum()
    print(f"\n3. DUPLICATE ROWS: {dup_count} ({(dup_count / n_rows * 100):.2f}%)")

    # 4. Date & Temporal Continuity
    df["Date_Parsed"] = pd.to_datetime(df["Date"])
    min_date = df["Date_Parsed"].min()
    max_date = df["Date_Parsed"].max()
    unique_dates = df["Date_Parsed"].nunique()
    date_diffs = df.sort_values("Date_Parsed")["Date_Parsed"].drop_duplicates().diff().dropna().unique()

    print(f"\n4. TEMPORAL CONTINUITY:")
    print(f"   - Start date: {min_date.strftime('%Y-%m-%d')}")
    print(f"   - End date:   {max_date.strftime('%Y-%m-%d')}")
    print(f"   - Total unique weekly dates: {unique_dates}")
    print(f"   - Time intervals observed: {[str(d) for d in date_diffs]}")

    # 5. Campaign Architecture & Factorial Design
    unique_campaigns = df["Campaign_ID"].nunique()
    records_per_campaign = df["Campaign_ID"].value_counts()
    print(f"\n5. CAMPAIGN STRUCTURE:")
    print(f"   - Unique Campaign IDs: {unique_campaigns}")
    print(f"   - Records per campaign: min={records_per_campaign.min()}, max={records_per_campaign.max()}, mean={records_per_campaign.mean():.1f}")
    
    # Check factorial design combinations
    combo_cols = ["Funnel", "Retargeting", "Audience", "Creative"]
    campaign_combos = df.groupby("Campaign_ID")[combo_cols].first().reset_index()
    unique_combos = campaign_combos[combo_cols].drop_duplicates()
    expected_combos = 3 * 2 * 3 * 2  # Funnel(3) * Retargeting(2) * Audience(3) * Creative(2) = 36
    print(f"   - Factorial parameters: Funnel(3) x Retargeting(2) x Audience(3) x Creative(2) = {expected_combos} combinations")
    print(f"   - Actual unique campaign configurations: {len(unique_combos)}")
    is_orthogonal = (len(unique_combos) == expected_combos) and (unique_campaigns == expected_combos)
    print(f"   - Design is strictly orthogonal full-factorial: {is_orthogonal}")

    # 6. Categorical Variable Distributions
    print(f"\n6. CATEGORICAL DISTRIBUTIONS:")
    for col in combo_cols:
        counts = df[col].value_counts()
        pcts = (counts / n_rows * 100).round(2)
        print(f"   - {col}:")
        for val, cnt in counts.items():
            print(f"       * {val:15s}: {cnt:5d} ({pcts[val]:.1f}%)")

    # 7. Numerical Summary & Business Metrics
    # Note: Revenue = Spend * ROAS, CPA = Spend / Conversions (when conv > 0)
    df["Revenue"] = df["Spend"] * df["ROAS"]
    num_cols = ["Audience_Size", "CTR", "Conversions", "ROAS", "Spend", "Revenue"]
    
    print(f"\n7. NUMERICAL METRICS SUMMARY:")
    desc = df[num_cols].describe().T
    desc["skew"] = df[num_cols].skew()
    print(desc[["mean", "std", "min", "25%", "50%", "75%", "max", "skew"]].round(2).to_string())

    # Overall totals
    total_spend = df["Spend"].sum()
    total_revenue = df["Revenue"].sum()
    total_conversions = df["Conversions"].sum()
    blended_roas = total_revenue / total_spend
    blended_cpa = total_spend / total_conversions if total_conversions > 0 else np.nan
    avg_ctr = df["CTR"].mean()

    print(f"\n8. MACRO BUSINESS KPIS (OVERALL AGGREGATION):")
    print(f"   - Total Ad Spend:       ${total_spend:,.2f}")
    print(f"   - Total Ad Revenue:     ${total_revenue:,.2f}")
    print(f"   - Blended Portfolio ROAS: {blended_roas:.2f}x")
    print(f"   - Total Conversions:     {total_conversions:,}")
    print(f"   - Blended CPA:          ${blended_cpa:.2f} per conversion")
    print(f"   - Mean Weekly CTR:      {avg_ctr:.2f}%")

    # 9. Factor Impact Breakdown (Creative, Retargeting, Funnel, Audience)
    print(f"\n9. FACTOR IMPACT BREAKDOWN (Means):")
    for factor in combo_cols:
        grouped = df.groupby(factor)[["CTR", "Conversions", "ROAS", "Spend", "Revenue"]].mean()
        print(f"\n   --- Breakdown by {factor} ---")
        print(grouped.round(2).to_string())

    # 10. Save Exploratory Charts
    figures_dir = Path("docs/phase-1/figures")
    if not figures_dir.exists():
        figures_dir = Path(__file__).resolve().parent.parent / "docs" / "phase-1" / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n10. GENERATING EDA FIGURES TO {figures_dir}...")
    generate_eda_charts(df, figures_dir)
    print("   Charts successfully generated!")

    return df


def generate_eda_charts(df: pd.DataFrame, output_dir: Path):
    sns.set_theme(style="whitegrid", palette="muted")
    plt.rcParams.update({"font.size": 11, "figure.autolayout": True})

    # Figure 1: Distribution of key numerical variables
    fig, axes = plt.subplots(2, 2, figsize=(12, 10))
    sns.histplot(df["CTR"], kde=True, ax=axes[0, 0], color="#2563eb", bins=25)
    axes[0, 0].set_title("CTR Distribution (%)", fontweight="bold")
    axes[0, 0].set_xlabel("CTR (%)")

    sns.histplot(df["Conversions"], discrete=True, ax=axes[0, 1], color="#16a34a")
    axes[0, 1].set_title("Conversions Distribution (Weekly Count)", fontweight="bold")
    axes[0, 1].set_xlabel("Conversions")

    sns.histplot(df["ROAS"], kde=True, ax=axes[1, 0], color="#d97706", bins=25)
    axes[1, 0].set_title("ROAS Distribution (x)", fontweight="bold")
    axes[1, 0].set_xlabel("ROAS")

    sns.histplot(df["Spend"], kde=True, ax=axes[1, 1], color="#dc2626", bins=25)
    axes[1, 1].set_title("Weekly Spend Distribution ($)", fontweight="bold")
    axes[1, 1].set_xlabel("Spend ($)")

    fig.suptitle("Distribution of Key Campaign Performance Metrics", fontsize=14, fontweight="bold")
    fig.savefig(output_dir / "01_metric_distributions.png", dpi=180)
    plt.close(fig)

    # Figure 2: Correlation Heatmap
    corr_cols = ["Audience_Size", "CTR", "Conversions", "ROAS", "Spend", "Revenue"]
    corr = df[corr_cols].corr()
    fig, ax = plt.subplots(figsize=(8, 6))
    sns.heatmap(corr, annot=True, fmt=".2f", cmap="coolwarm", vmin=-1, vmax=1, ax=ax, square=True)
    ax.set_title("Pearson Correlation Matrix", fontweight="bold")
    fig.savefig(output_dir / "02_correlation_heatmap.png", dpi=180)
    plt.close(fig)

    # Figure 3: Creative Personalization Lift Analysis (High vs Low)
    fig, axes = plt.subplots(1, 3, figsize=(15, 5))
    sns.boxplot(x="Creative", y="CTR", data=df, ax=axes[0], palette=["#93c5fd", "#2563eb"])
    axes[0].set_title("CTR by Creative Personalization", fontweight="bold")
    axes[0].set_ylabel("CTR (%)")

    sns.boxplot(x="Creative", y="Conversions", data=df, ax=axes[1], palette=["#86efac", "#16a34a"])
    axes[1].set_title("Conversions by Creative Personalization", fontweight="bold")
    axes[1].set_ylabel("Conversions")

    sns.boxplot(x="Creative", y="ROAS", data=df, ax=axes[2], palette=["#fde047", "#ca8a04"])
    axes[2].set_title("ROAS by Creative Personalization", fontweight="bold")
    axes[2].set_ylabel("ROAS")

    fig.suptitle("Impact of Creative Personalization (High vs Low)", fontsize=14, fontweight="bold")
    fig.savefig(output_dir / "03_creative_personalization_lift.png", dpi=180)
    plt.close(fig)

    # Figure 4: Retargeting Strategy (Dynamic vs Standard) by Funnel
    fig, axes = plt.subplots(1, 2, figsize=(14, 5))
    sns.barplot(x="Funnel", y="ROAS", hue="Retargeting", data=df, ax=axes[0], palette="Set2", errorbar="se")
    axes[0].set_title("ROAS across Funnel Stages & Retargeting", fontweight="bold")
    axes[0].set_ylabel("Mean ROAS")

    sns.barplot(x="Funnel", y="Conversions", hue="Retargeting", data=df, ax=axes[1], palette="Set2", errorbar="se")
    axes[1].set_title("Conversions across Funnel Stages & Retargeting", fontweight="bold")
    axes[1].set_ylabel("Mean Conversions")

    fig.suptitle("Funnel & Retargeting Strategy Analysis", fontsize=14, fontweight="bold")
    fig.savefig(output_dir / "04_funnel_retargeting_analysis.png", dpi=180)
    plt.close(fig)

    # Figure 5: Weekly Timeline Trends
    weekly_agg = df.groupby("Date_Parsed").agg({
        "Spend": "sum",
        "Revenue": "sum",
        "Conversions": "sum",
        "ROAS": "mean"
    }).reset_index()

    fig, ax1 = plt.subplots(figsize=(14, 6))
    ax2 = ax1.twinx()
    
    l1 = ax1.plot(weekly_agg["Date_Parsed"], weekly_agg["Spend"], color="#dc2626", label="Total Spend ($)", linewidth=2)
    l2 = ax1.plot(weekly_agg["Date_Parsed"], weekly_agg["Revenue"], color="#16a34a", label="Total Revenue ($)", linewidth=2)
    l3 = ax2.plot(weekly_agg["Date_Parsed"], weekly_agg["ROAS"], color="#2563eb", linestyle="--", label="Mean ROAS (x)", linewidth=2)

    ax1.set_xlabel("Date")
    ax1.set_ylabel("Spend & Revenue ($)", color="#111827")
    ax2.set_ylabel("Mean ROAS (x)", color="#2563eb")
    ax1.set_title("52-Week Portfolio Performance Over Time", fontweight="bold")

    lines = l1 + l2 + l3
    labels = [l.get_label() for l in lines]
    ax1.legend(lines, labels, loc="upper right")

    fig.savefig(output_dir / "05_timeline_trends.png", dpi=180)
    plt.close(fig)


if __name__ == "__main__":
    try:
        csv_file = find_dataset_path()
        audit_dataset(csv_file)
        print("\nDataset audit completed successfully.")
    except Exception as e:
        print(f"\n[ERROR] Audit failed: {e}", file=sys.stderr)
        sys.exit(1)
