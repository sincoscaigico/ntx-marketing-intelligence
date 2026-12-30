"""
Independent Metric Verification Script
Reads raw CSV directly and recalculates all metrics with high precision.
"""

from pathlib import Path
import pandas as pd
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
csv_path = REPO_ROOT / "data" / "raw" / "Coffeeshop_Personalization_Campaign_Data.csv"
print("Reading raw CSV from:", csv_path)

df = pd.read_csv(csv_path)

print("\n" + "=" * 80)
print("1. DATA INTEGRITY & SHAPE VERIFICATION")
print("=" * 80)
n_rows, n_cols = df.shape
print(f"Total Rows: {n_rows}")
print(f"Total Columns: {n_cols}")
print("Column Names & Types:")
for col, dtype in df.dtypes.items():
    print(f"  - {col}: {dtype}")

missing = df.isnull().sum()
print("\nMissing values per column:")
for col, val in missing.items():
    print(f"  - {col}: {val}")

duplicates = df.duplicated().sum()
print(f"\nDuplicate rows: {duplicates}")

print("\n" + "=" * 80)
print("2. RECORD COUNTS PER GROUP")
print("=" * 80)
for col in ["Creative", "Retargeting", "Funnel", "Audience"]:
    vc = df[col].value_counts()
    print(f"Group: {col}")
    for k, v in vc.items():
        print(f"  * {k}: {v} records ({v/n_rows*100:.2f}%)")

cross_cr_ret = pd.crosstab(df["Creative"], df["Retargeting"])
print("\nCross-tab Creative x Retargeting:")
print(cross_cr_ret)

print("\n" + "=" * 80)
print("3. METRICS RECALCULATION & COMPARISON")
print("=" * 80)

# CTR by Creative
ctr_by_cr = df.groupby("Creative")["CTR"].agg(["mean", "std", "count"])
print("\n--- CTR by Creative ---")
print(ctr_by_cr)
ctr_low = ctr_by_cr.loc["Low", "mean"]
ctr_high = ctr_by_cr.loc["High", "mean"]
ctr_abs_diff = ctr_high - ctr_low
ctr_rel_diff = (ctr_high - ctr_low) / ctr_low * 100
print(f"Low: {ctr_low:.6f}%")
print(f"High: {ctr_high:.6f}%")
print(f"Absolute Difference (High - Low): {ctr_abs_diff:+.6f}%")
print(f"Relative Difference (Lift): {ctr_rel_diff:+.4f}%")

# Conversions by Creative
conv_by_cr = df.groupby("Creative")["Conversions"].agg(["mean", "std", "sum", "count"])
print("\n--- Conversions by Creative ---")
print(conv_by_cr)
conv_low = conv_by_cr.loc["Low", "mean"]
conv_high = conv_by_cr.loc["High", "mean"]
conv_abs_diff = conv_high - conv_low
conv_rel_diff = (conv_high - conv_low) / conv_low * 100
print(f"Low: {conv_low:.6f}")
print(f"High: {conv_high:.6f}")
print(f"Absolute Difference (High - Low): {conv_abs_diff:+.6f}")
print(f"Relative Difference (Lift): {conv_rel_diff:+.4f}%")

# ROAS by Retargeting
roas_by_ret = df.groupby("Retargeting")["ROAS"].agg(["mean", "std", "count"])
print("\n--- ROAS by Retargeting ---")
print(roas_by_ret)
roas_std = roas_by_ret.loc["Standard", "mean"]
roas_dyn = roas_by_ret.loc["Dynamic", "mean"]
roas_abs_diff = roas_dyn - roas_std
roas_rel_diff = (roas_dyn - roas_std) / roas_std * 100
print(f"Standard: {roas_std:.6f}x")
print(f"Dynamic: {roas_dyn:.6f}x")
print(f"Absolute Difference (Dynamic - Standard): {roas_abs_diff:+.6f}x")
print(f"Relative Difference (Lift): {roas_rel_diff:+.4f}%")

# Spend by Creative
spend_by_cr = df.groupby("Creative")["Spend"].agg(["mean", "std", "sum"])
print("\n--- Spend by Creative ---")
print(spend_by_cr)
spend_cr_low = spend_by_cr.loc["Low", "mean"]
spend_cr_high = spend_by_cr.loc["High", "mean"]
print(f"Low: ${spend_cr_low:.4f}")
print(f"High: ${spend_cr_high:.4f}")
print(f"Diff: ${spend_cr_high - spend_cr_low:+.4f} ({(spend_cr_high - spend_cr_low)/spend_cr_low*100:+.2f}%)")

# Spend by Retargeting
spend_by_ret = df.groupby("Retargeting")["Spend"].agg(["mean", "std", "sum"])
print("\n--- Spend by Retargeting ---")
print(spend_by_ret)
spend_ret_std = spend_by_ret.loc["Standard", "mean"]
spend_ret_dyn = spend_by_ret.loc["Dynamic", "mean"]
print(f"Standard: ${spend_ret_std:.4f}")
print(f"Dynamic: ${spend_ret_dyn:.4f}")
print(f"Diff: ${spend_ret_dyn - spend_ret_std:+.4f} ({(spend_ret_dyn - spend_ret_std)/spend_ret_std*100:+.2f}%)")

# Spend by (Creative x Retargeting)
spend_by_cr_ret = df.groupby(["Creative", "Retargeting"])["Spend"].agg(["mean", "std", "sum", "count"])
print("\n--- Spend by (Creative x Retargeting) ---")
print(spend_by_cr_ret)

print("\n" + "=" * 80)
print("4. CPA VERIFICATION & SENSITIVITY ANALYSIS")
print("=" * 80)
# Zero conversions check
zero_conv_count = (df["Conversions"] == 0).sum()
zero_conv_pct = zero_conv_count / n_rows * 100
print(f"Rows with Conversions == 0: {zero_conv_count} / {n_rows} ({zero_conv_pct:.2f}%)")
print("Zero conversions breakdown by Creative:")
print(df.groupby("Creative")["Conversions"].apply(lambda s: (s == 0).sum()))

# Definition A: Group-level Blended CPA = sum(Spend) / sum(Conversions)
print("\n--- Definition A: Group-level Blended CPA = sum(Spend) / sum(Conversions) ---")
blended_cpa_portfolio = df["Spend"].sum() / df["Conversions"].sum()
print(f"Overall Portfolio Blended CPA: ${blended_cpa_portfolio:.4f}")

cpa_by_cr_blended = df.groupby("Creative").apply(lambda g: g["Spend"].sum() / g["Conversions"].sum())
print("Blended CPA by Creative:")
for k, v in cpa_by_cr_blended.items():
    print(f"  * {k}: ${v:.4f}")
cpa_cr_diff_abs = cpa_by_cr_blended["High"] - cpa_by_cr_blended["Low"]
cpa_cr_diff_rel = cpa_cr_diff_abs / cpa_by_cr_blended["Low"] * 100
print(f"  Creative Diff (High vs Low): ${cpa_cr_diff_abs:+.4f} ({cpa_cr_diff_rel:+.2f}%)")

cpa_by_ret_blended = df.groupby("Retargeting").apply(lambda g: g["Spend"].sum() / g["Conversions"].sum())
print("\nBlended CPA by Retargeting:")
for k, v in cpa_by_ret_blended.items():
    print(f"  * {k}: ${v:.4f}")
cpa_ret_diff_abs = cpa_by_ret_blended["Dynamic"] - cpa_by_ret_blended["Standard"]
cpa_ret_diff_rel = cpa_ret_diff_abs / cpa_by_ret_blended["Standard"] * 100
print(f"  Retargeting Diff (Dynamic vs Standard): ${cpa_ret_diff_abs:+.4f} ({cpa_ret_diff_rel:+.2f}%)")

cpa_by_cr_ret_blended = df.groupby(["Creative", "Retargeting"]).apply(lambda g: g["Spend"].sum() / g["Conversions"].sum())
print("\nBlended CPA by (Creative x Retargeting):")
print(cpa_by_cr_ret_blended)

# Definition B: Row-level CPA on non-zero conversions: mean(Spend / Conversions for Conversions > 0)
df_nonzero = df[df["Conversions"] > 0].copy()
df_nonzero["Row_CPA"] = df_nonzero["Spend"] / df_nonzero["Conversions"]
print(f"\n--- Definition B: Row-level mean CPA on non-zero rows (N={len(df_nonzero)}) ---")
print(f"Overall Non-Zero Row-level Mean CPA: ${df_nonzero['Row_CPA'].mean():.4f}")
print("Row-level Mean CPA by Creative:")
print(df_nonzero.groupby("Creative")["Row_CPA"].agg(["mean", "median", "std", "count"]))
print("Row-level Mean CPA by Retargeting:")
print(df_nonzero.groupby("Retargeting")["Row_CPA"].agg(["mean", "median", "std", "count"]))

print("\n" + "=" * 80)
print("5. REVENUE & BLENDED ROAS VERIFICATION")
print("=" * 80)
# Revenue = Spend * ROAS
df["Revenue"] = df["Spend"] * df["ROAS"]
tot_spend = df["Spend"].sum()
tot_revenue = df["Revenue"].sum()
blended_roas = tot_revenue / tot_spend
arithmetic_mean_roas = df["ROAS"].mean()

print(f"Total Spend:   ${tot_spend:,.4f}")
print(f"Total Revenue: ${tot_revenue:,.4f}")
print(f"Blended ROAS (Total Revenue / Total Spend): {blended_roas:.6f}x")
print(f"Arithmetic Mean ROAS (mean of ROAS column): {arithmetic_mean_roas:.6f}x")
print(f"Difference (Blended ROAS - Arithmetic Mean): {blended_roas - arithmetic_mean_roas:+.6f}x")

roas_by_ret_blended = df.groupby("Retargeting").apply(lambda g: (g["Spend"] * g["ROAS"]).sum() / g["Spend"].sum())
print("\nBlended ROAS by Retargeting:")
for k, v in roas_by_ret_blended.items():
    print(f"  * {k}: {v:.6f}x (Arithmetic mean: {roas_by_ret.loc[k, 'mean']:.6f}x)")

print("\n" + "=" * 80)
print("6. FORMAT & UNIT CHECKS")
print("=" * 80)
print(f"CTR: range [{df['CTR'].min():.2f}%, {df['CTR'].max():.2f}%], type: {df['CTR'].dtype}")
print(f"ROAS: range [{df['ROAS'].min():.2f}x, {df['ROAS'].max():.2f}x], type: {df['ROAS'].dtype}")
print(f"Spend: range [${df['Spend'].min():.2f}, ${df['Spend'].max():.2f}], type: {df['Spend'].dtype}")
print(f"Conversions: range [{df['Conversions'].min()}, {df['Conversions'].max()}], type: {df['Conversions'].dtype}")
