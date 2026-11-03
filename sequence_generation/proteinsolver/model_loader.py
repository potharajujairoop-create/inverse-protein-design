"""Model loader for initializing and loading ProteinSolver weights."""

import os
from typing import Optional, Any
from sequence_generation.proteinsolver.config import ProteinSolverConfig
from sequence_generation.proteinsolver.exceptions import CheckpointNotFoundError, ModelLoadingError


class ProteinSolverModelLoader:
    """Manages model checkpoint resolution and initialization for ProteinSolver."""

    @staticmethod
    def load_model(config: ProteinSolverConfig) -> Any:
        """
        Loads the ProteinSolver model based on configuration.
        
        Args:
            config: ProteinSolverConfig with checkpoint_path, device, and use_mock flag.
            
        Returns:
            Instantiated model object or MockModel placeholder.
            
        Raises:
            CheckpointNotFoundError: If checkpoint path is specified but does not exist.
            ModelLoadingError: If loading model weights fails or required packages are missing.
        """
        if config.use_mock:
            # Safe mock model for testing and development without heavy downloads
            return MockProteinSolverModel()

        if not config.checkpoint_path:
            raise CheckpointNotFoundError(
                "No ProteinSolver checkpoint path provided. "
                "To test without checkpoints, set use_mock=True in ProteinSolverConfig.",
                {"checkpoint_path": None}
            )

        if not os.path.exists(config.checkpoint_path):
            raise CheckpointNotFoundError(
                f"ProteinSolver checkpoint file does not exist at '{config.checkpoint_path}'.",
                {"checkpoint_path": config.checkpoint_path}
            )

        # In real mode: load using torch
        try:
            import torch
            device = torch.device(config.device if torch.cuda.is_available() and config.device == "cuda" else "cpu")
            checkpoint = torch.load(config.checkpoint_path, map_location=device)
            # In official ProteinSolver, checkpoint can be state_dict or complete model
            return checkpoint
        except ImportError:
            raise ModelLoadingError(
                "PyTorch ('torch') is required to load real ProteinSolver checkpoints.",
                {"package": "torch"}
            )
        except Exception as e:
            raise ModelLoadingError(
                f"Failed to load ProteinSolver model weights from '{config.checkpoint_path}': {str(e)}",
                {"checkpoint_path": config.checkpoint_path, "error": str(e)}
            )


class MockProteinSolverModel:
    """Placeholder model object used for testing and mock execution."""
    def __init__(self):
        self.is_mock = True
        self.name = "MockProteinSolverGNN"
