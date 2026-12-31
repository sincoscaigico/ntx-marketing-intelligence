"""Reproduce extended marketing experiments (Table 4.5, Factorial/Retargeting OLS, and paired tests)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import app.services.ml_service as ml  # noqa: E402


def main() -> None:
    ml.ML_BENCHMARKS_BACKEND_LOCKED = False
    result = ml.run_m5_3_model_benchmark_suite(persist_experiment_artifact=False)
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
