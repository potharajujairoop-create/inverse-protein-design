"""Wrapper integrating ProteinMPNN into the common inverse-folding adapter interface."""
from typing import Optional, List, Any, Callable
import torch

from input_processing.models import ProcessedStructureResult
from backend.schemas.candidate import CandidateRecord
from sequence_generation.common.base_adapter import BaseInverseFoldingAdapter
from sequence_generation.common.capabilities import ModelCapabilities
from sequence_generation.common.exceptions import (
    ModelCompatibilityError,
    ModelLoadingError,
    DeviceNotAvailableError,
    CandidateGenerationError,
)
from sequence_generation.proteinmpnn.config import ProteinMPNNConfig
from sequence_generation.proteinmpnn.adapter import ProteinMPNNAdapter


class ProteinMPNNWrapper(BaseInverseFoldingAdapter):
    """
    Lightweight wrapper conforming ProteinMPNN to the BaseInverseFoldingAdapter interface.
    
    Provides lazy model loading, strict N, CA, C, O backbone compatibility validation,
    translation of unified candidate counts to ProteinMPNN's num_sequences, and
    preservation of native NLL loss scores.
    """

    def __init__(
        self,
        config: Optional[ProteinMPNNConfig] = None,
        device: str = "cpu",
        adapter_factory: Optional[Callable[[ProteinMPNNConfig], ProteinMPNNAdapter]] = None,
    ):
        self.config = config or ProteinMPNNConfig()
        self.device = device
        self.config.device = device
        if not self.config.use_mock and self.config.checkpoint_path is None:
            from sequence_generation.common.checkpoint_resolution import resolve_checkpoint_path
            self.config.checkpoint_path = resolve_checkpoint_path("proteinmpnn", None)
        self._adapter_factory = adapter_factory or (lambda cfg: ProteinMPNNAdapter(config=cfg))
        self._adapter: Optional[ProteinMPNNAdapter] = None

    @property
    def model_name(self) -> str:
        return "proteinmpnn"

    @property
    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            model_name="proteinmpnn",
            supports_fixed_positions=True,
            supports_temperature=True,
            supports_random_seed=True,
            supports_greedy_generation=True,
            supports_scoring=False,
            supports_batch_generation=True,
            supports_cpu=True,
            supports_cuda=False,
            required_backbone_atoms=["N", "CA", "C", "O"],
            coordinate_format="[L, 4, 3]",
            native_score_names=["nll_score", "sequence_recovery"],
        )

    def is_loaded(self) -> bool:
        return self._adapter is not None

    def load_model(self, device: Optional[str] = None) -> None:
        target_device = (device or self.device).lower().strip()
        if target_device.startswith("cuda"):
            if not torch.cuda.is_available():
                raise DeviceNotAvailableError(
                    f"CUDA device requested ('{target_device}') but CUDA is not available. "
                    "Silent fallback to CPU is strictly prohibited.",
                    {"requested_device": target_device}
                )

        self.device = target_device
        self.config.device = target_device

        if not self.config.use_mock:
            from sequence_generation.common.checkpoint_resolution import resolve_checkpoint_path
            self.config.checkpoint_path = resolve_checkpoint_path("proteinmpnn", self.config.checkpoint_path)

        try:
            self._adapter = self._adapter_factory(self.config)
        except Exception as e:
            if isinstance(e, (ModelLoadingError, DeviceNotAvailableError)):
                raise
            raise ModelLoadingError(
                f"Failed to load ProteinMPNN model: {e}",
                {"device": target_device, "checkpoint_path": self.config.checkpoint_path}
            ) from e

    def is_compatible(self, structure: ProcessedStructureResult) -> bool:
        if hasattr(structure, "proteinmpnn_compatible"):
            return bool(structure.proteinmpnn_compatible)
        coords = structure.backbone_coordinates
        for atom in ("N", "CA", "C", "O"):
            atom_list = coords.get(atom, [])
            if len(atom_list) != structure.sequence_length or any(c is None for c in atom_list):
                return False
        return True

    def generate_candidates(
        self,
        structure: ProcessedStructureResult,
        num_candidates: int = 10,
        temperature: float = 1.0,
        random_seed: Optional[int] = 42,
        fixed_positions: Optional[List[int]] = None,
        **model_options: Any,
    ) -> List[CandidateRecord]:
        if not self.is_compatible(structure):
            raise ModelCompatibilityError(
                f"Protein structure '{structure.structure_id}' (chain {structure.selected_chain}) "
                "is incompatible with ProteinMPNN. Requires complete, valid N, CA, C, O coordinates.",
                {"structure_id": structure.structure_id, "model": self.model_name}
            )

        if not self.is_loaded():
            self.load_model()

        # Parameter mapping (num_candidates -> num_sequences)
        self.config.num_sequences = num_candidates
        self.config.temperature = temperature
        self.config.random_seed = random_seed

        if "sampling_strategy" in model_options:
            self.config.sampling_strategy = model_options["sampling_strategy"]
        if "ca_only" in model_options:
            self.config.ca_only = model_options["ca_only"]
        if "backbone_noise" in model_options:
            self.config.backbone_noise = model_options["backbone_noise"]

        try:
            assert self._adapter is not None
            return self._adapter.generate_candidates(
                structure_result=structure,
                fixed_positions=fixed_positions,
            )
        except Exception as e:
            if isinstance(e, ModelCompatibilityError):
                raise
            raise CandidateGenerationError(
                f"ProteinMPNN candidate generation failed: {e}",
                {"structure_id": structure.structure_id, "num_candidates": num_candidates}
            ) from e
