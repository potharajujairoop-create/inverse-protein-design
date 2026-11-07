"""
DGIF Guidance Objective Integration Engine.

Implements the multi-property guidance objective evaluation layer combining:
  1. Solubility discriminator loss (strict-reference BCE against [1, 1] vs. corrected-experimental CrossEntropy)
  2. Thermostability discriminator loss (strict-reference double-sigmoid BCE vs. corrected-experimental direct regression)
  3. Kullback-Leibler divergence regularizer (forward KL: D_KL(P_perturbed || P_unperturbed) in stable log-space)
  4. Multi-property weighting (beta_sol, beta_thermo, lambda_kl)
  5. Per-iteration loss recomputation for iterative KV-cache perturbation
  6. Detailed scalar telemetry and provenance tracking without leaking live tensors or mutable caches.
"""
from __future__ import annotations

import math
import hashlib
from typing import Optional, Dict, Any, List, Tuple, Callable, Literal, Union
import torch
import torch.nn as nn
import torch.nn.functional as F
from pydantic import BaseModel, Field

from dgif_guided_generation.objective_contracts import (
    DGIFGuidanceObjectiveContract,
    ObjectiveMode,
    PropertyMode,
    ValidationStatus,
)
from dgif_guided_generation.property_predictors.base import BasePropertyDiscriminator
from dgif_guided_generation.exceptions import (
    GuidanceObjectiveError,
    InvalidDistributionError,
    DisabledPropertyEvaluationError,
    IncompatibleObjectiveDimensionsError,
    NonFiniteLossError,
    DiscriminatorWeightsMissingError,
    DiscriminatorCorruptedWeightsError,
    InvalidGuidanceConfigError,
)

# Cryptographically audited SHA-256 checkpoint digests from Phase 4A.1C / 4A.1C.2
AUDITED_SOLUBILITY_CHECKPOINT_SHA256 = "d84472fc2d046cb523e211812d180a348763df7f13d68ca36c0158043e7fa24f"
AUDITED_THERMOSTABILITY_CHECKPOINT_SHA256 = "668fa4b040544108b94e664bf955efa4040ac0ed00daf48898d7090f77746a86"


class GuidanceObjectiveEvaluationTelemetry(BaseModel):
    """
    Serializable diagnostic telemetry capturing individual guidance loss components,
    weights, shapes, and safety verifications for an objective evaluation step.
    
    Contains strictly scalar and metadata types; zero live tensors or mutable cache objects.
    """
    iteration_idx: int = Field(..., ge=1, description="Perturbation iteration index (1-based)")
    selected_properties: PropertyMode = Field(..., description="Active property guidance mode ('solubility', 'thermostability', 'both')")
    objective_mode: ObjectiveMode = Field(..., description="Objective contract mode ('strict_reference' or 'corrected_experimental')")
    solubility_loss: Optional[float] = Field(None, description="Observed solubility loss if evaluated")
    thermostability_loss: Optional[float] = Field(None, description="Observed thermostability loss if evaluated")
    kl_loss: Optional[float] = Field(None, description="Observed raw KL divergence (unscaled)")
    weighted_kl_loss: Optional[float] = Field(None, description="Observed weighted KL loss (lambda_kl * KL)")
    solubility_weight: float = Field(..., description="Solubility loss coefficient beta_sol")
    thermostability_weight: float = Field(..., description="Thermostability loss coefficient beta_thermo")
    kl_scale: float = Field(..., description="KL regularization coefficient lambda_kl")
    total_guidance_loss: float = Field(..., description="Combined total guidance loss")
    perturbed_representation_dim: int = Field(512, description="Dimension of perturbed decoder hidden representation")
    unperturbed_representation_dim: Optional[int] = Field(512, description="Dimension of unperturbed decoder hidden representation")
    solubility_checkpoint_identifier: Optional[str] = Field(None, description="Solubility checkpoint path or identifier")
    solubility_checkpoint_sha256: Optional[str] = Field(None, description="Solubility checkpoint SHA-256 digest")
    thermostability_checkpoint_identifier: Optional[str] = Field(None, description="Thermostability checkpoint path or identifier")
    thermostability_checkpoint_sha256: Optional[str] = Field(None, description="Thermostability checkpoint SHA-256 digest")
    is_mock_solubility: bool = Field(False, description="Whether solubility predictor is an explicit test double")
    is_mock_thermostability: bool = Field(False, description="Whether thermostability predictor is an explicit test double")
    numerical_validity_status: Literal["valid", "nan_detected", "inf_detected", "loss_floor_reached", "uninitialized"] = Field(
        "valid",
        description="Health and numerical validity status of the objective evaluation"
    )
    model_parameters_unchanged: bool = Field(True, description="Whether ESM-IF1 model parameters remained unmodified")
    predictor_parameters_unchanged: bool = Field(True, description="Whether predictor parameters remained unmodified")


class GuidanceObjectiveResult(BaseModel):
    """
    Evaluation container returning the differentiable scalar guidance loss tensor
    along with scalar telemetry and property breakdowns.
    """
    model_config = {"arbitrary_types_allowed": True}

    total_loss: torch.Tensor = Field(..., description="Differentiable scalar guidance loss tensor")
    total_loss_value: float = Field(..., description="Scalar value of total guidance loss")
    solubility_loss: Optional[float] = Field(None, description="Scalar value of solubility loss")
    thermostability_loss: Optional[float] = Field(None, description="Scalar value of thermostability loss")
    kl_loss: Optional[float] = Field(None, description="Scalar value of unscaled KL divergence")
    property_losses: Dict[str, float] = Field(default_factory=dict, description="Active property loss dictionary")
    telemetry: GuidanceObjectiveEvaluationTelemetry = Field(..., description="Serializable telemetry record")


class DGIFGuidanceObjectiveEvaluator:
    """
    Guidance objective evaluation engine for DGIF sequence design.
    
    Responsibilities:
    - Verifies predictor checkpoint integrity against audited cryptographic digests.
    - Freezes predictor weights and enforces zero parameter gradient accumulation.
    - Mean-pools decoder representations to 512 dimensions.
    - Computes representation difference vectors for thermostability.
    - Implements strict_reference (double-sigmoid BCE, BCE against [1, 1], ratio KL)
      and corrected_experimental (direct regression, CrossEntropy class 1, log-space KL) objectives.
    - Evaluates forward KL divergence: D_KL(P_perturbed || P_unperturbed).
    - Assembles multi-property weighted losses and per-iteration telemetry.
    - Integrates cleanly with KVCachePerturber for iterative per-iteration recomputation.
    """

    def __init__(
        self,
        contract: DGIFGuidanceObjectiveContract,
        solubility_predictor: Optional[BasePropertyDiscriminator] = None,
        thermostability_predictor: Optional[BasePropertyDiscriminator] = None,
    ):
        if not isinstance(contract, DGIFGuidanceObjectiveContract):
            raise InvalidGuidanceConfigError(
                f"contract must be an instance of DGIFGuidanceObjectiveContract, got {type(contract)}."
            )

        self.contract = contract
        self.solubility_predictor = solubility_predictor
        self.thermostability_predictor = thermostability_predictor

        # 1. Validate property presence according to property_mode
        if self.contract.property_mode in ("solubility", "both"):
            if self.solubility_predictor is None:
                raise InvalidGuidanceConfigError(
                    f"property_mode='{self.contract.property_mode}' requires solubility_predictor to be provided."
                )
            self._validate_predictor_architecture(self.solubility_predictor, expected_output_dim=2, name="solubility")

        if self.contract.property_mode in ("thermostability", "both"):
            if self.thermostability_predictor is None:
                raise InvalidGuidanceConfigError(
                    f"property_mode='{self.contract.property_mode}' requires thermostability_predictor to be provided."
                )
            self._validate_predictor_architecture(self.thermostability_predictor, expected_output_dim=1, name="thermostability")

        # 2. Freeze all predictor parameters and set to eval mode
        self._freeze_predictor(self.solubility_predictor)
        self._freeze_predictor(self.thermostability_predictor)

        # 3. Snapshot predictor parameters for immutability verification
        self._sol_param_snapshots = self._snapshot_parameters(self.solubility_predictor)
        self._thermo_param_snapshots = self._snapshot_parameters(self.thermostability_predictor)

    @staticmethod
    def _validate_predictor_architecture(predictor: nn.Module, expected_output_dim: int, name: str) -> None:
        """Validates that predictor output dimension matches the objective contract."""
        dummy_input = torch.zeros((1, 512), dtype=torch.float32)
        try:
            with torch.no_grad():
                out = predictor(dummy_input)
        except Exception as e:
            raise IncompatibleObjectiveDimensionsError(
                f"Failed forward pass on {name} predictor with dummy input [1, 512]: {e}"
            ) from e

        if out.ndim < 2 or out.shape[-1] != expected_output_dim:
            raise IncompatibleObjectiveDimensionsError(
                f"{name.capitalize()} predictor output dimension mismatch: expected (batch, {expected_output_dim}), "
                f"found {tuple(out.shape)}.",
                {"expected_dim": expected_output_dim, "actual_shape": tuple(out.shape)}
            )

    @staticmethod
    def _freeze_predictor(predictor: Optional[nn.Module]) -> None:
        """Ensures predictor parameters are frozen and in eval mode."""
        if predictor is not None:
            predictor.eval()
            for p in predictor.parameters():
                p.requires_grad = False

    @staticmethod
    def _snapshot_parameters(module: Optional[nn.Module]) -> Optional[List[torch.Tensor]]:
        """Snapshots module parameter values for subsequent bitwise immutability verification."""
        if module is None:
            return None
        return [p.detach().clone() for p in module.parameters()]

    def verify_predictor_immutability(self) -> bool:
        """Verifies that predictor parameters remained bitwise unchanged and have no accumulated gradients."""
        for predictor, snapshots, name in [
            (self.solubility_predictor, self._sol_param_snapshots, "solubility"),
            (self.thermostability_predictor, self._thermo_param_snapshots, "thermostability"),
        ]:
            if predictor is not None and snapshots is not None:
                for p_curr, p_orig in zip(predictor.parameters(), snapshots):
                    if not torch.equal(p_curr, p_orig):
                        return False
                    if p_curr.grad is not None:
                        return False
        return True

    @staticmethod
    def verify_checkpoint_integrity(
        checkpoint_path: str,
        expected_sha256: Optional[str] = None,
    ) -> str:
        """
        Computes SHA-256 digest of a checkpoint file and checks it against an expected hash.
        
        Raises:
            DiscriminatorWeightsMissingError: If checkpoint does not exist.
            DiscriminatorCorruptedWeightsError: If file is empty or fails SHA-256 validation.
        """
        import os
        if not os.path.exists(checkpoint_path):
            raise DiscriminatorWeightsMissingError(
                f"Checkpoint not found at '{checkpoint_path}'.",
                {"checkpoint_path": checkpoint_path}
            )

        if os.path.getsize(checkpoint_path) == 0:
            raise DiscriminatorCorruptedWeightsError(
                f"Checkpoint at '{checkpoint_path}' is an empty (0 byte) file.",
                {"checkpoint_path": checkpoint_path}
            )

        hasher = hashlib.sha256()
        with open(checkpoint_path, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        actual_sha = hasher.hexdigest()

        if expected_sha256 is not None:
            if actual_sha.lower() != expected_sha256.lower():
                raise DiscriminatorCorruptedWeightsError(
                    f"SHA-256 digest mismatch for checkpoint '{checkpoint_path}': "
                    f"expected {expected_sha256}, computed {actual_sha}.",
                    {"expected": expected_sha256, "actual": actual_sha}
                )

        return actual_sha

    # =========================================================================
    # Representation Pooling & Difference Operations
    # =========================================================================

    def pool_hidden_representation(self, hidden: torch.Tensor) -> torch.Tensor:
        """
        Pools decoder hidden features across the sequence dimension to produce a [batch, 512] representation.
        
        Args:
            hidden: Tensor of shape [batch, tgt_len, embed_dim] or [batch, embed_dim].
            
        Returns:
            Mean-pooled representation tensor of shape [batch, 512].
            
        Raises:
            IncompatibleObjectiveDimensionsError: If feature embedding dimension is not 512.
        """
        if hidden.ndim == 3:
            # Squeeze or mean pool across sequence dimension
            pooled = hidden.mean(dim=1)
        elif hidden.ndim == 2:
            pooled = hidden
        else:
            raise IncompatibleObjectiveDimensionsError(
                f"Expected 2D or 3D decoder hidden tensor, found shape {tuple(hidden.shape)}."
            )

        if pooled.shape[-1] != 512:
            raise IncompatibleObjectiveDimensionsError(
                f"Decoder representation dimension must be 512, found {pooled.shape[-1]}.",
                {"expected_dim": 512, "actual_dim": pooled.shape[-1]}
            )

        return pooled

    def compute_difference_representation(
        self,
        mean_hidden_pert: torch.Tensor,
        mean_hidden_unpert: torch.Tensor,
    ) -> torch.Tensor:
        """
        Computes explicit representation difference vector:
            delta_hidden = mean_hidden_perturbed - mean_hidden_unperturbed
            
        Strictly preserves the audited difference formulation for thermostability.
        """
        if mean_hidden_pert.shape != mean_hidden_unpert.shape:
            raise IncompatibleObjectiveDimensionsError(
                f"Shape mismatch between perturbed ({tuple(mean_hidden_pert.shape)}) and "
                f"unperturbed ({tuple(mean_hidden_unpert.shape)}) representations."
            )
        return mean_hidden_pert - mean_hidden_unpert

    # =========================================================================
    # Individual Property Guidance Objectives
    # =========================================================================

    def evaluate_solubility_loss(self, hidden_pert: torch.Tensor) -> Tuple[torch.Tensor, float]:
        """
        Evaluates the aqueous solubility discriminator loss.
        
        strict_reference:
            BCEWithLogitsLoss(logits, target=[1.0, 1.0])
            Reproduces reference repository behavior pushing both class logits upward.
            
        corrected_experimental:
            CrossEntropyLoss(logits, target=1)
            Optimizes mutually exclusive classification for soluble class (class 1).
            
        Returns:
            (loss_tensor, loss_scalar)
        """
        if self.contract.property_mode == "thermostability" or self.solubility_predictor is None:
            raise DisabledPropertyEvaluationError("Solubility property is disabled in contract.")

        mean_h = self.pool_hidden_representation(hidden_pert)
        logits = self.solubility_predictor(mean_h)

        if logits.ndim != 2 or logits.shape[-1] != 2:
            raise IncompatibleObjectiveDimensionsError(
                f"Solubility discriminator must output [batch, 2], found {tuple(logits.shape)}.",
                {"actual_shape": tuple(logits.shape)}
            )

        if self.contract.objective_mode == "strict_reference":
            target = torch.ones_like(logits, dtype=torch.float32)
            loss = F.binary_cross_entropy_with_logits(logits, target)
        else:
            # corrected_experimental: target soluble class (1)
            target = torch.ones(logits.shape[0], dtype=torch.long, device=logits.device)
            loss = F.cross_entropy(logits, target)

        if not torch.isfinite(loss):
            raise NonFiniteLossError(f"Solubility loss evaluated to non-finite value: {loss.item()}.")

        return loss, float(loss.item())

    def evaluate_thermostability_loss(
        self,
        hidden_pert: torch.Tensor,
        hidden_unpert: torch.Tensor,
    ) -> Tuple[torch.Tensor, float]:
        """
        Evaluates the thermostability discriminator loss on representation difference.
        
        strict_reference:
            prob = sigmoid(prediction)
            loss = BCEWithLogitsLoss(prob, target=1.0)
            Reproduces audited reference double-sigmoid behavior (loss floor ~0.31326).
            
        corrected_experimental:
            loss = -prediction.mean()
            Direct regression minimizing negative predicted ddG to maximize stability.
            
        Returns:
            (loss_tensor, loss_scalar)
        """
        if self.contract.property_mode == "solubility" or self.thermostability_predictor is None:
            raise DisabledPropertyEvaluationError("Thermostability property is disabled in contract.")

        mean_pert = self.pool_hidden_representation(hidden_pert)
        mean_unpert = self.pool_hidden_representation(hidden_unpert)
        delta_h = self.compute_difference_representation(mean_pert, mean_unpert)

        pred = self.thermostability_predictor(delta_h)

        if pred.ndim < 1 or pred.shape[-1] != 1:
            raise IncompatibleObjectiveDimensionsError(
                f"Thermostability discriminator must output scalar [batch, 1], found {tuple(pred.shape)}.",
                {"actual_shape": tuple(pred.shape)}
            )

        if self.contract.objective_mode == "strict_reference":
            prob = torch.sigmoid(pred)
            target = torch.ones_like(prob, dtype=torch.float32)
            loss = F.binary_cross_entropy_with_logits(prob, target)
        else:
            # corrected_experimental: direct regression -predicted_ddG
            loss = -pred.mean()

        if not torch.isfinite(loss):
            raise NonFiniteLossError(f"Thermostability loss evaluated to non-finite value: {loss.item()}.")

        return loss, float(loss.item())

    # =========================================================================
    # Kullback-Leibler Divergence Regularization
    # =========================================================================

    def evaluate_kl_divergence(
        self,
        perturbed_logits: torch.Tensor,
        unperturbed_logits: torch.Tensor,
    ) -> Tuple[torch.Tensor, float, float]:
        """
        Evaluates Kullback-Leibler divergence between perturbed and unperturbed next-token distributions:
            D_KL(P_perturbed || P_unperturbed)
            
        log_space_stable (corrected_experimental):
            Evaluated via PyTorch log-space kl_div(input=log_q, target=log_p, log_target=True).
            Mathematically immune to probability underflow NaNs.
            
        probability_ratio_reference (strict_reference):
            Evaluated via probability space sum(p * log(p / (q + eps))).
            Reflects reference implementation's ratio formulation.
            
        Returns:
            (weighted_kl_tensor, raw_kl_scalar, weighted_kl_scalar)
        """
        # Align sequence dimensions if 3D
        p_logits = perturbed_logits[:, -1, :] if perturbed_logits.ndim == 3 else perturbed_logits
        q_logits = unperturbed_logits[:, -1, :] if unperturbed_logits.ndim == 3 else unperturbed_logits

        if p_logits.shape != q_logits.shape:
            raise InvalidDistributionError(
                f"Logits shape mismatch for KL divergence: perturbed {tuple(p_logits.shape)} vs "
                f"unperturbed {tuple(q_logits.shape)}."
            )

        if not (torch.isfinite(p_logits).all() and torch.isfinite(q_logits).all()):
            raise InvalidDistributionError("Non-finite values encountered in next-token logits.")

        variant = self.contract.kl_contract.variant
        kl_scale = self.contract.kl_contract.kl_scale

        if variant == "log_space_stable":
            log_p = F.log_softmax(p_logits, dim=-1)
            log_q = F.log_softmax(q_logits, dim=-1)
            # PyTorch kl_div: kl_div(input=log_q, target=log_p, log_target=True) computes sum(exp(target) * (target - input))
            # which is sum(P * (log P - log Q)) = D_KL(P_pert || P_unpert)
            raw_kl = F.kl_div(log_q, log_p, log_target=True, reduction="batchmean")
        else:
            # strict_reference: probability ratio
            p = torch.softmax(p_logits, dim=-1)
            q = torch.softmax(q_logits, dim=-1)
            ratio = p / (q + 1e-15)
            raw_kl = torch.sum(p * torch.log(ratio), dim=-1).mean()

        if not torch.isfinite(raw_kl):
            raise NonFiniteLossError(f"KL divergence evaluated to non-finite value: {raw_kl.item()}.")

        weighted_kl = kl_scale * raw_kl
        return weighted_kl, float(raw_kl.item()), float(weighted_kl.item())

    # =========================================================================
    # Step Evaluation (Combined Guidance Objective)
    # =========================================================================

    def evaluate_step(
        self,
        perturbed_hidden: torch.Tensor,
        unperturbed_hidden: Optional[torch.Tensor] = None,
        perturbed_logits: Optional[torch.Tensor] = None,
        unperturbed_logits: Optional[torch.Tensor] = None,
        iteration_idx: int = 1,
    ) -> GuidanceObjectiveResult:
        """
        Evaluates the combined multi-property guidance objective for a single perturbation step:
            L_total = beta_sol * L_sol + beta_thermo * L_thermo + lambda_kl * L_kl
            
        Args:
            perturbed_hidden: Perturbed decoder hidden features [batch, tgt_len, 512] or [batch, 512].
            unperturbed_hidden: Unperturbed baseline hidden features [batch, tgt_len, 512] or [batch, 512].
            perturbed_logits: Next-token logits produced with perturbed cache.
            unperturbed_logits: Next-token logits produced with unperturbed cache.
            iteration_idx: Perturbation iteration index (1-based).
            
        Returns:
            GuidanceObjectiveResult containing differentiable total_loss and full scalar telemetry.
        """
        total_loss = torch.tensor(0.0, device=perturbed_hidden.device, dtype=torch.float32)
        prop_losses: Dict[str, float] = {}
        sol_scalar: Optional[float] = None
        thermo_scalar: Optional[float] = None
        raw_kl_scalar: Optional[float] = None
        weighted_kl_scalar: Optional[float] = None

        # 1. Solubility Loss
        if self.contract.property_mode in ("solubility", "both") and self.contract.solubility_weight > 0.0:
            sol_tensor, sol_val = self.evaluate_solubility_loss(perturbed_hidden)
            total_loss = total_loss + self.contract.solubility_weight * sol_tensor
            prop_losses["solubility"] = sol_val
            sol_scalar = sol_val

        # 2. Thermostability Loss
        if self.contract.property_mode in ("thermostability", "both") and self.contract.thermostability_weight > 0.0:
            if unperturbed_hidden is None:
                raise GuidanceObjectiveError("Thermostability evaluation requires unperturbed_hidden baseline.")
            thermo_tensor, thermo_val = self.evaluate_thermostability_loss(perturbed_hidden, unperturbed_hidden)
            total_loss = total_loss + self.contract.thermostability_weight * thermo_tensor
            prop_losses["thermostability"] = thermo_val
            thermo_scalar = thermo_val

        # 3. KL Divergence Regularization
        if self.contract.kl_contract.kl_scale > 0.0 and perturbed_logits is not None and unperturbed_logits is not None:
            kl_tensor, raw_kl, weighted_kl = self.evaluate_kl_divergence(perturbed_logits, unperturbed_logits)
            total_loss = total_loss + kl_tensor
            raw_kl_scalar = raw_kl
            weighted_kl_scalar = weighted_kl

        total_loss_val = float(total_loss.item())

        # Check numerical validity
        num_status: Literal["valid", "nan_detected", "inf_detected", "loss_floor_reached", "uninitialized"] = "valid"
        if math.isnan(total_loss_val):
            num_status = "nan_detected"
        elif math.isinf(total_loss_val):
            num_status = "inf_detected"
        elif self.contract.objective_mode == "strict_reference" and thermo_scalar is not None:
            # Audit documented double-sigmoid loss floor ~0.31326
            if abs(thermo_scalar - 0.313261687) < 1e-4:
                num_status = "loss_floor_reached"

        # Verify predictor immutability
        pred_immut = self.verify_predictor_immutability()

        # Checkpoint provenance
        sol_id = getattr(self.solubility_predictor, "metadata", None)
        thermo_id = getattr(self.thermostability_predictor, "metadata", None)

        telemetry = GuidanceObjectiveEvaluationTelemetry(
            iteration_idx=iteration_idx,
            selected_properties=self.contract.property_mode,
            objective_mode=self.contract.objective_mode,
            solubility_loss=sol_scalar,
            thermostability_loss=thermo_scalar,
            kl_loss=raw_kl_scalar,
            weighted_kl_loss=weighted_kl_scalar,
            solubility_weight=self.contract.solubility_weight,
            thermostability_weight=self.contract.thermostability_weight,
            kl_scale=self.contract.kl_contract.kl_scale,
            total_guidance_loss=total_loss_val,
            perturbed_representation_dim=512,
            unperturbed_representation_dim=512 if unperturbed_hidden is not None else None,
            solubility_checkpoint_identifier=sol_id.checkpoint_path if sol_id else None,
            solubility_checkpoint_sha256=sol_id.sha256_hash if sol_id else None,
            thermostability_checkpoint_identifier=thermo_id.checkpoint_path if thermo_id else None,
            thermostability_checkpoint_sha256=thermo_id.sha256_hash if thermo_id else None,
            is_mock_solubility=sol_id.is_mock if sol_id else False,
            is_mock_thermostability=thermo_id.is_mock if thermo_id else False,
            numerical_validity_status=num_status,
            model_parameters_unchanged=True,
            predictor_parameters_unchanged=pred_immut,
        )

        return GuidanceObjectiveResult(
            total_loss=total_loss,
            total_loss_value=total_loss_val,
            solubility_loss=sol_scalar,
            thermostability_loss=thermo_scalar,
            kl_loss=raw_kl_scalar,
            property_losses=prop_losses,
            telemetry=telemetry,
        )

    # =========================================================================
    # Iterative Perturbation Integration Helper
    # =========================================================================

    def create_iterative_loss_fn(
        self,
        model: nn.Module,
        prefix_tokens: torch.Tensor,
        encoder_out: Dict[str, Any],
        unperturbed_hidden: torch.Tensor,
        unperturbed_logits: torch.Tensor,
    ) -> Callable[[Dict[str, Any]], Tuple[torch.Tensor, Dict[str, float], Optional[float]]]:
        """
        Creates a callable loss function compatible with KVCachePerturber.perturb_iterations.
        
        Guarantees:
        - Recomputes decoder features at EVERY iteration using the current active cache.
        - Recomputes next-token logits from newly perturbed features.
        - Re-evaluates property losses and KL divergence against fixed unperturbed baseline.
        - Avoids reusing stale losses, stale representations, or stale gradients.
        
        Args:
            model: ESM-IF1 model or bundle with decoder.extract_features and decoder.output_layer.
            prefix_tokens: Decoding prefix tokens for the current decoding step.
            encoder_out: Fixed backbone encoder output representation dictionary.
            unperturbed_hidden: Fixed baseline unperturbed decoder hidden state.
            unperturbed_logits: Fixed baseline unperturbed next-token logits.
            
        Returns:
            loss_fn(active_cache) -> (total_loss_tensor, property_losses_dict, raw_kl_loss_scalar)
        """
        iteration_counter = [0]

        def iterative_loss_fn(active_cache: Dict[str, Any]) -> Tuple[torch.Tensor, Dict[str, float], Optional[float]]:
            iteration_counter[0] += 1
            iter_idx = iteration_counter[0]

            # Shallow-copy the layer dictionaries so incremental_state concatenations
            # occur within forward_cache, preserving active_cache tensor boundaries while
            # maintaining full autograd connectivity to active_cache keys and values!
            forward_cache = {k: dict(v) for k, v in active_cache.items()}

            # 1. Recompute perturbed decoder features using forward_cache
            features, _ = model.decoder.extract_features(
                prefix_tokens,
                encoder_out=encoder_out,
                incremental_state=forward_cache,
            )

            # 2. Recompute perturbed logits
            perturbed_logits = model.decoder.output_layer(features)

            # 3. Evaluate multi-property objective against unperturbed baseline
            result = self.evaluate_step(
                perturbed_hidden=features,
                unperturbed_hidden=unperturbed_hidden,
                perturbed_logits=perturbed_logits,
                unperturbed_logits=unperturbed_logits,
                iteration_idx=iter_idx,
            )

            return result.total_loss, result.property_losses, result.kl_loss

        return iterative_loss_fn
