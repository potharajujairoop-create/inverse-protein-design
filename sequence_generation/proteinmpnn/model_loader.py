"""Model loader managing checkpoint verification and instantiation for ProteinMPNN."""

import os
from typing import Any
import torch

from sequence_generation.proteinmpnn.config import ProteinMPNNConfig
from sequence_generation.proteinmpnn.model import ProteinMPNN
from sequence_generation.proteinmpnn.exceptions import (
    CheckpointNotFoundError,
    ModelLoadingError,
)


class MockProteinMPNNModel:
    """Mock model placeholder for offline testing without checkpoint downloads."""

    def __init__(self):
        self.is_mock = True
        self.name = "MockProteinMPNN"


class ProteinMPNNModelLoader:
    """Manages model checkpoint resolution, strict state-dict loading, and CPU/GPU device placement."""

    @staticmethod
    def load_model(config: ProteinMPNNConfig) -> Any:
        """
        Loads the ProteinMPNN model according to configuration.

        Args:
            config: ProteinMPNNConfig specifying checkpoint path, device, and hyperparameters.

        Returns:
            Instantiated ProteinMPNN model object in eval() mode, or MockProteinMPNNModel if use_mock=True.

        Raises:
            CheckpointNotFoundError: If checkpoint path is unspecified or does not exist.
            ModelLoadingError: If checkpoint structure is invalid or state-dict loading fails.
        """
        if config.use_mock:
            return MockProteinMPNNModel()

        if not config.checkpoint_path:
            raise CheckpointNotFoundError(
                "No ProteinMPNN checkpoint path provided. "
                "To test without checkpoints, set use_mock=True in ProteinMPNNConfig.",
                {"checkpoint_path": None}
            )

        if not os.path.exists(config.checkpoint_path):
            raise CheckpointNotFoundError(
                f"ProteinMPNN checkpoint file does not exist at '{config.checkpoint_path}'.",
                {"checkpoint_path": config.checkpoint_path}
            )

        try:
            device = torch.device(config.device if (torch.cuda.is_available() and config.device == "cuda") else "cpu")
            checkpoint = torch.load(config.checkpoint_path, map_location=device)

            if not isinstance(checkpoint, dict) or "model_state_dict" not in checkpoint:
                raise ModelLoadingError(
                    "Invalid ProteinMPNN checkpoint format: missing 'model_state_dict' key in checkpoint dict.",
                    {"checkpoint_path": config.checkpoint_path}
                )

            k_neighbors = checkpoint.get("num_edges", config.k_neighbors)

            model = ProteinMPNN(
                num_letters=21,
                node_features=config.hidden_dim,
                edge_features=config.hidden_dim,
                hidden_dim=config.hidden_dim,
                num_encoder_layers=config.num_encoder_layers,
                num_decoder_layers=config.num_decoder_layers,
                k_neighbors=k_neighbors,
                augment_eps=config.backbone_noise,
                ca_only=config.ca_only,
            )

            model.load_state_dict(checkpoint["model_state_dict"], strict=True)
            model.to(device)
            model.eval()
            return model

        except (CheckpointNotFoundError, ModelLoadingError):
            raise
        except Exception as e:
            raise ModelLoadingError(
                f"Failed to load ProteinMPNN model weights from '{config.checkpoint_path}': {str(e)}",
                {"checkpoint_path": config.checkpoint_path, "error": str(e)}
            )
