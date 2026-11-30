"""Unit tests for aggregation error handling, validation, and status determination in Phase 3D.4."""
import pytest

from backend.schemas.candidate import CandidateRecord
from orchestration.models import ModelExecutionResult, OrchestrationResult
from orchestration.candidate_aggregator import CandidateAggregator


def test_invalid_candidates_captured_in_invalid_candidates_list():
    """Invalid sequences are filtered out and recorded in invalid_candidates with reason."""
    valid_cand = CandidateRecord(
        candidate_id="c1",
        sequence="ACDEFGHIKL",
        sequence_length=10,
        source_models=["proteinsolver"],
        generation_types=["ordinary"],
        model_scores={"proteinsolver": 1.2},
    )
    invalid_cand_chars = CandidateRecord(
        candidate_id="c2",
        sequence="ACDEFXHIKL",  # 'X' is non-canonical
        sequence_length=10,
        source_models=["proteinsolver"],
        generation_types=["ordinary"],
        model_scores={"proteinsolver": 1.5},
    )
    invalid_cand_space = CandidateRecord(
        candidate_id="c3",
        sequence="ACDEF GHIKL",  # internal space
        sequence_length=11,
        source_models=["proteinsolver"],
        generation_types=["ordinary"],
        model_scores={"proteinsolver": 1.7},
    )

    res = OrchestrationResult(
        structure_id="TEST_STRUCT",
        selected_models=["proteinsolver"],
        overall_status="success",
        model_results={
            "proteinsolver": ModelExecutionResult(
                model_name="proteinsolver",
                status="success",
                is_compatible=True,
                candidates=[valid_cand, invalid_cand_chars, invalid_cand_space],
            ),
        },
    )

    agg = CandidateAggregator()
    out = agg.aggregate(res)

    assert out.total_candidate_occurrences == 3
    assert out.unique_sequence_count == 1
    assert out.invalid_candidate_count == 2
    assert len(out.invalid_candidates) == 2

    # Check rejection audit details
    rej1 = out.invalid_candidates[0]
    assert rej1.source_model == "proteinsolver"
    assert "non-canonical" in rej1.reason.lower()
    assert "X" in rej1.sequence

    rej2 = out.invalid_candidates[1]
    assert rej2.source_model == "proteinsolver"
    assert "internal whitespace" in rej2.reason.lower()

    # Status should be partial_success because of invalid exclusions
    assert out.aggregation_status == "partial_success"


def test_partial_success_when_one_model_failed():
    """If one model failed during orchestration, aggregation succeeds for valid models with partial_success."""
    valid_cand = CandidateRecord(
        candidate_id="c1",
        sequence="ACDEFGHIKL",
        sequence_length=10,
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        model_scores={"proteinmpnn": 1.2},
    )

    res = OrchestrationResult(
        structure_id="TEST_STRUCT",
        selected_models=["proteinsolver", "proteinmpnn"],
        overall_status="partial_success",
        model_results={
            "proteinsolver": ModelExecutionResult(
                model_name="proteinsolver",
                status="failed",
                is_compatible=True,
                error_type="RuntimeError",
                error_message="OOM during sampling",
                candidates=[],
            ),
            "proteinmpnn": ModelExecutionResult(
                model_name="proteinmpnn",
                status="success",
                is_compatible=True,
                candidates=[valid_cand],
            ),
        },
    )

    agg = CandidateAggregator()
    out = agg.aggregate(res)

    assert out.aggregation_status == "partial_success"
    assert out.unique_sequence_count == 1
    assert out.model_candidate_counts["proteinmpnn"] == 1
    assert out.model_execution_statuses["proteinsolver"] == "failed"
    assert out.model_execution_statuses["proteinmpnn"] == "success"


def test_partial_success_when_one_model_incompatible():
    """If one model was incompatible during orchestration, aggregation reflects partial_success."""
    valid_cand = CandidateRecord(
        candidate_id="c1",
        sequence="ACDEFGHIKL",
        sequence_length=10,
        source_models=["proteinsolver"],
        generation_types=["ordinary"],
        model_scores={"proteinsolver": 2.1},
    )

    res = OrchestrationResult(
        structure_id="TEST_STRUCT",
        selected_models=["proteinsolver", "proteinmpnn"],
        overall_status="partial_success",
        model_results={
            "proteinsolver": ModelExecutionResult(
                model_name="proteinsolver",
                status="success",
                is_compatible=True,
                candidates=[valid_cand],
            ),
            "proteinmpnn": ModelExecutionResult(
                model_name="proteinmpnn",
                status="incompatible",
                is_compatible=False,
                compatibility_details="Missing oxygen coordinates",
                candidates=[],
            ),
        },
    )

    agg = CandidateAggregator()
    out = agg.aggregate(res)

    assert out.aggregation_status == "partial_success"
    assert out.unique_sequence_count == 1
    assert out.model_execution_statuses["proteinmpnn"] == "incompatible"


def test_failed_status_when_all_models_failed():
    """When all selected models failed or were incompatible, aggregation status is 'failed'."""
    res = OrchestrationResult(
        structure_id="TEST_STRUCT",
        selected_models=["proteinsolver", "proteinmpnn"],
        overall_status="failed",
        model_results={
            "proteinsolver": ModelExecutionResult(
                model_name="proteinsolver",
                status="failed",
                is_compatible=True,
                candidates=[],
            ),
            "proteinmpnn": ModelExecutionResult(
                model_name="proteinmpnn",
                status="failed",
                is_compatible=True,
                candidates=[],
            ),
        },
    )

    agg = CandidateAggregator()
    out = agg.aggregate(res)

    assert out.aggregation_status == "failed"
    assert out.unique_sequence_count == 0
    assert out.total_candidate_occurrences == 0


def test_empty_orchestration_result_returns_valid_empty_aggregation():
    """An empty orchestration result where all models succeeded with 0 candidates is 'success'."""
    res = OrchestrationResult(
        structure_id="TEST_STRUCT",
        selected_models=["proteinsolver"],
        overall_status="success",
        model_results={
            "proteinsolver": ModelExecutionResult(
                model_name="proteinsolver",
                status="success",
                is_compatible=True,
                candidates=[],
            ),
        },
    )

    agg = CandidateAggregator()
    out = agg.aggregate(res)

    assert out.aggregation_status == "success"
    assert out.unique_sequence_count == 0
    assert out.total_candidate_occurrences == 0


def test_none_input_raises_value_error():
    """Passing None to aggregate() raises ValueError."""
    agg = CandidateAggregator()
    with pytest.raises(ValueError) as exc_info:
        agg.aggregate(None)
    assert "cannot be None" in str(exc_info.value)
