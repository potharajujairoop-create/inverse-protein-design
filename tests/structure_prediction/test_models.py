"""Unit tests for structure prediction framework Pydantic models."""
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import pytest
from pydantic import ValidationError

from structure_prediction.models import (
    ConfidenceMetadata,
    StructurePredictionRequest,
    StructurePredictionResult,
    StructurePredictorCapabilities,
)


def test_request_valid_creation():
    """Verifies creation of valid StructurePredictionRequest via constructor and helper."""
    seq = "ACDEFGHIKLMNPQRSTVWY"
    seq_hash = hashlib.sha256(seq.encode("utf-8")).hexdigest()

    req = StructurePredictionRequest(
        candidate_id="cand_001",
        input_sequence=seq,
        sequence_sha256=seq_hash,
        predictor_name="mock_predictor",
        prediction_parameters={"seed": 123},
        metadata={"generator": "esmif1"},
    )
    assert req.candidate_id == "cand_001"
    assert req.input_sequence == seq
    assert req.sequence_sha256 == seq_hash
    assert req.predictor_name == "mock_predictor"
    assert req.prediction_parameters["seed"] == 123
    assert req.metadata["generator"] == "esmif1"

    # Test create() factory method
    req2 = StructurePredictionRequest.create(
        candidate_id="cand_002",
        input_sequence=seq,
        predictor_name="mock_predictor",
    )
    assert req2.candidate_id == "cand_002"
    assert req2.sequence_sha256 == seq_hash


def test_request_empty_candidate_id_raises():
    """Verifies that empty or whitespace-only candidate_id is rejected."""
    seq = "ACDEF"
    seq_hash = hashlib.sha256(seq.encode("utf-8")).hexdigest()

    with pytest.raises(ValidationError):
        StructurePredictionRequest(
            candidate_id="",
            input_sequence=seq,
            sequence_sha256=seq_hash,
            predictor_name="mock_predictor",
        )

    with pytest.raises(ValidationError):
        StructurePredictionRequest(
            candidate_id="   ",
            input_sequence=seq,
            sequence_sha256=seq_hash,
            predictor_name="mock_predictor",
        )


def test_request_sequence_validation_rejects_internal_whitespace_and_invalid_chars():
    """Verifies that whitespace and non-canonical amino acids are strictly rejected without silent modification."""
    # Internal whitespace
    with pytest.raises(ValidationError, match="whitespace"):
        StructurePredictionRequest.create(
            candidate_id="c1",
            input_sequence="ACD EF",
            predictor_name="mock_predictor",
        )

    # Line breaks
    with pytest.raises(ValidationError, match="whitespace"):
        StructurePredictionRequest.create(
            candidate_id="c2",
            input_sequence="ACD\nEF",
            predictor_name="mock_predictor",
        )

    # Non-canonical characters (e.g. X, B, Z, J, U, numbers)
    with pytest.raises(ValidationError, match="non-canonical"):
        StructurePredictionRequest.create(
            candidate_id="c3",
            input_sequence="ACDXEF",
            predictor_name="mock_predictor",
        )

    with pytest.raises(ValidationError, match="non-canonical"):
        StructurePredictionRequest.create(
            candidate_id="c4",
            input_sequence="ACD12EF",
            predictor_name="mock_predictor",
        )


def test_request_hash_mismatch_raises():
    """Verifies that tampering with sequence_sha256 is caught by validation."""
    seq = "ACDEFGH"
    bogus_hash = "0" * 64
    with pytest.raises(ValidationError, match="sequence_sha256 mismatch"):
        StructurePredictionRequest(
            candidate_id="c1",
            input_sequence=seq,
            sequence_sha256=bogus_hash,
            predictor_name="mock_predictor",
        )


def test_confidence_metadata_validation():
    """Verifies validation and range enforcement on ConfidenceMetadata."""
    valid_conf = ConfidenceMetadata(
        plddt_values=[85.0, 92.5, 70.0],
        plddt_source="b_factor",
        mean_plddt=82.5,
        confidence_method="alphafold_plddt",
        confidence_available=True,
        confidence_provenance="adapter_verified",
    )
    assert valid_conf.confidence_available is True
    assert valid_conf.mean_plddt == 82.5

    # Out-of-range pLDDT (>100 or <0)
    with pytest.raises(ValidationError, match="out of valid"):
        ConfidenceMetadata(plddt_values=[105.0])

    with pytest.raises(ValidationError, match="out of valid"):
        ConfidenceMetadata(plddt_values=[-5.0])

    with pytest.raises(ValidationError, match="out of valid"):
        ConfidenceMetadata(mean_plddt=120.0)


def test_result_status_validation():
    """Verifies that completed and failed statuses enforce proper output fields."""
    now = datetime.now(timezone.utc)
    seq = "ACDEF"
    seq_hash = hashlib.sha256(seq.encode("utf-8")).hexdigest()

    # Completed status requires output_structure_path and output_structure_format
    with pytest.raises(ValidationError, match="Completed prediction must provide output_structure_path"):
        StructurePredictionResult(
            prediction_id="p1",
            candidate_id="c1",
            input_sequence=seq,
            sequence_sha256=seq_hash,
            predictor_name="mock",
            predictor_version="1.0",
            prediction_timestamp=now,
            prediction_status="completed",
            output_structure_path=None,
            output_structure_format="pdb",
        )

    with pytest.raises(ValidationError, match="Completed prediction must specify output_structure_format"):
        StructurePredictionResult(
            prediction_id="p1",
            candidate_id="c1",
            input_sequence=seq,
            sequence_sha256=seq_hash,
            predictor_name="mock",
            predictor_version="1.0",
            prediction_timestamp=now,
            prediction_status="completed",
            output_structure_path=Path("dummy.pdb"),
            output_structure_format=None,
        )

    # Failed status requires an explanation in errors or warnings
    with pytest.raises(ValidationError, match="Failed prediction must provide at least one error"):
        StructurePredictionResult(
            prediction_id="p2",
            candidate_id="c1",
            input_sequence=seq,
            sequence_sha256=seq_hash,
            predictor_name="mock",
            predictor_version="1.0",
            prediction_timestamp=now,
            prediction_status="failed",
            errors=[],
            warnings=[],
        )


def test_capabilities_model():
    """Verifies StructurePredictorCapabilities immutability and default fields."""
    caps = StructurePredictorCapabilities(
        predictor_name="mock_predictor",
        predictor_version="1.0.0",
        supports_plddt=True,
        supports_pae=False,
        is_local=True,
        requires_gpu=False,
        max_sequence_length=1500,
        accepted_input_formats=["raw_sequence"],
        accepted_output_formats=["pdb"],
        is_mock=True,
    )
    assert caps.predictor_name == "mock_predictor"
    assert caps.is_mock is True
    assert caps.supports_plddt is True
    assert caps.supports_pae is False

    # Immutability
    with pytest.raises(ValidationError):
        caps.predictor_name = "other"  # type: ignore
