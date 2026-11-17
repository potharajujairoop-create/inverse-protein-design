"""Isolated synthetic mock property predictors for unit testing and offline development.

IMPORTANT:
These predictors generate purely synthetic mock values. They are strictly quarantined
for test suites and MUST NOT be used for production property predictions or registered
in public API routes. Every result sets is_mock=True and carries explicit mock attribution.
"""

from datetime import datetime, timezone
from typing import Optional, Set
import hashlib

from backend.schemas.property import (
    PropertyScoreResult,
    PredictionType,
    MethodCategory,
)
from property_prediction.base import BasePropertyPredictor, PredictorExecutionError


class MockThermostabilityPredictor(BasePropertyPredictor):
    """
    Synthetic mock thermostability predictor for test doubles and pipeline verification.

    Generates deterministic synthetic melting temperatures (Tm in °C) without executing ML inference.
    """

    def __init__(
        self,
        predictor_name: str = "mock_thermostability_predictor",
        predictor_version: str = "0.1.0-mock",
        should_fail: bool = False,
        should_skip: bool = False,
        fail_on_sequences: Optional[Set[str]] = None,
        skip_on_sequences: Optional[Set[str]] = None,
        constant_score: Optional[float] = None,
    ):
        self._name = predictor_name
        self._version = predictor_version
        self.should_fail = should_fail
        self.should_skip = should_skip
        self.fail_on_sequences = set(fail_on_sequences or [])
        self.skip_on_sequences = set(skip_on_sequences or [])
        self.constant_score = constant_score

    @property
    def predictor_name(self) -> str:
        return self._name

    @property
    def predictor_version(self) -> str:
        return self._version

    @property
    def prediction_type(self) -> PredictionType:
        return "thermostability"

    @property
    def method_category(self) -> MethodCategory:
        return "computational_heuristic"

    @property
    def score_interpretation(self) -> str:
        return "Synthetic mock melting temperature Tm in °C (test double only; not scientifically valid)"

    @property
    def higher_is_better(self) -> Optional[bool]:
        return True

    @property
    def units(self) -> Optional[str]:
        return "°C"

    @property
    def is_mock(self) -> bool:
        return True

    def _predict_single(self, sequence: str) -> PropertyScoreResult:
        now_iso = datetime.now(timezone.utc).isoformat()

        if self.should_fail or sequence in self.fail_on_sequences:
            raise PredictorExecutionError("Simulated mock thermostability prediction failure.")

        if self.should_skip or sequence in self.skip_on_sequences:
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
                status="skipped",
                skip_reason="Candidate skipped by mock thermostability predictor filter.",
                is_mock=True,
                is_computational=True,
                is_experimental=False,
                predicted_at=now_iso,
            )

        if self.constant_score is not None:
            raw_score = float(self.constant_score)
        else:
            # Deterministic synthetic Tm between 45.0°C and 75.0°C based on sequence length and hash
            h_val = int(hashlib.md5(sequence.encode("utf-8")).hexdigest()[:6], 16)
            raw_score = round(45.0 + ((len(sequence) * 5 + h_val) % 300) / 10.0, 2)

        return PropertyScoreResult(
            predictor_name=self.predictor_name,
            predictor_version=self.predictor_version,
            prediction_type=self.prediction_type,
            raw_score=raw_score,
            normalized_score=None,
            units=self.units,
            score_interpretation=self.score_interpretation,
            higher_is_better=self.higher_is_better,
            method_category=self.method_category,
            status="predicted",
            error_message=None,
            skip_reason=None,
            is_mock=True,
            is_computational=True,
            is_experimental=False,
            predicted_at=now_iso,
        )


class MockSolubilityPredictor(BasePropertyPredictor):
    """
    Synthetic mock solubility predictor for test doubles and pipeline verification.

    Generates deterministic synthetic aqueous solubility propensities [0.0 - 1.0] without ML inference.
    """

    def __init__(
        self,
        predictor_name: str = "mock_solubility_predictor",
        predictor_version: str = "0.1.0-mock",
        should_fail: bool = False,
        should_skip: bool = False,
        fail_on_sequences: Optional[Set[str]] = None,
        skip_on_sequences: Optional[Set[str]] = None,
        constant_score: Optional[float] = None,
    ):
        self._name = predictor_name
        self._version = predictor_version
        self.should_fail = should_fail
        self.should_skip = should_skip
        self.fail_on_sequences = set(fail_on_sequences or [])
        self.skip_on_sequences = set(skip_on_sequences or [])
        self.constant_score = constant_score

    @property
    def predictor_name(self) -> str:
        return self._name

    @property
    def predictor_version(self) -> str:
        return self._version

    @property
    def prediction_type(self) -> PredictionType:
        return "solubility"

    @property
    def method_category(self) -> MethodCategory:
        return "computational_heuristic"

    @property
    def score_interpretation(self) -> str:
        return "Synthetic mock aqueous solubility propensity [0.0 - 1.0] (test double only; not scientifically valid)"

    @property
    def higher_is_better(self) -> Optional[bool]:
        return True

    @property
    def units(self) -> Optional[str]:
        return "dimensionless"

    @property
    def is_mock(self) -> bool:
        return True

    def _predict_single(self, sequence: str) -> PropertyScoreResult:
        now_iso = datetime.now(timezone.utc).isoformat()

        if self.should_fail or sequence in self.fail_on_sequences:
            raise PredictorExecutionError("Simulated mock solubility prediction failure.")

        if self.should_skip or sequence in self.skip_on_sequences:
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
                status="skipped",
                skip_reason="Candidate skipped by mock solubility predictor filter.",
                is_mock=True,
                is_computational=True,
                is_experimental=False,
                predicted_at=now_iso,
            )

        if self.constant_score is not None:
            raw_score = float(self.constant_score)
        else:
            # Deterministic synthetic solubility index between 0.300 and 0.850 based on sequence length and hash
            h_val = int(hashlib.md5(sequence.encode("utf-8")).hexdigest()[:6], 16)
            raw_score = round(0.300 + ((len(sequence) * 7 + h_val) % 550) / 1000.0, 3)

        return PropertyScoreResult(
            predictor_name=self.predictor_name,
            predictor_version=self.predictor_version,
            prediction_type=self.prediction_type,
            raw_score=raw_score,
            normalized_score=None,
            units=self.units,
            score_interpretation=self.score_interpretation,
            higher_is_better=self.higher_is_better,
            method_category=self.method_category,
            status="predicted",
            error_message=None,
            skip_reason=None,
            is_mock=True,
            is_computational=True,
            is_experimental=False,
            predicted_at=now_iso,
        )
