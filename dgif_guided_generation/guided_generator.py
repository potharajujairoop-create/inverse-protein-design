"""
DGIF-Guided Autoregressive Amino-Acid Token Sampler and Sequence Generator.

Implements iterative discriminator-guided sequence generation conditioning on protein
backbone coordinates using ESM-IF1 and DGIF KV-cache perturbation mechanics.

Key architecture features:
1. Dual-cache autoregressive decoding (separate reference and perturbed incremental states).
2. ESM-IF1 official 35-token vocabulary with <cath> (ID 33) prefix conditioning.
3. IPDP-2 strict canonical-only output masking (IDs 4..23 allowed, others masked to -inf).
4. Out-of-place autograd perturbation on self-attention key/value caches (cross-attention invariant).
5. Multi-property guidance evaluation (solubility, thermostability, dual) with forward KL regularization.
6. Safe closed-state enforcement: real property guidance fails closed when audited checkpoints are absent.
7. Reproducible stochastic sampling with isolated torch.Generator seeds.
"""
from __future__ import annotations

import math
from typing import Optional, Dict, Any, List, Tuple, Union, Literal
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from pydantic import BaseModel, Field

from esm.inverse_folding.util import CoordBatchConverter

from dgif_guided_generation.config import DGIFGuidanceConfig
from dgif_guided_generation.objective_contracts import (
    DGIFGuidanceObjectiveContract,
    ObjectiveMode,
    PropertyMode,
)
from dgif_guided_generation.models import DGIFProvenanceRecord
from dgif_guided_generation.property_predictors.base import BasePropertyDiscriminator
from dgif_guided_generation.property_predictors.mock import MockPropertyDiscriminator
from dgif_guided_generation.kv_cache_perturber import (
    KVCachePerturber,
    KVCachePerturbationReport,
)
from dgif_guided_generation.guidance_objective import (
    DGIFGuidanceObjectiveEvaluator,
    GuidanceObjectiveResult,
)
from dgif_guided_generation.exceptions import (
    DGIFError,
    InvalidGuidanceConfigError,
    InvalidCoordinatesError,
    TokenPolicyViolationError,
    IncompleteSequenceError,
    DiscriminatorWeightsMissingError,
    RepresentationExtractionError,
    NonFiniteLossError,
    NonFiniteGradientError,
)
from sequence_generation.esmif1.models import (
    CANONICAL_AMINO_ACIDS,
    ESMIF1ModelBundle,
)
from sequence_generation.esmif1.model_loader import ESMIF1ModelLoader
from sequence_generation.esmif1.config import ESMIF1Config

# Official 35-token vocabulary indices
CATH_TOKEN_ID: int = 33
MASK_TOKEN_ID: int = 32
EXPECTED_VOCAB_SIZE: int = 35
CANONICAL_TOKEN_INDICES: List[int] = list(range(4, 24))


def apply_canonical_mask(
    logits: torch.Tensor,
    canonical_indices: Optional[List[int]] = None,
) -> torch.Tensor:
    """
    Applies the IPDP-2 canonical-only token policy to output logits.

    Sets all non-canonical and special token logits to -inf prior to softmax,
    guaranteeing that only standard 20 amino acids can be sampled.

    Args:
        logits: Tensor of shape [..., vocab_size] (vocab_size >= 35).
        canonical_indices: List of integer indices corresponding to canonical residues (default 4..23).

    Returns:
        Masked logits tensor of the same shape.

    Raises:
        TokenPolicyViolationError: If logits shape is invalid, all allowed logits are non-finite,
                                   or non-finite values exist in allowed logits.
    """
    if not isinstance(logits, torch.Tensor):
        raise TokenPolicyViolationError(f"Logits must be a torch.Tensor, got {type(logits)}.")

    if logits.ndim < 1 or logits.shape[-1] < EXPECTED_VOCAB_SIZE:
        raise TokenPolicyViolationError(
            f"Expected logits with last dimension >= {EXPECTED_VOCAB_SIZE} (ESM-IF1 vocabulary), "
            f"got shape {tuple(logits.shape)}."
        )

    if canonical_indices is None:
        canonical_indices = CANONICAL_TOKEN_INDICES

    # Check that allowed logits are finite
    allowed_slice = logits[..., canonical_indices]
    if not torch.isfinite(allowed_slice).any():
        raise TokenPolicyViolationError(
            "Empty allowed-token distribution: all canonical logits are non-finite (-inf/inf/nan)."
        )

    if not torch.isfinite(allowed_slice).all():
        raise TokenPolicyViolationError(
            "Non-finite values (NaN or Inf) detected within allowed canonical logits."
        )

    masked_logits = logits.clone()
    mask = torch.ones(logits.shape[-1], dtype=torch.bool, device=logits.device)
    mask[canonical_indices] = False
    masked_logits[..., mask] = -float("inf")

    return masked_logits


class DGIFGenerationResult(BaseModel):
    """Structured container holding results, provenance, and telemetry of DGIF guided generation."""
    sequence: str = Field(..., description="Generated amino-acid sequence string (length L)")
    sequence_length: int = Field(..., ge=1, description="Number of amino-acid residues L")
    status: Literal["success", "failed", "blocked"] = Field("success", description="Status of the generation pass")
    target_id: Optional[str] = Field("target_structure", description="Target PDB identifier")
    target_chain: Optional[str] = Field("A", description="Target backbone chain identifier")
    objective_mode: ObjectiveMode = Field("corrected_experimental", description="Objective contract mode")
    property_mode: PropertyMode = Field("both", description="Property guidance mode")
    sampling_configuration: Dict[str, Any] = Field(default_factory=dict, description="Temperature, seed, strategy")
    token_policy: str = Field("canonical_only", description="Active token policy (e.g. 'canonical_only')")
    telemetry: List[Dict[str, Any]] = Field(default_factory=list, description="Per-step perturbation telemetry")
    provenance: DGIFProvenanceRecord = Field(..., description="Audit provenance record")
    is_mock: bool = Field(False, description="Whether synthetic/test-double discriminators or model were used")
    details: Dict[str, Any] = Field(default_factory=dict, description="Additional diagnostic metadata")


class DGIFGuidedGenerator:
    """
    Discriminator-Guided Inverse Folding (DGIF) sequence generator for ESM-IF1.

    Orchestrates:
    - Backbone coordinate validation and feature extraction.
    - Autoregressive dual-cache synchronization (unperturbed reference vs guided perturbed).
    - Boundary handling at position 1 (unperturbed distribution when prior cache is empty).
    - Iterative self-attention KV-cache perturbation with strict cross-attention invariance.
    - IPDP-2 canonical-only token masking before sampling.
    - Comprehensive scalar telemetry and provenance tracking.
    """

    def __init__(
        self,
        model_or_bundle: Optional[Any] = None,
        config: Optional[DGIFGuidanceConfig] = None,
        contract: Optional[DGIFGuidanceObjectiveContract] = None,
        solubility_predictor: Optional[BasePropertyDiscriminator] = None,
        thermostability_predictor: Optional[BasePropertyDiscriminator] = None,
        device: Optional[str] = None,
    ):
        self.device = device or "cpu"
        self.config = config or DGIFGuidanceConfig(device=self.device)

        # 1. Resolve model and alphabet
        if model_or_bundle is None:
            bundle = ESMIF1ModelLoader.load_model(ESMIF1Config(device=self.device))
            self.model = bundle.model
            self.alphabet = bundle.alphabet
            self.is_mock_model = bundle.is_mock
        elif isinstance(model_or_bundle, ESMIF1ModelBundle):
            self.model = model_or_bundle.model
            self.alphabet = model_or_bundle.alphabet
            self.is_mock_model = model_or_bundle.is_mock
        elif hasattr(model_or_bundle, "decoder") and hasattr(model_or_bundle.decoder, "dictionary"):
            self.model = model_or_bundle
            self.alphabet = model_or_bundle.decoder.dictionary
            self.is_mock_model = getattr(model_or_bundle, "is_mock", False)
        elif isinstance(model_or_bundle, tuple) and len(model_or_bundle) == 2:
            self.model, self.alphabet = model_or_bundle
            self.is_mock_model = getattr(self.model, "is_mock", False)
        else:
            raise RepresentationExtractionError(
                f"Unsupported model_or_bundle format: {type(model_or_bundle)}."
            )

        # 2. Validate token dictionary contracts
        self._validate_dictionary(self.alphabet)

        # 3. Model setup (freeze weights and eval mode)
        self.model.eval()
        for p in self.model.parameters():
            p.requires_grad = False

        # 4. Resolve objective contract and guidance modes
        self.property_mode: PropertyMode = (
            "both" if self.config.objective == "both"
            else ("solubility" if self.config.objective == "solubility" else "thermostability")
        )
        if contract is not None:
            self.contract = contract
        else:
            self.contract = DGIFGuidanceObjectiveContract.create_corrected_experimental(
                property_mode=self.property_mode,
                thermostability_weight=self.config.thermostability_weight,
                solubility_weight=self.config.solubility_weight,
                step_size=self.config.step_size,
                kl_scale=self.config.kl_scale,
            )

        # 5. Resolve property predictors and verify scientific safety
        self.solubility_predictor = solubility_predictor
        self.thermostability_predictor = thermostability_predictor
        self.is_mock_guidance = False

        # Check if real guidance was requested while real checkpoints are absent
        if not self.config.use_mock_discriminators:
            # Scientific safety: require explicitly validated real discriminators
            if self.property_mode in ("solubility", "both") and (
                self.solubility_predictor is None or self.solubility_predictor.is_mock
            ):
                raise DiscriminatorWeightsMissingError(
                    f"Real property guidance is BLOCKED: Verified solubility discriminator checkpoint is absent. "
                    "Silent fallback to mock predictors is strictly prohibited. Provide verified real checkpoints "
                    "or explicitly enable use_mock_discriminators=True for offline testing."
                )
            if self.property_mode in ("thermostability", "both") and (
                self.thermostability_predictor is None or self.thermostability_predictor.is_mock
            ):
                raise DiscriminatorWeightsMissingError(
                    f"Real property guidance is BLOCKED: Verified thermostability discriminator checkpoint is absent. "
                    "Silent fallback to mock predictors is strictly prohibited. Provide verified real checkpoints "
                    "or explicitly enable use_mock_discriminators=True for offline testing."
                )
        else:
            # Explicit test-only mode: instantiate mock predictors if not injected
            self.is_mock_guidance = True
            if self.property_mode in ("solubility", "both") and self.solubility_predictor is None:
                self.solubility_predictor = MockPropertyDiscriminator(
                    property_name="solubility",
                    output_dim=2,
                )
            if self.property_mode in ("thermostability", "both") and self.thermostability_predictor is None:
                self.thermostability_predictor = MockPropertyDiscriminator(
                    property_name="thermostability",
                    output_dim=1,
                )

        # 6. Initialize guidance objective evaluator and KV-cache perturber
        self.evaluator = DGIFGuidanceObjectiveEvaluator(
            contract=self.contract,
            solubility_predictor=self.solubility_predictor,
            thermostability_predictor=self.thermostability_predictor,
        )
        self.perturber = KVCachePerturber(
            contract=self.contract,
            config=self.config,
            step_size=self.config.step_size,
            num_iterations=self.config.num_iterations,
        )

    @staticmethod
    def _validate_dictionary(alphabet: Any) -> None:
        """Validates that the provided alphabet conforms to the audited ESM-IF1 35-token contract."""
        cath_idx = alphabet.get_idx("<cath>")
        if cath_idx != CATH_TOKEN_ID:
            raise RepresentationExtractionError(
                f"Alphabet <cath> index mismatch: expected {CATH_TOKEN_ID}, got {cath_idx}."
            )

        all_toks = getattr(alphabet, "all_toks", None)
        if all_toks is None or len(all_toks) != EXPECTED_VOCAB_SIZE:
            raise RepresentationExtractionError(
                f"Alphabet vocabulary size mismatch: expected {EXPECTED_VOCAB_SIZE}, got {len(all_toks) if all_toks else 'None'}."
            )

        canonical_toks = [alphabet.get_tok(i) for i in CANONICAL_TOKEN_INDICES]
        if set(canonical_toks) != set(CANONICAL_AMINO_ACIDS):
            raise RepresentationExtractionError(
                f"Alphabet canonical residues mismatch at indices 4..23: {canonical_toks} vs {CANONICAL_AMINO_ACIDS}."
            )

    def validate_coordinates(self, coords: Any) -> torch.Tensor:
        """
        Validates input backbone coordinates shape, dimensions, and numerical validity.

        Args:
            coords: NumPy ndarray, list, or PyTorch tensor of shape [L, 3, 3] or [L, 4, 3].

        Returns:
            Validated float32 torch.Tensor of shape [L, 3, 3] or [L, 4, 3].

        Raises:
            InvalidCoordinatesError: If coordinates are empty, malformed, non-3D, or non-finite.
        """
        if coords is None:
            raise InvalidCoordinatesError("Backbone coordinates cannot be None.")

        if not isinstance(coords, (np.ndarray, torch.Tensor, list)):
            raise InvalidCoordinatesError(
                f"Expected coordinates as np.ndarray, torch.Tensor, or list, got {type(coords)}."
            )

        if isinstance(coords, list):
            try:
                coords_tensor = torch.tensor(coords, dtype=torch.float32)
            except Exception as e:
                raise InvalidCoordinatesError(f"Failed to convert coordinate list to torch.Tensor: {e}") from e
        elif isinstance(coords, np.ndarray):
            coords_tensor = torch.from_numpy(coords.astype(np.float32))
        else:
            coords_tensor = coords.to(dtype=torch.float32)

        if coords_tensor.ndim != 3:
            raise InvalidCoordinatesError(
                f"Expected 3D coordinate tensor [L, 3, 3] or [L, 4, 3], got ndim={coords_tensor.ndim} "
                f"with shape {tuple(coords_tensor.shape)}."
            )

        L = coords_tensor.shape[0]
        if L < 1:
            raise InvalidCoordinatesError(f"Coordinate sequence length must be >= 1, got L={L}.")

        num_atoms = coords_tensor.shape[1]
        coord_dim = coords_tensor.shape[2]

        if num_atoms not in (3, 4) or coord_dim != 3:
            raise InvalidCoordinatesError(
                f"Expected atom coordinates with shape [L, 3, 3] or [L, 4, 3], got shape {tuple(coords_tensor.shape)}."
            )

        if not torch.isfinite(coords_tensor).all():
            raise InvalidCoordinatesError(
                "Non-finite values (NaN or Inf) detected in backbone coordinates."
            )

        return coords_tensor

    def generate(
        self,
        coords: Union[np.ndarray, torch.Tensor, List],
        partial_seq: Optional[str] = None,
        temperature: Optional[float] = None,
        guidance_config: Optional[DGIFGuidanceConfig] = None,
        seed: Optional[int] = None,
        structure_id: Optional[str] = "target_structure",
        target_chain: Optional[str] = "A",
    ) -> DGIFGenerationResult:
        """
        Generates an amino-acid sequence conditioned on target backbone coordinates with DGIF guidance.

        Args:
            coords: Backbone coordinates of shape [L, 3, 3] or [L, 4, 3].
            partial_seq: Optional partial sequence string. Currently unsupported; passing any
                non-None value immediately raises NotImplementedError.
            temperature: Sampling temperature (> 0.0). Defaults to config.temperature.
            guidance_config: Optional override configuration.
            seed: Optional integer random seed for reproducible sampling.
            structure_id: Optional target identifier for provenance.
            target_chain: Optional target chain identifier for provenance.

        Returns:
            DGIFGenerationResult with sequence, provenance, and telemetry.

        Raises:
            NotImplementedError: If partial_seq is not None (partial-sequence conditioning is unsupported).
            InvalidCoordinatesError: On invalid coordinates.
            InvalidGuidanceConfigError: On invalid temperature or configuration.
            TokenPolicyViolationError: If non-canonical residue is sampled.
            IncompleteSequenceError: If generated sequence length does not match L.
        """
        # 0. Fail-fast safety check for unsupported partial sequence conditioning
        if partial_seq is not None:
            raise NotImplementedError(
                "Partial-sequence conditioning is not implemented in DGIFGuidedGenerator. "
                "Fixed residues and partial sequence constraints are currently unsupported."
            )

        # 1. Validate coordinates
        coords_tensor = self.validate_coordinates(coords)
        L = int(coords_tensor.shape[0])

        # 2. Resolve hyperparameters
        cfg = guidance_config or self.config
        temp = float(temperature if temperature is not None else cfg.temperature)
        if not math.isfinite(temp) or temp <= 0.0:
            raise InvalidGuidanceConfigError(f"Temperature must be a finite positive float, got {temp}.")

        rng_seed = seed if seed is not None else cfg.random_seed
        rng = None
        if rng_seed is not None:
            rng = torch.Generator(device=self.device).manual_seed(int(rng_seed))

        # 3. Prepare encoder inputs using CoordBatchConverter
        batch_converter = CoordBatchConverter(self.alphabet)
        batch_coords, confidence, _, _, padding_mask = batch_converter(
            [(coords_tensor.cpu(), None, None)],
            device=self.device,
        )

        # 4. Encoder pass (executed once under torch.no_grad)
        with torch.no_grad():
            encoder_out = self.model.encoder(batch_coords, padding_mask, confidence)

        enc_tensor = encoder_out["encoder_out"][0]
        if enc_tensor.shape != torch.Size([L + 2, 1, 512]):
            raise RepresentationExtractionError(
                f"Encoder output shape mismatch: expected [L+2, 1, 512] = [{L+2}, 1, 512], "
                f"got {tuple(enc_tensor.shape)}."
            )

        # 5. Initialize token buffers and incremental cache states
        sampled_tokens = torch.full((1, 1 + L), MASK_TOKEN_ID, dtype=torch.long, device=self.device)
        sampled_tokens[0, 0] = CATH_TOKEN_ID

        ref_incremental_state: Dict[str, Any] = {}
        pert_incremental_state: Dict[str, Any] = {}
        per_step_telemetry: List[Dict[str, Any]] = []

        # 6. Autoregressive decoding loop across positions 1..L
        for i in range(1, L + 1):
            if i == 1:
                # Position 1: Caches are empty; perturbation is skipped
                with torch.no_grad():
                    unpert_logits, _ = self.model.decoder(
                        sampled_tokens[:, :1],
                        encoder_out,
                        incremental_state=ref_incremental_state,
                    )
                    guided_logits, _ = self.model.decoder(
                        sampled_tokens[:, :1],
                        encoder_out,
                        incremental_state=pert_incremental_state,
                    )
            else:
                # Positions 2..L:
                # A. Unperturbed reference pass (torch.no_grad)
                with torch.no_grad():
                    unpert_logits, unpert_extra = self.model.decoder(
                        sampled_tokens[:, :i],
                        encoder_out,
                        incremental_state=ref_incremental_state,
                    )
                    unpert_hidden = unpert_extra["inner_states"][-1]

                # B. KV-cache perturbation pass (autograd enabled for KV targets)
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

                def loss_fn(active_cache_in: Dict[str, Any]) -> Tuple[torch.Tensor, Dict[str, float], Optional[float]]:
                    eval_cache = {k: (dict(v) if isinstance(v, dict) else v) for k, v in active_cache_in.items()}
                    with torch.enable_grad():
                        h_pert, _ = self.model.decoder.extract_features(
                            sampled_tokens[:, :i],
                            encoder_out,
                            incremental_state=eval_cache,
                        )
                        p_logits = self.model.decoder.output_layer(h_pert).transpose(1, 2)
                        eval_res = self.evaluator.evaluate_step(
                            perturbed_hidden=h_pert,
                            unperturbed_hidden=unpert_hidden,
                            perturbed_logits=p_logits,
                            unperturbed_logits=unpert_logits,
                            iteration_idx=1,
                        )
                    return eval_res.total_loss, eval_res.property_losses, eval_res.kl_loss

                updated_cache, report = self.perturber.perturb_iterations(
                    loss_fn,
                    cache=active_cache,
                    num_iterations=cfg.num_iterations,
                    model=self.model,
                )
                per_step_telemetry.append(report.model_dump())

                # C. Detach updated perturbed cache to release transient graph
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

                # D. Guided decoder pass with perturbed cache (torch.no_grad)
                with torch.no_grad():
                    guided_logits, _ = self.model.decoder(
                        sampled_tokens[:, :i],
                        encoder_out,
                        incremental_state=pert_clean,
                    )
                pert_incremental_state = pert_clean

            # 7. Apply IPDP-2 canonical-only token policy
            logits_1d = guided_logits[0].transpose(0, 1)  # shape [1, 35]
            masked_logits = apply_canonical_mask(logits_1d, CANONICAL_TOKEN_INDICES)

            # 8. Temperature scaling & softmax
            scaled_logits = masked_logits / temp
            probs = F.softmax(scaled_logits, dim=-1)

            # 9. Multinomial token sampling
            token_yi = torch.multinomial(probs, 1, generator=rng).squeeze(-1)
            token_val = int(token_yi.item())

            if token_val not in CANONICAL_TOKEN_INDICES:
                raise TokenPolicyViolationError(
                    f"Forbidden token ID {token_val} sampled at position {i}. "
                    f"Only canonical token IDs 4..23 are permitted."
                )

            sampled_tokens[0, i] = token_yi

        # 10. Extract sequence string and verify biological validity
        sampled_seq = sampled_tokens[0, 1:]
        seq_chars = [self.alphabet.get_tok(int(t.item())) for t in sampled_seq]
        sequence = "".join(seq_chars)

        if len(sequence) != L:
            raise IncompleteSequenceError(
                f"Generated sequence length mismatch: expected L={L}, got {len(sequence)}."
            )

        for idx, char in enumerate(sequence):
            if char not in CANONICAL_AMINO_ACIDS:
                raise TokenPolicyViolationError(
                    f"Non-canonical amino acid '{char}' found at sequence index {idx}."
                )

        # 11. Assemble provenance record
        is_mock_overall = self.is_mock_model or self.is_mock_guidance
        provenance = DGIFProvenanceRecord(
            model_name="esmif1",
            generation_type="dgif_guided",
            guidance_objective=self.config.objective,
            thermostability_weight=self.config.thermostability_weight,
            solubility_weight=self.config.solubility_weight,
            step_size=self.config.step_size,
            num_iterations=self.config.num_iterations,
            kl_scale=self.config.kl_scale,
            temperature=temp,
            random_seed=rng_seed,
            device=self.device,
            structure_id=structure_id or "target_structure",
            is_mock=is_mock_overall,
            discriminator_metadata={
                "solubility_is_mock": getattr(self.solubility_predictor, "is_mock", False),
                "thermostability_is_mock": getattr(self.thermostability_predictor, "is_mock", False),
                "token_policy": "canonical_only_4_to_23",
            },
        )

        return DGIFGenerationResult(
            sequence=sequence,
            sequence_length=L,
            status="success",
            target_id=structure_id,
            target_chain=target_chain,
            objective_mode=self.contract.objective_mode,
            property_mode=self.property_mode,
            sampling_configuration={
                "temperature": temp,
                "seed": rng_seed,
                "strategy": "multinomial",
            },
            token_policy="canonical_only",
            telemetry=per_step_telemetry,
            provenance=provenance,
            is_mock=is_mock_overall,
            details={
                "model_name": "esm_if1_gvp4_t16_142M_UR50",
                "vocab_size": EXPECTED_VOCAB_SIZE,
                "canonical_token_count": len(CANONICAL_TOKEN_INDICES),
            },
        )

    def generate_candidates(
        self,
        coords: Union[np.ndarray, torch.Tensor, List],
        num_candidates: int = 1,
        temperature: Optional[float] = None,
        guidance_config: Optional[DGIFGuidanceConfig] = None,
        seed: Optional[int] = None,
        structure_id: Optional[str] = "target_structure",
        target_chain: Optional[str] = "A",
    ) -> List[DGIFGenerationResult]:
        """
        Generates a batch of guided candidate sequences for the given target backbone.

        Args:
            coords: Backbone coordinates shape [L, 3, 3] or [L, 4, 3].
            num_candidates: Number of candidates to sample (>= 1).
            temperature: Sampling temperature.
            guidance_config: Optional override configuration.
            seed: Base random seed (each candidate increments seed by 1 for deterministic diversity).
            structure_id: Optional target identifier.
            target_chain: Optional target chain.

        Returns:
            List of DGIFGenerationResult instances.
        """
        if num_candidates < 1:
            raise InvalidGuidanceConfigError(f"num_candidates must be >= 1, got {num_candidates}.")

        candidates: List[DGIFGenerationResult] = []
        for c_idx in range(num_candidates):
            c_seed = (seed + c_idx) if seed is not None else None
            result = self.generate(
                coords=coords,
                temperature=temperature,
                guidance_config=guidance_config,
                seed=c_seed,
                structure_id=structure_id,
                target_chain=target_chain,
            )
            candidates.append(result)

        return candidates
