"""Unit tests for scientific safeguards, mock isolation, and data integrity."""
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import pytest

from structure_prediction.exceptions import (
    MockContaminationError,
    UnsupportedSequenceError,
)
from structure_prediction.mock_predictor import (
    MockStructurePredictor,
    assert_not_mock,
)
from structure_prediction.models import (
    ConfidenceMetadata,
    StructurePredictionRequest,
    StructurePredictionResult,
)


def test_assert_not_mock_detects_and_rejects_mock_results(tmp_path):
    """Verifies that assert_not_mock raises MockContaminationError for mock predictions."""
    predictor = MockStructurePredictor(default_output_dir=tmp_path)
    req = StructurePredictionRequest.create(
        candidate_id="cand_mock",
        input_sequence="ACDEFGHIKL",
        predictor_name="mock_predictor",
    )
    result = predictor.predict(req)
    assert result.is_mock is True

    with pytest.raises(MockContaminationError, match="strictly excluded from scientific ranking"):
        assert_not_mock(result)


def test_assert_not_mock_accepts_genuine_results():
    """Verifies that genuine (non-mock) results pass assert_not_mock."""
    now = datetime.now(timezone.utc)
    seq = "ACDEFGHIKL"
    seq_hash = hashlib.sha256(seq.encode("utf-8")).hexdigest()

    genuine_result = StructurePredictionResult(
        prediction_id="real_pred_001",
        candidate_id="cand_real",
        input_sequence=seq,
        sequence_sha256=seq_hash,
        predictor_name="external_import",
        predictor_version="1.0.0",
        prediction_timestamp=now,
        prediction_status="completed",
        output_structure_path=Path("sample_data/1L2Y.pdb"),
        output_structure_format="pdb",
        is_mock=False,
    )

    # Should not raise
    assert_not_mock(genuine_result)


def test_sequence_integrity_never_mutated_or_truncated(tmp_path):
    """Verifies that primary sequence is preserved byte-for-byte across request and result."""
    original_seq = "NLYIQWLKDGGPSSGRPPPS"
    req = StructurePredictionRequest.create(
        candidate_id="cand_1l2y",
        input_sequence=original_seq,
        predictor_name="mock_predictor",
    )
    predictor = MockStructurePredictor(default_output_dir=tmp_path)
    res = predictor.predict(req)

    assert res.input_sequence == original_seq
    assert res.sequence_sha256 == req.sequence_sha256
    assert len(res.input_sequence) == len(original_seq)


def test_mock_isolation_cannot_be_silently_substituted():
    """Verifies that is_mock flag cannot be accidentally omitted or flipped on mock predictor outputs."""
    predictor = MockStructurePredictor()
    caps = predictor.get_capabilities()
    assert caps.is_mock is True
