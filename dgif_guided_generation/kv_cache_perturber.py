"""
DGIF Self-Attention KV-Cache Perturbation Engine.

Implements iterative gradient-based perturbation of ESM-IF1 decoder self-attention
key and value tensors during guided generation, following Phase 4A.2A objective contracts
and Phase 4A.2B/4A.2B.1/4A.2B.2 autograd specifications.
"""
from __future__ import annotations

import math
from typing import Optional, Dict, Any, List, Tuple, Callable, Union
import torch
import torch.nn as nn
from pydantic import BaseModel, Field

from dgif_guided_generation.config import DGIFGuidanceConfig
from dgif_guided_generation.objective_contracts import (
    DGIFGuidanceObjectiveContract,
    ObjectiveMode,
)
from dgif_guided_generation.guidance_session import (
    DGIFGuidanceSession,
    CacheOwnership,
)
from dgif_guided_generation.exceptions import (
    KVCachePerturbationError,
    MissingSelfAttentionCacheError,
    MissingKVCacheEntryError,
    InvalidCacheTensorShapeError,
    NonFiniteLossError,
    NonFiniteGradientError,
    MissingGradientError,
    CrossAttentionMutationError,
    UnsupportedCacheOwnershipError,
    SessionClosedError,
    InvalidSessionStateError,
    InvalidGuidanceConfigError,
)


class CrossAttentionSnapshot(BaseModel):
    """Immutable diagnostic record of a cross-attention cache buffer before perturbation."""
    model_config = {"arbitrary_types_allowed": True}

    layer_name: str
    key_id: int
    val_id: int
    key_ptr: int
    val_ptr: int
    key_shape: Tuple[int, ...]
    val_shape: Tuple[int, ...]


class KVPerturbationIterationTelemetry(BaseModel):
    """Diagnostic telemetry captured for a single KV-cache perturbation iteration."""
    iteration: int = Field(..., ge=1, description="1-based perturbation iteration index")
    objective_mode: ObjectiveMode = Field(..., description="Objective contract mode applied")
    total_guidance_loss: float = Field(..., description="Observed guidance loss value")
    individual_property_losses: Dict[str, float] = Field(
        default_factory=dict,
        description="Observed property losses (solubility, thermostability, etc.)"
    )
    kl_loss: Optional[float] = Field(None, description="Observed KL regularization loss if computed")
    gradient_norms: Dict[str, float] = Field(
        default_factory=dict,
        description="Raw L2 gradient norm per layer and tensor (e.g. 'layer_0_prev_key')"
    )
    normalized_gradient_norms: Dict[str, float] = Field(
        default_factory=dict,
        description="Normalized gradient norm per layer and tensor"
    )
    applied_perturbation_norms: Dict[str, float] = Field(
        default_factory=dict,
        description="Norm of the applied perturbation vector per layer and tensor"
    )
    step_size: float = Field(..., description="Step size alpha applied")
    gamma: float = Field(..., description="Gradient normalization exponent gamma")
    epsilon: float = Field(..., description="Gradient normalization denominator epsilon")
    all_gradients_finite: bool = Field(True, description="Whether all computed gradients were finite")
    cross_attention_unchanged: bool = Field(True, description="Whether cross-attention tensors remained invariant")
    model_parameters_unchanged: bool = Field(True, description="Whether model parameters remained invariant")


class KVCachePerturbationReport(BaseModel):
    """Master telemetry report for an entire multi-iteration KV-cache perturbation sequence."""
    total_iterations: int = Field(..., ge=0, description="Total number of perturbation iterations performed")
    objective_mode: ObjectiveMode = Field(..., description="Objective contract mode applied")
    step_size: float = Field(..., description="Step size alpha applied")
    gamma: float = Field(..., description="Gradient normalization exponent gamma")
    epsilon: float = Field(..., description="Gradient normalization denominator epsilon")
    iterations: List[KVPerturbationIterationTelemetry] = Field(
        default_factory=list,
        description="Telemetry records for each individual iteration"
    )
    final_loss: Optional[float] = Field(None, description="Final guidance loss after perturbation")
    cross_attention_verified_invariant: bool = Field(
        True,
        description="Whether cross-attention buffers were verified bitwise invariant across all iterations"
    )
    model_parameters_verified_invariant: bool = Field(
        True,
        description="Whether model parameters were verified bitwise invariant across all iterations"
    )


class KVCachePerturber:
    """
    Perturbation engine for ESM-IF1 self-attention KV cache buffers.
    
    Responsibilities:
    - Identifies and isolates self-attention key/value cache tensors across all 8 decoder layers.
    - Preserves cross-attention key/value cache buffers strictly unmodified.
    - Computes exact gradients of scalar guidance losses w.r.t. actual self-attention KV tensors.
    - Applies contract-specified gradient normalization:
        * strict_reference: Asymmetric epsilon placement (scalar norm for keys, inside tensor norm for values).
        * corrected_experimental: Symmetric per-tensor Frobenius normalization.
    - Executes out-of-place tensor updates to maintain PyTorch autograd graph connectivity.
    - Emits structured, typed iteration telemetry without leaking mutable internal references.
    """

    def __init__(
        self,
        contract: DGIFGuidanceObjectiveContract,
        config: Optional[DGIFGuidanceConfig] = None,
        step_size: Optional[float] = None,
        num_iterations: Optional[int] = None,
        gamma: Optional[float] = None,
        epsilon: Optional[float] = None,
    ):
        if not isinstance(contract, DGIFGuidanceObjectiveContract):
            raise InvalidGuidanceConfigError(
                f"contract must be a DGIFGuidanceObjectiveContract instance, got {type(contract)}."
            )

        self.contract = contract
        self.config = config

        # Determine step_size (alpha)
        if step_size is not None:
            self.step_size = float(step_size)
        elif config is not None:
            self.step_size = float(config.step_size)
        else:
            self.step_size = 0.5 if contract.objective_mode == "strict_reference" else 0.1

        # Determine num_iterations (K)
        if num_iterations is not None:
            self.num_iterations = int(num_iterations)
        elif config is not None:
            self.num_iterations = int(config.num_iterations)
        else:
            self.num_iterations = 2

        # Determine gamma
        if gamma is not None:
            self.gamma = float(gamma)
        else:
            self.gamma = float(contract.gradient_normalization_contract.gamma)

        # Determine epsilon
        if epsilon is not None:
            self.epsilon = float(epsilon)
        else:
            self.epsilon = float(contract.gradient_normalization_contract.epsilon)

        # Validate hyperparameters
        if not math.isfinite(self.step_size) or self.step_size <= 0.0:
            raise InvalidGuidanceConfigError(
                f"step_size must be a finite positive float, got {self.step_size}."
            )
        if self.num_iterations < 1:
            raise InvalidGuidanceConfigError(
                f"num_iterations must be >= 1, got {self.num_iterations}."
            )
        if not math.isfinite(self.gamma) or self.gamma < 0.0:
            raise InvalidGuidanceConfigError(
                f"gamma must be a finite non-negative float, got {self.gamma}."
            )
        if not math.isfinite(self.epsilon) or self.epsilon <= 0.0:
            raise InvalidGuidanceConfigError(
                f"epsilon must be a finite positive float, got {self.epsilon}."
            )

    # =========================================================================
    # Cache Resolution & Validation
    # =========================================================================

    def resolve_cache(
        self,
        session: Optional[DGIFGuidanceSession] = None,
        cache: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Dict[str, Any], CacheOwnership]:
        """
        Resolves the active incremental cache dictionary and validates ownership and session state.
        """
        if session is not None:
            if session.lifecycle_state == "closed":
                raise SessionClosedError(f"Session '{session.session_id}' is closed and cannot be perturbed.")
            if session.lifecycle_state == "failed":
                raise InvalidSessionStateError(f"Session '{session.session_id}' is in 'failed' state.")
            if session.execution_policy == "metadata_only":
                raise UnsupportedCacheOwnershipError(
                    "Execution policy 'metadata_only' prohibits cache perturbation."
                )

            ownership = session._cache_ownership
            if ownership == "metadata_only":
                raise UnsupportedCacheOwnershipError(
                    "Session cache ownership is 'metadata_only' and does not permit perturbation."
                )

            if cache is None:
                cache = session._active_cache

        if cache is None:
            raise MissingSelfAttentionCacheError(
                "No cache provided and session has no active incremental cache."
            )

        if not isinstance(cache, dict):
            raise MissingSelfAttentionCacheError(
                f"Cache must be a dictionary, got {type(cache)}."
            )

        ownership_mode = session._cache_ownership if session is not None else "caller_owned"
        return cache, ownership_mode

    def partition_attention_buffers(
        self,
        cache: Dict[str, Any],
    ) -> Tuple[List[Tuple[str, Dict[str, Any]]], List[Tuple[str, Dict[str, Any]]]]:
        """
        Extracts and separates self-attention and cross-attention buffers across all 8 decoder layers.
        
        Returns:
            (self_attention_entries, cross_attention_entries)
        """
        attn_entries = [
            (k, v) for k, v in cache.items()
            if isinstance(v, dict) and "prev_key" in v
        ]

        if len(attn_entries) == 0:
            raise MissingSelfAttentionCacheError(
                "Incremental cache contains zero valid attention buffers with 'prev_key'."
            )

        # Separate self-attention from cross-attention
        self_attn_entries: List[Tuple[str, Dict[str, Any]]] = []
        cross_attn_entries: List[Tuple[str, Dict[str, Any]]] = []

        # Check if keys contain explicit name tags
        has_name_tags = any(
            ("self_attn" in k or "cross_attn" in k or "encoder_attn" in k)
            for k, _ in attn_entries
        )

        if has_name_tags:
            for k, buffer_dict in attn_entries:
                k_lower = k.lower()
                if "self_attn" in k_lower or "self" in k_lower:
                    self_attn_entries.append((k, buffer_dict))
                elif "cross_attn" in k_lower or "cross" in k_lower or "encoder_attn" in k_lower:
                    cross_attn_entries.append((k, buffer_dict))
                else:
                    # Fallback to even/odd if tag is ambiguous
                    idx = len(self_attn_entries) + len(cross_attn_entries)
                    if idx % 2 == 0:
                        self_attn_entries.append((k, buffer_dict))
                    else:
                        cross_attn_entries.append((k, buffer_dict))
        else:
            # Alternating ordering standard in ESM-IF1 incremental_state (even = self, odd = cross)
            for i, entry in enumerate(attn_entries):
                if i % 2 == 0:
                    self_attn_entries.append(entry)
                else:
                    cross_attn_entries.append(entry)

        # Validate expected layer count (8 layers)
        if len(self_attn_entries) != 8:
            raise MissingSelfAttentionCacheError(
                f"Expected exactly 8 self-attention layers in cache, found {len(self_attn_entries)}."
            )
        if len(cross_attn_entries) != 8:
            raise KVCachePerturbationError(
                f"Expected exactly 8 cross-attention layers in cache, found {len(cross_attn_entries)}."
            )

        # Validate self-attention entries structure and shapes [1, 8, t, 64]
        for idx, (name, buffer_dict) in enumerate(self_attn_entries):
            if "prev_key" not in buffer_dict or "prev_value" not in buffer_dict:
                raise MissingKVCacheEntryError(
                    f"Self-attention buffer '{name}' (layer {idx}) is missing 'prev_key' or 'prev_value'."
                )

            pk = buffer_dict["prev_key"]
            pv = buffer_dict["prev_value"]

            if not isinstance(pk, torch.Tensor) or not isinstance(pv, torch.Tensor):
                raise MissingKVCacheEntryError(
                    f"Self-attention buffer '{name}' prev_key or prev_value is not a torch.Tensor."
                )

            if pk.dim() != 4 or pv.dim() != 4:
                raise InvalidCacheTensorShapeError(
                    f"Self-attention buffer '{name}' tensor is not 4D: key={tuple(pk.shape)}, val={tuple(pv.shape)}."
                )

            # Check dimensions: batch=1, heads=8, head_dim=64
            if pk.shape[0] != 1 or pk.shape[1] != 8 or pk.shape[3] != 64:
                raise InvalidCacheTensorShapeError(
                    f"Self-attention buffer '{name}' key shape {tuple(pk.shape)} violates spec [1, 8, t, 64]."
                )
            if pv.shape[0] != 1 or pv.shape[1] != 8 or pv.shape[3] != 64:
                raise InvalidCacheTensorShapeError(
                    f"Self-attention buffer '{name}' val shape {tuple(pv.shape)} violates spec [1, 8, t, 64]."
                )
            if pk.shape != pv.shape:
                raise InvalidCacheTensorShapeError(
                    f"Self-attention buffer '{name}' key/value shape mismatch: key={tuple(pk.shape)}, val={tuple(pv.shape)}."
                )

        return self_attn_entries, cross_attn_entries

    # =========================================================================
    # Cross-Attention Immutability Safeguards
    # =========================================================================

    def snapshot_cross_attention(
        self,
        cross_entries: List[Tuple[str, Dict[str, Any]]],
    ) -> List[Tuple[CrossAttentionSnapshot, torch.Tensor, torch.Tensor]]:
        """
        Creates an immutable snapshot and detached clone of all cross-attention buffers.
        """
        snapshots = []
        for name, buffer_dict in cross_entries:
            pk = buffer_dict["prev_key"]
            pv = buffer_dict["prev_value"]

            meta = CrossAttentionSnapshot(
                layer_name=name,
                key_id=id(pk),
                val_id=id(pv),
                key_ptr=pk.data_ptr(),
                val_ptr=pv.data_ptr(),
                key_shape=tuple(pk.shape),
                val_shape=tuple(pv.shape),
            )
            # Store detached byte-for-byte clones for value comparison
            snapshots.append((meta, pk.detach().clone(), pv.detach().clone()))
        return snapshots

    def verify_cross_attention_immutability(
        self,
        cross_entries: List[Tuple[str, Dict[str, Any]]],
        snapshots: List[Tuple[CrossAttentionSnapshot, torch.Tensor, torch.Tensor]],
    ) -> bool:
        """
        Verifies that cross-attention buffers were not replaced, reallocated, resized, or mutated.
        """
        if len(cross_entries) != len(snapshots):
            raise CrossAttentionMutationError(
                f"Cross-attention buffer count changed from {len(snapshots)} to {len(cross_entries)}."
            )

        for (name, buffer_dict), (snap_meta, orig_k, orig_v) in zip(cross_entries, snapshots):
            pk = buffer_dict.get("prev_key")
            pv = buffer_dict.get("prev_value")

            if pk is None or pv is None:
                raise CrossAttentionMutationError(
                    f"Cross-attention buffer '{name}' lost 'prev_key' or 'prev_value'."
                )

            # 1. Identity check
            if id(pk) != snap_meta.key_id or id(pv) != snap_meta.val_id:
                raise CrossAttentionMutationError(
                    f"Cross-attention buffer '{name}' tensor object identity changed (tensor was replaced)."
                )

            # 2. Storage pointer check
            if pk.data_ptr() != snap_meta.key_ptr or pv.data_ptr() != snap_meta.val_ptr:
                raise CrossAttentionMutationError(
                    f"Cross-attention buffer '{name}' storage pointer changed (memory was reallocated)."
                )

            # 3. Shape check
            if tuple(pk.shape) != snap_meta.key_shape or tuple(pv.shape) != snap_meta.val_shape:
                raise CrossAttentionMutationError(
                    f"Cross-attention buffer '{name}' shape changed."
                )

            # 4. Bitwise value equality check
            if not torch.equal(pk, orig_k) or not torch.equal(pv, orig_v):
                raise CrossAttentionMutationError(
                    f"Cross-attention buffer '{name}' values were mutated during perturbation!"
                )

        return True

    # =========================================================================
    # Gradient Normalization Contracts
    # =========================================================================

    def normalize_gradient(
        self,
        grad: torch.Tensor,
        is_value: bool,
    ) -> Tuple[torch.Tensor, float, float]:
        """
        Normalizes gradient according to objective contract specifications.
        
        strict_reference:
          prev_key:   grad_k / (norm(grad_k) + epsilon) ** gamma
          prev_value: grad_v / (norm(grad_v + epsilon)) ** gamma  (reference epsilon asymmetry)
          
        corrected_experimental:
          both:       grad / (norm(grad) + epsilon) ** gamma     (symmetric scalar Frobenius normalization)
          
        Returns:
            (normalized_grad, raw_frobenius_norm, normalized_frobenius_norm)
        """
        raw_norm = torch.norm(grad).item()

        if self.contract.objective_mode == "strict_reference":
            if is_value:
                # Reference epsilon asymmetry: epsilon added inside tensor norm for values
                denom = (torch.norm(grad + self.epsilon)) ** self.gamma
            else:
                # Epsilon added to scalar norm for keys
                denom = (torch.norm(grad) + self.epsilon) ** self.gamma
        else:
            # corrected_experimental: symmetric per-tensor normalization
            denom = (torch.norm(grad) + self.epsilon) ** self.gamma

        norm_grad = grad / denom
        norm_val = torch.norm(norm_grad).item()
        return norm_grad, raw_norm, norm_val

    # =========================================================================
    # Perturbation Step
    # =========================================================================

    def perturb_step(
        self,
        guidance_loss: torch.Tensor,
        session: Optional[DGIFGuidanceSession] = None,
        cache: Optional[Dict[str, Any]] = None,
        property_losses: Optional[Dict[str, float]] = None,
        kl_loss: Optional[float] = None,
        model: Optional[nn.Module] = None,
        iteration_idx: int = 1,
    ) -> Tuple[Dict[str, Any], KVPerturbationIterationTelemetry]:
        """
        Executes a single gradient-based perturbation step on self-attention KV cache tensors.
        
        Args:
            guidance_loss: Scalar guidance loss tensor connected to the self-attention KV cache.
            session: Optional active DGIFGuidanceSession.
            cache: Optional incremental cache dictionary (if not provided, extracted from session).
            property_losses: Optional dictionary of individual property loss values for telemetry.
            kl_loss: Optional KL regularizer loss for telemetry.
            model: Optional model reference to verify parameter immutability.
            iteration_idx: Current iteration index for telemetry recording.
            
        Returns:
            (updated_cache, iteration_telemetry)
        """
        # 1. Validate guidance loss
        if not isinstance(guidance_loss, torch.Tensor):
            raise KVCachePerturbationError(
                f"guidance_loss must be a torch.Tensor, got {type(guidance_loss)}."
            )
        if guidance_loss.dim() != 0:
            raise KVCachePerturbationError(
                f"guidance_loss must be a 0-dimensional scalar tensor, got shape {tuple(guidance_loss.shape)}."
            )
        if not torch.isfinite(guidance_loss):
            raise NonFiniteLossError(
                f"guidance_loss is non-finite: {guidance_loss.item()}."
            )

        # 2. Resolve cache and partition buffers
        active_cache, ownership = self.resolve_cache(session, cache)
        self_entries, cross_entries = self.partition_attention_buffers(active_cache)

        # 3. Snapshot cross-attention buffers to guarantee immutability
        cross_snapshots = self.snapshot_cross_attention(cross_entries)

        # 4. Snapshot model parameters if model provided
        model_ref = model or (session._extractor.model if session and hasattr(session, "_extractor") else None)
        param_snapshots = None
        if model_ref is not None:
            param_snapshots = [p.detach().clone() for p in model_ref.parameters()]

        # 5. Collect target tensors for autograd
        targets: List[Tuple[str, torch.Tensor, bool]] = []
        for l_idx, (name, buffer_dict) in enumerate(self_entries):
            targets.append((f"layer_{l_idx}_prev_key", buffer_dict["prev_key"], False))
            targets.append((f"layer_{l_idx}_prev_value", buffer_dict["prev_value"], True))

        target_tensors = [t for _, t, _ in targets]

        # 6. Compute gradients w.r.t. target self-attention tensors
        try:
            grads = torch.autograd.grad(
                guidance_loss,
                target_tensors,
                retain_graph=True,
                create_graph=False,
                allow_unused=False,
            )
        except RuntimeError as e:
            raise MissingGradientError(
                f"Autograd failed to compute gradients for self-attention targets: {e}"
            ) from e

        # Validate gradients
        raw_norms: Dict[str, float] = {}
        norm_norms: Dict[str, float] = {}
        pert_norms: Dict[str, float] = {}
        normalized_grads: List[torch.Tensor] = []

        for (target_name, _, is_val), grad in zip(targets, grads):
            if grad is None:
                raise MissingGradientError(
                    f"Target '{target_name}' received None gradient (disconnected from guidance loss)."
                )
            if not torch.all(torch.isfinite(grad)):
                raise NonFiniteGradientError(
                    f"Target '{target_name}' received non-finite gradient (NaN or Inf detected)."
                )

            norm_g, raw_n, norm_n = self.normalize_gradient(grad, is_val)
            raw_norms[target_name] = raw_n
            norm_norms[target_name] = norm_n
            normalized_grads.append(norm_g)

        # 7. Apply perturbation update out-of-place to preserve computation graph
        grad_idx = 0
        for l_idx, (name, buffer_dict) in enumerate(self_entries):
            k_old = buffer_dict["prev_key"]
            v_old = buffer_dict["prev_value"]

            k_norm_g = normalized_grads[grad_idx]
            v_norm_g = normalized_grads[grad_idx + 1]
            grad_idx += 2

            # Delta vectors
            delta_k = -self.step_size * k_norm_g
            delta_v = -self.step_size * v_norm_g

            # Differentiable out-of-place update
            k_new = k_old + delta_k
            v_new = v_old + delta_v

            # Update cache dictionary reference
            buffer_dict["prev_key"] = k_new
            buffer_dict["prev_value"] = v_new

            pert_norms[f"layer_{l_idx}_prev_key"] = torch.norm(delta_k).item()
            pert_norms[f"layer_{l_idx}_prev_value"] = torch.norm(delta_v).item()

        # 8. Verify cross-attention immutability
        cross_ok = self.verify_cross_attention_immutability(cross_entries, cross_snapshots)

        # 9. Verify model parameters immutability
        params_ok = True
        if model_ref is not None and param_snapshots is not None:
            for p_curr, p_orig in zip(model_ref.parameters(), param_snapshots):
                if not torch.equal(p_curr, p_orig):
                    params_ok = False
                    break
            # Also verify all parameter gradients remain None
            all_grads_none = all(p.grad is None for p in model_ref.parameters())
            if not all_grads_none:
                params_ok = False

        # 10. Assemble iteration telemetry
        telemetry = KVPerturbationIterationTelemetry(
            iteration=iteration_idx,
            objective_mode=self.contract.objective_mode,
            total_guidance_loss=float(guidance_loss.item()),
            individual_property_losses=property_losses or {},
            kl_loss=float(kl_loss) if kl_loss is not None else None,
            gradient_norms=raw_norms,
            normalized_gradient_norms=norm_norms,
            applied_perturbation_norms=pert_norms,
            step_size=self.step_size,
            gamma=self.gamma,
            epsilon=self.epsilon,
            all_gradients_finite=True,
            cross_attention_unchanged=cross_ok,
            model_parameters_unchanged=params_ok,
        )

        return active_cache, telemetry

    # =========================================================================
    # Iterative Perturbation Loop
    # =========================================================================

    def perturb_iterations(
        self,
        loss_fn: Callable[
            [Dict[str, Any]],
            Union[torch.Tensor, Tuple[torch.Tensor, Dict[str, float]], Tuple[torch.Tensor, Dict[str, float], Optional[float]]],
        ],
        session: Optional[DGIFGuidanceSession] = None,
        cache: Optional[Dict[str, Any]] = None,
        num_iterations: Optional[int] = None,
        model: Optional[nn.Module] = None,
    ) -> Tuple[Dict[str, Any], KVCachePerturbationReport]:
        """
        Executes K iterative gradient perturbation steps over the active self-attention cache.
        
        Args:
            loss_fn: Callable taking the active cache dictionary and returning:
                     - scalar_loss: torch.Tensor
                     - (optional) property_losses: Dict[str, float]
                     - (optional) kl_loss: Optional[float]
            session: Optional active DGIFGuidanceSession.
            cache: Optional incremental cache dictionary.
            num_iterations: Optional iteration count override.
            model: Optional model reference to verify parameter immutability.
            
        Returns:
            (updated_cache, perturbation_report)
        """
        k_steps = num_iterations if num_iterations is not None else self.num_iterations
        if k_steps < 1:
            raise InvalidGuidanceConfigError(f"num_iterations must be >= 1, got {k_steps}.")

        active_cache, _ = self.resolve_cache(session, cache)
        telemetry_records: List[KVPerturbationIterationTelemetry] = []
        final_loss: Optional[float] = None

        for iter_idx in range(1, k_steps + 1):
            loss_result = loss_fn(active_cache)

            prop_losses = {}
            kl_loss_val = None

            if isinstance(loss_result, tuple):
                if len(loss_result) == 2:
                    current_loss, prop_losses = loss_result
                elif len(loss_result) == 3:
                    current_loss, prop_losses, kl_loss_val = loss_result
                else:
                    current_loss = loss_result[0]
            elif isinstance(loss_result, torch.Tensor):
                current_loss = loss_result
            else:
                raise KVCachePerturbationError(
                    f"loss_fn must return a torch.Tensor or tuple, got {type(loss_result)}."
                )

            active_cache, iter_telem = self.perturb_step(
                guidance_loss=current_loss,
                session=session,
                cache=active_cache,
                property_losses=prop_losses,
                kl_loss=kl_loss_val,
                model=model,
                iteration_idx=iter_idx,
            )

            telemetry_records.append(iter_telem)
            final_loss = iter_telem.total_guidance_loss

        report = KVCachePerturbationReport(
            total_iterations=k_steps,
            objective_mode=self.contract.objective_mode,
            step_size=self.step_size,
            gamma=self.gamma,
            epsilon=self.epsilon,
            iterations=telemetry_records,
            final_loss=final_loss,
            cross_attention_verified_invariant=all(r.cross_attention_unchanged for r in telemetry_records),
            model_parameters_verified_invariant=all(r.model_parameters_unchanged for r in telemetry_records),
        )

        return active_cache, report
