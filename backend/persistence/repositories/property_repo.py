"""Repository for PropertyPredictionModel queries and persistence."""

from typing import Optional, List, Dict, Any
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.persistence.models.property import PropertyPredictionModel
from backend.persistence.repositories.base import BaseRepository


class PropertyPredictionRepository(BaseRepository):
    """Encapsulates querying and persisting candidate property prediction records."""

    def get_by_id(self, property_prediction_id: str) -> Optional[PropertyPredictionModel]:
        """Retrieve prediction record by primary key."""
        return self._session.get(PropertyPredictionModel, property_prediction_id)

    def create(
        self,
        property_prediction_id: str,
        candidate_id: str,
        prediction_type: str,
        predictor_name: str,
        predictor_version: str,
        status: str,
        model_variant: Optional[str] = None,
        checkpoint_version: Optional[str] = None,
        raw_score: Optional[float] = None,
        normalized_score: Optional[float] = None,
        auxiliary_score: Optional[float] = None,
        units: Optional[str] = None,
        higher_is_better: bool = True,
        method_category: str = "computational_ml",
        score_interpretation: Optional[str] = None,
        is_mock: bool = False,
        error_message: Optional[str] = None,
        execution_metadata: Optional[Dict[str, Any]] = None,
        completed_at: Optional[Any] = None,
    ) -> PropertyPredictionModel:
        """
        Create and persist a new PropertyPredictionModel instance.
        
        Flushes session to assign persistence state without premature commit.
        """
        record = PropertyPredictionModel(
            property_prediction_id=property_prediction_id,
            candidate_id=candidate_id,
            prediction_type=prediction_type,
            predictor_name=predictor_name,
            predictor_version=predictor_version,
            status=status,
            model_variant=model_variant,
            checkpoint_version=checkpoint_version,
            raw_score=raw_score,
            normalized_score=normalized_score,
            auxiliary_score=auxiliary_score,
            units=units,
            higher_is_better=higher_is_better,
            method_category=method_category,
            score_interpretation=score_interpretation,
            is_mock=is_mock,
            error_message=error_message,
            execution_metadata=execution_metadata,
            completed_at=completed_at,
        )
        self._session.add(record)
        self._session.flush()
        return record

    def list_by_candidate(self, candidate_id: str) -> List[PropertyPredictionModel]:
        """Retrieve all property predictions associated with a candidate ordered by creation time."""
        stmt = (
            select(PropertyPredictionModel)
            .where(PropertyPredictionModel.candidate_id == candidate_id)
            .order_by(PropertyPredictionModel.created_at)
        )
        return list(self._session.scalars(stmt).all())

    def filter_by_type(self, candidate_id: str, prediction_type: str) -> List[PropertyPredictionModel]:
        """Retrieve predictions for a candidate filtered by prediction type."""
        stmt = (
            select(PropertyPredictionModel)
            .where(
                PropertyPredictionModel.candidate_id == candidate_id,
                PropertyPredictionModel.prediction_type == prediction_type,
            )
            .order_by(PropertyPredictionModel.created_at)
        )
        return list(self._session.scalars(stmt).all())

    def filter_by_predictor(self, candidate_id: str, predictor_name: str) -> List[PropertyPredictionModel]:
        """Retrieve predictions for a candidate filtered by predictor name."""
        stmt = (
            select(PropertyPredictionModel)
            .where(
                PropertyPredictionModel.candidate_id == candidate_id,
                PropertyPredictionModel.predictor_name == predictor_name,
            )
            .order_by(PropertyPredictionModel.created_at)
        )
        return list(self._session.scalars(stmt).all())

    def list_history(
        self, candidate_id: str, prediction_type: Optional[str] = None
    ) -> List[PropertyPredictionModel]:
        """
        List prediction history for a candidate, ordered newest first.
        
        Does not overwrite or collapse historical evaluations.
        """
        stmt = select(PropertyPredictionModel).where(PropertyPredictionModel.candidate_id == candidate_id)
        if prediction_type is not None:
            stmt = stmt.where(PropertyPredictionModel.prediction_type == prediction_type)
        stmt = stmt.order_by(PropertyPredictionModel.created_at.desc())
        return list(self._session.scalars(stmt).all())
