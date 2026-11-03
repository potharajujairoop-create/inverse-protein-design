"""Integration tests verifying real ProteinSolver checkpoint loading and CPU inference."""

import os
import pytest
from pathlib import Path

from input_processing.preprocessing import process_target_pdb
from sequence_generation.proteinsolver.config import ProteinSolverConfig
from sequence_generation.proteinsolver.adapter import ProteinSolverAdapter
from sequence_generation.proteinsolver.model_loader import ProteinSolverModelLoader
from sequence_generation.proteinsolver.proteinnet import ProteinNet
from sequence_generation.proteinsolver.models import PROTEINSOLVER_AMINO_ACIDS

CHECKPOINT_PATH = Path("checkpoints/proteinsolver/e53-s1952148-d93703104.state")
SAMPLE_PDB_PATH = Path("sample_data/1L2Y.pdb")


@pytest.mark.skipif(not CHECKPOINT_PATH.exists(), reason="Official checkpoint not found")
def test_real_checkpoint_loading():
    """Verifies that the official checkpoint loads strictly into ProteinNet on CPU."""
    config = ProteinSolverConfig(
        checkpoint_path=str(CHECKPOINT_PATH),
        use_mock=False,
        device="cpu"
    )
    model = ProteinSolverModelLoader.load_model(config)
    assert isinstance(model, ProteinNet)
    assert not model.training
    # Verify parameter device
    param = next(model.parameters())
    assert param.device.type == "cpu"


@pytest.mark.skipif(not (CHECKPOINT_PATH.exists() and SAMPLE_PDB_PATH.exists()), reason="Checkpoint or sample PDB missing")
def test_real_cpu_inference_e2e():
    """Verifies end-to-end CPU generation with real checkpoint on a validated structure."""
    structure_result = process_target_pdb(str(SAMPLE_PDB_PATH), selected_chain_id="A")
    assert structure_result.proteinsolver_compatible is True

    config = ProteinSolverConfig(
        checkpoint_path=str(CHECKPOINT_PATH),
        use_mock=False,
        num_candidates=2,
        temperature=1.0,
        value_selection_strategy="multinomial",
        random_seed=123
    )
    adapter = ProteinSolverAdapter(config)
    candidates = adapter.generate_candidates(structure_result)

    assert len(candidates) == 2
    for cand in candidates:
        assert cand.sequence_length == structure_result.sequence_length
        assert len(cand.sequence) == structure_result.sequence_length
        # No unassigned mask tokens
        assert "-" not in cand.sequence
        # All characters belong to canonical vocabulary
        for aa in cand.sequence:
            assert aa in PROTEINSOLVER_AMINO_ACIDS
        # Verify provenance
        assert cand.source_models == ["proteinsolver"]
        prov = cand.generation_provenance[0]
        assert prov.model_name == "proteinsolver"
        assert prov.generation_parameters["is_mock"] is False
        assert prov.raw_score is not None
        assert prov.raw_score > 0.0


@pytest.mark.skipif(not (CHECKPOINT_PATH.exists() and SAMPLE_PDB_PATH.exists()), reason="Checkpoint or sample PDB missing")
def test_real_cpu_inference_map_greedy():
    """Verifies deterministic MAP (greedy argmax) residue selection on real model."""
    structure_result = process_target_pdb(str(SAMPLE_PDB_PATH), selected_chain_id="A")

    config = ProteinSolverConfig(
        checkpoint_path=str(CHECKPOINT_PATH),
        use_mock=False,
        num_candidates=1,
        value_selection_strategy="map"
    )
    adapter = ProteinSolverAdapter(config)
    candidates = adapter.generate_candidates(structure_result)

    assert len(candidates) == 1
    cand = candidates[0]
    assert cand.sequence_length == 20
    assert "-" not in cand.sequence
    assert cand.generation_provenance[0].generation_parameters["is_mock"] is False
