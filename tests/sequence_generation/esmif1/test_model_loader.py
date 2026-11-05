"""Unit tests for ESMIF1ModelLoader verifying device validation and checkpoint requirements."""

import os
import pytest
import torch

from sequence_generation.esmif1.config import ESMIF1Config
from sequence_generation.esmif1.model_loader import ESMIF1ModelLoader, MockESMIF1Model
from sequence_generation.esmif1.models import ESMIF1ModelBundle, MockESMAlphabet
from sequence_generation.esmif1.exceptions import (
    CheckpointNotFoundError,
    ModelLoadingError,
)


def test_mock_model_loading():
    """Verify mock model loads successfully when use_mock=True and returns model bundle with alphabet."""
    cfg = ESMIF1Config(use_mock=True, device="cpu")
    bundle = ESMIF1ModelLoader.load_model(cfg)
    assert isinstance(bundle, ESMIF1ModelBundle)
    assert isinstance(bundle.model, MockESMIF1Model)
    assert bundle.is_mock is True
    assert bundle.alphabet is not None
    assert len(bundle.alphabet) == 33

    # Support tuple unpacking
    model, alphabet = bundle
    assert model is bundle.model
    assert alphabet is bundle.alphabet


def test_missing_checkpoint_path_raises_when_not_mock():
    """Verify CheckpointNotFoundError if checkpoint_path is None and use_mock=False."""
    cfg = ESMIF1Config(use_mock=False, checkpoint_path=None)
    with pytest.raises(CheckpointNotFoundError, match="No checkpoint path was provided"):
        ESMIF1ModelLoader.load_model(cfg)


def test_nonexistent_checkpoint_file_raises():
    """Verify CheckpointNotFoundError if checkpoint file path does not exist on disk."""
    cfg = ESMIF1Config(use_mock=False, checkpoint_path="nonexistent/path/esm_if1.pt")
    with pytest.raises(CheckpointNotFoundError, match="checkpoint file not found"):
        ESMIF1ModelLoader.load_model(cfg)


def test_validate_device_cpu():
    """Verify CPU device validation returns torch.device('cpu')."""
    dev = ESMIF1ModelLoader.validate_device("cpu")
    assert dev == torch.device("cpu")


def test_validate_device_cuda_raises_if_unavailable(monkeypatch):
    """Verify CUDA request raises ModelLoadingError without silent fallback when CUDA is unavailable."""
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    with pytest.raises(ModelLoadingError, match="Silent fallback to CPU is strictly prohibited"):
        ESMIF1ModelLoader.validate_device("cuda")


def test_validate_device_unsupported():
    """Verify unsupported device names raise ModelLoadingError."""
    with pytest.raises(ModelLoadingError, match="Unsupported device"):
        ESMIF1ModelLoader.validate_device("mps")


def test_lazy_official_loader_integration_with_fake_loader(tmp_path):
    """
    Verify that ESMIF1ModelLoader correctly routes to the official loader callable,
    passes the exact checkpoint path, places the model in eval mode, and retains the alphabet.
    """
    ckpt_file = tmp_path / "esm_if1_mock.pt"
    ckpt_file.write_text("synthetic checkpoint content")

    calls = []

    class FakeOfficialModel:
        def __init__(self):
            self.eval_called = False
            self.device = None

        def eval(self):
            self.eval_called = True
            return self

        def to(self, device):
            self.device = device
            return self

    class FakeOfficialAlphabet:
        def __init__(self):
            self.name = "official_esm_alphabet"

    fake_model = FakeOfficialModel()
    fake_alphabet = FakeOfficialAlphabet()

    def fake_official_loader(path_str):
        calls.append(path_str)
        return fake_model, fake_alphabet

    cfg = ESMIF1Config(
        use_mock=False,
        checkpoint_path=str(ckpt_file),
        device="cpu",
    )

    bundle = ESMIF1ModelLoader.load_model(cfg, loader_fn=fake_official_loader)

    assert len(calls) == 1
    assert calls[0] == str(ckpt_file)
    assert bundle.model is fake_model
    assert bundle.alphabet is fake_alphabet
    assert fake_model.eval_called is True
    assert fake_model.device == torch.device("cpu")
    assert bundle.is_mock is False


def test_missing_esm_dependency_raises_informative_error(tmp_path, monkeypatch):
    """Verify that attempting to load a real checkpoint without fair-esm raises ModelLoadingError."""
    ckpt_file = tmp_path / "esm_if1_mock.pt"
    ckpt_file.write_text("synthetic checkpoint content")

    cfg = ESMIF1Config(
        use_mock=False,
        checkpoint_path=str(ckpt_file),
        device="cpu",
    )

    # Ensure import esm fails
    import sys
    monkeypatch.setitem(sys.modules, "esm", None)
    monkeypatch.setitem(sys.modules, "esm.pretrained", None)

    with pytest.raises(ModelLoadingError, match="official Facebook Research ESM package"):
        ESMIF1ModelLoader.load_model(cfg)
