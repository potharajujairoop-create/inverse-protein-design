"""Tests for generator-specific score preservation and fault isolation (Feature E)."""
import pytest
from datetime import datetime, timezone
from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from sequence_validation.evaluator import CandidateSequenceEvaluator


@pytest.fixture
def evaluator():
    return CandidateSequenceEvaluator()


def test_generator_specific_score_and_provenance_preservation(evaluator):
    """
    Verifies that generator-specific native scores and provenance records
    are strictly preserved without modification or cross-model averaging.
    """
    prov1 = ModelProvenanceRecord(
        model_name="proteinsolver",
        generation_type="ordinary",
        raw_score=1.456,
        generation_parameters={"temperature": 1.0},
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    prov2 = ModelProvenanceRecord(
        model_name="proteinmpnn",
        generation_type="ordinary",
        raw_score=-2.891,
        generation_parameters={"temperature": 0.2},
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    prov3 = ModelProvenanceRecord(
        model_name="esmif1",
        generation_type="ordinary",
        raw_score=-1.120,
        generation_parameters={"temperature": 0.5},
        timestamp=datetime.now(timezone.utc).isoformat(),
    )

    candidate = CandidateRecord(
        candidate_id="cand_test_001",
        sequence="NLYIQWLKDGGPSSGRPPPS",
        sequence_length=20,
        source_models=["proteinsolver", "proteinmpnn", "esmif1"],
        generation_types=["ordinary"],
        generation_provenance=[prov1, prov2, prov3],
        model_scores={
            "proteinsolver": 1.456,
            "proteinmpnn": -2.891,
            "esmif1": -1.120,
        },
    )

    evaluation = evaluator.evaluate_candidate(
        candidate=candidate,
        reference_sequence="NLYIQWLKDGGPSSGRPPPS",
        reference_sequence_id="1L2Y",
    )

    # 1. Candidate ID matches
    assert evaluation.candidate_id == "cand_test_001"

    # 2. Source models matches
    assert evaluation.source_models == ["proteinsolver", "proteinmpnn", "esmif1"]

    # 3. Model scores are strictly identical
    assert evaluation.model_scores["proteinsolver"] == 1.456
    assert evaluation.model_scores["proteinmpnn"] == -2.891
    assert evaluation.model_scores["esmif1"] == -1.120

    # 4. Zero averaging occurred
    assert "average_score" not in evaluation.model_scores
    assert "composite_likelihood" not in evaluation.model_scores


def test_fault_isolation_in_batch_evaluation(evaluator):
    """
    Verifies that an invalid candidate (e.g. containing 'X' or empty) in a batch
    does NOT crash the evaluation of other valid candidates.
    """
    candidates = [
        "NLYIQWLKDGGPSSGRPPPS",  # Valid (1)
        "NLYXQWLKDGGPSSGRPPPS",  # Invalid with 'X' (2)
        "",                      # Invalid empty (3)
        "ACDEFGHIKLMNPQRSTVWY",  # Valid (4)
    ]

    batch_result = evaluator.evaluate_batch(
        candidates=candidates,
        reference_sequence="NLYIQWLKDGGPSSGRPPPS",
    )

    assert batch_result.total_candidates == 4
    assert batch_result.valid_candidates == 2
    assert batch_result.invalid_candidates == 2

    # Verify first valid candidate was fully evaluated
    assert batch_result.evaluations[0].validation_status == "valid"
    assert batch_result.evaluations[0].physicochemical_properties.status == "calculated"

    # Verify invalid candidates were safely captured
    assert batch_result.evaluations[1].validation_status == "invalid"
    assert any("ambiguous" in err for err in batch_result.evaluations[1].validation_errors)

    assert batch_result.evaluations[2].validation_status == "invalid"
    assert any("empty" in err for err in batch_result.evaluations[2].validation_errors)

    # Verify second valid candidate was fully evaluated
    assert batch_result.evaluations[3].validation_status == "valid"
    assert batch_result.evaluations[3].physicochemical_properties.status == "calculated"
