"""Integration tests for ESMIF1Adapter coordinating full sequence generation and scoring."""

import os
import pytest

from input_processing.preprocessing import process_target_pdb
from sequence_generation.esmif1 import ESMIF1Adapter, ESMIF1Config
from sequence_generation.esmif1.exceptions import InputConversionError

SAMPLE_PDB = "sample_data/1L2Y.pdb"


def test_adapter_generate_candidates_e2e():
    """Verify end-to-end candidate generation through the ESMIF1Adapter using mock execution."""
    assert os.path.exists(SAMPLE_PDB), f"Sample PDB not found at {SAMPLE_PDB}"
    structure_result = process_target_pdb(SAMPLE_PDB, selected_chain_id="A")

    cfg = ESMIF1Config(use_mock=True, num_sequences=3, temperature=0.1, random_seed=42)
    adapter = ESMIF1Adapter(cfg)
    assert adapter.model_name == "esmif1"

    candidates = adapter.generate_candidates(structure_result)

    assert len(candidates) == 3
    target_len = structure_result.sequence_length

    for cand in candidates:
        assert cand.sequence_length == target_len
        assert len(cand.sequence) == target_len
        assert cand.source_models == ["esmif1"]
        assert "esmif1" in cand.model_scores
        assert cand.model_scores["esmif1"] is not None

        prov = cand.generation_provenance[0]
        assert prov.model_name == "esmif1"
        assert prov.generation_parameters["is_mock"] is True
        assert prov.generation_parameters["structure_id"] == structure_result.structure_id
        assert prov.generation_parameters["temperature"] == 0.1


def test_adapter_score_sequence():
    """Verify adapter score_sequence computes fullseq, withcoord, and perplexity."""
    structure_result = process_target_pdb(SAMPLE_PDB, selected_chain_id="A")
    adapter = ESMIF1Adapter(ESMIF1Config(use_mock=True))

    native_seq = structure_result.extracted_sequence
    ll_full, ll_coord, ppl = adapter.score_sequence(structure_result, native_seq)

    assert isinstance(ll_full, float)
    assert isinstance(ll_coord, float)
    assert isinstance(ppl, float)
    assert ppl > 0.0


def test_adapter_rejects_missing_coordinate_before_inference():
    """Verify adapter immediately rejects missing backbone coordinates when span masking is disabled."""
    structure_result = process_target_pdb(SAMPLE_PDB, selected_chain_id="A")
    # Simulate missing CA coordinate at residue 2
    structure_result.backbone_coordinates["CA"][2] = None

    adapter = ESMIF1Adapter(ESMIF1Config(use_mock=True, enable_span_masking=False))

    with pytest.raises(InputConversionError, match="partial backbone atoms missing"):
        adapter.generate_candidates(structure_result)
