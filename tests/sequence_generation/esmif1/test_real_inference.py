"""Automated regression and integration tests for real ESM-IF1 checkpoint inference."""
import os
import pytest
from pathlib import Path

from input_processing import process_target_pdb
from sequence_generation.esmif1.config import ESMIF1Config
from sequence_generation.esmif1.model_loader import ESMIF1ModelLoader
from sequence_generation.esmif1.adapter import ESMIF1Adapter
from sequence_generation.esmif1.models import CANONICAL_AMINO_ACIDS

CHECKPOINT_PATH = Path("sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt")
PDB_PATH = Path("sample_data/1L2Y.pdb")

requires_checkpoint = pytest.mark.skipif(
    not CHECKPOINT_PATH.exists() or not PDB_PATH.exists(),
    reason="Official ESM-IF1 checkpoint or sample PDB not found on disk."
)


@requires_checkpoint
def test_real_checkpoint_manifest():
    """Validates checkpoint file integrity and presence."""
    assert CHECKPOINT_PATH.exists()
    size = CHECKPOINT_PATH.stat().st_size
    assert size > 1_600_000_000, f"Checkpoint size {size} is unexpectedly small."


@requires_checkpoint
def test_real_model_loading():
    """Validates real ESM-IF1 model loading, parameter count, and alphabet."""
    cfg = ESMIF1Config(
        checkpoint_path=str(CHECKPOINT_PATH),
        use_mock=False,
        device="cpu",
    )
    bundle = ESMIF1ModelLoader.load_model(cfg)
    model, alphabet = bundle
    assert not bundle.is_mock
    params = sum(p.numel() for p in model.parameters())
    assert params > 140_000_000, f"Expected >140M params, got {params}"
    assert len(alphabet.all_toks) == 35


@requires_checkpoint
def test_real_native_sequence_scoring():
    """Validates official sequence scoring on the native 1L2Y backbone."""
    parsed = process_target_pdb(str(PDB_PATH))
    native_seq = parsed.extracted_sequence

    cfg = ESMIF1Config(
        checkpoint_path=str(CHECKPOINT_PATH),
        use_mock=False,
        device="cpu",
    )
    adapter = ESMIF1Adapter(config=cfg)
    ll_full, ll_coord, ppl = adapter.score_sequence(parsed, native_seq)

    assert isinstance(ll_full, float)
    assert isinstance(ll_coord, float)
    assert isinstance(ppl, float)
    assert -5.0 < ll_full < 0.0
    assert -5.0 < ll_coord < 0.0
    assert 1.0 < ppl < 20.0


@requires_checkpoint
def test_real_candidate_generation():
    """Validates generation of candidate sequences using the real pretrained model."""
    parsed = process_target_pdb(str(PDB_PATH))

    cfg = ESMIF1Config(
        checkpoint_path=str(CHECKPOINT_PATH),
        use_mock=False,
        device="cpu",
        temperature=1.0,
        random_seed=123,
        num_sequences=2,
    )
    adapter = ESMIF1Adapter(config=cfg)
    candidates = adapter.generate_candidates(parsed)

    assert len(candidates) == 2
    for cand in candidates:
        assert len(cand.sequence) == 20
        assert all(aa in CANONICAL_AMINO_ACIDS for aa in cand.sequence)
        assert cand.validation_status == "valid"
        assert cand.source_models == ["esmif1"]
        assert "esmif1" in cand.model_scores
        score = cand.model_scores["esmif1"]
        assert score is not None
        assert -10.0 < score < 0.0


@requires_checkpoint
def test_real_generation_determinism_with_seed():
    """Validates reproducibility with fixed random seed."""
    parsed = process_target_pdb(str(PDB_PATH))

    cfg = ESMIF1Config(
        checkpoint_path=str(CHECKPOINT_PATH),
        use_mock=False,
        device="cpu",
        temperature=1.0,
        random_seed=999,
        num_sequences=1,
    )
    adapter1 = ESMIF1Adapter(config=cfg)
    cands1 = adapter1.generate_candidates(parsed)

    adapter2 = ESMIF1Adapter(config=cfg)
    cands2 = adapter2.generate_candidates(parsed)

    assert cands1[0].sequence == cands2[0].sequence
