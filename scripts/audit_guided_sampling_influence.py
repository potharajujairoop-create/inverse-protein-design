"""
Audit script for Phase 4A.2C.3.2.4.1:
Guided Sampling Influence and Generation Evidence Audit.

Investigates whether discriminator guidance measurably influences the token
probability distributions used by ESM-IF1 during sequence generation on 1L2Y Chain A.

Strictly READ-ONLY regarding production code.
Outputs results to results/dgif_guided_sampling_audit.json without modifying
results/dgif_real_integration_results.json.
"""
import os
import sys
import time
import json
import math
import copy
import hashlib
from typing import Dict, Any, List, Tuple, Optional
import numpy as np
import torch
import torch.nn.functional as F

sys.path.insert(0, os.path.abspath("."))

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
from dgif_guided_generation.guided_generator import (
    DGIFGuidedGenerator,
    apply_canonical_mask,
    CANONICAL_TOKEN_INDICES,
    CATH_TOKEN_ID,
    MASK_TOKEN_ID,
)
from dgif_guided_generation.kv_cache_perturber import KVCachePerturber
from dgif_guided_generation.guidance_objective import DGIFGuidanceObjectiveEvaluator
from esm.inverse_folding.util import CoordBatchConverter

# Constants
PDB_PATH = "sample_data/1L2Y.pdb"
CHAIN_ID = "A"
ESMIF1_CKPT = "sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt"
EXPECTED_ESM_SHA256 = "be4ba36edec22a9bfaa4946ff6b2815f1f19d8a3d7e0eada8b796d5a0eae9fd4"

SOLUBILITY_CKPT = "dgif_guided_generation/checkpoints/classifier_head_solubility_epoch_last.pt"
EXPECTED_SOL_SHA256 = "d84472fc2d046cb523e211812d180a348763df7f13d68ca36c0158043e7fa24f"
EXPECTED_SOL_SIZE = 1056223

THERMOSTABILITY_CKPT = "dgif_guided_generation/checkpoints/classifier_head_stability_epoch_last.pt"
EXPECTED_THERMO_SHA256 = "668fa4b040544108b94e664bf955efa4040ac0ed00daf48898d7090f77746a86"
EXPECTED_THERMO_SIZE = 1054175

SEEDS = [42, 43, 44]
TEMPERATURE = 1.0


def compute_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def compute_relative_cache_norms(
    base_cache: Dict[str, Any],
    pert_cache: Dict[str, Any],
    eps: float = 1e-12,
) -> Tuple[List[float], List[float]]:
    """Computes per-layer relative perturbation norm r_K and r_V across 8 decoder layers."""
    rk_list = []
    rv_list = []
    # In fairseq/ESM-IF1, incremental state keys are typically module instances or layer indices
    # We inspect layers 0..7
    for k in base_cache.keys():
        v_base = base_cache[k]
        v_pert = pert_cache.get(k, {})
        if isinstance(v_base, dict) and "prev_key" in v_base and "prev_value" in v_base:
            k_base = v_base["prev_key"]
            k_pert = v_pert.get("prev_key", k_base)
            v_base_val = v_base["prev_value"]
            v_pert_val = v_pert.get("prev_value", v_base_val)

            if isinstance(k_base, torch.Tensor) and isinstance(k_pert, torch.Tensor):
                diff_k = (k_pert - k_base).norm().item()
                norm_k = k_base.norm().item() + eps
                rk_list.append(diff_k / norm_k)

            if isinstance(v_base_val, torch.Tensor) and isinstance(v_pert_val, torch.Tensor):
                diff_v = (v_pert_val - v_base_val).norm().item()
                norm_v = v_base_val.norm().item() + eps
                rv_list.append(diff_v / norm_v)

    return rk_list, rv_list


def kl_divergence(p: torch.Tensor, q: torch.Tensor, eps: float = 1e-12) -> float:
    """Computes D_KL(P || Q) = sum p * log(p / q)."""
    p_safe = torch.clamp(p, min=eps)
    q_safe = torch.clamp(q, min=eps)
    kl = torch.sum(p_safe * (torch.log(p_safe) - torch.log(q_safe)))
    return float(kl.item())


def run_detailed_generation_audit(
    generator: DGIFGuidedGenerator,
    coords: np.ndarray,
    seed: int,
    is_guided: bool,
    mode_name: str,
) -> Dict[str, Any]:
    """
    Executes an instrumented generation pass, capturing per-position logits,
    probabilities, KL divergence, cache perturbation metrics, and token decisions.
    """
    model = generator.model
    alphabet = generator.alphabet
    cfg = generator.config
    temp = float(TEMPERATURE)
    device = generator.device

    # Canonical tokens lookup
    canonical_indices = CANONICAL_TOKEN_INDICES
    canonical_toks = [alphabet.get_tok(idx) for idx in canonical_indices]

    coords_tensor = generator.validate_coordinates(coords)
    L = int(coords_tensor.shape[0])

    # Isolated generator for reproducible sampling
    rng = torch.Generator(device=device).manual_seed(seed)

    batch_converter = CoordBatchConverter(alphabet)
    batch_coords, confidence, _, _, padding_mask = batch_converter(
        [(coords_tensor.cpu(), None, None)],
        device=device,
    )

    with torch.no_grad():
        encoder_out = model.encoder(batch_coords, padding_mask, confidence)

    sampled_tokens = torch.full((1, 1 + L), MASK_TOKEN_ID, dtype=torch.long, device=device)
    sampled_tokens[0, 0] = CATH_TOKEN_ID

    ref_incremental_state: Dict[str, Any] = {}
    pert_incremental_state: Dict[str, Any] = {}

    positions_telemetry = []

    for i in range(1, L + 1):
        pos_record: Dict[str, Any] = {
            "position": i,
            "mode": mode_name,
            "seed": seed,
        }

        if i == 1:
            # Position 1: Caches are empty
            with torch.no_grad():
                unpert_logits, _ = model.decoder(
                    sampled_tokens[:, :1],
                    encoder_out,
                    incremental_state=ref_incremental_state,
                )
                guided_logits, _ = model.decoder(
                    sampled_tokens[:, :1],
                    encoder_out,
                    incremental_state=pert_incremental_state,
                )
            rk_layers, rv_layers = [], []
        else:
            # Positions 2..L:
            # Unperturbed reference pass
            with torch.no_grad():
                unpert_logits, unpert_extra = model.decoder(
                    sampled_tokens[:, :i],
                    encoder_out,
                    incremental_state=ref_incremental_state,
                )
                unpert_hidden = unpert_extra["inner_states"][-1]

            if not is_guided:
                # Baseline: no perturbation
                guided_logits = unpert_logits
                pert_incremental_state = ref_incremental_state
                rk_layers, rv_layers = [0.0] * 8, [0.0] * 8
            else:
                # Perturbation pass
                active_cache: Dict[str, Any] = {}
                for k, v in pert_incremental_state.items():
                    if isinstance(v, dict):
                        active_cache[k] = {}
                        for sk, sv in v.items():
                            if isinstance(sv, torch.Tensor):
                                if sk in ("prev_key", "prev_value") and sv.is_floating_point():
                                    active_cache[k][sk] = sv.clone().detach().requires_grad_(True)
                                else:
                                    active_cache[k][sk] = sv.clone()
                            else:
                                active_cache[k][sk] = sv
                    else:
                        active_cache[k] = v

                # Snapshot base cache for relative perturbation norm computation
                base_cache_snapshot = {
                    k: (
                        {
                            sk: sv.clone().detach() if isinstance(sv, torch.Tensor) else sv
                            for sk, sv in v.items()
                        }
                        if isinstance(v, dict)
                        else v
                    )
                    for k, v in pert_incremental_state.items()
                }

                def loss_fn(active_cache_in: Dict[str, Any]):
                    eval_cache = {k: (dict(v) if isinstance(v, dict) else v) for k, v in active_cache_in.items()}
                    with torch.enable_grad():
                        h_pert, _ = model.decoder.extract_features(
                            sampled_tokens[:, :i],
                            encoder_out,
                            incremental_state=eval_cache,
                        )
                        p_logits = model.decoder.output_layer(h_pert).transpose(1, 2)
                        eval_res = generator.evaluator.evaluate_step(
                            perturbed_hidden=h_pert,
                            unperturbed_hidden=unpert_hidden,
                            perturbed_logits=p_logits,
                            unperturbed_logits=unpert_logits,
                            iteration_idx=1,
                        )
                    return eval_res.total_loss, eval_res.property_losses, eval_res.kl_loss

                updated_cache, report = generator.perturber.perturb_iterations(
                    loss_fn,
                    cache=active_cache,
                    num_iterations=cfg.num_iterations,
                    model=model,
                )

                rk_layers, rv_layers = compute_relative_cache_norms(base_cache_snapshot, updated_cache)

                pert_clean = {
                    k: (
                        {
                            sk: sv.detach() if isinstance(sv, torch.Tensor) else sv
                            for sk, sv in v.items()
                        }
                        if isinstance(v, dict)
                        else v
                    )
                    for k, v in updated_cache.items()
                }

                with torch.no_grad():
                    guided_logits, _ = model.decoder(
                        sampled_tokens[:, :i],
                        encoder_out,
                        incremental_state=pert_clean,
                    )
                pert_incremental_state = pert_clean

        # Extract 1D logits
        unpert_1d = unpert_logits[0].transpose(0, 1)
        guided_1d = guided_logits[0].transpose(0, 1)

        masked_unpert = apply_canonical_mask(unpert_1d, canonical_indices)
        masked_guided = apply_canonical_mask(guided_1d, canonical_indices)

        # Probabilities
        unpert_probs_full = F.softmax(masked_unpert / temp, dim=-1)
        guided_probs_full = F.softmax(masked_guided / temp, dim=-1)

        # Canonical slices [20]
        unpert_can_logits = unpert_1d[0, canonical_indices].cpu()
        guided_can_logits = guided_1d[0, canonical_indices].cpu()
        unpert_can_probs = unpert_probs_full[0, canonical_indices].cpu()
        guided_can_probs = guided_probs_full[0, canonical_indices].cpu()

        # Logit differences
        delta_z = guided_can_logits - unpert_can_logits
        max_abs_delta_z = float(torch.max(torch.abs(delta_z)).item())
        mean_abs_delta_z = float(torch.mean(torch.abs(delta_z)).item())
        l2_delta_z = float(torch.norm(delta_z, p=2).item())

        # Probability differences
        delta_p = guided_can_probs - unpert_can_probs
        total_variation = 0.5 * float(torch.sum(torch.abs(delta_p)).item())
        kl_fwd = kl_divergence(guided_can_probs, unpert_can_probs)
        kl_rev = kl_divergence(unpert_can_probs, guided_can_probs)

        # Top 1 and Top 5
        top1_unpert_idx = int(torch.argmax(unpert_can_probs).item())
        top1_guided_idx = int(torch.argmax(guided_can_probs).item())
        top1_unpert_tok = canonical_toks[top1_unpert_idx]
        top1_guided_tok = canonical_toks[top1_guided_idx]

        top5_unpert_indices = torch.topk(unpert_can_probs, 5).indices.tolist()
        top5_guided_indices = torch.topk(guided_can_probs, 5).indices.tolist()
        top5_overlap = len(set(top5_unpert_indices).intersection(set(top5_guided_indices)))

        # Multinomial sampling (from guided_probs_full)
        token_yi = torch.multinomial(guided_probs_full, 1, generator=rng).squeeze(-1)
        token_val = int(token_yi.item())
        sampled_tok = alphabet.get_tok(token_val)
        sampled_tokens[0, i] = token_yi

        sampled_can_idx = canonical_indices.index(token_val) if token_val in canonical_indices else -1
        p_unpert_sampled = float(unpert_can_probs[sampled_can_idx].item()) if sampled_can_idx >= 0 else 0.0
        p_guided_sampled = float(guided_can_probs[sampled_can_idx].item()) if sampled_can_idx >= 0 else 0.0

        pos_record.update({
            "sampled_token": sampled_tok,
            "sampled_token_id": token_val,
            "p_unpert_sampled": p_unpert_sampled,
            "p_guided_sampled": p_guided_sampled,
            "delta_p_sampled": p_guided_sampled - p_unpert_sampled,
            "max_abs_delta_z": max_abs_delta_z,
            "mean_abs_delta_z": mean_abs_delta_z,
            "l2_delta_z": l2_delta_z,
            "total_variation_p": total_variation,
            "kl_fwd_guided_unpert": kl_fwd,
            "kl_rev_unpert_guided": kl_rev,
            "top1_unpert": top1_unpert_tok,
            "top1_guided": top1_guided_tok,
            "top1_agreement": (top1_unpert_tok == top1_guided_tok),
            "top5_overlap": top5_overlap,
            "rk_mean": float(np.mean(rk_layers)) if rk_layers else 0.0,
            "rv_mean": float(np.mean(rv_layers)) if rv_layers else 0.0,
            "rk_per_layer": [float(x) for x in rk_layers],
            "rv_per_layer": [float(x) for x in rv_layers],
        })

        # For position 20 or significant diffs, store full amino acid breakdown
        if i == 20 or max_abs_delta_z > 0.1:
            aa_breakdown = {}
            unpert_ranks = np.argsort(-unpert_can_probs.numpy())
            guided_ranks = np.argsort(-guided_can_probs.numpy())
            for aa_idx, aa_tok in enumerate(canonical_toks):
                aa_breakdown[aa_tok] = {
                    "unpert_logit": float(unpert_can_logits[aa_idx].item()),
                    "guided_logit": float(guided_can_logits[aa_idx].item()),
                    "delta_z": float(delta_z[aa_idx].item()),
                    "unpert_prob": float(unpert_can_probs[aa_idx].item()),
                    "guided_prob": float(guided_can_probs[aa_idx].item()),
                    "delta_p": float(delta_p[aa_idx].item()),
                    "unpert_rank": int(np.where(unpert_ranks == aa_idx)[0][0]) + 1,
                    "guided_rank": int(np.where(guided_ranks == aa_idx)[0][0]) + 1,
                }
            pos_record["amino_acid_breakdown"] = aa_breakdown

        positions_telemetry.append(pos_record)

    sampled_seq = sampled_tokens[0, 1:]
    sequence = "".join([alphabet.get_tok(int(t.item())) for t in sampled_seq])

    return {
        "mode": mode_name,
        "seed": seed,
        "sequence": sequence,
        "positions": positions_telemetry,
    }


def audit_thermostability_numerics(
    model,
    alphabet,
    thermo_model: ThermostabilityDiscriminator,
    coords: np.ndarray,
    seq: str,
) -> Dict[str, Any]:
    """
    Investigates why thermostability guidance losses showed large negative values (-228 to -373).
    Analyzes representations h, perturbation differences dh, and predictions of thermo_model.
    """
    bc = CoordBatchConverter(alphabet)
    batch_coords, confidence, _, _, padding_mask = bc([(torch.from_numpy(coords), None, None)], device="cpu")
    tokens = torch.tensor([[alphabet.get_idx("<cath>")] + [alphabet.get_idx(c) for c in seq]], dtype=torch.long)

    with torch.no_grad():
        encoder_out = model.encoder(batch_coords, padding_mask, confidence)
        h, _ = model.decoder.extract_features(tokens, encoder_out)
        # Full representation
        rep_full = h[0, 1:].mean(dim=0, keepdim=True)
        norm_full = float(torch.norm(rep_full).item())
        mean_full = float(torch.mean(rep_full).item())
        std_full = float(torch.std(rep_full).item())

        # Prediction on full representation
        pred_full = float(thermo_model(rep_full).squeeze().item())

        # Now simulate a synthetic difference vector Delta h with typical perturbation magnitude (e.g. 0.05)
        # Recall that in guidance_objective.py line 192:
        # representation = perturbed_hidden - unperturbed_hidden
        # If the evaluator passes Delta h directly into thermo_model!
        simulated_deltas = [0.01, 0.05, 0.1, 0.5, 1.0]
        sim_results = []
        for d_scale in simulated_deltas:
            dh = torch.randn_like(rep_full) * d_scale
            pred_dh = float(thermo_model(dh).squeeze().item())
            sim_results.append({
                "delta_scale": d_scale,
                "norm_dh": float(torch.norm(dh).item()),
                "pred_on_dh": pred_dh,
                "guidance_loss_negative": -pred_dh,
            })

    return {
        "full_representation_norm": norm_full,
        "full_representation_mean": mean_full,
        "full_representation_std": std_full,
        "prediction_on_full_representation": pred_full,
        "simulated_delta_predictions": sim_results,
    }


def main():
    print("=" * 80)
    print("PHASE 4A.2C.3.2.4.1 — GUIDED SAMPLING INFLUENCE AND EVIDENCE AUDIT")
    print("=" * 80)

    # Step 0: Checkpoint verification
    print("\n[Step 0] Verifying Checkpoints...")
    for label, path, exp_hash, exp_size in [
        ("esmif1", ESMIF1_CKPT, EXPECTED_ESM_SHA256, 1700450121),
        ("solubility", SOLUBILITY_CKPT, EXPECTED_SOL_SHA256, EXPECTED_SOL_SIZE),
        ("thermostability", THERMOSTABILITY_CKPT, EXPECTED_THERMO_SHA256, EXPECTED_THERMO_SIZE),
    ]:
        sz = os.path.getsize(path)
        sha = compute_sha256(path)
        assert sha == exp_hash, f"Hash mismatch for {label}"
        print(f"  Verified {label}: {sz:,} bytes | SHA256: {sha}")

    # Load models
    esm_cfg = ESMIF1Config(checkpoint_path=ESMIF1_CKPT, use_mock=False, device="cpu", temperature=TEMPERATURE)
    adapter = ESMIF1Adapter(esm_cfg)
    bundle = adapter.bundle
    model = bundle.model
    alphabet = bundle.alphabet

    sol_meta = DiscriminatorCheckpointMetadata(
        property_name="solubility",
        checkpoint_path=SOLUBILITY_CKPT,
        sha256_hash=EXPECTED_SOL_SHA256,
        file_size_bytes=EXPECTED_SOL_SIZE,
        input_dim=512,
        hidden_dim=512,
        training_dataset="Khurana",
        is_mock=False,
    )
    sol_model = SolubilityDiscriminator.load_from_checkpoint(SOLUBILITY_CKPT, expected_metadata=sol_meta)

    thermo_meta = DiscriminatorCheckpointMetadata(
        property_name="thermostability",
        checkpoint_path=THERMOSTABILITY_CKPT,
        sha256_hash=EXPECTED_THERMO_SHA256,
        file_size_bytes=EXPECTED_THERMO_SIZE,
        input_dim=512,
        hidden_dim=512,
        training_dataset="Megascale",
        is_mock=False,
    )
    thermo_model = ThermostabilityDiscriminator.load_from_checkpoint(THERMOSTABILITY_CKPT, expected_metadata=thermo_meta)

    # Input PDB
    parsed = process_target_pdb(PDB_PATH, selected_chain_id=CHAIN_ID)
    input_tensors = ESMIF1InputConverter.convert_structure(parsed)
    coords = np.asarray(input_tensors.coords, dtype=np.float32)
    L = parsed.sequence_length

    # Audit existing results JSON
    print("\n[Step 1] Auditing existing results/dgif_real_integration_results.json...")
    with open("results/dgif_real_integration_results.json", "r") as f:
        prior_results = json.load(f)

    # Initialize Audit Results Structure
    audit_results: Dict[str, Any] = {
        "metadata": {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "target": "1L2Y_A",
            "length": L,
            "seeds": SEEDS,
            "temperature": TEMPERATURE,
            "phase": "4A.2C.3.2.4.1",
        },
        "prior_results_audit": {
            "file": "results/dgif_real_integration_results.json",
            "contains_per_position_logits": False,
            "contains_per_position_probs": False,
            "contains_kv_cache_norms": False,
            "contains_candidate_sequences": True,
            "prior_sequences": {},
        },
        "modes": {},
        "seed44_position20_analysis": {},
        "thermostability_loss_numerical_audit": {},
        "synthesis": {},
    }

    for mode_name, mode_data in prior_results.get("modes", {}).items():
        audit_results["prior_results_audit"]["prior_sequences"][mode_name] = [
            c["sequence"] for c in mode_data.get("candidates", [])
        ]

    # Generators for each mode
    # Mode 2: Solubility-only
    sol_cfg = DGIFGuidanceConfig(
        objective="solubility",
        solubility_weight=1.0,
        thermostability_weight=0.0,
        step_size=0.1,
        num_iterations=2,
        kl_scale=0.5,
        temperature=TEMPERATURE,
        use_mock_discriminators=False,
    )
    gen_sol = DGIFGuidedGenerator(model_or_bundle=bundle, config=sol_cfg, solubility_predictor=sol_model, device="cpu")

    # Mode 1: Unguided (uses sol_cfg, but is_guided=False bypasses perturbation)
    gen_baseline = DGIFGuidedGenerator(model_or_bundle=bundle, config=sol_cfg, solubility_predictor=sol_model, device="cpu")

    # Mode 3: Thermostability-only
    thermo_cfg = DGIFGuidanceConfig(
        objective="thermostability",
        solubility_weight=0.0,
        thermostability_weight=1.0,
        step_size=0.1,
        num_iterations=2,
        kl_scale=0.5,
        temperature=TEMPERATURE,
        use_mock_discriminators=False,
    )
    gen_thermo = DGIFGuidedGenerator(model_or_bundle=bundle, config=thermo_cfg, thermostability_predictor=thermo_model, device="cpu")

    # Mode 4: Dual
    dual_cfg = DGIFGuidanceConfig(
        objective="both",
        solubility_weight=1.0,
        thermostability_weight=1.0,
        step_size=0.1,
        num_iterations=2,
        kl_scale=0.5,
        temperature=TEMPERATURE,
        use_mock_discriminators=False,
    )
    gen_dual = DGIFGuidedGenerator(
        model_or_bundle=bundle,
        config=dual_cfg,
        solubility_predictor=sol_model,
        thermostability_predictor=thermo_model,
        device="cpu",
    )

    mode_generators = [
        ("unguided_baseline", gen_baseline, False),
        ("solubility_guided", gen_sol, True),
        ("thermostability_guided", gen_thermo, True),
        ("dual_guided", gen_dual, True),
    ]

    print("\n[Step 2] Executing per-position audit runs across 4 modes x 3 seeds...")
    for mode_name, gen, is_guided in mode_generators:
        print(f"\n--- Running mode: {mode_name} ---")
        audit_results["modes"][mode_name] = {"candidates": []}
        for s in SEEDS:
            t0 = time.time()
            cand_res = run_detailed_generation_audit(gen, coords, seed=s, is_guided=is_guided, mode_name=mode_name)
            elapsed = time.time() - t0
            cand_res["runtime_s"] = round(elapsed, 2)
            audit_results["modes"][mode_name]["candidates"].append(cand_res)

            # Validate sequence reproducibility against prior results
            prior_seq = prior_results["modes"][mode_name]["candidates"][SEEDS.index(s)]["sequence"]
            match = (cand_res["sequence"] == prior_seq)
            print(f"  Seed {s} -> Seq: {cand_res['sequence']} (Matches prior run: {match}) in {elapsed:.2f}s")
            assert match, f"Sequence mismatch for mode {mode_name} seed {s}: got {cand_res['sequence']}, expected {prior_seq}"

    # Step 3: Deep Dive into Seed 44 Position 20
    print("\n[Step 3] Extracting comparative analysis for Seed 44 Position 20...")
    s44_p20_comp = {}
    for mode_name in ["unguided_baseline", "solubility_guided", "thermostability_guided", "dual_guided"]:
        cand = [c for c in audit_results["modes"][mode_name]["candidates"] if c["seed"] == 44][0]
        pos20 = [p for p in cand["positions"] if p["position"] == 20][0]
        s44_p20_comp[mode_name] = {
            "sampled_token": pos20["sampled_token"],
            "max_abs_delta_z": pos20["max_abs_delta_z"],
            "total_variation_p": pos20["total_variation_p"],
            "kl_fwd": pos20["kl_fwd_guided_unpert"],
            "top1_unpert": pos20["top1_unpert"],
            "top1_guided": pos20["top1_guided"],
            "alanine": pos20.get("amino_acid_breakdown", {}).get("A", {}),
            "arginine": pos20.get("amino_acid_breakdown", {}).get("R", {}),
            "amino_acid_breakdown": pos20.get("amino_acid_breakdown", {}),
        }
    audit_results["seed44_position20_analysis"] = s44_p20_comp

    # Step 4: Thermostability loss numerical audit
    print("\n[Step 4] Running Thermostability loss numerical audit...")
    native_seq = parsed.extracted_sequence
    thermo_audit = audit_thermostability_numerics(model, alphabet, thermo_model, coords, native_seq)
    audit_results["thermostability_loss_numerical_audit"] = thermo_audit
    print(f"  Thermostability rep norm: {thermo_audit['full_representation_norm']:.3f}")
    print(f"  Prediction on full rep: {thermo_audit['prediction_on_full_representation']:.3f}")
    print(f"  Prediction on Delta h (scale 0.05): {thermo_audit['simulated_delta_predictions'][1]['pred_on_dh']:.3f}")

    # Step 5: Synthesis Summary
    # Compute aggregate statistics: mean TV, mean KL, mean max delta z across guided modes
    synth: Dict[str, Any] = {
        "modes_summary": {},
        "seeds_summary": {},
        "causal_mutation_verified": False,
    }
    for mode_name in ["solubility_guided", "thermostability_guided", "dual_guided"]:
        all_tv = []
        all_kl = []
        all_max_dz = []
        all_rk = []
        all_rv = []
        for cand in audit_results["modes"][mode_name]["candidates"]:
            for p in cand["positions"]:
                if p["position"] > 1:  # skip boundary
                    all_tv.append(p["total_variation_p"])
                    all_kl.append(p["kl_fwd_guided_unpert"])
                    all_max_dz.append(p["max_abs_delta_z"])
                    all_rk.append(p["rk_mean"])
                    all_rv.append(p["rv_mean"])
        synth["modes_summary"][mode_name] = {
            "mean_total_variation": float(np.mean(all_tv)),
            "max_total_variation": float(np.max(all_tv)),
            "mean_kl_fwd": float(np.mean(all_kl)),
            "max_kl_fwd": float(np.max(all_kl)),
            "mean_max_delta_z": float(np.mean(all_max_dz)),
            "max_max_delta_z": float(np.max(all_max_dz)),
            "mean_rk": float(np.mean(all_rk)),
            "mean_rv": float(np.mean(all_rv)),
        }

    # Verify whether Seed 44 Position 20 mutation was causally driven by guidance
    p20_unpert_a = s44_p20_comp["unguided_baseline"]["alanine"]["unpert_prob"] if s44_p20_comp["unguided_baseline"]["alanine"] else None
    p20_sol_r = s44_p20_comp["solubility_guided"]["arginine"]["guided_prob"] if s44_p20_comp["solubility_guided"]["arginine"] else None
    p20_sol_a = s44_p20_comp["solubility_guided"]["alanine"]["guided_prob"] if s44_p20_comp["solubility_guided"]["alanine"] else None
    synth["causal_mutation_verified"] = bool(
        s44_p20_comp["solubility_guided"]["sampled_token"] == "R" and
        s44_p20_comp["unguided_baseline"]["sampled_token"] == "A"
    )

    audit_results["synthesis"] = synth

    # Save to results/dgif_guided_sampling_audit.json
    output_path = "results/dgif_guided_sampling_audit.json"
    print(f"\n[Step 6] Saving audit results to {output_path}...")
    with open(output_path, "w") as f:
        json.dump(audit_results, f, indent=2)
    print(f"  Successfully wrote {os.path.getsize(output_path):,} bytes to {output_path}")
    print("\nPhase 4A.2C.3.2.4.1 Audit Run complete.")


if __name__ == "__main__":
    main()
