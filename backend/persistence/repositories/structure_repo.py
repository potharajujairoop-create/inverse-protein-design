"""Repository for StructurePredictionModel queries and persistence."""

from typing import Optional, List, Dict, Any
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.persistence.models.base import utc_now
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.repositories.base import BaseRepository


class StructurePredictionRepository(BaseRepository):
    """Encapsulates querying and persisting candidate structure prediction records."""

    def get_by_id(self, prediction_id: str) -> Optional[StructurePredictionModel]:
        """Retrieve structural prediction record by primary key."""
        return self._session.get(StructurePredictionModel, prediction_id)

    def create(
        self,
        prediction_id: str,
        candidate_id: str,
        predictor_name: str,
        predictor_version: str,
        status: str,
        checkpoint_version: Optional[str] = None,
        prediction_parameters: Optional[Dict[str, Any]] = None,
        output_structure_path: Optional[str] = None,
        output_structure_format: Optional[str] = None,
        structure_file_sha256: Optional[str] = None,
        mean_plddt: Optional[float] = None,
        confidence_provenance: Optional[str] = None,
        has_pae: bool = False,
        pae_matrix_path: Optional[str] = None,
        is_mock: bool = False,
        error_message: Optional[str] = None,
        execution_metadata: Optional[Dict[str, Any]] = None,
        started_at: Optional[Any] = None,
        completed_at: Optional[Any] = None,
    ) -> StructurePredictionModel:
        """
        Create and persist a new StructurePredictionModel instance.
        
        Flushes session to assign persistence state without premature commit.
        """
        record = StructurePredictionModel(
            prediction_id=prediction_id,
            candidate_id=candidate_id,
            predictor_name=predictor_name,
            predictor_version=predictor_version,
            status=status,
            checkpoint_version=checkpoint_version,
            prediction_parameters=prediction_parameters,
            output_structure_path=output_structure_path,
            output_structure_format=output_structure_format,
            structure_file_sha256=structure_file_sha256,
            mean_plddt=mean_plddt,
            confidence_provenance=confidence_provenance,
            has_pae=has_pae,
            pae_matrix_path=pae_matrix_path,
            is_mock=is_mock,
            error_message=error_message,
            execution_metadata=execution_metadata,
            started_at=started_at,
            completed_at=completed_at,
        )
        self._session.add(record)
        self._session.flush()
        return record

    def update_completed(
        self,
        prediction_id: str,
        output_structure_path: str,
        output_structure_format: str,
        structure_file_sha256: str,
        mean_plddt: Optional[float] = None,
        confidence_provenance: Optional[str] = "adapter_verified",
        has_pae: bool = False,
        pae_matrix_path: Optional[str] = None,
        is_mock: bool = False,
        execution_metadata: Optional[Dict[str, Any]] = None,
        completed_at: Optional[Any] = None,
    ) -> Optional[StructurePredictionModel]:
        """Update an existing pending/running prediction record to completed status."""
        record = self.get_by_id(prediction_id)
        if record is None:
            return None
        record.status = "completed"
        record.output_structure_path = output_structure_path
        record.output_structure_format = output_structure_format
        record.structure_file_sha256 = structure_file_sha256
        record.mean_plddt = mean_plddt
        record.confidence_provenance = confidence_provenance
        record.has_pae = has_pae
        record.pae_matrix_path = pae_matrix_path
        record.is_mock = is_mock
        record.execution_metadata = execution_metadata or record.execution_metadata
        record.completed_at = completed_at or utc_now()
        self._session.flush()
        return record

    def update_failed(
        self,
        prediction_id: str,
        error_message: str,
        is_mock: bool = False,
        execution_metadata: Optional[Dict[str, Any]] = None,
        completed_at: Optional[Any] = None,
    ) -> Optional[StructurePredictionModel]:
        """Update an existing pending/running prediction record to failed status."""
        record = self.get_by_id(prediction_id)
        if record is None:
            return None
        record.status = "failed"
        record.error_message = error_message
        record.is_mock = is_mock
        record.execution_metadata = execution_metadata or record.execution_metadata
        record.completed_at = completed_at or utc_now()
        self._session.flush()
        return record

    def list_by_candidate(self, candidate_id: str) -> List[StructurePredictionModel]:
        """Retrieve all structural predictions associated with a candidate ordered by creation time."""
        stmt = (
            select(StructurePredictionModel)
            .where(StructurePredictionModel.candidate_id == candidate_id)
            .order_by(StructurePredictionModel.created_at)
        )
        return list(self._session.scalars(stmt).all())

    def filter_by_predictor(self, candidate_id: str, predictor_name: str) -> List[StructurePredictionModel]:
        """Retrieve predictions for a candidate filtered by predictor name."""
        stmt = (
            select(StructurePredictionModel)
            .where(
                StructurePredictionModel.candidate_id == candidate_id,
                StructurePredictionModel.predictor_name == predictor_name,
            )
            .order_by(StructurePredictionModel.created_at)
        )
        return list(self._session.scalars(stmt).all())

    def filter_by_status(self, candidate_id: str, status: str) -> List[StructurePredictionModel]:
        """Retrieve predictions for a candidate filtered by prediction status."""
        stmt = (
            select(StructurePredictionModel)
            .where(
                StructurePredictionModel.candidate_id == candidate_id,
                StructurePredictionModel.status == status,
            )
            .order_by(StructurePredictionModel.created_at)
        )
        return list(self._session.scalars(stmt).all())

    def list_history(
        self, candidate_id: str, predictor_name: Optional[str] = None
    ) -> List[StructurePredictionModel]:
        """
        List prediction history for a candidate, ordered newest first.
        
        Does not overwrite or collapse historical evaluations.
        """
        stmt = select(StructurePredictionModel).where(StructurePredictionModel.candidate_id == candidate_id)
        if predictor_name is not None:
            stmt = stmt.where(StructurePredictionModel.predictor_name == predictor_name)
        stmt = stmt.order_by(StructurePredictionModel.created_at.desc())
        return list(self._session.scalars(stmt).all())
