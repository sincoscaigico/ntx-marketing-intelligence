"""Reproduce extended marketing experiments (Table 4.5, Factorial/Retargeting OLS, and Holdout paired tests)."""

import json
import sys
from pathlib import Path

import joblib
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import app.services.data_pipeline_service as dp  # noqa: E402
import app.services.ml_service as ml  # noqa: E402


def _run_holdout_paired_tests() -> dict:
    """Reproduce Holdout Weeks 41-52 paired Bootstrap (B=2000, B=5000) and paired t-tests."""
    df = dp.run_data_pipeline(source_csv=ml.RAW_CSV_PATH, persist_outputs=False)["dataframe"]
    weeks = sorted(df["Date_Parsed"].unique())
    train = df[df["Date_Parsed"].isin(weeks[:40])]
    test = df[df["Date_Parsed"].isin(weeks[40:])]
    models = joblib.load(ml.BUNDLE_PATH)["models"]
    keys = ["Funnel", "Retargeting", "Audience", "Creative"]

    paired_results = {}
    for target, model_key in (("Conversions", "cfg_conversions"), ("ROAS", "cfg_roas")):
        base = test.join(train.groupby(keys)[target].mean().rename("base"), on=keys)["base"]
        pred = np.clip(models[model_key].predict(test[ml.CAT_FEATURES + ml.NUM_FEATURES_CONFIG]), 0, None)
        paired_results[target.lower()] = {
            f"B_{n_boot}": ml._paired_bootstrap_mse_test(
                test[target].values, pred, base.values, n_boot=n_boot
            )
            for n_boot in (2000, 5000)
        }
    return paired_results


def main() -> None:
    ml.ML_BENCHMARKS_BACKEND_LOCKED = False
    result = ml.run_m5_3_model_benchmark_suite(persist_experiment_artifact=False)
    result["holdout_weeks_41_to_52_paired_tests"] = _run_holdout_paired_tests()
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
