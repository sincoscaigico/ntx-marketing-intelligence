"""Tests for Phase E: Marketing Recommendation, What-If Scenario Explorer, Decision Engine, and Gemini Advisor."""

def test_recommendations_endpoint(client):
    resp = client.get("/api/v1/recommendations")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["success"] is True
    assert payload["total_recommendations"] >= 3
    first = payload["recommendations"][0]
    assert "content" in first
    assert "rationale" in first
    assert "supporting_evidence" in first
    assert "applicable_scope" in first
    assert "confidence_and_limitations" in first


def test_what_if_scenario_separates_evidence_classes(client):
    resp = client.post(
        "/api/v1/what-if/scenarios",
        json={
            "campaign_id": "CAMP_01",
            "spend": 250.0,
            "roas_assumption_mode": "historical_config_blended",
            "scenario_name": "Test Scenario 1",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["readiness_status"] == "READY"
    assert body["historical_observed_baseline"]["evidence_class"] == "observed_and_derived_historical"
    assert body["simulated_reference_math"]["evidence_class"] == "simulated_formula_math"
    assert body["ml_prediction"]["evidence_class"] == "ml_predicted_and_derived"
    assert body["decision_engine"]["status"] in {"RECOMMEND", "MAINTAIN", "ADJUST", "CAUTION"}
    assert body["decision_engine"]["thresholds_are_provisional"] is True


def test_what_if_extrapolation_triggers_caution_and_warning(client):
    resp = client.post(
        "/api/v1/what-if/scenarios",
        json={
            "funnel": "TOFU",
            "retargeting": "Standard",
            "audience": "Custom",
            "creative": "Low",
            "spend": 600.0,
            "scenario_name": "High Extrapolation Scenario",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["readiness_status"] == "OUT_OF_HISTORICAL_RANGE"
    assert body["decision_engine"]["status"] == "CAUTION"
    assert len(body["warnings"]) >= 1


def test_what_if_compare_scenarios(client):
    resp = client.post(
        "/api/v1/what-if/scenarios/compare",
        json={
            "scenarios": [
                {
                    "funnel": "MOFU",
                    "retargeting": "Standard",
                    "audience": "Custom",
                    "creative": "Low",
                    "spend": 200.0,
                    "scenario_name": "Baseline Standard Low",
                },
                {
                    "funnel": "MOFU",
                    "retargeting": "Dynamic",
                    "audience": "Custom",
                    "creative": "High",
                    "spend": 200.0,
                    "scenario_name": "Upgraded Dynamic High",
                },
            ]
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["scenario_count"] == 2
    s1, s2 = body["scenarios"]
    assert s2["ml_prediction"]["predicted_roas"] > s1["ml_prediction"]["predicted_roas"]
    assert s2["ml_prediction"]["predicted_conversions"] > s1["ml_prediction"]["predicted_conversions"]


def test_decision_engine_evaluate_endpoint(client):
    resp = client.post(
        "/api/v1/decisions/evaluate",
        json={
            "funnel": "BOFU",
            "retargeting": "Dynamic",
            "audience": "Lookalike_1%",
            "creative": "High",
            "spend": 220.0,
            "predicted_roas": 3.1,
            "predicted_conversions": 1.8,
        },
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["status"] == "RECOMMEND"
    assert data["rule_set_version"] == "1.0.0-provisional"


def test_decision_explanation_safe_fallback_without_api_key(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    resp = client.post(
        "/api/v1/decision-explanations",
        json={
            "scenario_request": {
                "funnel": "MOFU",
                "retargeting": "Dynamic",
                "audience": "Custom",
                "creative": "High",
                "spend": 240.0,
                "scenario_name": "Advisor Test Scenario",
            },
            "user_question": "Tại sao kịch bản này được khuyến nghị?",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["gemini_status"] == "UNAVAILABLE_FALLBACK_USED"
    exp = body["explanation"]
    assert {"title", "summary", "analysis", "reasons", "actions", "risks", "limitations"}.issubset(exp.keys())
    assert body["authoritative_decision_status"] == body["validated_scenario_result"]["decision_engine"]["status"]


def test_gemini_payload_validator_rejects_contradictory_or_malformed_output():
    from app.services.decision_support_service import _validate_gemini_explanation_payload

    valid_payload = {
        "title": "Đánh giá kịch bản — Trạng thái: CAUTION",
        "summary": "Decision Engine xếp loại kịch bản ở mức 'CAUTION'.",
        "analysis": "Phân tích chi tiết trong phạm vi dữ liệu.",
        "reasons": ["Lý do 1"],
        "actions": ["Hành động 1"],
        "risks": ["Rủi ro 1"],
        "limitations": ["Giới hạn 1"],
    }
    assert _validate_gemini_explanation_payload(valid_payload, authoritative_status="CAUTION") is not None

    # Rejects payload that claims 'RECOMMEND' when authoritative status is 'CAUTION'
    contradictory = {
        **valid_payload,
        "title": "Đánh giá kịch bản — Trạng thái: RECOMMEND",
        "summary": "Kịch bản được xếp loại 'RECOMMEND'.",
    }
    assert _validate_gemini_explanation_payload(contradictory, authoritative_status="CAUTION") is None

    # Rejects payload where list fields are not lists of strings
    malformed = {**valid_payload, "reasons": "Not a list"}
    assert _validate_gemini_explanation_payload(malformed, authoritative_status="CAUTION") is None
