"""Unit tests for ProteinSolver candidate conversion and provenance retention."""

import pytest
from sequence_generation.proteinsolver.models import (
    ProteinSolverInputGraph,
    ProteinSolverInferenceResult,
)
from sequence_generation.proteinsolver.candidate_converter import ProteinSolverCandidateConverter


def test_candidate_conversion_and_provenance():
    graph = ProteinSolverInputGraph(
        structure_id="1abc",
        chain_id="A",
        num_nodes=5,
        edge_index=[[0, 1], [1, 0]],
        edge_distances=[3.8, 3.8],
        node_features=[20] * 5,
        cutoff_distance=12.0
    )
    inference_result = ProteinSolverInferenceResult(
        sequences=["ACDEF", "GHIKL"],
        log_probabilities=[-5.2, -6.1],
        raw_scores=[1.04, 1.22],
        generation_method="mock_sampling",
        execution_time_seconds=0.01,
        is_mock=True,
        generation_parameters={"temperature": 0.2, "random_seed": 42}
    )

    candidates = ProteinSolverCandidateConverter.convert_results(inference_result, graph)

    assert len(candidates) == 2

    c0 = candidates[0]
    assert c0.sequence == "ACDEF"
    assert c0.sequence_length == 5
    assert c0.source_models == ["proteinsolver"]
    assert c0.generation_types == ["ordinary"]
    assert c0.model_scores == {"proteinsolver": 1.04}
    assert c0.duplicate_status is False
    assert c0.occurrence_count == 1

    # Check provenance details
    assert len(c0.generation_provenance) == 1
    prov = c0.generation_provenance[0]
    assert prov.model_name == "proteinsolver"
    assert prov.generation_type == "ordinary"
    assert prov.raw_score == 1.04
    assert prov.generation_parameters["structure_id"] == "1abc"
    assert prov.generation_parameters["chain_id"] == "A"
    assert prov.generation_parameters["cutoff_distance"] == 12.0
    assert prov.generation_parameters["is_mock"] is True


def test_deterministic_candidate_id():
    seq = "ACDEFGHIKLMNPQRSTVWY"
    id1 = ProteinSolverCandidateConverter._generate_candidate_id(seq)
    id2 = ProteinSolverCandidateConverter._generate_candidate_id(seq)
    assert id1 == id2
    assert id1.startswith("cand_")
