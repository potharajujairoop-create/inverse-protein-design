"""Tests for quarantined synthetic mock property predictors."""

import pytest
from property_prediction.mock import (
    MockThermostabilityPredictor,
    MockSolubilityPredictor,
)
from backend.schemas.property import build_candidate_property_prediction


def test_mock_thermostability_predictor_metadata_and_mock_flag():
    """MockThermostabilityPredictor must expose mock identification and naming."""
    pred = MockThermostabilityPredictor()
    assert pred.predictor_name == "mock_thermostability_predictor"
    assert "mock" in pred.predictor_version
    assert pred.is_mock is True
    assert pred.prediction_type == "thermostability"
    assert pred.method_category == "computational_heuristic"
    assert "test double only" in pred.score_interpretation
    assert pred.units == "°C"
    assert pred.higher_is_better is True


def test_mock_solubility_predictor_metadata_and_mock_flag():
    """MockSolubilityPredictor must expose mock identification and naming."""
    pred = MockSolubilityPredictor()
    assert pred.predictor_name == "mock_solubility_predictor"
    assert "mock" in pred.predictor_version
    assert pred.is_mock is True
    assert pred.prediction_type == "solubility"
    assert pred.method_category == "computational_heuristic"
    assert "test double only" in pred.score_interpretation
    assert pred.units == "dimensionless"
    assert pred.higher_is_better is True


def test_mock_thermostability_prediction_success():
    """MockThermostabilityPredictor must produce finite, deterministic synthetic scores with is_mock=True."""
    pred = MockThermostabilityPredictor()
    seq = "NLYIQWLKDGGPSSGRPPPS"
    res1 = pred.predict_sequence(seq)
    res2 = pred.predict_sequence(seq)

    assert res1.status == "predicted"
    assert res1.is_mock is True
    assert res1.is_computational is True
    assert res1.is_experimental is False
    assert res1.units == "°C"
    assert 40.0 <= res1.raw_score <= 80.0
    # Determinism
    assert res1.raw_score == res2.raw_score


def test_mock_solubility_prediction_success():
    """MockSolubilityPredictor must produce finite, deterministic synthetic scores with is_mock=True."""
    pred = MockSolubilityPredictor()
    seq = "NLYIQWLKDGGPSSGRPPPS"
    res1 = pred.predict_sequence(seq)
    res2 = pred.predict_sequence(seq)

    assert res1.status == "predicted"
    assert res1.is_mock is True
    assert res1.is_computational is True
    assert res1.is_experimental is False
    assert res1.units == "dimensionless"
    assert 0.0 <= res1.raw_score <= 1.0
    # Determinism
    assert res1.raw_score == res2.raw_score


def test_mock_predictors_reject_invalid_sequences():
    """Mock predictors must enforce canonical amino acid validation."""
    t_pred = MockThermostabilityPredictor()
    s_pred = MockSolubilityPredictor()

    # Non-canonical characters
    res_t = t_pred.predict_sequence("INVALID_X_SEQ")
    assert res_t.status == "failed"
    assert res_t.raw_score is None
    assert res_t.is_mock is True
    assert "non-canonical" in (res_t.error_message or "")

    res_s = s_pred.predict_sequence("INVALID_123_SEQ")
    assert res_s.status == "failed"
    assert res_s.raw_score is None
    assert res_s.is_mock is True
    assert "non-canonical" in (res_s.error_message or "")

    # Empty sequence
    res_empty = t_pred.predict_sequence("")
    assert res_empty.status == "failed"
    assert res_empty.raw_score is None


def test_mock_simulated_failures():
    """Mock predictors must support simulated failures for error path testing."""
    t_pred = MockThermostabilityPredictor(should_fail=True)
    res_t = t_pred.predict_sequence("NLYIQWLKDGGPSSGRPPPS")

    assert res_t.status == "failed"
    assert res_t.raw_score is None
    assert res_t.is_mock is True
    assert "Simulated mock thermostability prediction failure" in (res_t.error_message or "")

    s_pred = MockSolubilityPredictor(fail_on_sequences={"NLYIQWLKDGGPSSGRPPPS"})
    res_s = s_pred.predict_sequence("NLYIQWLKDGGPSSGRPPPS")

    assert res_s.status == "failed"
    assert res_s.raw_score is None
    assert res_s.is_mock is True
    assert "Simulated mock solubility prediction failure" in (res_s.error_message or "")


def test_mock_simulated_skips():
    """Mock predictors must support simulated skipped predictions."""
    t_pred = MockThermostabilityPredictor(should_skip=True)
    res_t = t_pred.predict_sequence("NLYIQWLKDGGPSSGRPPPS")

    assert res_t.status == "skipped"
    assert res_t.raw_score is None
    assert res_t.is_mock is True
    assert res_t.skip_reason is not None

    s_pred = MockSolubilityPredictor(skip_on_sequences={"NLYIQWLKDGGPSSGRPPPS"})
    res_s = s_pred.predict_sequence("NLYIQWLKDGGPSSGRPPPS")

    assert res_s.status == "skipped"
    assert res_s.raw_score is None
    assert res_s.is_mock is True
    assert res_s.skip_reason is not None


def test_mock_candidate_container_integration():
    """Candidate prediction container built with mock predictors must have is_mock=True."""
    t_pred = MockThermostabilityPredictor()
    s_pred = MockSolubilityPredictor()

    seq = "NLYIQWLKDGGPSSGRPPPS"
    t_res = t_pred.predict_sequence(seq)
    s_res = s_pred.predict_sequence(seq)

    cand_pred = build_candidate_property_prediction(
        candidate_id="cand_mock_001",
        thermostability_result=t_res,
        solubility_result=s_res,
    )

    assert cand_pred.overall_status == "completed"
    assert cand_pred.is_mock is True
    assert cand_pred.thermostability.is_mock is True
    assert cand_pred.solubility.is_mock is True

    # Compatibility export
    metrics = cand_pred.to_candidate_metrics()
    assert metrics["is_mock"] is True
    assert metrics["thermostability_score"] == t_res.raw_score
    assert metrics["solubility_score"] == s_res.raw_score
