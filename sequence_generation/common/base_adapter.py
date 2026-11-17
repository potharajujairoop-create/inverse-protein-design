"""Abstract base adapter contract for all inverse-folding models."""
from abc import ABC, abstractmethod
from typing import List, Optional, Any, Dict

from input_processing.models import ProcessedStructureResult
from backend.schemas.candidate import CandidateRecord
from sequence_generation.common.capabilities import ModelCapabilities
from sequence_generation.common.adapter_types import ScoringResult
from sequence_generation.common.exceptions import UnsupportedCapabilityError


class BaseInverseFoldingAdapter(ABC):
    """
    Abstract contract defining standardized interaction for all inverse-folding adapters.
    
    Subclasses wrap specific models (ProteinSolver, ProteinMPNN, ESM-IF1), translating
    standardized request parameters into underlying model calls while preserving
    model-specific architectures, native score formats, and provenance tracking.
    """

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Returns the canonical model identifier (e.g. 'proteinsolver', 'proteinmpnn', 'esmif1')."""
        pass

    @property
    @abstractmethod
    def capabilities(self) -> ModelCapabilities:
        """Returns the declared capabilities and operational constraints of this adapter."""
        pass

    @abstractmethod
    def is_loaded(self) -> bool:
        """Returns True if the underlying model weights and checkpoint are resident in memory."""
        pass

    @abstractmethod
    def load_model(self, device: Optional[str] = None) -> None:
        """
        Loads the underlying neural network weights and instantiates the adapter engine.
        
        Args:
            device: Target compute device ('cpu' or 'cuda'). If None, uses default device.
            
        Raises:
            DeviceNotAvailableError: If a requested device is unavailable.
            ModelLoadingError: If weights or checkpoint cannot be deserialized.
        """
        pass

    @abstractmethod
    def is_compatible(self, structure: ProcessedStructureResult) -> bool:
        """
        Evaluates whether a target protein structure satisfies this model's input requirements.
        
        Args:
            structure: Phase 2 validated protein structure.
            
        Returns:
            True if compatible, False otherwise.
        """
        pass

    @abstractmethod
    def generate_candidates(
        self,
        structure: ProcessedStructureResult,
        num_candidates: int = 10,
        temperature: float = 1.0,
        random_seed: Optional[int] = 42,
        fixed_positions: Optional[List[int]] = None,
        **model_options: Any,
    ) -> List[CandidateRecord]:
        """
        Generates candidate amino acid sequences conditioned on target 3D backbone coordinates.
        
        Args:
            structure: Phase 2 validated protein structure.
            num_candidates: Number of sequences to sample.
            temperature: Softmax sampling temperature (> 0.0).
            random_seed: Random seed for reproducible generation.
            fixed_positions: Optional 0-indexed residue positions to preserve.
            **model_options: Additional model-specific options.
            
        Returns:
            List of CandidateRecord instances conforming to the unified schema.
            
        Raises:
            ModelCompatibilityError: If structure is incompatible with this model.
            UnsupportedParameterError: If requested option is not supported.
            CandidateGenerationError: If inference fails during sampling.
        """
        pass

    def score_sequence(
        self,
        structure: ProcessedStructureResult,
        sequence: str,
    ) -> ScoringResult:
        """
        Evaluates conditional compatibility of a sequence against the backbone.
        
        Default implementation raises UnsupportedCapabilityError if model does
        not support standalone scoring.
        """
        if not self.capabilities.supports_scoring:
            raise UnsupportedCapabilityError(
                f"Model '{self.model_name}' does not support standalone sequence scoring.",
                {"model_name": self.model_name}
            )
        raise NotImplementedError("Subclass must implement score_sequence if supports_scoring is True.")
