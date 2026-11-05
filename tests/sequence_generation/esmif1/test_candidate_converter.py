"""Unit tests for ESMIF1CandidateConverter verifying candidate conversion and provenance."""

import pytest
from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from sequence_generation.esmif1.candidate_converter import ESMIF1CandidateConverter
from sequence_generation.esmif1.models import (
    ESMIF1InferenceResult,
    ESMIF1InputTensors,
)


def test_candidate_conversion_and_provenance():
    """Verify inference results map accurately to unified CandidateRecord schemas."""
    input_tensors = ESMIF1InputTensors(
        structure_id="1L2Y",
        chain_id="A",
        sequence="NLYIQWLKDG",
        sequence_length=10,
        coords=[[[1.0, 2.0, 3.0] for _ in range(3)] for _ in range(10)],
        coord_mask=[True] * 10,
        masked_positions=[],
        residue_mappings=[],
    )

    inference_result = ESMIF1InferenceResult(
        sequences=["AARQEWLARG", "EARRRWLAEG"],
        scores=[-1.25, -1.15],
        log_likelihoods_fullseq=[-1.25, -1.15],
        log_likelihoods_withcoord=[-1.25, -1.15],
        perplexities=[3.49, 3.16],
        is_mock=True,
        generation_parameters={"temperature": 0.1, "random_seed": 42},
    )

    records = ESMIF1CandidateConverter.convert_results(inference_result, input_tensors)

    assert len(records) == 2
    for idx, rec in enumerate(records):
        assert isinstance(rec, CandidateRecord)
        assert rec.candidate_id.startswith("cand_")
        assert rec.sequence == inference_result.sequences[idx]
        assert rec.sequence_length == 10
        assert rec.source_models == ["esmif1"]
        assert rec.generation_types == ["ordinary"]
        assert rec.model_scores["esmif1"] == inference_result.scores[idx]
        assert rec.validation_status == "valid"

        # Provenance verification
        assert len(rec.generation_provenance) == 1
        prov = rec.generation_provenance[0]
        assert isinstance(prov, ModelProvenanceRecord)
        assert prov.model_name == "esmif1"
        assert prov.generation_type == "ordinary"
        assert prov.raw_score == inference_result.scores[idx]
        assert prov.generation_parameters["structure_id"] == "1L2Y"
        assert prov.generation_parameters["chain_id"] == "A"
        assert prov.generation_parameters["is_mock"] is True
        assert prov.generation_parameters["temperature"] == 0.1


def test_deterministic_candidate_id():
    """Verify that identical sequences generate identical candidate IDs."""
    seq = "AARQEWLARGGANSGQPAPT"
    id1 = ESMIF1CandidateConverter._generate_candidate_id(seq)
    id2 = ESMIF1CandidateConverter._generate_candidate_id(seq)
    assert id1 == id2
    assert id1.startswith("cand_")
    assert len(id1) == 17  # 'cand_' (5) + 12 hex chars
