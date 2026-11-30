"""Unit tests for provenance merging and score preservation in Phase 3D.4."""
import pytest

from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from orchestration.models import ModelExecutionResult, OrchestrationResult
from orchestration.candidate_aggregator import CandidateAggregator


def test_three_model_provenance_preservation():
    """All 3 models generating the same sequence retain 3 complete, distinct provenance records."""
    same_seq = "ACDEFGHIKL"

    prov_ps = ModelProvenanceRecord(
        model_name="proteinsolver",
        generation_type="ordinary",
        raw_score=2.345,
        generation_parameters={"temperature": 1.0, "seed": 42, "strategy": "map_greedy"},
        timestamp="2026-11-05T18:00:00Z",
    )
    cand_ps = CandidateRecord(
        candidate_id="cand_1",
        sequence=same_seq,
        sequence_length=10,
        source_models=["proteinsolver"],
        generation_types=["ordinary"],
        generation_provenance=[prov_ps],
        model_scores={"proteinsolver": 2.345},
    )

    prov_mpnn = ModelProvenanceRecord(
        model_name="proteinmpnn",
        generation_type="ordinary",
        raw_score=1.123,
        generation_parameters={"temperature": 0.8, "seed": 999, "ca_only": False},
        timestamp="2026-11-05T18:00:05Z",
    )
    cand_mpnn = CandidateRecord(
        candidate_id="cand_2",
        sequence=same_seq,
        sequence_length=10,
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        generation_provenance=[prov_mpnn],
        model_scores={"proteinmpnn": 1.123},
    )

    prov_esm = ModelProvenanceRecord(
        model_name="esmif1",
        generation_type="ordinary",
        raw_score=-1.678,
        generation_parameters={
            "temperature": 1.2,
            "seed": 1234,
            "log_likelihood_fullseq": -1.71,
            "log_likelihood_withcoord": -1.678,
            "perplexity": 5.35,
        },
        timestamp="2026-11-05T18:00:10Z",
    )
    cand_esm = CandidateRecord(
        candidate_id="cand_3",
        sequence=same_seq,
        sequence_length=10,
        source_models=["esmif1"],
        generation_types=["ordinary"],
        generation_provenance=[prov_esm],
        model_scores={"esmif1": -1.678},
    )

    res = OrchestrationResult(
        structure_id="TARGET_PDB_123",
        selected_models=["proteinsolver", "proteinmpnn", "esmif1"],
        overall_status="success",
        model_results={
            "proteinsolver": ModelExecutionResult(
                model_name="proteinsolver",
                status="success",
                is_compatible=True,
                candidates=[cand_ps],
            ),
            "proteinmpnn": ModelExecutionResult(
                model_name="proteinmpnn",
                status="success",
                is_compatible=True,
                candidates=[cand_mpnn],
            ),
            "esmif1": ModelExecutionResult(
                model_name="esmif1",
                status="success",
                is_compatible=True,
                candidates=[cand_esm],
            ),
        },
    )

    agg = CandidateAggregator()
    out = agg.aggregate(res)

    assert out.unique_sequence_count == 1
    merged = out.unique_candidates[0]

    # Provenance list contains all 3 records in order of model execution
    assert len(merged.generation_provenance) == 3
    p1, p2, p3 = merged.generation_provenance

    # Record 1: ProteinSolver
    assert p1.model_name == "proteinsolver"
    assert p1.raw_score == 2.345
    assert p1.generation_parameters["strategy"] == "map_greedy"
    assert p1.generation_parameters["structure_id"] == "TARGET_PDB_123"

    # Record 2: ProteinMPNN
    assert p2.model_name == "proteinmpnn"
    assert p2.raw_score == 1.123
    assert p2.generation_parameters["temperature"] == 0.8
    assert p2.generation_parameters["structure_id"] == "TARGET_PDB_123"

    # Record 3: ESM-IF1
    assert p3.model_name == "esmif1"
    assert p3.raw_score == -1.678
    assert p3.generation_parameters["log_likelihood_withcoord"] == -1.678
    assert p3.generation_parameters["perplexity"] == 5.35
    assert p3.generation_parameters["structure_id"] == "TARGET_PDB_123"

    # Native scores in model_scores map
    assert merged.model_scores["proteinsolver"] == 2.345
    assert merged.model_scores["proteinmpnn"] == 1.123
    assert merged.model_scores["esmif1"] == -1.678


def test_no_score_averaging_or_blending():
    """Scores from different models are strictly kept separate and never averaged or summed."""
    same_seq = "ACDEFGHIKL"
    cand_ps = CandidateRecord(
        candidate_id="c1",
        sequence=same_seq,
        sequence_length=10,
        source_models=["proteinsolver"],
        generation_types=["ordinary"],
        generation_provenance=[
            ModelProvenanceRecord(
                model_name="proteinsolver",
                generation_type="ordinary",
                raw_score=10.0,
                timestamp="2026-11-05T18:00:00Z",
            )
        ],
        model_scores={"proteinsolver": 10.0},
    )
    cand_mpnn = CandidateRecord(
        candidate_id="c2",
        sequence=same_seq,
        sequence_length=10,
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        generation_provenance=[
            ModelProvenanceRecord(
                model_name="proteinmpnn",
                generation_type="ordinary",
                raw_score=2.0,
                timestamp="2026-11-05T18:00:05Z",
            )
        ],
        model_scores={"proteinmpnn": 2.0},
    )

    res = OrchestrationResult(
        structure_id="STRUCT_X",
        selected_models=["proteinsolver", "proteinmpnn"],
        overall_status="success",
        model_results={
            "proteinsolver": ModelExecutionResult(
                model_name="proteinsolver",
                status="success",
                is_compatible=True,
                candidates=[cand_ps],
            ),
            "proteinmpnn": ModelExecutionResult(
                model_name="proteinmpnn",
                status="success",
                is_compatible=True,
                candidates=[cand_mpnn],
            ),
        },
    )

    agg = CandidateAggregator()
    out = agg.aggregate(res)
    merged = out.unique_candidates[0]

    # No average or composite score
    assert "average_score" not in merged.model_scores
    assert "combined_score" not in merged.model_scores
    assert "composite_score" not in merged.model_scores
    assert merged.model_scores == {"proteinsolver": 10.0, "proteinmpnn": 2.0}


def test_multiple_score_observations_from_same_model_preserved_in_provenance():
    """If the same model samples the same sequence twice with different scores, both are preserved."""
    same_seq = "ACDEFGHIKL"
    prov1 = ModelProvenanceRecord(
        model_name="proteinmpnn",
        generation_type="ordinary",
        raw_score=1.5,
        generation_parameters={"seed": 101},
        timestamp="2026-11-05T18:00:00Z",
    )
    cand1 = CandidateRecord(
        candidate_id="c1",
        sequence=same_seq,
        sequence_length=10,
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        generation_provenance=[prov1],
        model_scores={"proteinmpnn": 1.5},
    )

    prov2 = ModelProvenanceRecord(
        model_name="proteinmpnn",
        generation_type="ordinary",
        raw_score=1.8,
        generation_parameters={"seed": 102},
        timestamp="2026-11-05T18:00:05Z",
    )
    cand2 = CandidateRecord(
        candidate_id="c2",
        sequence=same_seq,
        sequence_length=10,
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        generation_provenance=[prov2],
        model_scores={"proteinmpnn": 1.8},
    )

    res = OrchestrationResult(
        structure_id="STRUCT_Y",
        selected_models=["proteinmpnn"],
        overall_status="success",
        model_results={
            "proteinmpnn": ModelExecutionResult(
                model_name="proteinmpnn",
                status="success",
                is_compatible=True,
                candidates=[cand1, cand2],
            ),
        },
    )

    agg = CandidateAggregator()
    out = agg.aggregate(res)
    merged = out.unique_candidates[0]

    assert merged.occurrence_count == 2
    assert len(merged.generation_provenance) == 2
    assert merged.generation_provenance[0].raw_score == 1.5
    assert merged.generation_provenance[1].raw_score == 1.8
