"""Abstract base contract and strict checkpoint verification for property discriminators."""
import os
import hashlib
from abc import ABC, abstractmethod
from typing import Optional, Dict, Any, Type, TypeVar
import torch
import torch.nn as nn

from dgif_guided_generation.config import DiscriminatorCheckpointMetadata
from dgif_guided_generation.exceptions import (
    DiscriminatorWeightsMissingError,
    DiscriminatorCorruptedWeightsError,
    DiscriminatorArchitectureMismatchError,
)

T = TypeVar("T", bound="BasePropertyDiscriminator")


class BasePropertyDiscriminator(nn.Module, ABC):
    """
    Abstract contract defining property discriminators used in DGIF guidance.
    
    Enforces strict checkpoint loading, integrity verification, differentiability,
    and clear provenance metadata.
    """

    def __init__(self, metadata: DiscriminatorCheckpointMetadata):
        super().__init__()
        self._metadata = metadata

    @property
    @abstractmethod
    def property_name(self) -> str:
        """Returns the canonical property identifier ('thermostability' or 'solubility')."""
        pass

    @property
    def is_mock(self) -> bool:
        """Returns True if this discriminator represents an unvalidated test double."""
        return self._metadata.is_mock

    @property
    def metadata(self) -> DiscriminatorCheckpointMetadata:
        """Returns the verified checkpoint metadata and audit trail."""
        return self._metadata

    @abstractmethod
    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Differentiable forward pass mapping representation to a property logit or score.
        
        Args:
            x: Input feature tensor [..., input_dim].
            
        Returns:
            Scalar property prediction tensor [..., 1].
        """
        pass

    @classmethod
    def load_from_checkpoint(
        cls: Type[T],
        checkpoint_path: str,
        expected_metadata: Optional[DiscriminatorCheckpointMetadata] = None,
        device: str = "cpu",
    ) -> T:
        """
        Strict checkpoint loading with cryptographic integrity checks and architecture verification.
        
        Raises:
            DiscriminatorWeightsMissingError: If checkpoint file does not exist.
            DiscriminatorCorruptedWeightsError: If file is empty, corrupted, or fails SHA-256 validation.
            DiscriminatorArchitectureMismatchError: If state_dict tensors do not match expected architecture.
        """
        # 1. Verify filesystem existence
        if not os.path.exists(checkpoint_path):
            raise DiscriminatorWeightsMissingError(
                f"Discriminator checkpoint not found at '{checkpoint_path}'. "
                "Silent fallback to random or uninitialized weights is strictly prohibited.",
                {"checkpoint_path": checkpoint_path}
            )

        # 2. Check file size
        file_size = os.path.getsize(checkpoint_path)
        if file_size == 0:
            raise DiscriminatorCorruptedWeightsError(
                f"Discriminator checkpoint at '{checkpoint_path}' is an empty (0 bytes) file.",
                {"checkpoint_path": checkpoint_path, "file_size": file_size}
            )

        if expected_metadata and expected_metadata.file_size_bytes is not None:
            if file_size != expected_metadata.file_size_bytes:
                raise DiscriminatorCorruptedWeightsError(
                    f"Checkpoint file size mismatch for '{checkpoint_path}': "
                    f"expected {expected_metadata.file_size_bytes} bytes, found {file_size} bytes.",
                    {"expected": expected_metadata.file_size_bytes, "actual": file_size}
                )

        # 3. Cryptographic hash check (if provided)
        if expected_metadata and expected_metadata.sha256_hash:
            hasher = hashlib.sha256()
            with open(checkpoint_path, "rb") as f:
                while chunk := f.read(65536):
                    hasher.update(chunk)
            actual_sha256 = hasher.hexdigest()
            if actual_sha256.lower() != expected_metadata.sha256_hash.lower():
                raise DiscriminatorCorruptedWeightsError(
                    f"SHA-256 digest mismatch for checkpoint '{checkpoint_path}'. "
                    f"Expected {expected_metadata.sha256_hash}, computed {actual_sha256}.",
                    {"expected_sha256": expected_metadata.sha256_hash, "actual_sha256": actual_sha256}
                )

        # 4. Safe deserialization
        try:
            state_dict = torch.load(checkpoint_path, map_location=device, weights_only=True)
            if isinstance(state_dict, dict) and "state_dict" in state_dict:
                state_dict = state_dict["state_dict"]
        except Exception as e:
            raise DiscriminatorCorruptedWeightsError(
                f"Failed to deserialize PyTorch checkpoint '{checkpoint_path}': {e}",
                {"checkpoint_path": checkpoint_path, "error": str(e)}
            ) from e

        if not isinstance(state_dict, dict):
            raise DiscriminatorCorruptedWeightsError(
                f"Checkpoint '{checkpoint_path}' did not contain a valid PyTorch state dictionary.",
                {"checkpoint_path": checkpoint_path, "type": type(state_dict).__name__}
            )

        # 5. Architecture validation
        input_dim = expected_metadata.input_dim if expected_metadata else 512
        hidden_dim = expected_metadata.hidden_dim if expected_metadata else 512

        # Reference DGIF architecture parameter keys: hidden and mlp
        expected_keys = {"hidden.weight", "hidden.bias", "mlp.weight", "mlp.bias"}

        if not expected_keys.issubset(set(state_dict.keys())):
            raise DiscriminatorArchitectureMismatchError(
                f"Checkpoint '{checkpoint_path}' is missing expected discriminator layer weights. "
                f"Expected keys: {sorted(list(expected_keys))}, found keys: {sorted(list(state_dict.keys()))}",
                {"found_keys": list(state_dict.keys()), "expected_keys": list(expected_keys)}
            )

        # Check weight tensor shapes
        hidden_weight = state_dict["hidden.weight"]
        if hidden_weight.shape != (hidden_dim, input_dim):
            raise DiscriminatorArchitectureMismatchError(
                f"Architecture mismatch in hidden.weight: expected shape ({hidden_dim}, {input_dim}), "
                f"found {tuple(hidden_weight.shape)}.",
                {"expected_shape": (hidden_dim, input_dim), "actual_shape": tuple(hidden_weight.shape)}
            )

        hidden_bias = state_dict["hidden.bias"]
        if hidden_bias.shape != (hidden_dim,):
            raise DiscriminatorArchitectureMismatchError(
                f"Architecture mismatch in hidden.bias: expected shape ({hidden_dim},), "
                f"found {tuple(hidden_bias.shape)}.",
                {"expected_shape": (hidden_dim,), "actual_shape": tuple(hidden_bias.shape)}
            )

        mlp_weight = state_dict["mlp.weight"]
        output_dim = mlp_weight.shape[0]
        if mlp_weight.shape not in ((1, hidden_dim), (2, hidden_dim)):
            raise DiscriminatorArchitectureMismatchError(
                f"Architecture mismatch in mlp.weight: expected shape (1 or 2, {hidden_dim}), "
                f"found {tuple(mlp_weight.shape)}.",
                {"expected_shape": f"(1 or 2, {hidden_dim})", "actual_shape": tuple(mlp_weight.shape)}
            )

        mlp_bias = state_dict["mlp.bias"]
        if mlp_bias.shape != (output_dim,):
            raise DiscriminatorArchitectureMismatchError(
                f"Architecture mismatch in mlp.bias: expected shape ({output_dim},), "
                f"found {tuple(mlp_bias.shape)}.",
                {"expected_shape": (output_dim,), "actual_shape": tuple(mlp_bias.shape)}
            )

        # 6. Instantiate model and load verified weights strictly
        final_metadata = expected_metadata or DiscriminatorCheckpointMetadata(
            property_name=getattr(cls, "CANONICAL_PROPERTY", "thermostability"),  # type: ignore
            checkpoint_path=checkpoint_path,
            input_dim=input_dim,
            hidden_dim=hidden_dim,
            file_size_bytes=file_size,
            is_mock=False,
        )

        import inspect
        init_kwargs = {"metadata": final_metadata, "input_dim": input_dim, "hidden_dim": hidden_dim}
        if "output_dim" in inspect.signature(cls.__init__).parameters:
            init_kwargs["output_dim"] = output_dim
        model = cls(**init_kwargs)
        model.load_state_dict(state_dict, strict=True)
        model.to(device)
        model.eval()

        # Freeze all parameters: discriminators remain frozen during guidance
        for param in model.parameters():
            param.requires_grad = False

        return model
