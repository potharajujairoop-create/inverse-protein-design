"""Unit tests for ProteinSolver model loading and checkpoint verification."""

import pytest
from sequence_generation.proteinsolver.config import ProteinSolverConfig
from sequence_generation.proteinsolver.model_loader import ProteinSolverModelLoader, MockProteinSolverModel
from sequence_generation.proteinsolver.exceptions import CheckpointNotFoundError, ModelLoadingError


def test_mock_model_loading_success():
    config = ProteinSolverConfig(use_mock=True)
    model = ProteinSolverModelLoader.load_model(config)
    assert isinstance(model, MockProteinSolverModel)
    assert model.is_mock is True


def test_missing_checkpoint_path_raises():
    config = ProteinSolverConfig(use_mock=False, checkpoint_path=None)
    with pytest.raises(CheckpointNotFoundError, match="No ProteinSolver checkpoint path provided"):
        ProteinSolverModelLoader.load_model(config)


def test_nonexistent_checkpoint_file_raises():
    config = ProteinSolverConfig(use_mock=False, checkpoint_path="nonexistent/path/weights.pt")
    with pytest.raises(CheckpointNotFoundError, match="does not exist"):
        ProteinSolverModelLoader.load_model(config)


def test_corrupted_checkpoint_file_raises(tmp_path):
    corrupted_file = tmp_path / "corrupted.pt"
    corrupted_file.write_text("not a valid pytorch binary checkpoint")

    config = ProteinSolverConfig(use_mock=False, checkpoint_path=str(corrupted_file))
    with pytest.raises(ModelLoadingError):
        ProteinSolverModelLoader.load_model(config)
