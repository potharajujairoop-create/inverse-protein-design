"""Tests for S4PREDPredictor adapter inference, probability validation, and batch processing."""
import pytest
from pathlib import Path

from sequence_generation.s4pred.adapter import S4PREDPredictor
from sequence_generation.s4pred.config import S4PREDConfig
from sequence_generation.s4pred.exceptions import (
    S4PREDModelNotLoadedError,
    S4PREDSequenceValidationError,
)


@pytest.fixture(scope="module")
def loaded_predictor():
    """Module-scoped loaded S4PRED predictor fixture to avoid reloading checkpoints for every test."""
    p = S4PREDPredictor(S4PREDConfig(device="cpu"))
    p.load_model()
    return p


def test_predictor_unloaded_raises():
    """Verifies that predict_sequence on unloaded predictor raises S4PREDModelNotLoadedError."""
    p = S4PREDPredictor()
    assert not p.is_loaded
    with pytest.raises(S4PREDModelNotLoadedError, match="model is not loaded"):
        p.predict_sequence("ACDEFGHIKLMNPQRSTVWY")


def test_predictor_is_loaded(loaded_predictor):
    """Verifies that model is correctly marked as loaded."""
    assert loaded_predictor.is_loaded
    assert loaded_predictor.ensemble is not None


def test_predict_single_sequence_success(loaded_predictor):
    """Verifies end-to-end single sequence prediction on native Trp-cage sequence."""
    seq = "NLYIQWLKDGGPSSGRPPPS"
    pred = loaded_predictor.predict_sequence(
        sequence=seq,
        candidate_id="test_cand_1",
        source_models=["proteinmpnn"]
    )

    assert pred.status == "calculated"
    assert pred.candidate_id == "test_cand_1"
    assert pred.sequence == seq
    assert pred.sequence_length == 20
    assert len(pred.predicted_states) == 20
    assert len(pred.residue_predictions) == 20
    assert pred.source_models == ["proteinmpnn"]
    assert pred.model_identifier == "S4PRED-AWD-GRU-Ensemble"

    # Validate probabilities and confidence
    for i, res in enumerate(pred.residue_predictions):
        assert res.index == i
        assert res.amino_acid == seq[i]
        assert res.predicted_state in ("C", "H", "E")
        prob_sum = res.prob_coil + res.prob_helix + res.prob_strand
        assert pytest.approx(prob_sum, abs=1e-3) == 1.0
        assert 0.0 <= res.prob_coil <= 1.0
        assert 0.0 <= res.prob_helix <= 1.0
        assert 0.0 <= res.prob_strand <= 1.0
        assert 0 <= res.confidence <= 9

    # Validate percentage composition sums to 100%
    comp_sum = pred.helix_percentage + pred.strand_percentage + pred.coil_percentage
    assert pytest.approx(comp_sum, abs=0.5) == 100.0


def test_predict_batch_success(loaded_predictor):
    """Verifies batch inference across multiple candidate sequences."""
    candidates = [
        {"candidate_id": "c1", "sequence": "NLYIQWLKDGGPSSGRPPPS", "source_models": ["proteinsolver"]},
        {"candidate_id": "c2", "sequence": "EAAAKEAAAKEAAAKEAAAK", "source_models": ["proteinmpnn"]},
        ("c3", "NLYIQWLKDGGPSSGRPPPS"),
        "EAAAKEAAAKEAAAKEAAAK",
    ]

    batch_result = loaded_predictor.predict_batch(candidates)
    assert batch_result.total_candidates == 4
    assert batch_result.successful_predictions == 4
    assert batch_result.failed_predictions == 0
    assert len(batch_result.predictions) == 4
    assert batch_result.mean_helix_percentage is not None
    assert batch_result.mean_coil_percentage is not None
    assert batch_result.mean_batch_confidence is not None


def test_predict_batch_fault_isolation(loaded_predictor):
    """Verifies that an invalid sequence in a batch produces a failed prediction record without halting the batch."""
    candidates = [
        {"candidate_id": "valid_1", "sequence": "NLYIQWLKDGGPSSGRPPPS"},
        {"candidate_id": "invalid_1", "sequence": "ACDXEF"},  # Non-canonical 'X'
        {"candidate_id": "valid_2", "sequence": "EAAAKEAAAKEAAAKEAAAK"},
    ]

    batch_result = loaded_predictor.predict_batch(candidates)
    assert batch_result.total_candidates == 3
    assert batch_result.successful_predictions == 2
    assert batch_result.failed_predictions == 1

    # Check that failed prediction retains candidate ID and error message
    failed_record = batch_result.predictions[1]
    assert failed_record.candidate_id == "invalid_1"
    assert failed_record.status == "failed"
    assert "Non-canonical" in failed_record.error_message
