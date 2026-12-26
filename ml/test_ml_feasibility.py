"""
ML Feasibility & Benchmark Experiment Script
Tests both Formulation 1 (Configuration-based Estimation) and Formulation 2 (Next-Week Time-Series Forecasting)
with strict data leakage prevention and comparison against baseline models.
"""

from pathlib import Path
import pandas as pd
import numpy as np

from sklearn.model_selection import GroupKFold
from sklearn.linear_model import Ridge, PoissonRegressor
from sklearn.ensemble import RandomForestRegressor, GradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.preprocessing import OneHotEncoder
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline

PROJECT_ROOT = Path(__file__).resolve().parent.parent
csv_path = PROJECT_ROOT / "data" / "raw" / "Coffeeshop_Personalization_Campaign_Data.csv"


def evaluate_predictions(y_true, y_pred, is_roas=False):
    mae = mean_absolute_error(y_true, y_pred)
    rmse = np.sqrt(mean_squared_error(y_true, y_pred))
    r2 = r2_score(y_true, y_pred)
    wape = np.sum(np.abs(y_true - y_pred)) / np.sum(y_true) * 100
    res = {"MAE": mae, "RMSE": rmse, "R2": r2, "WAPE": wape}
    if is_roas:
        mape = np.mean(np.abs((y_true - y_pred) / y_true)) * 100
        res["MAPE"] = mape
    return res


def main():
    df = pd.read_csv(csv_path)
    df["Date_Parsed"] = pd.to_datetime(df["Date"])
    df = df.sort_values(["Campaign_ID", "Date_Parsed"]).reset_index(drop=True)

    print("=" * 80)
    print("1. DATASET PROFILE & TIME SPLIT SETUP")
    print("=" * 80)
    unique_dates = sorted(df["Date_Parsed"].unique())
    print(f"Total Weeks: {len(unique_dates)}")
    split_idx = 40  # 40 weeks train (approx 77%), 12 weeks test (approx 23%)
    train_dates = unique_dates[:split_idx]
    test_dates = unique_dates[split_idx:]
    print(f"Train Date Range: {train_dates[0].strftime('%Y-%m-%d')} to {train_dates[-1].strftime('%Y-%m-%d')} ({len(train_dates)} weeks)")
    print(f"Test Date Range:  {test_dates[0].strftime('%Y-%m-%d')} to {test_dates[-1].strftime('%Y-%m-%d')} ({len(test_dates)} weeks)")

    train_mask = df["Date_Parsed"].isin(train_dates)
    test_mask = df["Date_Parsed"].isin(test_dates)

    train_df = df[train_mask].copy()
    test_df = df[test_mask].copy()

    print(f"Train Rows: {len(train_df)} ({len(train_df)/len(df)*100:.1f}%)")
    print(f"Test Rows:  {len(test_df)} ({len(test_df)/len(df)*100:.1f}%)")

    # ==============================================================================
    # EXPERIMENT 1: CONFIGURATION-BASED ESTIMATION (PRE-CAMPAIGN PLANNING)
    # ==============================================================================
    print("\n" + "=" * 80)
    print("EXPERIMENT 1: CONFIGURATION-BASED ESTIMATION (TEMPORAL SPLIT)")
    print("=" * 80)

    cat_features = ["Funnel", "Retargeting", "Audience", "Creative"]
    num_features = ["Spend", "Audience_Size"]
    all_features = cat_features + num_features

    X_train_exp1 = train_df[all_features]
    X_test_exp1 = test_df[all_features]

    preprocessor = ColumnTransformer(
        transformers=[
            ("cat", OneHotEncoder(drop="first", handle_unknown="ignore"), cat_features),
            ("num", "passthrough", num_features),
        ]
    )

    y_conv_train = train_df["Conversions"].values
    y_conv_test = test_df["Conversions"].values

    print("\n--- TASK A: PREDICTING CONVERSIONS ---")
    b1_conv_pred = np.full_like(y_conv_test, fill_value=np.mean(y_conv_train), dtype=float)
    b1_conv_metrics = evaluate_predictions(y_conv_test, b1_conv_pred)

    conv_group_means = train_df.groupby(cat_features)["Conversions"].mean().to_dict()
    b2_conv_pred = test_df.set_index(cat_features).index.map(conv_group_means).values
    b2_conv_metrics = evaluate_predictions(y_conv_test, b2_conv_pred)

    ridge_conv_pipe = Pipeline([("prep", preprocessor), ("model", Ridge(alpha=1.0))])
    ridge_conv_pipe.fit(X_train_exp1, y_conv_train)
    ridge_conv_pred = np.clip(ridge_conv_pipe.predict(X_test_exp1), 0, None)
    ridge_conv_metrics = evaluate_predictions(y_conv_test, ridge_conv_pred)

    rf_conv_pipe = Pipeline([("prep", preprocessor), ("model", RandomForestRegressor(n_estimators=100, max_depth=6, random_state=42))])
    rf_conv_pipe.fit(X_train_exp1, y_conv_train)
    rf_conv_pred = np.clip(rf_conv_pipe.predict(X_test_exp1), 0, None)
    rf_conv_metrics = evaluate_predictions(y_conv_test, rf_conv_pred)

    gb_conv_pipe = Pipeline([("prep", preprocessor), ("model", GradientBoostingRegressor(n_estimators=100, max_depth=4, random_state=42))])
    gb_conv_pipe.fit(X_train_exp1, y_conv_train)
    gb_conv_pred = np.clip(gb_conv_pipe.predict(X_test_exp1), 0, None)
    gb_conv_metrics = evaluate_predictions(y_conv_test, gb_conv_pred)

    poiss_conv_pipe = Pipeline([("prep", preprocessor), ("model", PoissonRegressor(alpha=1.0, max_iter=300))])
    poiss_conv_pipe.fit(X_train_exp1, y_conv_train)
    poiss_conv_pred = poiss_conv_pipe.predict(X_test_exp1)
    poiss_conv_metrics = evaluate_predictions(y_conv_test, poiss_conv_pred)

    exp1_conv_df = pd.DataFrame([
        {"Model": "Baseline 1: Global Mean", **b1_conv_metrics},
        {"Model": "Baseline 2: Config Group Mean", **b2_conv_metrics},
        {"Model": "Ridge Regression", **ridge_conv_metrics},
        {"Model": "Poisson Regression", **poiss_conv_metrics},
        {"Model": "Random Forest Regressor", **rf_conv_metrics},
        {"Model": "Gradient Boosting Regressor", **gb_conv_metrics},
    ])
    print(exp1_conv_df.to_string(index=False))

    y_roas_train = train_df["ROAS"].values
    y_roas_test = test_df["ROAS"].values

    print("\n--- TASK B: PREDICTING ROAS ---")
    b1_roas_pred = np.full_like(y_roas_test, fill_value=np.mean(y_roas_train), dtype=float)
    b1_roas_metrics = evaluate_predictions(y_roas_test, b1_roas_pred, is_roas=True)

    roas_group_means = train_df.groupby(cat_features)["ROAS"].mean().to_dict()
    b2_roas_pred = test_df.set_index(cat_features).index.map(roas_group_means).values
    b2_roas_metrics = evaluate_predictions(y_roas_test, b2_roas_pred, is_roas=True)

    ridge_roas_pipe = Pipeline([("prep", preprocessor), ("model", Ridge(alpha=1.0))])
    ridge_roas_pipe.fit(X_train_exp1, y_roas_train)
    ridge_roas_pred = ridge_roas_pipe.predict(X_test_exp1)
    ridge_roas_metrics = evaluate_predictions(y_roas_test, ridge_roas_pred, is_roas=True)

    rf_roas_pipe = Pipeline([("prep", preprocessor), ("model", RandomForestRegressor(n_estimators=100, max_depth=6, random_state=42))])
    rf_roas_pipe.fit(X_train_exp1, y_roas_train)
    rf_roas_pred = rf_roas_pipe.predict(X_test_exp1)
    rf_roas_metrics = evaluate_predictions(y_roas_test, rf_roas_pred, is_roas=True)

    gb_roas_pipe = Pipeline([("prep", preprocessor), ("model", GradientBoostingRegressor(n_estimators=100, max_depth=4, random_state=42))])
    gb_roas_pipe.fit(X_train_exp1, y_roas_train)
    gb_roas_pred = gb_roas_pipe.predict(X_test_exp1)
    gb_roas_metrics = evaluate_predictions(y_roas_test, gb_roas_pred, is_roas=True)

    exp1_roas_df = pd.DataFrame([
        {"Model": "Baseline 1: Global Mean", **b1_roas_metrics},
        {"Model": "Baseline 2: Config Group Mean", **b2_roas_metrics},
        {"Model": "Ridge Regression", **ridge_roas_metrics},
        {"Model": "Random Forest Regressor", **rf_roas_metrics},
        {"Model": "Gradient Boosting Regressor", **gb_roas_metrics},
    ])
    print(exp1_roas_df.to_string(index=False))

    print("\n" + "=" * 80)
    print("EXPERIMENT 2: GENERALIZATION TO UNSEEN CAMPAIGNS (4-FOLD GROUP-K-FOLD)")
    print("=" * 80)

    gkf = GroupKFold(n_splits=4)
    groups = df["Campaign_ID"].values
    X_all = df[all_features]

    cv_conv_rf_r2 = []
    cv_conv_base_r2 = []
    cv_roas_rf_r2 = []
    cv_roas_base_r2 = []

    for train_idx, val_idx in gkf.split(X_all, df["Conversions"], groups):
        X_tr, X_val = X_all.iloc[train_idx], X_all.iloc[val_idx]
        y_c_tr, y_c_val = df["Conversions"].iloc[train_idx], df["Conversions"].iloc[val_idx]
        y_r_tr, y_r_val = df["ROAS"].iloc[train_idx], df["ROAS"].iloc[val_idx]
        
        cv_conv_base_r2.append(r2_score(y_c_val, np.full_like(y_c_val, np.mean(y_c_tr))))
        rf_c = Pipeline([("prep", preprocessor), ("model", RandomForestRegressor(n_estimators=50, max_depth=5, random_state=42))])
        rf_c.fit(X_tr, y_c_tr)
        cv_conv_rf_r2.append(r2_score(y_c_val, rf_c.predict(X_val)))
        
        cv_roas_base_r2.append(r2_score(y_r_val, np.full_like(y_r_val, np.mean(y_r_tr))))
        rf_r = Pipeline([("prep", preprocessor), ("model", RandomForestRegressor(n_estimators=50, max_depth=5, random_state=42))])
        rf_r.fit(X_tr, y_r_tr)
        cv_roas_rf_r2.append(r2_score(y_r_val, rf_r.predict(X_val)))

    print("Leave-Campaigns-Out GroupKFold R2 Results:")
    print(f"  - Conversions Baseline R2: {np.mean(cv_conv_base_r2):.4f}")
    print(f"  - Conversions RF Model R2: {np.mean(cv_conv_rf_r2):.4f}")
    print(f"  - ROAS Baseline R2:        {np.mean(cv_roas_base_r2):.4f}")
    print(f"  - ROAS RF Model R2:        {np.mean(cv_roas_rf_r2):.4f}")

    print("\n" + "=" * 80)
    print("EXPERIMENT 3: NEXT-WEEK TIME-SERIES FORECASTING (WITH LAG FEATURES)")
    print("=" * 80)

    df_lag = df.copy()
    df_lag["Conv_lag1"] = df_lag.groupby("Campaign_ID")["Conversions"].shift(1)
    df_lag["ROAS_lag1"] = df_lag.groupby("Campaign_ID")["ROAS"].shift(1)
    df_lag["CTR_lag1"] = df_lag.groupby("Campaign_ID")["CTR"].shift(1)
    df_lag["Spend_lag1"] = df_lag.groupby("Campaign_ID")["Spend"].shift(1)
    df_lag["Conv_roll4"] = df_lag.groupby("Campaign_ID")["Conversions"].shift(1).rolling(4, min_periods=1).mean()
    df_lag["ROAS_roll4"] = df_lag.groupby("Campaign_ID")["ROAS"].shift(1).rolling(4, min_periods=1).mean()

    df_lag = df_lag.dropna().reset_index(drop=True)

    train_mask_lag = df_lag["Date_Parsed"].isin(train_dates)
    test_mask_lag = df_lag["Date_Parsed"].isin(test_dates)

    train_lag_df = df_lag[train_mask_lag].copy()
    test_lag_df = df_lag[test_mask_lag].copy()

    lag_features = ["Conv_lag1", "ROAS_lag1", "CTR_lag1", "Spend_lag1", "Conv_roll4", "ROAS_roll4"]
    exp3_features = all_features + lag_features

    preprocessor_lag = ColumnTransformer(
        transformers=[
            ("cat", OneHotEncoder(drop="first", handle_unknown="ignore"), cat_features),
            ("num", "passthrough", num_features + lag_features),
        ]
    )

    naive_conv_pred = test_lag_df["Conv_lag1"].values
    naive_roas_pred = test_lag_df["ROAS_lag1"].values

    naive_conv_metrics = evaluate_predictions(test_lag_df["Conversions"].values, naive_conv_pred)
    naive_roas_metrics = evaluate_predictions(test_lag_df["ROAS"].values, naive_roas_pred, is_roas=True)

    rf_lag_conv = Pipeline([("prep", preprocessor_lag), ("model", RandomForestRegressor(n_estimators=100, max_depth=6, random_state=42))])
    rf_lag_conv.fit(train_lag_df[exp3_features], train_lag_df["Conversions"].values)
    rf_lag_conv_pred = rf_lag_conv.predict(test_lag_df[exp3_features])
    rf_lag_conv_metrics = evaluate_predictions(test_lag_df["Conversions"].values, rf_lag_conv_pred)

    rf_lag_roas = Pipeline([("prep", preprocessor_lag), ("model", RandomForestRegressor(n_estimators=100, max_depth=6, random_state=42))])
    rf_lag_roas.fit(train_lag_df[exp3_features], train_lag_df["ROAS"].values)
    rf_lag_roas_pred = rf_lag_roas.predict(test_lag_df[exp3_features])
    rf_lag_roas_metrics = evaluate_predictions(test_lag_df["ROAS"].values, rf_lag_roas_pred, is_roas=True)

    print("Conversions Next-Week Forecast:")
    print("  - Naive Persistence (Last Week):", naive_conv_metrics)
    print("  - RF with Lag Features:         ", rf_lag_conv_metrics)

    print("\nROAS Next-Week Forecast:")
    print("  - Naive Persistence (Last Week):", naive_roas_metrics)
    print("  - RF with Lag Features:         ", rf_lag_roas_metrics)

    print("\n" + "=" * 80)
    print("FEATURE IMPORTANCE ANALYSIS (RANDOM FOREST - EXP 1)")
    print("=" * 80)
    prep_fitted = rf_conv_pipe.named_steps["prep"]
    ohe_names = prep_fitted.named_transformers_["cat"].get_feature_names_out(cat_features).tolist()
    feat_names = ohe_names + num_features
    conv_imp = rf_conv_pipe.named_steps["model"].feature_importances_
    roas_imp = rf_roas_pipe.named_steps["model"].feature_importances_

    imp_df = pd.DataFrame({"Feature": feat_names, "Conv_Importance": conv_imp, "ROAS_Importance": roas_imp}).sort_values("Conv_Importance", ascending=False)
    print(imp_df.round(4).to_string(index=False))


if __name__ == "__main__":
    main()
