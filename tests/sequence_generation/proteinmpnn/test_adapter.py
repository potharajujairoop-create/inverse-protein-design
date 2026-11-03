"""Integration tests for ProteinMPNN adapter."""

from pathlib import Path
import pytest

from input_processing.preprocessing import process_target_pdb
from sequence_generation.proteinmpnn.config import ProteinMPNNConfig
from sequence_generation.proteinmpnn.adapter import ProteinMPNNAdapter

SAMPLE_PDB_PATH = Path("sample_data/1L2Y.pdb")


def test_adapter_generate_candidates_e2e():
    """Verifies end-to-end execution of ProteinMPNN adapter on benchmark structure in mock mode."""
    assert SAMPLE_PDB_PATH.exists()
    structure_result = process_target_pdb(str(SAMPLE_PDB_PATH), selected_chain_id="A")

    config = ProteinMPNNConfig(
        use_mock=True,
        num_sequences=3,
        temperature=0.2,
        random_seed=42
    )
    adapter = ProteinMPNNAdapter(config)

    assert adapter.model_name == "proteinmpnn"

    candidates = adapter.generate_candidates(structure_result)

    assert len(candidates) == 3
    for cand in candidates:
        assert cand.sequence_length == structure_result.sequence_length
        assert len(cand.sequence) == structure_result.sequence_length
        assert cand.source_models == ["proteinmpnn"]
        assert cand.generation_types == ["ordinary"]
        prov = cand.generation_provenance[0]
        assert prov.model_name == "proteinmpnn"
        assert prov.generation_parameters["is_mock"] is True
        assert prov.raw_score is not None


def test_adapter_generate_with_fixed_positions():
    """Verifies that fixed positions are preserved in adapter-generated sequences."""
    structure_result = process_target_pdb(str(SAMPLE_PDB_PATH), selected_chain_id="A")
    native_seq = structure_result.extracted_sequence

    # Fix the first 3 residues
    config = ProteinMPNNConfig(use_mock=True, num_sequences=2, random_seed=7)
    adapter = ProteinMPNNAdapter(config)

    candidates = adapter.generate_candidates(structure_result, fixed_positions=[0, 1, 2])

    for cand in candidates:
        assert cand.sequence[0:3] == native_seq[0:3]


def test_adapter_rejects_missing_coordinate_before_inference():
    """Verifies that missing backbone coordinates are rejected before inference."""
    from sequence_generation.proteinmpnn.exceptions import InputConversionError

    structure_result = process_target_pdb(str(SAMPLE_PDB_PATH), selected_chain_id="A")
    # Simulate missing N atom at residue 0
    structure_result.backbone_coordinates["N"][0] = None

    adapter = ProteinMPNNAdapter(ProteinMPNNConfig(use_mock=True))

    with pytest.raises(InputConversionError) as exc_info:
        adapter.generate_candidates(structure_result)
    assert "missing 'N' backbone coordinate" in str(exc_info.value)
