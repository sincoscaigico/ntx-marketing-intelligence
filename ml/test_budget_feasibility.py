"""
Budget Simulator Feasibility Analysis Script
Examines the causal and statistical basis for budget allocation recommendations.
"""

from pathlib import Path
import pandas as pd
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
csv_path = PROJECT_ROOT / "data" / "raw" / "Coffeeshop_Personalization_Campaign_Data.csv"


def main():
    df = pd.read_csv(csv_path)
    df["Revenue"] = df["Spend"] * df["ROAS"]

    print("=" * 80)
    print("1. SPEND DISTRIBUTION AND VARIATION ANALYSIS")
    print("=" * 80)

    # Is Spend experimentally controlled or observational?
    print("\n--- Overall Spend Distribution ---")
    print(df["Spend"].describe())

    print("\n--- Spend Distribution by Campaign (first 6) ---")
    spend_by_camp = df.groupby("Campaign_ID")["Spend"].agg(["mean", "std", "min", "max", "count"])
    print(spend_by_camp.head(6))

    print("\n--- Spend Distribution by Configuration Group ---")
    for grp_name, grp_cols in [("Creative", ["Creative"]), ("Retargeting", ["Retargeting"]), 
                                ("Funnel", ["Funnel"]), ("Audience", ["Audience"])]:
        g = df.groupby(grp_cols)["Spend"].agg(["mean", "std", "min", "max"])
        print(f"\nSpend by {grp_name}:")
        print(g.round(2))

    # Check if Spend varies independently of configuration
    print("\n--- Spend Independence Test ---")
    from scipy import stats
    groups_ret = [df[df["Retargeting"] == r]["Spend"].values for r in df["Retargeting"].unique()]
    f_stat, p_val = stats.f_oneway(*groups_ret)
    print(f"ANOVA Spend ~ Retargeting: F={f_stat:.4f}, p={p_val:.4f}")

    groups_cr = [df[df["Creative"] == c]["Spend"].values for c in df["Creative"].unique()]
    f_stat2, p_val2 = stats.f_oneway(*groups_cr)
    print(f"ANOVA Spend ~ Creative: F={f_stat2:.4f}, p={p_val2:.4f}")

    print("\n" + "=" * 80)
    print("2. SPEND-OUTCOME RELATIONSHIP ANALYSIS")
    print("=" * 80)

    # Correlation between Spend and outcomes within each config group
    print("\n--- Correlation: Spend vs Conversions (per config group) ---")
    configs = df.groupby(["Funnel", "Retargeting", "Audience", "Creative"])
    corr_spend_conv = configs.apply(lambda g: g["Spend"].corr(g["Conversions"]), include_groups=False)
    print(f"Mean correlation across 36 groups: {corr_spend_conv.mean():.4f}")
    print(f"Std:  {corr_spend_conv.std():.4f}")
    print(f"Min:  {corr_spend_conv.min():.4f}")
    print(f"Max:  {corr_spend_conv.max():.4f}")

    print("\n--- Correlation: Spend vs ROAS (per config group) ---")
    corr_spend_roas = configs.apply(lambda g: g["Spend"].corr(g["ROAS"]), include_groups=False)
    print(f"Mean correlation across 36 groups: {corr_spend_roas.mean():.4f}")
    print(f"Std:  {corr_spend_roas.std():.4f}")
    print(f"Min:  {corr_spend_roas.min():.4f}")
    print(f"Max:  {corr_spend_roas.max():.4f}")

    print("\n--- Correlation: Spend vs Revenue (per config group) ---")
    corr_spend_rev = configs.apply(lambda g: g["Spend"].corr(g["Revenue"]), include_groups=False)
    print(f"Mean correlation across 36 groups: {corr_spend_rev.mean():.4f}")
    print(f"Std:  {corr_spend_rev.std():.4f}")

    # Overall correlations
    print("\n--- Overall Pearson Correlations ---")
    print(f"Spend vs Conversions: {df['Spend'].corr(df['Conversions']):.4f}")
    print(f"Spend vs ROAS:        {df['Spend'].corr(df['ROAS']):.4f}")
    print(f"Spend vs CTR:         {df['Spend'].corr(df['CTR']):.4f}")
    print(f"Spend vs Revenue:     {df['Spend'].corr(df['Revenue']):.4f}")

    print("\n" + "=" * 80)
    print("3. EXTRAPOLATION RISK ASSESSMENT")
    print("=" * 80)

    print("\n--- Spend Range per Configuration Group ---")
    spend_range = configs["Spend"].agg(["min", "max", "mean", "std"])
    print(f"Global min Spend across all groups: ${spend_range['min'].min():.2f}")
    print(f"Global max Spend across all groups: ${spend_range['max'].max():.2f}")
    print(f"Mean of group-level min Spend: ${spend_range['min'].mean():.2f}")
    print(f"Mean of group-level max Spend: ${spend_range['max'].mean():.2f}")

    # Check what happens at spend quantiles
    print("\n--- Outcome at Spend Quantiles (All Data) ---")
    df["Spend_Q"] = pd.qcut(df["Spend"], q=5, labels=["Q1 (Lowest)", "Q2", "Q3", "Q4", "Q5 (Highest)"])
    q_analysis = df.groupby("Spend_Q", observed=True).agg({
        "Conversions": "mean",
        "ROAS": "mean",
        "Revenue": "mean",
        "Spend": ["mean", "min", "max"]
    }).round(4)
    print(q_analysis)

    # Check within Dynamic Retargeting specifically
    print("\n--- Outcome at Spend Quantiles (Dynamic Retargeting Only) ---")
    df_dyn = df[df["Retargeting"] == "Dynamic"].copy()
    df_dyn["Spend_Q"] = pd.qcut(df_dyn["Spend"], q=5, labels=["Q1", "Q2", "Q3", "Q4", "Q5"])
    q_dyn = df_dyn.groupby("Spend_Q", observed=True).agg({
        "Conversions": "mean",
        "ROAS": "mean",
    }).round(4)
    print(q_dyn)

    print("\n" + "=" * 80)
    print("4. ROAS STABILITY AND DIMINISHING RETURNS CHECK")
    print("=" * 80)

    print("\n--- ROAS Stability Across Spend Quartiles Within Config Groups ---")
    def roas_by_spend_quartile(grp):
        if len(grp) < 8:
            return pd.Series({"Q1_ROAS": np.nan, "Q4_ROAS": np.nan})
        grp = grp.sort_values("Spend")
        q1 = grp.iloc[:len(grp)//4]["ROAS"].mean()
        q4 = grp.iloc[-len(grp)//4:]["ROAS"].mean()
        return pd.Series({"Q1_ROAS": q1, "Q4_ROAS": q4, "Diff": q4 - q1})

    roas_stability = configs.apply(roas_by_spend_quartile, include_groups=False)
    print(f"Mean ROAS at lowest spend quartile:  {roas_stability['Q1_ROAS'].mean():.4f}")
    print(f"Mean ROAS at highest spend quartile: {roas_stability['Q4_ROAS'].mean():.4f}")
    print(f"Mean Diff (Q4 - Q1): {roas_stability['Diff'].mean():.4f}")
    print(f"Std of Diff: {roas_stability['Diff'].std():.4f}")

    print("\n--- Expected Revenue If Budget Reallocated (Naive Calculation) ---")
    config_stats = configs.agg({
        "ROAS": "mean",
        "Conversions": "mean",
        "Spend": ["mean", "sum"],
        "Revenue": "sum"
    }).round(4)
    config_stats.columns = ["_".join(c) for c in config_stats.columns]
    config_stats = config_stats.sort_values("ROAS_mean", ascending=False)
    print("Top 5 configs by mean ROAS:")
    print(config_stats[["ROAS_mean", "Conversions_mean", "Spend_mean", "Revenue_sum"]].head(5))
    print("\nBottom 5 configs by mean ROAS:")
    print(config_stats[["ROAS_mean", "Conversions_mean", "Spend_mean", "Revenue_sum"]].tail(5))

    print("\n" + "=" * 80)
    print("5. WHAT THE DATA ACTUALLY SUPPORTS VS WHAT IT DOES NOT")
    print("=" * 80)
    total_budget = df["Spend"].sum()
    total_revenue = df["Revenue"].sum()
    print(f"Total observed budget: ${total_budget:,.2f}")
    print(f"Total observed revenue: ${total_revenue:,.2f}")
    print(f"Overall ROAS: {total_revenue/total_budget:.4f}x")

    dyn_roas_mean = df[df["Retargeting"] == "Dynamic"]["ROAS"].mean()
    std_roas_mean = df[df["Retargeting"] == "Standard"]["ROAS"].mean()
    print(f"\nDynamic Retargeting mean ROAS: {dyn_roas_mean:.4f}x")
    print(f"Standard Retargeting mean ROAS: {std_roas_mean:.4f}x")
    print(f"Hypothetical revenue if all ${total_budget:,.2f} went to Dynamic: ${total_budget * dyn_roas_mean:,.2f}")
    print(f"That is a {((dyn_roas_mean / (total_revenue/total_budget)) - 1)*100:.2f}% increase IF (big IF):")
    print(f"  - ROAS remains {dyn_roas_mean:.2f}x at double the spend level")
    print(f"  - No audience saturation or overlap effects")
    print(f"  - No diminishing returns at higher budget levels")
    print(f"  - Market conditions remain identical")


if __name__ == "__main__":
    main()
