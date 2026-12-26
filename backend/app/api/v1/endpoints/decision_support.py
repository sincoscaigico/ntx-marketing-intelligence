"""API routes for Marketing Recommendations, What-If Scenario Explorer, Decision Engine, and Gemini Advisor."""

from app.core.db_ownership import assert_owned_database

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.security import require_permissions
from app.db.session import get_db
from app.schemas.decision_support import (
    DecisionEvaluationRequest,
    DecisionExplanationRequest,
    WhatIfCompareRequest,
    WhatIfScenarioRequest,
)
from app.services.decision_support_service import (
    compare_what_if_scenarios,
    evaluate_deterministic_decision,
    generate_advisor_explanation,
    generate_marketing_recommendations,
    run_what_if_scenario,
)
from app.services.ml_service import MLArtifactError

MARKETING_INTELLIGENCE_GUARD = Depends(
    require_permissions("ml:model:execute")
)

router = APIRouter(
    tags=["decision-support"],
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
)


@router.get("/recommendations", summary="Danh sách khuyến nghị Marketing có dẫn chứng từ Analytics & ML")
@router.get(
    "/decision-support/recommendations",
    summary="Alias Baseline Section 9 cho danh sách khuyến nghị Marketing",
)
def get_recommendations(db: Session = Depends(get_db)) -> dict:
    assert_owned_database(db)
    return generate_marketing_recommendations(db=db)


@router.post("/what-if/scenarios", summary="Chạy mô phỏng kịch bản What-If Scenario Explorer")
@router.post(
    "/decision-support/what-if",
    summary="Alias Baseline Section 9 cho What-If Scenario Explorer",
)
def create_what_if_scenario(
    payload: WhatIfScenarioRequest,
    db: Session = Depends(get_db),
):
    assert_owned_database(db)
    try:
        return run_what_if_scenario(payload, db=db)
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


@router.post("/what-if/scenarios/compare", summary="So sánh nhiều kịch bản What-If trên cùng mô hình & bộ quy tắc")
@router.post(
    "/decision-support/what-if/compare",
    summary="Alias Baseline Section 9 cho so sánh nhiều kịch bản What-If",
)
def compare_scenarios(
    payload: WhatIfCompareRequest,
    db: Session = Depends(get_db),
):
    assert_owned_database(db)
    try:
        return compare_what_if_scenarios(payload, db=db)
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


@router.post("/decisions/evaluate", summary="Đánh giá tất định bằng Decision Engine (Deterministic Rules)")
@router.post(
    "/decision-support/evaluate",
    summary="Alias Baseline Section 9 cho Decision Engine",
)
def evaluate_decision(
    payload: DecisionEvaluationRequest,
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    result = evaluate_deterministic_decision(
        funnel=payload.funnel,
        retargeting=payload.retargeting,
        audience=payload.audience,
        creative=payload.creative,
        spend=payload.spend,
        predicted_roas=payload.predicted_roas,
        predicted_conversions=payload.predicted_conversions,
        historical_blended_roas=payload.historical_blended_roas,
        spend_min_observed=payload.spend_min_observed,
        spend_max_observed=payload.spend_max_observed,
        gross_margin_pct=payload.gross_margin_pct,
        custom_break_even_roas=payload.custom_break_even_roas,
        db=db,
    )
    return {
        "success": True,
        "data": result,
    }


@router.post(
    "/decision-explanations",
    summary="Giải thích kết quả What-If & Decision Engine (Gemini Marketing Advisor kèm Fallback an toàn)",
)
@router.post(
    "/decision-support/explain",
    summary="Alias Baseline Section 9 cho giải thích kết quả What-If & Decision Engine",
)
def create_decision_explanation(
    payload: DecisionExplanationRequest,
    db: Session = Depends(get_db),
):
    assert_owned_database(db)
    try:
        return generate_advisor_explanation(payload, db=db)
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
