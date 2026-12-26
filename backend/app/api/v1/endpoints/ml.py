"""API endpoints for Machine Learning Model Metadata, PostgreSQL ML Registry, and Campaign Outcome Predictions."""

from app.core.db_ownership import assert_owned_database

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.security import require_permissions
from app.db.session import get_db
from app.schemas.ml import CampaignPredictionRequest, CampaignPredictionResponse
from app.services.ml_service import (
    ML_BENCHMARKS_BACKEND_LOCKED,
    MLArtifactError,
    compute_global_explainability_and_uncertainty,
    evaluate_multi_horizon_and_poisson_experiment,
    get_ml_registry_overview,
    get_model_catalog_metadata,
    predict_campaign_outcomes,
)

MARKETING_INTELLIGENCE_GUARD = Depends(
    require_permissions("ml:model:execute")
)

router = APIRouter(
    prefix="/ml",
    tags=["machine-learning"],
)


@router.get(
    "/models",
    summary="Thông tin phiên bản mô hình ML, kết quả đánh giá và giới hạn",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
)
@router.get(
    "/metadata",
    summary="Alias Baseline Section 9 cho thông tin mô hình ML",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
)
def get_ml_models(db: Session = Depends(get_db)):
    assert_owned_database(db)
    try:
        return {
            "success": True,
            "data": get_model_catalog_metadata(db=db),
        }
    except MLArtifactError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "success": False,
                "status": "MODEL_UNAVAILABLE",
                "error_code": exc.error_code,
                "detail": exc.public_detail,
            },
        )


@router.get(
    "/registry",
    summary="Trạng thái PostgreSQL ML Model Registry (model_runs & model_evaluations)",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
)
def get_ml_registry(db: Session = Depends(get_db)):
    assert_owned_database(db)
    return {
        "success": True,
        "data": get_ml_registry_overview(db=db),
    }


@router.get(
    "/diagnostics",
    summary="Đánh giá mô hình đa tầm nhìn (1w, 4w, 12w) và thực nghiệm Poisson có kiểm soát (M5.2)",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
)
@router.get(
    "/evaluation-horizons",
    summary="Alias cho đánh giá mô hình đa tầm nhìn (1w, 4w, 12w) và thực nghiệm Poisson",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
)
def get_ml_diagnostics(db: Session = Depends(get_db)):
    assert_owned_database(db)
    try:
        return {
            "success": True,
            "data": evaluate_multi_horizon_and_poisson_experiment(db=db),
        }
    except MLArtifactError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "success": False,
                "status": "MODEL_UNAVAILABLE",
                "error_code": exc.error_code,
                "detail": exc.public_detail,
            },
        )


@router.get(
    "/benchmarks",
    summary="M5.3 Machine Learning Benchmarking & Model Selection (temporarily disabled)",
)
@router.get(
    "/benchmark",
    summary="Alias cho M5.3 Machine Learning Benchmarking & Model Selection (temporarily disabled)",
)
def get_ml_benchmarks():
    # Authoritative fail-closed lock: zero DB session, zero deny-audit commit, zero artifact writes.
    # Re-enabling requires restoring MARKETING_INTELLIGENCE_GUARD, db: Session = Depends(get_db),
    # and assert_owned_database(db) before calling run_m5_3_model_benchmark_suite.
    if ML_BENCHMARKS_BACKEND_LOCKED or True:
        return JSONResponse(
            status_code=503,
            content={
                "success": False,
                "status": "BENCHMARKS_LOCKED",
                "error_code": "ML_BENCHMARKS_LOCKED",
                "detail": "Model benchmark suite is temporarily disabled.",
            },
        )


@router.get(
    "/explainability",
    summary="M5.4 Explainable AI, Feature Importance, Permutation Importance, Interpretation Safety & Split Conformal Assessment",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
)
@router.get(
    "/explain",
    summary="Alias cho M5.4 Explainable AI & Split Conformal Reliability Assessment",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
)
def get_ml_explainability(db: Session = Depends(get_db)):
    assert_owned_database(db)
    try:
        return {
            "success": True,
            "data": compute_global_explainability_and_uncertainty(db=db),
        }
    except MLArtifactError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "success": False,
                "status": "MODEL_UNAVAILABLE",
                "error_code": exc.error_code,
                "detail": exc.public_detail,
            },
        )


@router.post(
    "/predictions",
    response_model=CampaignPredictionResponse,
    summary="Dự đoán Conversions và ROAS ở cấp campaign-week",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
)
@router.post(
    "/predict",
    response_model=CampaignPredictionResponse,
    summary="Alias Baseline Section 9 cho dự đoán Conversions và ROAS",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
)
def run_ml_prediction(
    payload: CampaignPredictionRequest,
    db: Session = Depends(get_db),
):
    assert_owned_database(db)
    try:
        result = predict_campaign_outcomes(payload, db=db)
        return CampaignPredictionResponse.model_validate(result)
    except MLArtifactError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "success": False,
                "status": "MODEL_UNAVAILABLE",
                "error_code": exc.error_code,
                "detail": exc.public_detail,
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
