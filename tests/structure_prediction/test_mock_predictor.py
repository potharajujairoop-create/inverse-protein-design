"""Unit and integration tests for MockStructurePredictor."""
from pathlib import Path
import pytest

from structure_evaluation.structure_parser import StructureParser
from structure_prediction.exceptions import PredictorUnavailableError
from structure_prediction.mock_predictor import MockStructurePredictor
from structure_prediction.models import StructurePredictionRequest


def test_mock_predictor_capabilities():
    """Verifies capabilities of MockStructurePredictor."""
    predictor = MockStructurePredictor(predictor_version="mock-test-1.0")
    caps = predictor.get_capabilities()

    assert caps.predictor_name == "mock_predictor"
    assert caps.predictor_version == "mock-test-1.0"
    assert caps.is_mock is True
    assert caps.supports_plddt is True
    assert caps.supports_pae is False
    assert caps.is_local is True
    assert caps.requires_gpu is False


def test_mock_predictor_predict_deterministic(tmp_path):
    """Verifies that MockStructurePredictor produces deterministic outputs for same sequence and seed."""
    predictor = MockStructurePredictor(default_output_dir=tmp_path)
    seq = "ACDEFGHIKLMNPQRSTVWY"

    req1 = StructurePredictionRequest.create(
        candidate_id="cand_mock_1",
        input_sequence=seq,
        predictor_name="mock_predictor",
        prediction_parameters={"seed": 42},
    )
    req2 = StructurePredictionRequest.create(
        candidate_id="cand_mock_2",
        input_sequence=seq,
        predictor_name="mock_predictor",
        prediction_parameters={"seed": 42},
    )

    res1 = predictor.predict(req1)
    res2 = predictor.predict(req2)

    assert res1.prediction_status == "completed"
    assert res2.prediction_status == "completed"
    assert res1.is_mock is True
    assert res2.is_mock is True

    # PDB files exist
    assert res1.output_structure_path is not None
    assert res1.output_structure_path.exists()
    assert res2.output_structure_path is not None
    assert res2.output_structure_path.exists()

    # Coordinates must be identical for same seed
    text1 = res1.output_structure_path.read_text(encoding="utf-8")
    text2 = res2.output_structure_path.read_text(encoding="utf-8")

    # Filter out headers containing timestamps or random prediction IDs
    atoms1 = [line for line in text1.splitlines() if line.startswith("ATOM")]
    atoms2 = [line for line in text2.splitlines() if line.startswith("ATOM")]
    assert atoms1 == atoms2

    # pLDDT values must be identical
    assert res1.confidence_metadata.plddt_values == res2.confidence_metadata.plddt_values
    assert len(res1.confidence_metadata.plddt_values) == 20


def test_mock_predictor_different_seeds_produce_different_plddt(tmp_path):
    """Verifies that different seeds yield distinct pseudo-pLDDT values."""
    predictor = MockStructurePredictor(default_output_dir=tmp_path)
    seq = "ACDEFGHIKL"

    req1 = StructurePredictionRequest.create(
        candidate_id="c1",
        input_sequence=seq,
        predictor_name="mock_predictor",
        prediction_parameters={"seed": 100},
    )
    req2 = StructurePredictionRequest.create(
        candidate_id="c2",
        input_sequence=seq,
        predictor_name="mock_predictor",
        prediction_parameters={"seed": 200},
    )

    res1 = predictor.predict(req1)
    res2 = predictor.predict(req2)

    assert res1.confidence_metadata.plddt_values != res2.confidence_metadata.plddt_values


def test_mock_structure_contains_synthetic_remark_headers(tmp_path):
    """Verifies that the generated PDB file contains unambiguous REMARK 999 mock warnings."""
    predictor = MockStructurePredictor(default_output_dir=tmp_path)
    req_canonical = StructurePredictionRequest.create(
        candidate_id="c_remark",
        input_sequence="ADEFGHKLMN",
        predictor_name="mock_predictor",
    )
    res = predictor.predict(req_canonical)

    pdb_text = res.output_structure_path.read_text(encoding="utf-8")
    assert "REMARK 999 SYNTHETIC TEST FIXTURE - MOCK STRUCTURE" in pdb_text
    assert "THIS IS NOT A REAL PREDICTION" in pdb_text


def test_mock_structure_parses_with_phase_6d1_structure_parser(tmp_path):
    """Verifies end-to-end integration: StructureParser parses mock structure with exact sequence concordance."""
    predictor = MockStructurePredictor(default_output_dir=tmp_path)
    seq = "MKWVTFISLLFLFSSAYSRGVFRRDTHKSEIAHRFKDLGEEHFKGLVLIAFSQYLQQCPFDEHVKLVN"
    req = StructurePredictionRequest.create(
        candidate_id="cand_parser_integration",
        input_sequence=seq,
        predictor_name="mock_predictor",
    )
    result = predictor.predict(req)

    parser = StructureParser()
    structure_rec = parser.parse(
        file_input=result.output_structure_path,
        structure_id="mock_parsed",
        chain_id="A",
        candidate_sequence=seq,
        confidence_provenance="unverified",
    )

    assert structure_rec.metadata.structure_id == "mock_parsed"
    assert structure_rec.selected_chain == "A"
    assert structure_rec.validation_result.sequence_concordance == 1.0
    assert len(structure_rec.validation_result.sequence_mismatches) == 0
    assert structure_rec.validation_result.resolved_ca_count == len(seq)
    assert structure_rec.validation_result.coordinate_coverage == 1.0


def test_mock_predictor_availability_toggle(tmp_path):
    """Verifies that toggling availability prevents execution and raises PredictorUnavailableError."""
    predictor = MockStructurePredictor(default_output_dir=tmp_path, is_operational=False)
    assert predictor.is_available() is False

    valid, msgs = predictor.validate_environment()
    assert valid is False
    assert any("unavailable" in m.lower() for m in msgs)

    req = StructurePredictionRequest.create(
        candidate_id="c_unavail",
        input_sequence="ACDEF",
        predictor_name="mock_predictor",
    )
    with pytest.raises(PredictorUnavailableError):
        predictor.predict(req)

    # Re-enable
    predictor.set_availability(True)
    assert predictor.is_available() is True
    res = predictor.predict(req)
    assert res.prediction_status == "completed"
