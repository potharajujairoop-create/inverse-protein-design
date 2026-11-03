"""Unit tests for ProteinSolver inference engine and mock candidate sampling."""

import pytest
from sequence_generation.proteinsolver.models import (
    ProteinSolverInputGraph,
    PROTEINSOLVER_AMINO_ACIDS,
)
from sequence_generation.proteinsolver.config import ProteinSolverConfig
from sequence_generation.proteinsolver.model_loader import MockProteinSolverModel
from sequence_generation.proteinsolver.inference import ProteinSolverInferenceEngine
from sequence_generation.proteinsolver.exceptions import InferenceError


def _create_test_graph(num_nodes: int = 10) -> ProteinSolverInputGraph:
    return ProteinSolverInputGraph(
        structure_id="test_struct",
        chain_id="A",
        num_nodes=num_nodes,
        edge_index=[[0, 1], [1, 0]],
        edge_distances=[3.8, 3.8],
        node_features=[20] * num_nodes,
        cutoff_distance=12.0
    )


def test_mock_inference_sampling_success():
    config = ProteinSolverConfig(use_mock=True, num_candidates=4, temperature=0.2)
    model = MockProteinSolverModel()
    engine = ProteinSolverInferenceEngine(model, config)

    graph = _create_test_graph(num_nodes=15)
    result = engine.sample_candidates(graph)

    assert result.is_mock is True
    assert len(result.sequences) == 4
    assert len(result.raw_scores) == 4
    assert len(result.log_probabilities) == 4
    assert all(len(s) == 15 for s in result.sequences)

    # Verify all characters in sampled sequences are canonical ProteinSolver amino acids
    valid_set = set(PROTEINSOLVER_AMINO_ACIDS)
    for seq in result.sequences:
        assert all(aa in valid_set for aa in seq)


def test_mock_inference_reproducibility():
    config1 = ProteinSolverConfig(use_mock=True, num_candidates=3, random_seed=123)
    config2 = ProteinSolverConfig(use_mock=True, num_candidates=3, random_seed=123)
    graph = _create_test_graph(num_nodes=8)

    res1 = ProteinSolverInferenceEngine(MockProteinSolverModel(), config1).sample_candidates(graph)
    res2 = ProteinSolverInferenceEngine(MockProteinSolverModel(), config2).sample_candidates(graph)

    assert res1.sequences == res2.sequences
    assert res1.raw_scores == res2.raw_scores


def test_invalid_empty_graph_raises():
    config = ProteinSolverConfig(use_mock=True)
    engine = ProteinSolverInferenceEngine(MockProteinSolverModel(), config)

    empty_graph = ProteinSolverInputGraph(
        structure_id="test",
        chain_id="A",
        num_nodes=0,
        edge_index=[[], []],
        edge_distances=[],
        node_features=[]
    )

    with pytest.raises(InferenceError, match="num_nodes <= 0"):
        engine.sample_candidates(empty_graph)
