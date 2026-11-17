"""Wrapper integrating ESM-IF1 into the common inverse-folding adapter interface."""
from typing import Optional, List, Any, Callable
import torch

from input_processing.models import ProcessedStructureResult
from backend.schemas.candidate import CandidateRecord
from sequence_generation.common.base_adapter import BaseInverseFoldingAdapter
from sequence_generation.common.capabilities import ModelCapabilities
from sequence_generation.common.adapter_types import ScoringResult
from sequence_generation.common.exceptions import (
    ModelCompatibilityError,
    UnsupportedParameterError,
    ModelLoadingError,
    DeviceNotAvailableError,
    CandidateGenerationError,
)
from sequence_generation.esmif1.config import ESMIF1Config
from sequence_generation.esmif1.adapter import ESMIF1Adapter


class ESMIF1Wrapper(BaseInverseFoldingAdapter):
    """
    Lightweight wrapper conforming ESM-IF1 to the BaseInverseFoldingAdapter interface.
    
    Provides strictly deferred (lazy) model loading to protect host RAM from unnecessary
    1.7 GB weight deserialization, N, CA, C coordinate compatibility checking,
    translation of unified candidate counts, rejection of unsupported fixed-position
    constraints, and exposure of official sequence scoring.
    """

    def __init__(
        self,
        config: Optional[ESMIF1Config] = None,
        device: str = "cpu",
        adapter_factory: Optional[Callable[[ESMIF1Config], ESMIF1Adapter]] = None,
    ):
        self.config = config or ESMIF1Config()
        self.device = device
        self.config.device = device
        if not self.config.use_mock and self.config.checkpoint_path is None:
            from sequence_generation.common.checkpoint_resolution import resolve_checkpoint_path
            self.config.checkpoint_path = resolve_checkpoint_path("esmif1", None)
        self._adapter_factory = adapter_factory or (lambda cfg: ESMIF1Adapter(config=cfg))
        self._adapter: Optional[ESMIF1Adapter] = None

    @property
    def model_name(self) -> str:
        return "esmif1"

    @property
    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            model_name="esmif1",
            supports_fixed_positions=False,
            supports_temperature=True,
            supports_random_seed=True,
            supports_greedy_generation=False,
            supports_scoring=True,
            supports_batch_generation=True,
            supports_cpu=True,
            supports_cuda=False,
            required_backbone_atoms=["N", "CA", "C"],
            coordinate_format="[L, 3, 3]",
            native_score_names=["ll_fullseq", "ll_withcoord", "perplexity"],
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
            self.config.checkpoint_path = resolve_checkpoint_path("esmif1", self.config.checkpoint_path)

        try:
            self._adapter = self._adapter_factory(self.config)
        except Exception as e:
            if isinstance(e, (ModelLoadingError, DeviceNotAvailableError)):
                raise
            raise ModelLoadingError(
                f"Failed to load ESM-IF1 model: {e}",
                {"device": target_device, "checkpoint_path": self.config.checkpoint_path}
            ) from e

    def is_compatible(self, structure: ProcessedStructureResult) -> bool:
        if hasattr(structure, "esmif1_compatible"):
            return bool(structure.esmif1_compatible)
        coords = structure.backbone_coordinates
        for atom in ("N", "CA", "C"):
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
                "is incompatible with ESM-IF1. Requires valid N, CA, C coordinates.",
                {"structure_id": structure.structure_id, "model": self.model_name}
            )

        # Explicit rejection of unsupported parameter
        if fixed_positions is not None and len(fixed_positions) > 0:
            raise UnsupportedParameterError(
                "ESM-IF1 does not support fixed-position constraints via the current adapter interface.",
                {"unsupported_parameter": "fixed_positions", "provided_value": fixed_positions}
            )

        if not self.is_loaded():
            self.load_model()

        # Parameter mapping (num_candidates -> num_sequences)
        self.config.num_sequences = num_candidates
        self.config.temperature = temperature
        self.config.random_seed = random_seed

        if "enable_span_masking" in model_options:
            self.config.enable_span_masking = model_options["enable_span_masking"]
        if "score_mode" in model_options:
            self.config.score_mode = model_options["score_mode"]

        try:
            assert self._adapter is not None
            return self._adapter.generate_candidates(structure_result=structure)
        except Exception as e:
            if isinstance(e, (ModelCompatibilityError, UnsupportedParameterError)):
                raise
            raise CandidateGenerationError(
                f"ESM-IF1 candidate generation failed: {e}",
                {"structure_id": structure.structure_id, "num_candidates": num_candidates}
            ) from e

    def score_sequence(
        self,
        structure: ProcessedStructureResult,
        sequence: str,
    ) -> ScoringResult:
        if not self.is_compatible(structure):
            raise ModelCompatibilityError(
                f"Protein structure '{structure.structure_id}' (chain {structure.selected_chain}) "
                "is incompatible with ESM-IF1 for scoring.",
                {"structure_id": structure.structure_id, "model": self.model_name}
            )

        if not self.is_loaded():
            self.load_model()

        try:
            assert self._adapter is not None
            ll_full, ll_coord, ppl = self._adapter.score_sequence(structure, sequence)
            return ScoringResult(
                sequence=sequence,
                model_name=self.model_name,
                primary_score=ll_coord,
                scores={
                    "ll_fullseq": round(ll_full, 4),
                    "ll_withcoord": round(ll_coord, 4),
                    "perplexity": round(ppl, 4),
                },
                metadata={"score_mode": self.config.score_mode}
            )
        except Exception as e:
            if isinstance(e, ModelCompatibilityError):
                raise
            raise CandidateGenerationError(
                f"ESM-IF1 scoring failed: {e}",
                {"structure_id": structure.structure_id, "sequence": sequence}
            ) from e
