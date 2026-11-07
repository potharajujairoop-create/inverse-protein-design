"""
Integration tests for real DGIF guided generation on CPU using real checkpoints and 1L2Y.pdb.
Validates:
1. Real model loading (ESM-IF1 + Solubility + Thermostability).
2. Unguided baseline generation.
3. Solubility-only DGIF generation.
4. Thermostability-only DGIF generation.
5. Dual-property DGIF generation.
6. Model parameter immutability and lack of parameter gradients.
7. Architectural invariants: cross-attention invariance, canonical-only sequence tokens.
"""
import os
import pytest
import numpy as np
import torch

from input_processing import process_target_pdb
from sequence_generation.esmif1.input_converter import ESMIF1InputConverter
from sequence_generation.esmif1.config import ESMIF1Config
from sequence_generation.esmif1.model_loader import ESMIF1ModelLoader
from sequence_generation.esmif1.adapter import ESMIF1Adapter
from sequence_generation.esmif1.models import CANONICAL_AMINO_ACIDS
from dgif_guided_generation.config import DGIFGuidanceConfig, DiscriminatorCheckpointMetadata
from dgif_guided_generation.property_predictors import (
    SolubilityDiscriminator,
    ThermostabilityDiscriminator,
)
from dgif_guided_generation.guided_generator import DGIFGuidedGenerator

PDB_PATH = "sample_data/1L2Y.pdb"
ESMIF1_CKPT = "sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt"
SOLUBILITY_CKPT = "dgif_guided_generation/checkpoints/classifier_head_solubility_epoch_last.pt"
THERMOSTABILITY_CKPT = "dgif_guided_generation/checkpoints/classifier_head_stability_epoch_last.pt"

requires_all_checkpoints = pytest.mark.skipif(
    not (os.path.exists(ESMIF1_CKPT) and os.path.exists(SOLUBILITY_CKPT) and os.path.exists(THERMOSTABILITY_CKPT) and os.path.exists(PDB_PATH)),
    reason="One or more required real checkpoints or 1L2Y.pdb fixture not found."
)


@pytest.fixture(scope="module")
def input_backbone():
    """Extracts 1L2Y chain A backbone coordinates."""
    parsed = process_target_pdb(PDB_PATH, selected_chain_id="A")
    input_tensors = ESMIF1InputConverter.convert_structure(parsed)
    coords = np.asarray(input_tensors.coords, dtype=np.float32)
    return parsed, coords


@pytest.fixture(scope="module")
def shared_models():
    """Loads ESM-IF1 bundle and both real property discriminators once for the test module."""
    esm_cfg = ESMIF1Config(checkpoint_path=ESMIF1_CKPT, use_mock=False, device="cpu", num_sequences=1)
    adapter = ESMIF1Adapter(esm_cfg)

    sol_model = SolubilityDiscriminator.load_from_checkpoint(SOLUBILITY_CKPT)
    thermo_model = ThermostabilityDiscriminator.load_from_checkpoint(THERMOSTABILITY_CKPT)

    return adapter, adapter.bundle, sol_model, thermo_model


@requires_all_checkpoints
def test_real_model_loading_and_attributes(shared_models):
    """Verifies that all three models load strictly and report real (non-mock) status."""
    adapter, bundle, sol_model, thermo_model = shared_models

    assert not bundle.is_mock
    assert not sol_model.is_mock
    assert not thermo_model.is_mock

    assert sol_model.property_name == "solubility"
    assert thermo_model.property_name == "thermostability"

    assert sol_model.output_dim == 2
    assert thermo_model.output_dim == 1


@requires_all_checkpoints
def test_unguided_baseline_generation(shared_models, input_backbone):
    """Verifies unguided ESM-IF1 baseline sampling on 1L2Y backbone."""
    adapter, _, _, _ = shared_models
    parsed, _ = input_backbone

    adapter.config.random_seed = 42
    adapter.config.num_sequences = 1
    candidates = adapter.generate_candidates(parsed)

    assert len(candidates) == 1
    cand = candidates[0]
    assert len(cand.sequence) == 20
    assert all(c in CANONICAL_AMINO_ACIDS for c in cand.sequence)
    assert cand.sequence == "MNAVRWNANGGTQAGTPEPA"


@requires_all_checkpoints
def test_solubility_guided_generation(shared_models, input_backbone):
    """Verifies real solubility-only DGIF guidance produces valid sequences and correct telemetry."""
    _, bundle, sol_model, _ = shared_models
    _, coords = input_backbone

    guidance_cfg = DGIFGuidanceConfig(
        objective="solubility",
        solubility_weight=1.0,
        thermostability_weight=0.0,
        step_size=0.1,
        num_iterations=2,
        kl_scale=0.5,
        temperature=1.0,
        use_mock_discriminators=False,
        random_seed=42,
    )
    generator = DGIFGuidedGenerator(
        model_or_bundle=bundle,
        config=guidance_cfg,
        solubility_predictor=sol_model,
        device="cpu",
    )
    res = generator.generate(coords, seed=42)

    assert len(res.sequence) == 20
    assert all(c in CANONICAL_AMINO_ACIDS for c in res.sequence)
    assert not res.is_mock
    assert res.property_mode == "solubility"
    assert len(res.telemetry) == 19

    # Verify telemetry invariants for every decoding step
    for step in res.telemetry:
        for it in step["iterations"]:
            assert it["cross_attention_unchanged"] is True
            assert it["model_parameters_unchanged"] is True
            assert it["all_gradients_finite"] is True
            assert "solubility" in it["individual_property_losses"]
            assert "thermostability" not in it["individual_property_losses"]


@requires_all_checkpoints
def test_thermostability_guided_generation(shared_models, input_backbone):
    """Verifies real thermostability-only DGIF guidance produces valid sequences and correct telemetry."""
    _, bundle, _, thermo_model = shared_models
    _, coords = input_backbone

    guidance_cfg = DGIFGuidanceConfig(
        objective="thermostability",
        thermostability_weight=1.0,
        solubility_weight=0.0,
        step_size=0.1,
        num_iterations=2,
        kl_scale=0.5,
        temperature=1.0,
        use_mock_discriminators=False,
        random_seed=42,
    )
    generator = DGIFGuidedGenerator(
        model_or_bundle=bundle,
        config=guidance_cfg,
        thermostability_predictor=thermo_model,
        device="cpu",
    )
    res = generator.generate(coords, seed=42)

    assert len(res.sequence) == 20
    assert all(c in CANONICAL_AMINO_ACIDS for c in res.sequence)
    assert not res.is_mock
    assert res.property_mode == "thermostability"
    assert len(res.telemetry) == 19

    for step in res.telemetry:
        for it in step["iterations"]:
            assert it["cross_attention_unchanged"] is True
            assert it["model_parameters_unchanged"] is True
            assert it["all_gradients_finite"] is True
            assert "thermostability" in it["individual_property_losses"]
            assert "solubility" not in it["individual_property_losses"]


@requires_all_checkpoints
def test_dual_property_guided_generation(shared_models, input_backbone):
    """Verifies real dual-property DGIF guidance produces valid sequences and evaluates both properties."""
    _, bundle, sol_model, thermo_model = shared_models
    _, coords = input_backbone

    guidance_cfg = DGIFGuidanceConfig(
        objective="both",
        solubility_weight=1.0,
        thermostability_weight=1.0,
        step_size=0.1,
        num_iterations=2,
        kl_scale=0.5,
        temperature=1.0,
        use_mock_discriminators=False,
        random_seed=42,
    )
    generator = DGIFGuidedGenerator(
        model_or_bundle=bundle,
        config=guidance_cfg,
        solubility_predictor=sol_model,
        thermostability_predictor=thermo_model,
        device="cpu",
    )
    res = generator.generate(coords, seed=42)

    assert len(res.sequence) == 20
    assert all(c in CANONICAL_AMINO_ACIDS for c in res.sequence)
    assert not res.is_mock
    assert res.property_mode == "both"
    assert len(res.telemetry) == 19

    for step in res.telemetry:
        for it in step["iterations"]:
            assert it["cross_attention_unchanged"] is True
            assert it["model_parameters_unchanged"] is True
            assert it["all_gradients_finite"] is True
            assert "solubility" in it["individual_property_losses"]
            assert "thermostability" in it["individual_property_losses"]


@requires_all_checkpoints
def test_model_parameter_immutability(shared_models):
    """Verifies that none of the models accumulated gradients or mutated weights during generation."""
    adapter, bundle, sol_model, thermo_model = shared_models

    for m in (bundle.model, sol_model, thermo_model):
        for name, param in m.named_parameters():
            assert not param.requires_grad, f"Parameter '{name}' should have requires_grad=False"
            assert param.grad is None, f"Parameter '{name}' should have grad=None"
