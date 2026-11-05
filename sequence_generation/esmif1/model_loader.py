"""Model loader managing checkpoint verification, device allocation, and model instantiation for ESM-IF1."""

import os
import random
import torch
import torch.nn as nn
from typing import Optional, Any, Tuple, Callable

from sequence_generation.esmif1.config import ESMIF1Config
from sequence_generation.esmif1.exceptions import (
    CheckpointNotFoundError,
    ModelLoadingError,
)
from sequence_generation.esmif1.models import (
    CANONICAL_AMINO_ACIDS,
    MockESMAlphabet,
    ESMIF1ModelBundle,
)


class MockESMIF1Model(nn.Module):
    """
    Test double reproducing the official ESM-IF1 sampling and scoring interface
    for offline testing and unit validation without downloading the 1.7 GB weights.
    """

    def __init__(self, config: ESMIF1Config):
        super().__init__()
        self.config = config
        self.is_mock = True
        self.eval()

    def sample(
        self,
        coords: Any,
        partial_seq: Optional[Any] = None,
        temperature: float = 1.0,
        confidence: Optional[Any] = None,
    ) -> str:
        """
        Samples an amino acid sequence conditioned on coords shape [L, 3, 3].
        Matches the official public signature: sample(coords, partial_seq=None, temperature=1.0, confidence=None).
        Accepts NumPy ndarray, list, or PyTorch tensor.
        """
        if hasattr(coords, "shape"):
            L = int(coords.shape[0])
        else:
            L = len(coords)
        res = [random.choice(CANONICAL_AMINO_ACIDS) for _ in range(L)]
        return "".join(res)

    def score_sequence(
        self,
        coords: Any,
        sequence: str
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        Mock per-residue log probabilities matching the official scoring output.
        """
        L = len(sequence)
        log_probs = torch.full((L,), -1.5, dtype=torch.float32)
        target_padding_mask = torch.zeros((L,), dtype=torch.bool)
        return log_probs, target_padding_mask


class ESMIF1ModelLoader:
    """Manages ESM-IF1 model instantiation, checkpoint verification, and strict device mapping."""

    @classmethod
    def validate_device(cls, device_str: str) -> torch.device:
        """
        Validates target compute device without silent fallback.

        Args:
            device_str: 'cpu' or 'cuda'.

        Returns:
            torch.device instance.

        Raises:
            ModelLoadingError: If CUDA is requested but not available.
        """
        device_lower = device_str.lower().strip()
        if device_lower.startswith("cuda"):
            if not torch.cuda.is_available():
                raise ModelLoadingError(
                    f"CUDA device requested ('{device_str}') but CUDA is not available in the current environment. "
                    "Silent fallback to CPU is strictly prohibited."
                )
            return torch.device(device_str)
        elif device_lower == "cpu":
            return torch.device("cpu")
        else:
            raise ModelLoadingError(f"Unsupported device '{device_str}'. Must be 'cpu' or 'cuda'.")

    @classmethod
    def load_model(
        cls,
        config: Optional[ESMIF1Config] = None,
        loader_fn: Optional[Callable[[str], Tuple[Any, Any]]] = None,
    ) -> ESMIF1ModelBundle:
        """
        Loads the ESM-IF1 model and official alphabet according to the provided configuration.

        Args:
            config: ESMIF1Config settings. If None, default configuration is used.
            loader_fn: Optional official loader function (e.g. esm.pretrained.load_model_and_alphabet_local)
                       injected for testing or custom dispatch.

        Returns:
            ESMIF1ModelBundle holding model and official alphabet.

        Raises:
            CheckpointNotFoundError: If checkpoint path is missing or does not exist on disk.
            ModelLoadingError: If device is unavailable or checkpoint cannot be loaded.
        """
        cfg = config or ESMIF1Config()
        device = cls.validate_device(cfg.device)

        if cfg.use_mock:
            model = MockESMIF1Model(cfg)
            alphabet = MockESMAlphabet()
            model.to(device)
            return ESMIF1ModelBundle(model=model, alphabet=alphabet, is_mock=True)

        # Real checkpoint loading path
        if not cfg.checkpoint_path:
            raise CheckpointNotFoundError(
                "No checkpoint path was provided in ESMIF1Config and use_mock=False. "
                "Specify a valid checkpoint_path to load the pretrained model."
            )

        if not os.path.exists(cfg.checkpoint_path):
            raise CheckpointNotFoundError(
                f"ESM-IF1 checkpoint file not found at: '{cfg.checkpoint_path}'."
            )

        # Lazy official loader call
        if loader_fn is None:
            try:
                import esm.pretrained
                loader_fn = esm.pretrained.load_model_and_alphabet_local
            except ImportError as e:
                raise ModelLoadingError(
                    "The official Facebook Research ESM package ('fair-esm' / 'esm') is not installed in the environment. "
                    "Install 'fair-esm' to enable pretrained checkpoint loading."
                ) from e

        try:
            # Enable safe unpickling of argparse.Namespace on PyTorch 2.6+
            import argparse
            if hasattr(torch.serialization, "add_safe_globals"):
                torch.serialization.add_safe_globals([argparse.Namespace])

            model, alphabet = loader_fn(cfg.checkpoint_path)
            if hasattr(model, "eval") and callable(model.eval):
                model.eval()
            if hasattr(model, "to") and callable(model.to):
                model.to(device)
            return ESMIF1ModelBundle(model=model, alphabet=alphabet, is_mock=False)

        except Exception as e:
            if isinstance(e, (CheckpointNotFoundError, ModelLoadingError)):
                raise
            raise ModelLoadingError(f"Failed to load ESM-IF1 checkpoint from '{cfg.checkpoint_path}': {e}") from e
