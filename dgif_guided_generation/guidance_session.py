"""
DGIF Guidance Session and ESM-IF1 KV-Cache Compatibility Layer.

Manages the lifecycle of target protein preparation, representation extraction,
KV-cache inspection, and objective contract validation without performing
iterative perturbations or sequence generation.
"""
import uuid
import math
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List, Tuple, Union, Literal
import numpy as np
import torch
import torch.nn as nn
from pydantic import BaseModel, Field

from dgif_guided_generation.exceptions import (
    GuidanceSessionError,
    InvalidSessionStateError,
    SessionClosedError,
    SessionValidationError,
    KVCacheCompatibilityError,
    PredictorIncompatibleError,
    ExecutionPolicyViolationError,
    UnverifiedSemanticsError,
)
from dgif_guided_generation.representation_extractor import (
    ESMIF1RepresentationExtractor,
    EncoderRepresentation,
    DecoderHiddenRepresentation,
    KVCacheMetadata,
    ExtractedRepresentations,
)
from dgif_guided_generation.objective_contracts import (
    DGIFGuidanceObjectiveContract,
    ObjectiveMode,
    PropertyMode,
)

SessionLifecycleState = Literal[
    "created",
    "model_ready",
    "encoder_ready",
    "decoder_ready",
    "validated",
    "closed",
    "failed",
]

ExecutionPolicy = Literal[
    "metadata_only",
    "experimental_allowed",
    "verified_only",
]

CacheOwnership = Literal[
    "metadata_only",
    "session_owned",
    "caller_owned",
]


class KVCacheLayerMetadata(BaseModel):
    """Structured description of an individual attention layer's cache state."""
    sublayer_type: Literal["self_attention", "cross_attention"]
    layer_index: int = Field(..., ge=0, le=15)
    key_shape: Tuple[int, ...]
    value_shape: Tuple[int, ...]
    dtype: str
    device: str
    num_heads: int
    head_dim: int
    cached_tokens: int
    has_padding_mask: bool


class KVCacheCompatibilityReport(BaseModel):
    """
    Detailed compatibility report describing the incremental decoder attention cache.
    
    Guarantees:
    - Encapsulates internal cache structures (no raw dict references).
    - Distinguishes self-attention (8 layers) from cross-attention (8 layers).
    - Validates dimensions against ESM-IF1 specifications (heads=8, dim=64).
    """
    is_compatible: bool = True
    num_layers: int = 8
    num_heads: int = 8
    head_dim: int = 64
    embed_dim: int = 512
    self_attention_layers: List[KVCacheLayerMetadata] = Field(default_factory=list)
    cross_attention_layers: List[KVCacheLayerMetadata] = Field(default_factory=list)
    tokens_cached: int = 0
    cache_ownership: CacheOwnership = "metadata_only"
    anomalies: List[str] = Field(default_factory=list)


class PredictorCompatibilityReport(BaseModel):
    """Structured report validating discriminator compatibility with the session."""
    property_name: str
    is_compatible: bool
    expected_input_dim: int = 512
    actual_input_dim: int
    expected_output_dim: int
    actual_output_dim: int
    device: str
    is_mock: bool = False
    checkpoint_path: Optional[str] = None
    checkpoint_sha256: Optional[str] = None
    issues: List[str] = Field(default_factory=list)


class SessionMetadata(BaseModel):
    """Read-only diagnostic snapshot of session configuration and status."""
    session_id: str
    lifecycle_state: SessionLifecycleState
    execution_policy: ExecutionPolicy
    structure_id: str
    target_chain: str
    sequence_length: Optional[int] = None
    coordinate_shape: Optional[Tuple[int, int, int]] = None
    model_identifier: str
    device: str
    is_mock_model: bool
    encoder_ready: bool = False
    decoder_step: Optional[int] = None
    tokens_cached: int = 0
    objective_mode: Optional[str] = None
    property_mode: Optional[str] = None
    solubility_compatible: Optional[bool] = None
    thermostability_compatible: Optional[bool] = None
    created_at: str


class DGIFGuidanceSession:
    """
    Controlled guidance session managing ESM-IF1 representation extraction,
    KV-cache inspection, and objective contract validation for one target protein.

    Enforces:
    - Strict lifecycle state transitions.
    - Zero modification to underlying ESM-IF1 model weights or execution modes.
    - Strict cache ownership and cleanup without mutating caller state.
    - Scientific execution policy gating ('metadata_only', 'experimental_allowed', 'verified_only').
    - Clear isolation between distinct sessions.
    """

    def __init__(
        self,
        extractor: ESMIF1RepresentationExtractor,
        structure_id: str = "target_structure",
        target_chain: str = "A",
        execution_policy: ExecutionPolicy = "experimental_allowed",
        session_id: Optional[str] = None,
    ):
        self._session_id = session_id or str(uuid.uuid4())
        self._extractor = extractor
        self._structure_id = structure_id
        self._target_chain = target_chain
        self._execution_policy = execution_policy

        self._lifecycle_state: SessionLifecycleState = "created"
        self._created_at = datetime.now(timezone.utc).isoformat()

        # Target geometric and representation state
        self._coords: Optional[np.ndarray] = None
        self._sequence_length: Optional[int] = None
        self._encoder_representation: Optional[EncoderRepresentation] = None
        self._encoder_out_dict: Optional[Dict[str, List[torch.Tensor]]] = None

        # Decoder state
        self._current_step: Optional[int] = None
        self._decoder_representation: Optional[DecoderHiddenRepresentation] = None
        self._kv_metadata: Optional[KVCacheCompatibilityReport] = None

        # Internal session-owned incremental cache
        self._active_cache: Optional[Dict[str, Any]] = None
        self._cache_ownership: CacheOwnership = "metadata_only"

        # Objective contract & predictors
        self._objective_contract: Optional[DGIFGuidanceObjectiveContract] = None
        self._solubility_report: Optional[PredictorCompatibilityReport] = None
        self._thermostability_report: Optional[PredictorCompatibilityReport] = None

        # Check model ready on creation
        if self._extractor.model is not None:
            self._lifecycle_state = "model_ready"

    # =========================================================================
    # Properties
    # =========================================================================

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def lifecycle_state(self) -> SessionLifecycleState:
        return self._lifecycle_state

    @property
    def execution_policy(self) -> ExecutionPolicy:
        return self._execution_policy

    @property
    def structure_id(self) -> str:
        return self._structure_id

    @property
    def target_chain(self) -> str:
        return self._target_chain

    @property
    def sequence_length(self) -> Optional[int]:
        return self._sequence_length

    @property
    def current_step(self) -> Optional[int]:
        return self._current_step

    @property
    def objective_contract(self) -> Optional[DGIFGuidanceObjectiveContract]:
        return self._objective_contract

    # =========================================================================
    # Lifecycle Controls & State Machine
    # =========================================================================

    def _assert_not_closed_or_failed(self) -> None:
        if self._lifecycle_state == "closed":
            raise SessionClosedError(f"Session '{self._session_id}' is closed and cannot be used.")
        if self._lifecycle_state == "failed":
            raise InvalidSessionStateError(f"Session '{self._session_id}' is in 'failed' state.")

    def close(self) -> None:
        """
        Closes the guidance session, releases session-owned cache buffers,
        and guarantees no mutation remains on the underlying model.
        """
        if self._lifecycle_state == "closed":
            return

        if self._active_cache is not None and self._cache_ownership == "session_owned":
            self._active_cache.clear()
            self._active_cache = None

        self._encoder_out_dict = None
        self._encoder_representation = None
        self._decoder_representation = None
        self._lifecycle_state = "closed"

    def __enter__(self) -> "DGIFGuidanceSession":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    # =========================================================================
    # Target Preparation & Encoder Representation
    # =========================================================================

    def prepare_target(
        self,
        coords: Union[np.ndarray, torch.Tensor, List],
        confidence: Optional[Union[np.ndarray, torch.Tensor, List]] = None,
        return_all_hiddens: bool = False,
        preserve_gradients: bool = False,
    ) -> EncoderRepresentation:
        """
        Featurizes backbone coordinates and executes ESM-IF1 encoder forward pass.
        
        Transitions state: 'model_ready' -> 'encoder_ready'.
        """
        self._assert_not_closed_or_failed()

        if self._lifecycle_state not in ("model_ready", "encoder_ready", "decoder_ready", "validated"):
            raise InvalidSessionStateError(
                f"Cannot prepare target in state '{self._lifecycle_state}'. Must be 'model_ready' or higher."
            )

        try:
            # Featurize coordinates
            batch_coords, batch_conf, padding_mask, L = self._extractor.validate_and_prepare_coords(
                coords, confidence
            )
            self._sequence_length = L
            if isinstance(coords, dict):
                self._coords = np.stack([coords["N"], coords["CA"], coords["C"]], axis=1).astype(np.float32)
            elif isinstance(coords, np.ndarray):
                self._coords = coords
            else:
                self._coords = np.asarray(coords, dtype=np.float32)

            # Execute encoder forward pass via extractor
            extracted = self._extractor.extract_encoder_representation(
                coords=self._coords,
                confidence=confidence,
                return_all_hiddens=return_all_hiddens,
                preserve_gradients=preserve_gradients,
            )
            if extracted.encoder is None:
                raise GuidanceSessionError("Extractor returned empty encoder representation.")

            self._encoder_representation = extracted.encoder

            # Store encoder_out dictionary for subsequent decoder steps
            with self._extractor._preserve_module_training_modes():
                self._encoder_out_dict = self._extractor.model.encoder(
                    batch_coords, padding_mask, batch_conf, return_all_hiddens=return_all_hiddens
                )

            self._lifecycle_state = "encoder_ready"
            return self._encoder_representation

        except Exception as e:
            self._lifecycle_state = "failed"
            if isinstance(e, (GuidanceSessionError, SessionValidationError)):
                raise
            raise GuidanceSessionError(f"Target preparation failed: {e}") from e

    # =========================================================================
    # Decoder Representation & KV-Cache Inspection
    # =========================================================================

    def step_decoder(
        self,
        prefix_tokens: torch.Tensor,
        step_idx: int,
        incremental_state: Optional[Dict[str, Any]] = None,
        confidence: Optional[Union[np.ndarray, torch.Tensor, List]] = None,
        preserve_gradients: bool = False,
    ) -> Tuple[DecoderHiddenRepresentation, KVCacheCompatibilityReport]:
        """
        Executes a single autoregressive decoding step and extracts decoder representations and KV cache metadata.
        
        Transitions state: 'encoder_ready' / 'decoder_ready' -> 'decoder_ready'.
        """
        self._assert_not_closed_or_failed()

        if self._lifecycle_state not in ("encoder_ready", "decoder_ready", "validated"):
            raise InvalidSessionStateError(
                f"Cannot step decoder in state '{self._lifecycle_state}'. Target must be prepared first."
            )

        if self._coords is None or self._sequence_length is None:
            raise InvalidSessionStateError("Target backbone coordinates have not been prepared.")

        if not (1 <= step_idx <= self._sequence_length):
            raise InvalidSessionStateError(
                f"step_idx must be in [1, {self._sequence_length}], got {step_idx}."
            )

        # Handle cache ownership
        if incremental_state is not None:
            active_cache = incremental_state
            self._cache_ownership = "caller_owned"
        else:
            if self._active_cache is None:
                self._active_cache = dict()
            active_cache = self._active_cache
            self._cache_ownership = "session_owned"

        try:
            if not preserve_gradients:
                with torch.no_grad():
                    extracted = self._extractor.extract_decoder_step_representation(
                        coords=self._coords,
                        prefix_tokens=prefix_tokens,
                        step_idx=step_idx,
                        encoder_out=self._encoder_out_dict,
                        incremental_state=active_cache,
                        confidence=confidence,
                        preserve_gradients=False,
                    )
            else:
                extracted = self._extractor.extract_decoder_step_representation(
                    coords=self._coords,
                    prefix_tokens=prefix_tokens,
                    step_idx=step_idx,
                    encoder_out=self._encoder_out_dict,
                    incremental_state=active_cache,
                    confidence=confidence,
                    preserve_gradients=True,
                )

            if extracted.decoder is None:
                raise GuidanceSessionError("Extractor returned empty decoder hidden representation.")

            if not preserve_gradients:
                if extracted.decoder.tensor.requires_grad:
                    extracted.decoder.tensor = extracted.decoder.tensor.detach()
                extracted.decoder.requires_grad = False

            self._current_step = step_idx
            self._decoder_representation = extracted.decoder

            # Inspect and validate KV cache compatibility
            self._kv_metadata = self._inspect_kv_cache(active_cache, ownership=self._cache_ownership)

            if self._lifecycle_state != "validated":
                self._lifecycle_state = "decoder_ready"

            return self._decoder_representation, self._kv_metadata

        except Exception as e:
            self._lifecycle_state = "failed"
            if isinstance(e, (GuidanceSessionError, KVCacheCompatibilityError)):
                raise
            raise GuidanceSessionError(f"Decoder step failed: {e}") from e

    # =========================================================================
    # KV-Cache Compatibility Layer
    # =========================================================================

    def _inspect_kv_cache(
        self,
        incremental_state: Optional[Dict[str, Any]],
        ownership: CacheOwnership,
    ) -> KVCacheCompatibilityReport:
        """
        Deeply inspects the decoder incremental cache dictionary without exposing
        mutable references or leaking tensors.
        """
        if incremental_state is None or len(incremental_state) == 0:
            return KVCacheCompatibilityReport(
                is_compatible=True,
                tokens_cached=0,
                cache_ownership=ownership,
            )

        self_attn_layers: List[KVCacheLayerMetadata] = []
        cross_attn_layers: List[KVCacheLayerMetadata] = []
        anomalies: List[str] = []
        tokens_cached = 0

        attn_entries = [
            (k, v) for k, v in incremental_state.items()
            if isinstance(v, dict) and "prev_key" in v
        ]

        # In ESM-IF1, self-attention and cross-attention alternate per layer
        for i, (full_key, buffer_dict) in enumerate(attn_entries):
            prev_key = buffer_dict.get("prev_key")
            prev_val = buffer_dict.get("prev_value")
            prev_mask = buffer_dict.get("prev_key_padding_mask")

            if prev_key is None or prev_val is None:
                anomalies.append(f"Cache entry [{i}] '{full_key}' is missing prev_key or prev_value.")
                continue

            if not isinstance(prev_key, torch.Tensor) or not isinstance(prev_val, torch.Tensor):
                anomalies.append(f"Cache entry [{i}] '{full_key}' prev_key or prev_value is not a torch.Tensor.")
                continue

            # Verify shapes [batch, num_heads, seq_len, head_dim]
            k_shape = tuple(prev_key.shape)
            v_shape = tuple(prev_val.shape)

            if len(k_shape) != 4 or len(v_shape) != 4:
                anomalies.append(f"Cache entry [{i}] tensor shape is not 4D: k={k_shape}, v={v_shape}.")
                continue

            if k_shape != v_shape:
                anomalies.append(f"Cache entry [{i}] key/value shape mismatch: k={k_shape}, v={v_shape}.")
                continue

            num_heads = k_shape[1]
            seq_len = k_shape[2]
            head_dim = k_shape[3]

            if num_heads != 8 or head_dim != 64:
                anomalies.append(
                    f"Cache entry [{i}] dimensions mismatch ESM-IF1 spec (heads=8, dim=64): heads={num_heads}, dim={head_dim}."
                )

            # Distinguish self-attention from cross-attention:
            # Self-attention indices: even (0, 2, ..., 14)
            # Cross-attention indices: odd (1, 3, ..., 15)
            is_self_attn = (i % 2 == 0)
            layer_idx = i // 2

            layer_meta = KVCacheLayerMetadata(
                sublayer_type="self_attention" if is_self_attn else "cross_attention",
                layer_index=layer_idx,
                key_shape=k_shape,
                value_shape=v_shape,
                dtype=str(prev_key.dtype),
                device=str(prev_key.device),
                num_heads=num_heads,
                head_dim=head_dim,
                cached_tokens=seq_len,
                has_padding_mask=(prev_mask is not None),
            )

            if is_self_attn:
                self_attn_layers.append(layer_meta)
                tokens_cached = max(tokens_cached, seq_len)
            else:
                cross_attn_layers.append(layer_meta)

        # Check expected counts
        if len(self_attn_layers) > 0 and len(self_attn_layers) != 8:
            anomalies.append(f"Expected 8 self-attention layers, found {len(self_attn_layers)}.")
        if len(cross_attn_layers) > 0 and len(cross_attn_layers) != 8:
            anomalies.append(f"Expected 8 cross-attention layers, found {len(cross_attn_layers)}.")

        is_compatible = len(anomalies) == 0

        report = KVCacheCompatibilityReport(
            is_compatible=is_compatible,
            num_layers=8,
            num_heads=8,
            head_dim=64,
            embed_dim=512,
            self_attention_layers=self_attn_layers,
            cross_attention_layers=cross_attn_layers,
            tokens_cached=tokens_cached,
            cache_ownership=ownership,
            anomalies=anomalies,
        )

        if not is_compatible and self._execution_policy != "metadata_only":
            raise KVCacheCompatibilityError(
                f"KV-cache compatibility check failed: {'; '.join(anomalies)}",
                {"anomalies": anomalies}
            )

        return report

    # =========================================================================
    # Predictor Compatibility
    # =========================================================================

    def check_predictor_compatibility(
        self,
        predictor: Any,
        expected_property: str,
        expected_output_dim: int,
    ) -> PredictorCompatibilityReport:
        """
        Validates whether a property discriminator is compatible with ESM-IF1 representations.
        
        Checks:
        - Input dimension (must accept 512-dim representations).
        - Output dimension (solubility=2, thermostability=1).
        - Property name alignment.
        - Device compatibility.
        """
        issues: List[str] = []

        actual_input_dim = getattr(predictor, "input_dim", None)
        actual_output_dim = None
        property_name = getattr(predictor, "property_name", expected_property)
        is_mock = getattr(predictor, "is_mock", False)

        # Inspect output dimension from fc2/mlp or forward shape
        if hasattr(predictor, "mlp") and hasattr(predictor.mlp, "out_features"):
            actual_output_dim = predictor.mlp.out_features
        elif hasattr(predictor, "fc2") and hasattr(predictor.fc2, "out_features"):
            actual_output_dim = predictor.fc2.out_features
        else:
            # Test small dummy forward pass
            try:
                with torch.no_grad():
                    dummy_in = torch.randn(1, 512)
                    dummy_out = predictor(dummy_in)
                    actual_output_dim = dummy_out.shape[-1]
            except Exception as e:
                issues.append(f"Could not infer output dimension from predictor: {e}")

        # Check input dim
        if actual_input_dim is None:
            actual_input_dim = 512  # ESM-IF1 standard
        elif actual_input_dim != 512:
            issues.append(f"Predictor input_dim ({actual_input_dim}) != ESM-IF1 embed_dim (512).")

        # Check output dim
        if actual_output_dim is not None and actual_output_dim != expected_output_dim:
            issues.append(
                f"Predictor output_dim ({actual_output_dim}) != expected ({expected_output_dim}) for {expected_property}."
            )

        # Check property name
        if property_name != expected_property:
            issues.append(f"Predictor property '{property_name}' does not match expected '{expected_property}'.")

        # Check device
        pred_device = "cpu"
        try:
            for p in predictor.parameters():
                pred_device = str(p.device)
                break
        except Exception:
            pass

        meta = getattr(predictor, "metadata", None)
        ckpt_path = getattr(meta, "checkpoint_path", None) if meta else None
        ckpt_sha = getattr(meta, "sha256_hash", None) if meta else None

        is_compat = len(issues) == 0
        return PredictorCompatibilityReport(
            property_name=property_name,
            is_compatible=is_compat,
            expected_input_dim=512,
            actual_input_dim=actual_input_dim,
            expected_output_dim=expected_output_dim,
            actual_output_dim=actual_output_dim or expected_output_dim,
            device=pred_device,
            is_mock=is_mock,
            checkpoint_path=ckpt_path,
            checkpoint_sha256=ckpt_sha,
            issues=issues,
        )

    # =========================================================================
    # Objective Contract Validation & Scientific Gating
    # =========================================================================

    def validate_objective(
        self,
        contract: DGIFGuidanceObjectiveContract,
        solubility_predictor: Optional[Any] = None,
        thermostability_predictor: Optional[Any] = None,
    ) -> None:
        """
        Validates objective contract compatibility, predictor dimensions, and execution policy.
        
        Transitions state: 'model_ready' / 'encoder_ready' / 'decoder_ready' -> 'validated'.
        
        Raises:
            SessionValidationError: If contract or predictors are structurally incompatible.
            ExecutionPolicyViolationError: If configuration violates the session's execution policy.
            UnverifiedSemanticsError: If policy='verified_only' and unverified semantics are present.
        """
        self._assert_not_closed_or_failed()

        # 1. Execution policy gating
        if self._execution_policy == "verified_only":
            try:
                contract.assert_execution_allowed(require_verified_semantics=True)
            except UnverifiedSemanticsError as e:
                self._lifecycle_state = "failed"
                raise ExecutionPolicyViolationError(
                    f"Execution policy 'verified_only' rejected session: {e}",
                    {"details": e.details}
                ) from e

        # 2. Check property-specific predictors
        if contract.property_mode in ("solubility", "both"):
            if solubility_predictor is None and self._execution_policy != "metadata_only":
                raise SessionValidationError(
                    f"property_mode='{contract.property_mode}' requires solubility_predictor to be provided."
                )
            if solubility_predictor is not None:
                rep = self.check_predictor_compatibility(solubility_predictor, "solubility", expected_output_dim=2)
                self._solubility_report = rep
                if not rep.is_compatible:
                    self._lifecycle_state = "failed"
                    raise PredictorIncompatibleError(
                        f"Solubility predictor incompatible: {'; '.join(rep.issues)}",
                        {"issues": rep.issues}
                    )

        if contract.property_mode in ("thermostability", "both"):
            if thermostability_predictor is None and self._execution_policy != "metadata_only":
                raise SessionValidationError(
                    f"property_mode='{contract.property_mode}' requires thermostability_predictor to be provided."
                )
            if thermostability_predictor is not None:
                rep = self.check_predictor_compatibility(thermostability_predictor, "thermostability", expected_output_dim=1)
                self._thermostability_report = rep
                if not rep.is_compatible:
                    self._lifecycle_state = "failed"
                    raise PredictorIncompatibleError(
                        f"Thermostability predictor incompatible: {'; '.join(rep.issues)}",
                        {"issues": rep.issues}
                    )

        self._objective_contract = contract
        self._lifecycle_state = "validated"

    # =========================================================================
    # Diagnostic Snapshot
    # =========================================================================

    def get_session_metadata(self) -> SessionMetadata:
        """Returns a typed diagnostic snapshot of current session state."""
        coord_shape = tuple(self._coords.shape) if self._coords is not None else None
        dev_str = str(self._extractor._get_device())
        is_mock = getattr(self._extractor, "is_mock", False)

        return SessionMetadata(
            session_id=self._session_id,
            lifecycle_state=self._lifecycle_state,
            execution_policy=self._execution_policy,
            structure_id=self._structure_id,
            target_chain=self._target_chain,
            sequence_length=self._sequence_length,
            coordinate_shape=coord_shape,
            model_identifier=self._extractor.checkpoint_identifier,
            device=dev_str,
            is_mock_model=is_mock,
            encoder_ready=(self._encoder_representation is not None),
            decoder_step=self._current_step,
            tokens_cached=self._kv_metadata.tokens_cached if self._kv_metadata else 0,
            objective_mode=self._objective_contract.objective_mode if self._objective_contract else None,
            property_mode=self._objective_contract.property_mode if self._objective_contract else None,
            solubility_compatible=self._solubility_report.is_compatible if self._solubility_report else None,
            thermostability_compatible=self._thermostability_report.is_compatible if self._thermostability_report else None,
            created_at=self._created_at,
        )
