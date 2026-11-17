"""Abstract base interface and contracts for candidate property predictors.

Defines the core BasePropertyPredictor class requiring strict metadata, sequence
validation against canonical amino acids, single and batch prediction workflows,
and comprehensive error handling that produces typed PropertyScoreResult records.
"""

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import List, Set, Optional, Any
import logging

from backend.schemas.property import (
    PropertyScoreResult,
    PredictionType,
    MethodCategory,
)

logger = logging.getLogger(__name__)

CANONICAL_AMINO_ACIDS: Set[str] = set("ACDEFGHIKLMNPQRSTVWY")


class PropertyPredictionError(Exception):
    """Base exception for all property prediction errors."""
    pass


class InvalidSequenceError(PropertyPredictionError):
    """Raised when an input sequence fails validation (e.g. empty or non-canonical amino acids)."""
    pass


class PredictorExecutionError(PropertyPredictionError):
    """Raised when a predictor encounters an internal computation failure."""
    pass


class PredictorConfigurationError(PropertyPredictionError):
    """Raised when a predictor is improperly configured (e.g. missing weights or parameters)."""
    pass


class BasePropertyPredictor(ABC):
    """
    Abstract contract for standalone protein property predictors.

    Evaluates amino-acid sequences directly, independent of 3D PDB files,
    ESMFold models, or GPU acceleration.
    """

    @property
    @abstractmethod
    def predictor_name(self) -> str:
        """Unique canonical identifier for this predictor (e.g., 'mock_thermostability_predictor')."""
        pass

    @property
    @abstractmethod
    def predictor_version(self) -> str:
        """Semantic version of the predictor implementation or model weights."""
        pass

    @property
    @abstractmethod
    def prediction_type(self) -> PredictionType:
        """Target property category ('thermostability' or 'solubility')."""
        pass

    @property
    @abstractmethod
    def method_category(self) -> MethodCategory:
        """Methodology class ('computational_ml' or 'computational_heuristic')."""
        pass

    @property
    @abstractmethod
    def score_interpretation(self) -> str:
        """Human-readable explanation of score scale, meaning, and polarity."""
        pass

    @property
    @abstractmethod
    def higher_is_better(self) -> Optional[bool]:
        """True if higher score indicates better property; False if lower is better; None if unranked."""
        pass

    @property
    @abstractmethod
    def units(self) -> Optional[str]:
        """Measurement units (e.g., '°C', 'dimensionless') or None if unitless."""
        pass

    @property
    def is_mock(self) -> bool:
        """
        True if this predictor is an unvalidated synthetic test double.
        Production implementations must return False.
        """
        return False

    def validate_sequence(self, sequence: str) -> str:
        """
        Validates and normalizes an input amino-acid sequence.

        Args:
            sequence: Raw sequence string.

        Returns:
            Cleaned uppercase sequence string.

        Raises:
            InvalidSequenceError: If sequence is empty, not a string, or contains non-canonical residues.
        """
        if not isinstance(sequence, str):
            raise InvalidSequenceError(
                f"Sequence must be a string, got {type(sequence).__name__}."
            )

        cleaned = sequence.strip().upper()
        if not cleaned:
            raise InvalidSequenceError("Sequence cannot be empty or whitespace-only.")

        invalid_chars = set(cleaned) - CANONICAL_AMINO_ACIDS
        if invalid_chars:
            sorted_invalid = sorted(list(invalid_chars))
            raise InvalidSequenceError(
                f"Sequence contains non-canonical amino acid characters: {sorted_invalid}. "
                f"Only standard 20 amino acids ({sorted(list(CANONICAL_AMINO_ACIDS))[:5]}...) are permitted."
            )

        return cleaned

    @abstractmethod
    def _predict_single(self, sequence: str) -> PropertyScoreResult:
        """
        Subclass implementation hook for evaluating a single pre-validated sequence.

        Args:
            sequence: Validated, canonical uppercase amino-acid sequence.

        Returns:
            PropertyScoreResult with status='predicted' and a finite raw_score.
        """
        pass

    def predict_sequence(self, sequence: str) -> PropertyScoreResult:
        """
        Public entrypoint for evaluating a single candidate sequence.

        Validates the sequence, invokes the underlying predictor, and encapsulates
        any unexpected exceptions into a structured failed PropertyScoreResult.

        Args:
            sequence: Candidate amino-acid sequence string.

        Returns:
            PropertyScoreResult with status='predicted' on success or status='failed' on error.
        """
        now_iso = datetime.now(timezone.utc).isoformat()

        # Step 1: Sequence validation
        try:
            validated_seq = self.validate_sequence(sequence)
        except InvalidSequenceError as val_err:
            return PropertyScoreResult(
                predictor_name=self.predictor_name,
                predictor_version=self.predictor_version,
                prediction_type=self.prediction_type,
                raw_score=None,
                normalized_score=None,
                units=self.units,
                score_interpretation=self.score_interpretation,
                higher_is_better=self.higher_is_better,
                method_category=self.method_category,
                status="failed",
                error_message=str(val_err),
                is_mock=self.is_mock,
                is_computational=True,
                is_experimental=False,
                predicted_at=now_iso,
            )

        # Step 2: Prediction computation
        try:
            result = self._predict_single(validated_seq)
            return result
        except Exception as exec_err:
            logger.error(
                "Predictor '%s' failed on sequence of length %d: %s",
                self.predictor_name,
                len(validated_seq),
                str(exec_err),
                exc_info=True,
            )
            return PropertyScoreResult(
                predictor_name=self.predictor_name,
                predictor_version=self.predictor_version,
                prediction_type=self.prediction_type,
                raw_score=None,
                normalized_score=None,
                units=self.units,
                score_interpretation=self.score_interpretation,
                higher_is_better=self.higher_is_better,
                method_category=self.method_category,
                status="failed",
                error_message=f"Prediction computation failed: {str(exec_err)}",
                is_mock=self.is_mock,
                is_computational=True,
                is_experimental=False,
                predicted_at=now_iso,
            )

    def predict_batch(self, sequences: List[str]) -> List[PropertyScoreResult]:
        """
        Evaluates a batch of candidate sequences sequentially or via vectorized subclass overrides.

        Args:
            sequences: List of candidate amino-acid sequence strings.

        Returns:
            List of PropertyScoreResult objects, one per input sequence in original order.

        Raises:
            ValueError: If sequences is not a list.
        """
        if not isinstance(sequences, list):
            raise ValueError(f"sequences must be a list of strings, got {type(sequences).__name__}.")

        results: List[PropertyScoreResult] = []
        for seq in sequences:
            res = self.predict_sequence(seq)
            results.append(res)
        return results
