"""
Final verification script for Phase 1 document update.
Re-derives all key statistics cited in docs from raw CSV.
"""
from pathlib import Path
import pandas as pd
import numpy as np
from scipy import stats

csv_path = Path("C:/Users/Asus/Desktop/marketing-intelligence-platform/data/raw/Coffeeshop_Personalization_Campaign_Data.csv")
df = pd.read_csv(csv_path)
df["Revenue"] = df["Spend"] * df["ROAS"]

print("=" * 80)
print("VERIFICATION 1: Spend-ROAS correlation (overall and within-group)")
print("=" * 80)

# Overall
r_overall, p_overall = stats.pearsonr(df["Spend"], df["ROAS"])
print(f"Overall Pearson r(Spend, ROAS) = {r_overall:.6f}, p = {p_overall:.6f}")

# Within each of the 36 config groups
configs = df.groupby(["Funnel", "Retargeting", "Audience", "Creative"])
within_corrs = []
for name, grp in configs:
    r, _ = stats.pearsonr(grp["Spend"], grp["ROAS"])
    within_corrs.append(r)
within_corrs = np.array(within_corrs)
print(f"Within-group mean r(Spend, ROAS) = {within_corrs.mean():.6f}")
print(f"Within-group std  = {within_corrs.std():.6f}")
print(f"Within-group min  = {within_corrs.min():.6f}")
print(f"Within-group max  = {within_corrs.max():.6f}")
# Meaning: r = -0.003 means Spend explains ~0.001% of ROAS variance within groups.
print(f"R-squared of within-group mean r: {within_corrs.mean()**2:.6f} ({within_corrs.mean()**2*100:.4f}%)")

print("\n" + "=" * 80)
print("VERIFICATION 2: R² ~0.17-0.20 provenance check")
print("=" * 80)
from sklearn.model_selection import GroupKFold
from sklearn.linear_model import Ridge
from sklearn.ensemble import RandomForestRegressor
from sklearn.preprocessing import OneHotEncoder
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
from sklearn.metrics import r2_score, mean_absolute_error

df["Date_Parsed"] = pd.to_datetime(df["Date"])
df = df.sort_values(["Campaign_ID", "Date_Parsed"]).reset_index(drop=True)
unique_dates = sorted(df["Date_Parsed"].unique())

train_dates = unique_dates[:40]
test_dates = unique_dates[40:]
train_df = df[df["Date_Parsed"].isin(train_dates)]
test_df = df[df["Date_Parsed"].isin(test_dates)]

print(f"Train: {len(train_df)} rows, weeks 1-40 ({train_dates[0].strftime('%Y-%m-%d')} to {train_dates[-1].strftime('%Y-%m-%d')})")
print(f"Test:  {len(test_df)} rows, weeks 41-52 ({test_dates[0].strftime('%Y-%m-%d')} to {test_dates[-1].strftime('%Y-%m-%d')})")
print(f"NO random shuffling. Strict temporal split.")

cat_features = ["Funnel", "Retargeting", "Audience", "Creative"]
num_features = ["Spend", "Audience_Size"]
preprocessor = ColumnTransformer([
    ("cat", OneHotEncoder(drop="first", handle_unknown="ignore"), cat_features),
    ("num", "passthrough", num_features),
])

# Ridge for Conversions
ridge_conv = Pipeline([("prep", preprocessor), ("model", Ridge(alpha=1.0))])
ridge_conv.fit(train_df[cat_features + num_features], train_df["Conversions"])
pred_conv = np.clip(ridge_conv.predict(test_df[cat_features + num_features]), 0, None)
r2_conv = r2_score(test_df["Conversions"], pred_conv)
mae_conv = mean_absolute_error(test_df["Conversions"], pred_conv)

# Ridge for ROAS
ridge_roas = Pipeline([("prep", preprocessor), ("model", Ridge(alpha=1.0))])
ridge_roas.fit(train_df[cat_features + num_features], train_df["ROAS"])
pred_roas = ridge_roas.predict(test_df[cat_features + num_features])
r2_roas = r2_score(test_df["ROAS"], pred_roas)
mae_roas = mean_absolute_error(test_df["ROAS"], pred_roas)

# Baselines
baseline_conv_r2 = r2_score(test_df["Conversions"], np.full(len(test_df), train_df["Conversions"].mean()))
baseline_roas_r2 = r2_score(test_df["ROAS"], np.full(len(test_df), train_df["ROAS"].mean()))

print(f"\nConversions Ridge: R2={r2_conv:.4f}, MAE={mae_conv:.4f} (Baseline Mean R2={baseline_conv_r2:.4f})")
print(f"ROAS Ridge:        R2={r2_roas:.4f}, MAE={mae_roas:.4f} (Baseline Mean R2={baseline_roas_r2:.4f})")
print("Features used: Funnel, Retargeting, Audience, Creative, Spend, Audience_Size")
print("Features NOT used: Revenue, CTR, ROAS (for Conv), Conversions (for ROAS)")

print("\n" + "=" * 80)
print("VERIFICATION 3: ROAS confidence interval basis")
print("=" * 80)

# Per-config ROAS stats across 52 weeks
config_roas = configs["ROAS"].agg(["mean", "std", "count"])
config_roas["sem"] = config_roas["std"] / np.sqrt(config_roas["count"])
config_roas["ci95_half"] = config_roas["sem"] * stats.t.ppf(0.975, df=config_roas["count"]-1)
print("ROAS per-config statistics (first 6 groups):")
print(config_roas.head(6).round(4))
print(f"\nMean of std(ROAS) across configs: {config_roas['std'].mean():.4f}")
print(f"Mean of SEM(ROAS) across configs: {config_roas['sem'].mean():.4f}")
print(f"Mean 95% CI half-width: {config_roas['ci95_half'].mean():.4f}")

# For Dynamic vs Standard specifically
for ret_val in ["Dynamic", "Standard"]:
    subset = df[df["Retargeting"] == ret_val]
    m = subset["ROAS"].mean()
    s = subset["ROAS"].std()
    n = len(subset)
    sem = s / np.sqrt(n)
    ci = sem * stats.t.ppf(0.975, df=n-1)
    print(f"\nRetargeting={ret_val}: mean={m:.4f}, std={s:.4f}, N={n}, SEM={sem:.4f}, 95%CI=[{m-ci:.4f}, {m+ci:.4f}]")

print("\n" + "=" * 80)
print("VERIFICATION 4: Aggregate KPIs from raw CSV")
print("=" * 80)
print(f"Total Spend:       ${df['Spend'].sum():,.2f}")
print(f"Total Revenue:     ${df['Revenue'].sum():,.2f}")
print(f"Blended ROAS:      {df['Revenue'].sum() / df['Spend'].sum():.4f}x")
print(f"Arithmetic Mean ROAS: {df['ROAS'].mean():.4f}x")
print(f"Total Conversions: {df['Conversions'].sum()}")
print(f"Blended CPA:       ${df['Spend'].sum() / df['Conversions'].sum():.2f}")
print(f"Mean CTR:          {df['CTR'].mean():.4f}%")

# Spend range
print(f"\nSpend observed range: [{df['Spend'].min():.2f}, {df['Spend'].max():.2f}]")
print(f"Spend per-config min of mins: {configs['Spend'].min().min():.2f}")
print(f"Spend per-config max of maxes: {configs['Spend'].max().max():.2f}")

# Key lifts recalculated
ctr_low = df[df["Creative"]=="Low"]["CTR"].mean()
ctr_high = df[df["Creative"]=="High"]["CTR"].mean()
conv_low = df[df["Creative"]=="Low"]["Conversions"].mean()
conv_high = df[df["Creative"]=="High"]["Conversions"].mean()
roas_std = df[df["Retargeting"]=="Standard"]["ROAS"].mean()
roas_dyn = df[df["Retargeting"]=="Dynamic"]["ROAS"].mean()
print(f"\nCTR lift (Creative): {ctr_low:.4f}% -> {ctr_high:.4f}%, lift = +{(ctr_high/ctr_low-1)*100:.2f}%")
print(f"Conv lift (Creative): {conv_low:.4f} -> {conv_high:.4f}, lift = +{(conv_high/conv_low-1)*100:.2f}%")
print(f"ROAS lift (Retargeting): {roas_std:.4f}x -> {roas_dyn:.4f}x, lift = +{(roas_dyn/roas_std-1)*100:.2f}%")
