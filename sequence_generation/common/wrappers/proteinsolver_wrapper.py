"""Wrapper integrating ProteinSolver into the common inverse-folding adapter interface."""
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
from sequence_generation.proteinsolver.config import ProteinSolverConfig
from sequence_generation.proteinsolver.adapter import ProteinSolverAdapter


class ProteinSolverWrapper(BaseInverseFoldingAdapter):
    """
    Lightweight wrapper conforming ProteinSolver to the BaseInverseFoldingAdapter interface.
    
    Provides lazy model loading, input compatibility checking, unified parameter mapping,
    and preservation of native pseudo-perplexity scores without modifying underlying
    ProteinSolver source code.
    """

    def __init__(
        self,
        config: Optional[ProteinSolverConfig] = None,
        device: str = "cpu",
        adapter_factory: Optional[Callable[[ProteinSolverConfig], ProteinSolverAdapter]] = None,
    ):
        self.config = config or ProteinSolverConfig()
        self.device = device
        self.config.device = device
        if not self.config.use_mock and self.config.checkpoint_path is None:
            from sequence_generation.common.checkpoint_resolution import resolve_checkpoint_path
            self.config.checkpoint_path = resolve_checkpoint_path("proteinsolver", None)
        self._adapter_factory = adapter_factory or (lambda cfg: ProteinSolverAdapter(config=cfg))
        self._adapter: Optional[ProteinSolverAdapter] = None

    @property
    def model_name(self) -> str:
        return "proteinsolver"

    @property
    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            model_name="proteinsolver",
            supports_fixed_positions=True,
            supports_temperature=True,
            supports_random_seed=True,
            supports_greedy_generation=True,
            supports_scoring=False,
            supports_batch_generation=True,
            supports_cpu=True,
            supports_cuda=False,
            required_backbone_atoms=["CA"],
            coordinate_format="[L, 3]",
            native_score_names=["pseudo_perplexity", "mean_log_prob"],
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
            self.config.checkpoint_path = resolve_checkpoint_path("proteinsolver", self.config.checkpoint_path)

        try:
            self._adapter = self._adapter_factory(self.config)
        except Exception as e:
            if isinstance(e, (ModelLoadingError, DeviceNotAvailableError)):
                raise
            raise ModelLoadingError(
                f"Failed to load ProteinSolver model: {e}",
                {"device": target_device, "checkpoint_path": self.config.checkpoint_path}
            ) from e

    def is_compatible(self, structure: ProcessedStructureResult) -> bool:
        if hasattr(structure, "proteinsolver_compatible"):
            return bool(structure.proteinsolver_compatible)
        ca_coords = structure.backbone_coordinates.get("CA", [])
        return len(ca_coords) == structure.sequence_length and all(c is not None for c in ca_coords)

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
                "is incompatible with ProteinSolver. Requires continuous, valid C-alpha coordinates.",
                {"structure_id": structure.structure_id, "model": self.model_name}
            )

        if not self.is_loaded():
            self.load_model()

        # Parameter mapping
        self.config.num_candidates = num_candidates
        self.config.temperature = temperature
        self.config.random_seed = random_seed

        if "value_selection_strategy" in model_options:
            self.config.value_selection_strategy = model_options["value_selection_strategy"]
        if "random_position" in model_options:
            self.config.random_position = model_options["random_position"]
        if "cutoff_distance" in model_options:
            self.config.cutoff_distance = model_options["cutoff_distance"]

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
                f"ProteinSolver candidate generation failed: {e}",
                {"structure_id": structure.structure_id, "num_candidates": num_candidates}
            ) from e
