"""Unit tests for sequence-based deduplication and deterministic identity in Phase 3D.4."""
import pytest

from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from orchestration.models import ModelExecutionResult, OrchestrationResult
from orchestration.candidate_aggregator import CandidateAggregator, generate_candidate_id


def _make_candidate(
    seq: str,
    model_name: str,
    score: float = 1.0,
    seed: int = 42,
    structure_id: str = "STRUCT_1",
) -> CandidateRecord:
    cand_id = generate_candidate_id(seq.strip().upper())
    prov = ModelProvenanceRecord(
        model_name=model_name,  # type: ignore
        generation_type="ordinary",
        raw_score=score,
        generation_parameters={"seed": seed, "structure_id": structure_id},
        timestamp="2026-11-05T18:00:00Z",
    )
    return CandidateRecord(
        candidate_id=cand_id,
        sequence=seq,
        sequence_length=len(seq.strip()),
        source_models=[model_name],
        generation_types=["ordinary"],
        generation_provenance=[prov],
        model_scores={model_name: score},
        validation_status="valid",
        occurrence_count=1,
    )


def test_different_sequences_remain_separate():
    """Distinct sequences are not merged."""
    cand1 = _make_candidate("ACDEFGHIKL", "proteinsolver")
    cand2 = _make_candidate("ACDEFGHIKA", "proteinmpnn")

    res = OrchestrationResult(
        structure_id="TEST_STRUCT",
        selected_models=["proteinsolver", "proteinmpnn"],
        overall_status="success",
        model_results={
            "proteinsolver": ModelExecutionResult(
                model_name="proteinsolver",
                status="success",
                is_compatible=True,
                candidates=[cand1],
            ),
            "proteinmpnn": ModelExecutionResult(
                model_name="proteinmpnn",
                status="success",
                is_compatible=True,
                candidates=[cand2],
            ),
        },
    )

    agg = CandidateAggregator()
    out = agg.aggregate(res)

    assert out.unique_sequence_count == 2
    assert len(out.unique_candidates) == 2
    assert out.duplicate_occurrences == 0
    assert out.unique_candidates[0].sequence == "ACDEFGHIKL"
    assert out.unique_candidates[1].sequence == "ACDEFGHIKA"


def test_two_models_generating_identical_sequence_merged():
    """Identical sequences from two models merge into one candidate with occurrence_count=2."""
    same_seq = "ACDEFGHIKL"
    cand1 = _make_candidate(same_seq, "proteinsolver", score=2.5)
    cand2 = _make_candidate(same_seq, "proteinmpnn", score=1.1)

    res = OrchestrationResult(
        structure_id="TEST_STRUCT",
        selected_models=["proteinsolver", "proteinmpnn"],
        overall_status="success",
        model_results={
            "proteinsolver": ModelExecutionResult(
                model_name="proteinsolver",
                status="success",
                is_compatible=True,
                candidates=[cand1],
            ),
            "proteinmpnn": ModelExecutionResult(
                model_name="proteinmpnn",
                status="success",
                is_compatible=True,
                candidates=[cand2],
            ),
        },
    )

    agg = CandidateAggregator()
    out = agg.aggregate(res)

    assert out.unique_sequence_count == 1
    assert out.total_candidate_occurrences == 2
    assert out.duplicate_occurrences == 1
    assert len(out.unique_candidates) == 1

    merged = out.unique_candidates[0]
    assert merged.sequence == same_seq
    assert merged.occurrence_count == 2
    assert merged.duplicate_status is True
    assert merged.source_models == ["proteinsolver", "proteinmpnn"]


def test_three_models_generating_identical_sequence_merged():
    """Identical sequences from all three models merge with occurrence_count=3."""
    same_seq = "ACDEFGHIKL"
    cand1 = _make_candidate(same_seq, "proteinsolver", score=2.5)
    cand2 = _make_candidate(same_seq, "proteinmpnn", score=1.1)
    cand3 = _make_candidate(same_seq, "esmif1", score=-1.45)

    res = OrchestrationResult(
        structure_id="TEST_STRUCT",
        selected_models=["proteinsolver", "proteinmpnn", "esmif1"],
        overall_status="success",
        model_results={
            "proteinsolver": ModelExecutionResult(
                model_name="proteinsolver",
                status="success",
                is_compatible=True,
                candidates=[cand1],
            ),
            "proteinmpnn": ModelExecutionResult(
                model_name="proteinmpnn",
                status="success",
                is_compatible=True,
                candidates=[cand2],
            ),
            "esmif1": ModelExecutionResult(
                model_name="esmif1",
                status="success",
                is_compatible=True,
                candidates=[cand3],
            ),
        },
    )

    agg = CandidateAggregator()
    out = agg.aggregate(res)

    assert out.unique_sequence_count == 1
    assert out.total_candidate_occurrences == 3
    assert out.duplicate_occurrences == 2
    merged = out.unique_candidates[0]
    assert merged.occurrence_count == 3
    assert merged.source_models == ["proteinsolver", "proteinmpnn", "esmif1"]
    assert len(merged.generation_provenance) == 3


def test_single_model_sampling_duplicate_sequence_twice():
    """Duplicate sequences from the same model merge with occurrence_count=2 and single source model."""
    same_seq = "ACDEFGHIKL"
    cand1 = _make_candidate(same_seq, "proteinsolver", score=2.5, seed=1)
    cand2 = _make_candidate(same_seq, "proteinsolver", score=2.7, seed=2)

    res = OrchestrationResult(
        structure_id="TEST_STRUCT",
        selected_models=["proteinsolver"],
        overall_status="success",
        model_results={
            "proteinsolver": ModelExecutionResult(
                model_name="proteinsolver",
                status="success",
                is_compatible=True,
                candidates=[cand1, cand2],
            ),
        },
    )

    agg = CandidateAggregator()
    out = agg.aggregate(res)

    assert out.unique_sequence_count == 1
    assert out.total_candidate_occurrences == 2
    assert out.duplicate_occurrences == 1
    merged = out.unique_candidates[0]
    assert merged.occurrence_count == 2
    assert merged.duplicate_status is True
    assert merged.source_models == ["proteinsolver"]
    assert len(merged.generation_provenance) == 2


def test_case_insensitive_deduplication():
    """Sequences differing only in letter case normalize and deduplicate to the same candidate."""
    cand1 = _make_candidate("acdefghikl", "proteinsolver")
    cand2 = _make_candidate("ACDEFGHIKL", "proteinmpnn")

    res = OrchestrationResult(
        structure_id="TEST_STRUCT",
        selected_models=["proteinsolver", "proteinmpnn"],
        overall_status="success",
        model_results={
            "proteinsolver": ModelExecutionResult(
                model_name="proteinsolver",
                status="success",
                is_compatible=True,
                candidates=[cand1],
            ),
            "proteinmpnn": ModelExecutionResult(
                model_name="proteinmpnn",
                status="success",
                is_compatible=True,
                candidates=[cand2],
            ),
        },
    )

    agg = CandidateAggregator()
    out = agg.aggregate(res)

    assert out.unique_sequence_count == 1
    assert out.unique_candidates[0].sequence == "ACDEFGHIKL"
    assert out.unique_candidates[0].occurrence_count == 2


def test_deterministic_candidate_id_generation():
    """Candidate ID generation is strictly deterministic based on normalized sequence."""
    seq = "ACDEFGHIKLMNPQRSTVWY"
    id1 = generate_candidate_id(seq)
    id2 = generate_candidate_id(seq)
    assert id1 == id2
    assert id1.startswith("cand_")
    assert len(id1) == 17  # "cand_" (5) + 12 hex chars = 17


def test_deterministic_first_seen_ordering():
    """Unique candidates follow deterministic first-seen ordering across models and candidates."""
    cand_a = _make_candidate("AAAAAAAAAA", "proteinsolver")
    cand_b = _make_candidate("CCCCCCCCCC", "proteinsolver")
    cand_c = _make_candidate("DDDDDDDDDD", "proteinmpnn")

    res = OrchestrationResult(
        structure_id="TEST_STRUCT",
        selected_models=["proteinsolver", "proteinmpnn"],
        overall_status="success",
        model_results={
            "proteinsolver": ModelExecutionResult(
                model_name="proteinsolver",
                status="success",
                is_compatible=True,
                candidates=[cand_a, cand_b],
            ),
            "proteinmpnn": ModelExecutionResult(
                model_name="proteinmpnn",
                status="success",
                is_compatible=True,
                candidates=[cand_c, cand_a],  # cand_a duplicate
            ),
        },
    )

    agg = CandidateAggregator()
    out = agg.aggregate(res)

    assert [c.sequence for c in out.unique_candidates] == ["AAAAAAAAAA", "CCCCCCCCCC", "DDDDDDDDDD"]
