"""Tests for property prediction data contracts and schemas."""

import math
import pytest
from datetime import datetime, timezone

from backend.schemas.property import (
    PropertyScoreResult,
    CandidatePropertyPredictionResult,
    BatchPropertyPredictionResponse,
    build_candidate_property_prediction,
)
from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord


def _make_score(
    prediction_type: str = "thermostability",
    status: str = "predicted",
    raw_score: float = 65.0,
    is_mock: bool = False,
    error_message: str = None,
    skip_reason: str = None,
) -> PropertyScoreResult:
    return PropertyScoreResult(
        predictor_name="test_predictor",
        predictor_version="1.0.0",
        prediction_type=prediction_type,
        raw_score=raw_score if status == "predicted" else None,
        normalized_score=None,
        units="°C" if prediction_type == "thermostability" else "dimensionless",
        score_interpretation="Test score",
        higher_is_better=True,
        method_category="computational_ml",
        status=status,
        error_message=error_message,
        skip_reason=skip_reason,
        is_mock=is_mock,
        is_computational=True,
        is_experimental=False,
        predicted_at=datetime.now(timezone.utc).isoformat(),
    )


def test_finite_score_validation():
    """PropertyScoreResult must strictly accept finite numbers and reject NaN, +Inf, -Inf."""
    valid_res = _make_score(raw_score=55.5)
    assert valid_res.raw_score == 55.5

    # NaN rejection
    with pytest.raises(ValueError, match="NaN, \\+Inf, and -Inf are strictly rejected"):
        _make_score(raw_score=float("nan"))

    # +Inf rejection
    with pytest.raises(ValueError, match="NaN, \\+Inf, and -Inf are strictly rejected"):
        _make_score(raw_score=float("inf"))

    # -Inf rejection
    with pytest.raises(ValueError, match="NaN, \\+Inf, and -Inf are strictly rejected"):
        _make_score(raw_score=float("-inf"))


def test_failed_result_without_score():
    """A failed prediction must have raw_score=None; fabricated scores must be rejected."""
    failed_res = _make_score(status="failed", error_message="Compute error")
    assert failed_res.raw_score is None
    assert failed_res.status == "failed"
    assert failed_res.error_message == "Compute error"

    # Attempting to attach a score to a failed prediction must raise ValueError
    with pytest.raises(ValueError, match="A failed prediction must not contain a raw_score"):
        PropertyScoreResult(
            predictor_name="test",
            predictor_version="1.0",
            prediction_type="thermostability",
            raw_score=50.0,
            score_interpretation="Test",
            method_category="computational_ml",
            status="failed",
            error_message="Failed but fabricated score",
            predicted_at=datetime.now(timezone.utc).isoformat(),
        )


def test_skipped_result_handling():
    """A skipped prediction must have raw_score=None and can record skip_reason."""
    skipped_res = _make_score(status="skipped", skip_reason="Not eligible")
    assert skipped_res.raw_score is None
    assert skipped_res.status == "skipped"
    assert skipped_res.skip_reason == "Not eligible"

    # Attaching score to skipped prediction must raise ValueError
    with pytest.raises(ValueError, match="A skipped prediction must not contain a raw_score"):
        PropertyScoreResult(
            predictor_name="test",
            predictor_version="1.0",
            prediction_type="solubility",
            raw_score=0.8,
            score_interpretation="Test",
            method_category="computational_ml",
            status="skipped",
            skip_reason="Skipped with score",
            predicted_at=datetime.now(timezone.utc).isoformat(),
        )


def test_successful_result_requires_raw_score():
    """A successful prediction (status='predicted') must contain a raw_score."""
    with pytest.raises(ValueError, match="must contain a finite raw_score"):
        PropertyScoreResult(
            predictor_name="test",
            predictor_version="1.0",
            prediction_type="thermostability",
            raw_score=None,
            score_interpretation="Test",
            method_category="computational_ml",
            status="predicted",
            predicted_at=datetime.now(timezone.utc).isoformat(),
        )


def test_rejection_of_experimental_labeling():
    """Computational property predictions must never be marked as experimental."""
    with pytest.raises(ValueError, match="cannot be labeled as experimental measurements"):
        PropertyScoreResult(
            predictor_name="test",
            predictor_version="1.0",
            prediction_type="solubility",
            raw_score=0.75,
            score_interpretation="Test",
            method_category="computational_ml",
            status="predicted",
            is_experimental=True,
            predicted_at=datetime.now(timezone.utc).isoformat(),
        )


def test_partial_success_both_successful():
    """Candidate with both predictions successful must have status='completed'."""
    t_res = _make_score(prediction_type="thermostability", status="predicted", raw_score=60.0)
    s_res = _make_score(prediction_type="solubility", status="predicted", raw_score=0.72)

    cand_pred = build_candidate_property_prediction(
        candidate_id="cand_test_001",
        thermostability_result=t_res,
        solubility_result=s_res,
    )
    assert cand_pred.overall_status == "completed"
    assert cand_pred.thermostability.raw_score == 60.0
    assert cand_pred.solubility.raw_score == 0.72
    assert cand_pred.is_mock is False


def test_partial_success_one_successful():
    """Candidate with one successful prediction must have status='partially_completed'."""
    # Case A: Thermostability succeeded, solubility failed
    t_res = _make_score(prediction_type="thermostability", status="predicted", raw_score=60.0)
    s_fail = _make_score(prediction_type="solubility", status="failed", error_message="Model error")

    cand_pred_a = build_candidate_property_prediction(
        candidate_id="cand_test_002",
        thermostability_result=t_res,
        solubility_result=s_fail,
    )
    assert cand_pred_a.overall_status == "partially_completed"
    assert cand_pred_a.thermostability.raw_score == 60.0
    assert cand_pred_a.solubility.raw_score is None

    # Case B: Thermostability failed, solubility succeeded
    t_fail = _make_score(prediction_type="thermostability", status="failed", error_message="OOM")
    s_res = _make_score(prediction_type="solubility", status="predicted", raw_score=0.81)

    cand_pred_b = build_candidate_property_prediction(
        candidate_id="cand_test_003",
        thermostability_result=t_fail,
        solubility_result=s_res,
    )
    assert cand_pred_b.overall_status == "partially_completed"
    assert cand_pred_b.thermostability.raw_score is None
    assert cand_pred_b.solubility.raw_score == 0.81


def test_both_predictors_failed():
    """Candidate where both predictions failed or were skipped must have status='failed'."""
    t_fail = _make_score(prediction_type="thermostability", status="failed", error_message="Fail 1")
    s_skip = _make_score(prediction_type="solubility", status="skipped", skip_reason="Skip 1")

    cand_pred = build_candidate_property_prediction(
        candidate_id="cand_test_004",
        thermostability_result=t_fail,
        solubility_result=s_skip,
    )
    assert cand_pred.overall_status == "failed"
    assert cand_pred.thermostability.raw_score is None
    assert cand_pred.solubility.raw_score is None


def test_mock_flag_propagation():
    """If either prediction is mock, the candidate container must report is_mock=True."""
    t_mock = _make_score(prediction_type="thermostability", status="predicted", raw_score=60.0, is_mock=True)
    s_real = _make_score(prediction_type="solubility", status="predicted", raw_score=0.70, is_mock=False)

    cand_pred = build_candidate_property_prediction(
        candidate_id="cand_test_005",
        thermostability_result=t_mock,
        solubility_result=s_real,
    )
    assert cand_pred.is_mock is True


def test_no_combined_property_score():
    """Thermostability and solubility scores must remain strictly independent with no composite score."""
    t_res = _make_score(prediction_type="thermostability", status="predicted", raw_score=58.2)
    s_res = _make_score(prediction_type="solubility", status="predicted", raw_score=0.64)

    cand_pred = build_candidate_property_prediction(
        candidate_id="cand_test_006",
        thermostability_result=t_res,
        solubility_result=s_res,
    )

    # Verify no combined or scalarized score attribute exists on the schemas
    assert not hasattr(cand_pred, "combined_score")
    assert not hasattr(cand_pred, "composite_score")
    assert not hasattr(cand_pred, "total_score")
    assert not hasattr(t_res, "combined_score")
    assert not hasattr(s_res, "combined_score")


def test_candidate_record_compatibility_and_metadata_preservation():
    """Populating property metrics must not alter or corrupt CandidateRecord metadata or model scores."""
    cand = CandidateRecord(
        candidate_id="cand_test_abc123",
        sequence="NLYIQWLKDGGPSSGRPPPS",
        sequence_length=20,
        source_models=["proteinmpnn", "esmif1"],
        generation_types=["ordinary"],
        generation_provenance=[
            ModelProvenanceRecord(
                model_name="proteinmpnn",
                generation_type="ordinary",
                raw_score=1.45,
                generation_parameters={"temp": 0.2},
                timestamp=datetime.now(timezone.utc).isoformat(),
            )
        ],
        model_scores={"proteinmpnn": 1.45, "esmif1": 2.10},
    )

    t_res = _make_score(prediction_type="thermostability", status="predicted", raw_score=63.0)
    s_res = _make_score(prediction_type="solubility", status="predicted", raw_score=0.79)

    cand_pred = build_candidate_property_prediction(
        candidate_id=cand.candidate_id,
        thermostability_result=t_res,
        solubility_result=s_res,
    )

    # Export metrics dictionary and update cand.property_predictions
    metrics_dict = cand_pred.to_candidate_metrics()
    cand.property_predictions.thermostability_score = metrics_dict["thermostability_score"]
    cand.property_predictions.thermostability_predictor = metrics_dict["thermostability_predictor"]
    cand.property_predictions.solubility_score = metrics_dict["solubility_score"]
    cand.property_predictions.solubility_predictor = metrics_dict["solubility_predictor"]
    cand.property_predictions.is_mock = metrics_dict["is_mock"]

    # Verify property scores are attached correctly
    assert cand.property_predictions.thermostability_score == 63.0
    assert cand.property_predictions.solubility_score == 0.79
    assert cand.property_predictions.is_mock is False

    # Verify original metadata is completely preserved
    assert cand.candidate_id == "cand_test_abc123"
    assert cand.sequence == "NLYIQWLKDGGPSSGRPPPS"
    assert cand.sequence_length == 20
    assert cand.source_models == ["proteinmpnn", "esmif1"]
    assert cand.model_scores == {"proteinmpnn": 1.45, "esmif1": 2.10}
    assert len(cand.generation_provenance) == 1
    assert cand.generation_provenance[0].raw_score == 1.45


def test_batch_property_prediction_response_schema():
    """BatchPropertyPredictionResponse must correctly summarize candidate counts."""
    t_res = _make_score(prediction_type="thermostability", status="predicted", raw_score=60.0)
    s_res = _make_score(prediction_type="solubility", status="predicted", raw_score=0.72)
    s_fail = _make_score(prediction_type="solubility", status="failed", error_message="Error")

    item1 = build_candidate_property_prediction("c1", t_res, s_res)  # completed
    item2 = build_candidate_property_prediction("c2", t_res, s_fail) # partially_completed
    item3 = build_candidate_property_prediction("c3", None, s_fail)  # failed

    batch = BatchPropertyPredictionResponse(
        batch_id="batch_001",
        generation_id="gen_001",
        status="partially_completed",
        total_candidates=3,
        completed_candidates=1,
        partially_completed_candidates=1,
        failed_candidates=1,
        items=[item1, item2, item3],
    )

    assert batch.total_candidates == 3
    assert batch.completed_candidates == 1
    assert batch.partially_completed_candidates == 1
    assert batch.failed_candidates == 1
    assert len(batch.items) == 3
