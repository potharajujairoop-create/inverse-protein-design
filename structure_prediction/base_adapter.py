"""Base adapter interface for structure prediction backends."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List, Tuple

from structure_prediction.exceptions import (
    InvalidPredictionRequestError,
    PredictorUnavailableError,
    UnsupportedSequenceError,
)
from structure_prediction.models import (
    StructurePredictionRequest,
    StructurePredictionResult,
    StructurePredictorCapabilities,
)


class BaseStructurePredictionAdapter(ABC):
    """
    Abstract base class for all structure prediction backends and importers.
    
    Adheres to the IPDP-2 adapter architecture, ensuring strict fault isolation,
    standardized capability reporting, and unambiguous provenance tracking.
    """

    @abstractmethod
    def get_predictor_name(self) -> str:
        """Returns the unique identifier of the predictor backend."""
        pass

    @abstractmethod
    def get_predictor_version(self) -> str:
        """Returns the version string of the predictor software or model."""
        pass

    @abstractmethod
    def get_capabilities(self) -> StructurePredictorCapabilities:
        """Returns structured capability declarations and hardware requirements."""
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """
        Evaluates whether the backend runtime, dependencies, and model checkpoints
        are loaded and available for prediction execution.
        """
        pass

    @abstractmethod
    def validate_environment(self) -> Tuple[bool, List[str]]:
        """
        Inspects environment prerequisites (GPU, RAM, packages, weights).
        
        Returns:
            Tuple of (is_valid, list_of_diagnostics_or_missing_prerequisites).
        """
        pass

    def validate_request(self, request: StructurePredictionRequest) -> None:
        """
        Validates request constraints against predictor capabilities.
        
        Raises:
            PredictorUnavailableError: If the backend is not available.
            InvalidPredictionRequestError: If predictor_name does not match.
            UnsupportedSequenceError: If sequence length exceeds maximum.
        """
        if not self.is_available():
            raise PredictorUnavailableError(
                f"Predictor '{self.get_predictor_name()}' is not available in the current environment."
            )

        if request.predictor_name != self.get_predictor_name():
            raise InvalidPredictionRequestError(
                f"Request targeted predictor '{request.predictor_name}', but adapter is '{self.get_predictor_name()}'."
            )

        capabilities = self.get_capabilities()
        if capabilities.max_sequence_length is not None:
            if len(request.input_sequence) > capabilities.max_sequence_length:
                raise UnsupportedSequenceError(
                    f"Sequence length {len(request.input_sequence)} exceeds max supported length "
                    f"{capabilities.max_sequence_length} for predictor '{self.get_predictor_name()}'."
                )

    @abstractmethod
    def predict(self, request: StructurePredictionRequest) -> StructurePredictionResult:
        """
        Executes structure prediction for the requested candidate sequence.
        
        Args:
            request: Validated StructurePredictionRequest.
            
        Returns:
            StructurePredictionResult with execution status, output path, and confidence metadata.
        """
        pass
