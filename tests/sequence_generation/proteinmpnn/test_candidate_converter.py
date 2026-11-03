"""Unit tests for ProteinMPNN candidate converter."""

import pytest
from sequence_generation.proteinmpnn.models import (
    ProteinMPNNInputTensors,
    ProteinMPNNInferenceResult,
)
from sequence_generation.proteinmpnn.candidate_converter import ProteinMPNNCandidateConverter


def test_candidate_conversion_and_provenance():
    """Verifies that inference results are converted into unified CandidateRecord instances with full provenance."""
    L = 5
    input_tensors = ProteinMPNNInputTensors(
        structure_id="TEST_PROV",
        chain_id="A",
        sequence_length=L,
        X=[[[0.0, 0.0, 0.0] for _ in range(4)] for _ in range(L)],
        S=[0, 1, 2, 3, 4],
        mask=[1.0] * L,
        chain_M=[1.0] * L,
        residue_idx=list(range(1, L + 1)),
        chain_encoding_all=[1] * L,
        is_mock=True,
    )

    inference_result = ProteinMPNNInferenceResult(
        sequences=["ACDEF", "FGHIJ"],
        scores=[1.452, 1.890],
        sequence_recovery_rates=[0.60, 0.20],
        generation_method="mock_sampling",
        execution_time_seconds=0.05,
        is_mock=True,
        generation_parameters={"temperature": 0.5, "random_seed": 42}
    )

    candidates = ProteinMPNNCandidateConverter.convert_results(inference_result, input_tensors)

    assert len(candidates) == 2

    c1 = candidates[0]
    assert c1.sequence == "ACDEF"
    assert c1.sequence_length == 5
    assert c1.source_models == ["proteinmpnn"]
    assert c1.generation_types == ["ordinary"]
    assert c1.model_scores == {"proteinmpnn": 1.452}
    assert c1.validation_status == "pending"

    prov1 = c1.generation_provenance[0]
    assert prov1.model_name == "proteinmpnn"
    assert prov1.generation_type == "ordinary"
    assert prov1.raw_score == 1.452
    assert prov1.generation_parameters["is_mock"] is True
    assert prov1.generation_parameters["structure_id"] == "TEST_PROV"
    assert prov1.generation_parameters["chain_id"] == "A"
    assert prov1.generation_parameters["sequence_recovery_rate"] == 0.60
    assert prov1.generation_parameters["temperature"] == 0.5


def test_deterministic_candidate_id():
    """Verifies that identical sequences produce identical candidate IDs."""
    id1 = ProteinMPNNCandidateConverter._generate_candidate_id("ACDEFGHIKLMNPQRSTVWY")
    id2 = ProteinMPNNCandidateConverter._generate_candidate_id("ACDEFGHIKLMNPQRSTVWY")
    id3 = ProteinMPNNCandidateConverter._generate_candidate_id("YCDEFGHIKLMNPQRSTVWA")

    assert id1 == id2
    assert id1 != id3
    assert id1.startswith("cand_")
