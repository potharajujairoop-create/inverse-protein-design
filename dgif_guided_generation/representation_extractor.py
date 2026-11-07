"""ESM-IF1 representation extraction contract for DGIF research.

This module provides a strictly read-only, non-destructive extraction interface
for ESM-IF1 encoder, decoder hidden states, and incremental key/value attention caches.
It preserves model parameters, restores model execution modes, and enforces
traceable provenance without implementing unverified guidance heuristics.
"""
from dataclasses import dataclass, field
from contextlib import contextmanager
from typing import Optional, Dict, Any, List, Tuple, Union
import numpy as np
import torch
import torch.nn as nn

from dgif_guided_generation.exceptions import RepresentationExtractionError


@dataclass
class EncoderRepresentation:
    """Structured container for ESM-IF1 backbone encoder representations."""
    tensor: torch.Tensor  # shape: [T_src, batch, embed_dim]
    padding_mask: torch.Tensor  # shape: [batch, T_src]
    sequence_length: int  # Unpadded residue count L
    padded_length: int  # T_src = L + 2 (includes <cath> and <eos> pads)
    embed_dim: int  # Default: 512
    dtype: str
    device: str
    requires_grad: bool
    intermediate_states: Optional[List[torch.Tensor]] = None


@dataclass
class DecoderHiddenRepresentation:
    """Structured container for ESM-IF1 autoregressive decoder representations."""
    tensor: torch.Tensor  # shape: [batch, step_len, embed_dim] (post layer-norm)
    step_idx: Optional[int]  # 1-based residue position index in [1, L], or None for full seq
    sequence_length: int
    embed_dim: int  # Default: 512
    dtype: str
    device: str
    requires_grad: bool
    is_incremental: bool
    inner_states: Optional[List[torch.Tensor]] = None  # Per-layer hidden states


@dataclass
class KVCacheMetadata:
    """Structured metadata describing the incremental multi-head key/value cache."""
    num_layers: int  # ESM-IF1 default: 8 decoder layers
    num_heads: int  # ESM-IF1 default: 8 attention heads
    head_dim: int  # ESM-IF1 default: 64 (512 // 8)
    self_attn_key_shape: Optional[Tuple[int, ...]] = None  # [batch, num_heads, t, head_dim]
    self_attn_value_shape: Optional[Tuple[int, ...]] = None
    cross_attn_key_shape: Optional[Tuple[int, ...]] = None  # [batch, num_heads, T_src, head_dim]
    cross_attn_value_shape: Optional[Tuple[int, ...]] = None
    tokens_cached: int = 0  # Number of positions currently stored in self-attention cache


@dataclass
class ExtractionProvenance:
    """Provenance and safety metadata for extracted representations."""
    checkpoint_identifier: str
    esm_version: str
    extraction_method: str
    gradients_enabled: bool
    is_experimental: bool = True
    is_validated_discriminator_input: bool = False
    limitations: List[str] = field(default_factory=list)


@dataclass
class ExtractedRepresentations:
    """Top-level container returned by extraction methods."""
    encoder: Optional[EncoderRepresentation] = None
    decoder: Optional[DecoderHiddenRepresentation] = None
    kv_cache: Optional[KVCacheMetadata] = None
    provenance: Optional[ExtractionProvenance] = None


class ESMIF1RepresentationExtractor:
    """
    Read-only extraction interface for ESM-IF1 encoder, decoder, and KV cache representations.

    Guarantees:
    - Zero parameter updates: Never mutates or updates model weights.
    - Execution mode preservation: Restores original model training/eval mode.
    - Strict input validation: Rejects non-conformant coordinate inputs.
    - Gradient compatibility: Supports autograd flow without modifying parameters.
    - Clean abstraction: Keeps decoder hidden states distinct from KV cache buffers.
    """

    def __init__(
        self,
        model_or_bundle: Any,
        alphabet: Optional[Any] = None,
        checkpoint_identifier: str = "esm_if1_gvp4_t16_142M_UR50",
    ):
        """
        Initializes the extractor with an existing model or bundle.

        Args:
            model_or_bundle: ESMIF1ModelBundle or instantiated GVPTransformerModel.
            alphabet: Optional official ESM alphabet.
            checkpoint_identifier: Informational name of the loaded checkpoint.
        """
        # Unpack bundle if provided
        if hasattr(model_or_bundle, "model"):
            self.model = model_or_bundle.model
            self.alphabet = alphabet or getattr(model_or_bundle, "alphabet", None)
            self.is_mock = getattr(model_or_bundle, "is_mock", False)
        else:
            self.model = model_or_bundle
            self.alphabet = alphabet or getattr(model_or_bundle, "alphabet", None)
            self.is_mock = getattr(model_or_bundle, "is_mock", False)

        self.checkpoint_identifier = checkpoint_identifier
        self._esm_version = self._detect_esm_version()

    @staticmethod
    def _detect_esm_version() -> str:
        try:
            import esm
            return getattr(esm, "__version__", "unknown")
        except Exception:
            return "fair-esm-unavailable"

    def _get_device(self) -> torch.device:
        """Determines the active compute device for model parameters."""
        try:
            for p in self.model.parameters():
                return p.device
        except Exception:
            pass
        return torch.device("cpu")

    def _get_dictionary(self) -> Any:
        """Retrieves decoding dictionary for CoordBatchConverter."""
        if hasattr(self.model, "decoder") and hasattr(self.model.decoder, "dictionary"):
            return self.model.decoder.dictionary
        if self.alphabet is not None:
            return self.alphabet
        raise RepresentationExtractionError(
            "Model or alphabet does not expose a decoding dictionary required for coordinate conversion."
        )

    @contextmanager
    def _preserve_module_training_modes(self):
        """
        Captures the exact .training flag of every module in self.model.modules(),
        sets the model to eval() mode for extraction, and guarantees exact restoration
        of every module's original training state upon exit, preserving mixed submodule modes.
        """
        module_states: List[Tuple[nn.Module, bool]] = []
        if hasattr(self.model, "modules") and callable(self.model.modules):
            for m in self.model.modules():
                module_states.append((m, m.training))
        elif hasattr(self.model, "training"):
            module_states.append((self.model, self.model.training))

        if hasattr(self.model, "eval") and callable(self.model.eval):
            self.model.eval()

        try:
            yield
        finally:
            for module, orig_training in module_states:
                module.training = orig_training


    def validate_and_prepare_coords(
        self,
        coords: Union[np.ndarray, torch.Tensor, List],
        confidence: Optional[Union[np.ndarray, torch.Tensor, List]] = None,
    ) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, int]:
        """
        Validates backbone coordinates and runs CoordBatchConverter.

        Args:
            coords: Array/tensor of shape [L, 3, 3] representing N, CA, C coordinates.
            confidence: Optional per-residue confidence scores of length L.

        Returns:
            Tuple of (batch_coords, batch_confidence, padding_mask, sequence_length L).

        Raises:
            RepresentationExtractionError: If coordinates are invalid or shape mismatches.
        """
        if isinstance(coords, dict):
            if not all(k in coords for k in ("N", "CA", "C")):
                raise RepresentationExtractionError(
                    f"Coordinates dictionary must contain keys 'N', 'CA', and 'C', found: {list(coords.keys())}."
                )
            try:
                coords_arr = np.stack([coords["N"], coords["CA"], coords["C"]], axis=1).astype(np.float32)
            except Exception as e:
                raise RepresentationExtractionError(f"Failed to stack coordinate dictionary arrays: {e}") from e
        else:
            try:
                coords_arr = np.asarray(coords, dtype=np.float32)
            except Exception as e:
                raise RepresentationExtractionError(f"Failed to parse coordinates into numpy array: {e}") from e

        if coords_arr.ndim != 3:
            raise RepresentationExtractionError(
                f"Coordinates must have 3 dimensions [L, 3, 3], got {coords_arr.ndim} dimensions (shape {coords_arr.shape})."
            )

        if coords_arr.shape[-2:] != (3, 3):
            raise RepresentationExtractionError(
                f"Coordinates trailing shape must be (3, 3) for N, CA, C atoms, got {coords_arr.shape[-2:]}."
            )

        L = coords_arr.shape[0]
        if L == 0:
            raise RepresentationExtractionError("Coordinates array cannot be empty (length 0).")

        # Validate confidence if provided
        conf_list: Optional[List[float]] = None
        if confidence is not None:
            conf_arr = np.asarray(confidence, dtype=np.float32).flatten()
            if len(conf_arr) != L:
                raise RepresentationExtractionError(
                    f"Confidence length ({len(conf_arr)}) does not match residue length ({L})."
                )
            conf_list = conf_arr.tolist()

        try:
            from esm.inverse_folding.util import CoordBatchConverter
            converter = CoordBatchConverter(self._get_dictionary())
            batch_coords, batch_conf, _, _, padding_mask = converter(
                [(coords_arr.tolist(), conf_list, None)]
            )
            device = self._get_device()
            return batch_coords.to(device), batch_conf.to(device), padding_mask.to(device), L
        except Exception as e:
            if isinstance(e, RepresentationExtractionError):
                raise
            raise RepresentationExtractionError(f"CoordBatchConverter failed to featurize coordinates: {e}") from e

    def extract_encoder_representation(
        self,
        coords: Union[np.ndarray, torch.Tensor, List],
        confidence: Optional[Union[np.ndarray, torch.Tensor, List]] = None,
        return_all_hiddens: bool = False,
        preserve_gradients: bool = False,
    ) -> ExtractedRepresentations:
        """
        Extracts ESM-IF1 GVP-Transformer encoder representations from backbone coordinates.

        Args:
            coords: [L, 3, 3] coordinates.
            confidence: Optional confidence scores.
            return_all_hiddens: Whether to populate intermediate encoder layer states.
            preserve_gradients: If True and torch.is_grad_enabled(), keeps tensors attached to autograd graph.

        Returns:
            ExtractedRepresentations populated with EncoderRepresentation.
        """
        batch_coords, batch_conf, padding_mask, L = self.validate_and_prepare_coords(coords, confidence)

        if not hasattr(self.model, "encoder"):
            raise RepresentationExtractionError("Model does not have an 'encoder' module.")

        with self._preserve_module_training_modes():
            try:
                encoder_out_dict = self.model.encoder(
                    batch_coords,
                    padding_mask,
                    batch_conf,
                    return_all_hiddens=return_all_hiddens,
                )

                enc_tensor = encoder_out_dict["encoder_out"][0]
                enc_pad = encoder_out_dict["encoder_padding_mask"][0]
                enc_states = encoder_out_dict.get("encoder_states")

                if not preserve_gradients and not torch.is_grad_enabled():
                    enc_tensor = enc_tensor.detach()
                    enc_pad = enc_pad.detach()
                    if enc_states:
                        enc_states = [s.detach() for s in enc_states]

                encoder_rep = EncoderRepresentation(
                    tensor=enc_tensor,
                    padding_mask=enc_pad,
                    sequence_length=L,
                    padded_length=enc_tensor.shape[0],
                    embed_dim=enc_tensor.shape[-1],
                    dtype=str(enc_tensor.dtype),
                    device=str(enc_tensor.device),
                    requires_grad=enc_tensor.requires_grad,
                    intermediate_states=enc_states,
                )

                provenance = ExtractionProvenance(
                    checkpoint_identifier=self.checkpoint_identifier,
                    esm_version=self._esm_version,
                    extraction_method="encoder_forward",
                    gradients_enabled=torch.is_grad_enabled() and preserve_gradients,
                    limitations=[
                        "Encoder output includes +2 padding tokens (<cath> prefix and <eos> suffix).",
                        "Encoder output is conditioned only on geometric coordinates, not sequence tokens.",
                    ],
                )

                return ExtractedRepresentations(encoder=encoder_rep, provenance=provenance)

            except Exception as e:
                if isinstance(e, RepresentationExtractionError):
                    raise
                raise RepresentationExtractionError(f"Encoder representation extraction failed: {e}") from e

    def extract_decoder_step_representation(
        self,
        coords: Union[np.ndarray, torch.Tensor, List],
        prefix_tokens: torch.Tensor,
        step_idx: int,
        encoder_out: Optional[Dict[str, List[torch.Tensor]]] = None,
        incremental_state: Optional[Dict[str, Any]] = None,
        confidence: Optional[Union[np.ndarray, torch.Tensor, List]] = None,
        preserve_gradients: bool = False,
    ) -> ExtractedRepresentations:
        """
        Extracts the decoder hidden representation and KV cache state at an autoregressive decoding step.

        Args:
            coords: [L, 3, 3] coordinates.
            prefix_tokens: 2D LongTensor [batch, current_length] containing prefix tokens up to step_idx.
            step_idx: 1-based target decoding residue position in [1, L].
            encoder_out: Optional precomputed encoder output dictionary.
            incremental_state: Optional dictionary holding KV cache states from prior decoding steps.
            confidence: Optional confidence scores.
            preserve_gradients: If True, preserves gradient graph on extracted decoder hidden states.

        Returns:
            ExtractedRepresentations populated with DecoderHiddenRepresentation and KVCacheMetadata.
        """
        batch_coords, batch_conf, padding_mask, L = self.validate_and_prepare_coords(coords, confidence)

        if not (1 <= step_idx <= L):
            raise RepresentationExtractionError(
                f"step_idx must be between 1 and {L} inclusive, got {step_idx}."
            )

        if not hasattr(self.model, "decoder"):
            raise RepresentationExtractionError("Model does not have a 'decoder' module.")

        owns_cache = incremental_state is None
        active_cache: Dict[str, Any] = dict() if owns_cache else incremental_state

        with self._preserve_module_training_modes():
            try:
                # 1. Compute encoder output if not supplied
                if encoder_out is None:
                    encoder_out = self.model.encoder(batch_coords, padding_mask, batch_conf)

                # Ensure tokens are on the correct device
                tokens = prefix_tokens.to(self._get_device())

                # 2. Extract decoder features via decoder.extract_features()
                features, extra = self.model.decoder.extract_features(
                    tokens,
                    encoder_out=encoder_out,
                    incremental_state=active_cache,
                )
                # features shape: [batch, tgt_len, embed_dim]
                # When incremental_state is active, tgt_len is 1 (the single current position)

                inner_states = extra.get("inner_states")

                if not preserve_gradients and not torch.is_grad_enabled():
                    features = features.detach()
                    if inner_states:
                        inner_states = [s.detach() if s is not None else None for s in inner_states]

                decoder_rep = DecoderHiddenRepresentation(
                    tensor=features,
                    step_idx=step_idx,
                    sequence_length=L,
                    embed_dim=features.shape[-1],
                    dtype=str(features.dtype),
                    device=str(features.device),
                    requires_grad=features.requires_grad,
                    is_incremental=True,
                    inner_states=inner_states,
                )

                # 3. Parse KV cache metadata (shapes and counts only, no raw dictionary)
                kv_metadata = self._parse_kv_cache(active_cache)

                provenance = ExtractionProvenance(
                    checkpoint_identifier=self.checkpoint_identifier,
                    esm_version=self._esm_version,
                    extraction_method="decoder_extract_features_step",
                    gradients_enabled=torch.is_grad_enabled() and preserve_gradients,
                    limitations=[
                        "Features correspond to post-LayerNorm decoder states.",
                        "KV cache metadata contains layer/head shapes only; internal state is encapsulated.",
                        "Whether DGIF guidance operates directly on this post-norm feature remains unverified.",
                    ],
                )

                return ExtractedRepresentations(
                    decoder=decoder_rep,
                    kv_cache=kv_metadata,
                    provenance=provenance,
                )

            except Exception as e:
                if isinstance(e, RepresentationExtractionError):
                    raise
                raise RepresentationExtractionError(f"Decoder step representation extraction failed: {e}") from e
            finally:
                if owns_cache:
                    active_cache.clear()

    def extract_full_sequence_decoder_representation(
        self,
        coords: Union[np.ndarray, torch.Tensor, List],
        sequence: str,
        confidence: Optional[Union[np.ndarray, torch.Tensor, List]] = None,
        preserve_gradients: bool = False,
    ) -> ExtractedRepresentations:
        """
        Extracts full-sequence decoder representations in teacher-forcing mode (non-incremental).

        Args:
            coords: [L, 3, 3] coordinates.
            sequence: Target amino acid sequence of length L.
            confidence: Optional confidence scores.
            preserve_gradients: Whether to retain autograd graph.

        Returns:
            ExtractedRepresentations populated with full-sequence DecoderHiddenRepresentation.
        """
        batch_coords, batch_conf, padding_mask, L = self.validate_and_prepare_coords(coords, confidence)

        if len(sequence) != L:
            raise RepresentationExtractionError(
                f"Sequence length ({len(sequence)}) does not match backbone coordinates length ({L})."
            )

        dictionary = self._get_dictionary()
        mask_idx = dictionary.get_idx("<mask>")
        cath_idx = dictionary.get_idx("<cath>")

        # Prepare tokens [1, 1 + L]: token 0 is <cath>, tokens 1..L are the sequence residues
        tokens = torch.full((1, 1 + L), mask_idx, dtype=torch.long, device=self._get_device())
        tokens[0, 0] = cath_idx
        for i, aa in enumerate(sequence):
            tokens[0, i + 1] = dictionary.get_idx(aa)

        with self._preserve_module_training_modes():
            try:
                encoder_out = self.model.encoder(batch_coords, padding_mask, batch_conf)
                features, extra = self.model.decoder.extract_features(
                    tokens,
                    encoder_out=encoder_out,
                    incremental_state=None,  # Full sequence teacher forcing (no KV cache)
                )

                inner_states = extra.get("inner_states")

                if not preserve_gradients and not torch.is_grad_enabled():
                    features = features.detach()
                    if inner_states:
                        inner_states = [s.detach() if s is not None else None for s in inner_states]

                decoder_rep = DecoderHiddenRepresentation(
                    tensor=features,
                    step_idx=None,
                    sequence_length=L,
                    embed_dim=features.shape[-1],
                    dtype=str(features.dtype),
                    device=str(features.device),
                    requires_grad=features.requires_grad,
                    is_incremental=False,
                    inner_states=inner_states,
                )

                provenance = ExtractionProvenance(
                    checkpoint_identifier=self.checkpoint_identifier,
                    esm_version=self._esm_version,
                    extraction_method="decoder_full_sequence_teacher_forcing",
                    gradients_enabled=torch.is_grad_enabled() and preserve_gradients,
                    limitations=[
                        "Extracted under full teacher-forcing with causal future masking.",
                        "Representation tensor has shape [1, 1 + L, 512] spanning prefix <cath> and all residues.",
                    ],
                )

                return ExtractedRepresentations(decoder=decoder_rep, provenance=provenance)

            except Exception as e:
                if isinstance(e, RepresentationExtractionError):
                    raise
                raise RepresentationExtractionError(f"Full-sequence decoder extraction failed: {e}") from e

    @staticmethod
    def _parse_kv_cache(incremental_state: Optional[Dict[str, Any]]) -> Optional[KVCacheMetadata]:
        """Inspects and parses incremental_state to extract key/value cache dimensions."""
        if incremental_state is None:
            return None

        self_key_shape: Optional[Tuple[int, ...]] = None
        self_val_shape: Optional[Tuple[int, ...]] = None
        cross_key_shape: Optional[Tuple[int, ...]] = None
        cross_val_shape: Optional[Tuple[int, ...]] = None
        tokens_cached = 0

        num_heads = 8
        head_dim = 64
        num_layers = 8

        # Inspect internal attention buffers
        for full_key, buffer_dict in incremental_state.items():
            if not isinstance(buffer_dict, dict):
                continue

            prev_key = buffer_dict.get("prev_key")
            prev_val = buffer_dict.get("prev_value")

            if prev_key is not None and isinstance(prev_key, torch.Tensor):
                # Shape is [batch, num_heads, seq_len, head_dim]
                shape = tuple(prev_key.shape)
                if len(shape) == 4:
                    num_heads = shape[1]
                    head_dim = shape[3]
                    seq_len = shape[2]

                    # Distinguish self-attention from cross-attention:
                    # In cross attention, seq_len is static (T_src).
                    # In self-attention, seq_len matches the current decoding step.
                    if self_key_shape is None:
                        self_key_shape = shape
                        self_val_shape = tuple(prev_val.shape) if prev_val is not None else None
                        tokens_cached = seq_len
                    elif shape[2] != self_key_shape[2]:
                        cross_key_shape = shape
                        cross_val_shape = tuple(prev_val.shape) if prev_val is not None else None

        return KVCacheMetadata(
            num_layers=num_layers,
            num_heads=num_heads,
            head_dim=head_dim,
            self_attn_key_shape=self_key_shape,
            self_attn_value_shape=self_val_shape,
            cross_attn_key_shape=cross_key_shape,
            cross_attn_value_shape=cross_val_shape,
            tokens_cached=tokens_cached,
        )
