"""Repository for StructuralEvaluationModel queries and persistence."""

import hashlib
from typing import Optional, List, Dict, Any, NamedTuple
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.repositories.base import BaseRepository


class PredictionArtifactMismatchError(ValueError):
    """Raised when an evaluated artifact's byte hash does not match its recorded digest."""
    pass


class EvaluationArtifactPayload(NamedTuple):
    """Authoritative database-stored artifact payload and SHA-256 digest."""
    artifact_bytes: bytes
    artifact_sha256: str


class StructuralEvaluationRepository(BaseRepository):
    """Encapsulates querying and persisting candidate 3D structural evaluation records."""

    def get_by_id(self, evaluation_id: str) -> Optional[StructuralEvaluationModel]:
        """Retrieve structural evaluation record by primary key."""
        return self._session.get(StructuralEvaluationModel, evaluation_id)

    def create(
        self,
        evaluation_id: str,
        prediction_id: str,
        candidate_id: str,
        target_structure_id: str,
        target_chain_id: str,
        evaluation_status: str,
        candidate_chain_id: Optional[str] = None,
        ca_rmsd_angstrom: Optional[float] = None,
        fixed_alignment_tm_score: Optional[float] = None,
        tm_score_type: str = "fixed_alignment_tm_score",
        d0_angstrom: Optional[float] = None,
        sequence_identity: Optional[float] = None,
        valid_coordinate_pair_count: Optional[int] = None,
        target_coordinate_coverage: Optional[float] = None,
        candidate_coordinate_coverage: Optional[float] = None,
        geometry_valid: Optional[bool] = None,
        rotation_matrix: Optional[Any] = None,
        translation_vector: Optional[Any] = None,
        is_mock: bool = False,
        error_message: Optional[str] = None,
        skip_reason: Optional[str] = None,
        warnings_json: Optional[Any] = None,
        created_at: Optional[Any] = None,
        artifact_bytes: Optional[bytes] = None,
        artifact_sha256: Optional[str] = None,
    ) -> StructuralEvaluationModel:
        """
        Create and persist a new StructuralEvaluationModel instance.
        
        Enforces payload/digest consistency and flushes session to assign persistence state
        and enforce database constraints without premature commit (preserves caller transaction scope).
        """
        # Invariant enforcement (Step 7Q DEFECT-7P-CRIT-01):
        # Newly created evaluated records must provide non-empty artifact_bytes and a verified SHA-256 digest.
        hex_digits = set("0123456789abcdef")

        if evaluation_status == "evaluated":
            if artifact_bytes is None:
                raise PredictionArtifactMismatchError(
                    "Newly created structural evaluation with evaluation_status='evaluated' requires artifact_bytes."
                )
            if not isinstance(artifact_bytes, (bytes, bytearray, memoryview)) or len(artifact_bytes) == 0:
                raise PredictionArtifactMismatchError(
                    "Newly created structural evaluation with evaluation_status='evaluated' requires non-empty artifact_bytes."
                )
            if artifact_sha256 is None or not isinstance(artifact_sha256, str) or not artifact_sha256.strip():
                raise PredictionArtifactMismatchError(
                    "Newly created structural evaluation with evaluation_status='evaluated' requires artifact_sha256."
                )
            clean_sha = artifact_sha256.strip().lower()
            if len(clean_sha) != 64 or not all(c in hex_digits for c in clean_sha):
                raise PredictionArtifactMismatchError(
                    f"Provided artifact_sha256 '{artifact_sha256}' is not a valid 64-character lowercase hex SHA-256 digest."
                )
            calc_sha = hashlib.sha256(artifact_bytes).hexdigest().lower()
            if calc_sha != clean_sha:
                raise PredictionArtifactMismatchError(
                    f"Provided artifact_sha256 '{artifact_sha256}' does not match digest of provided artifact_bytes '{calc_sha}'."
                )
            artifact_bytes = bytes(artifact_bytes)
            artifact_sha256 = calc_sha
        else:
            # Non-evaluated status (e.g. 'skipped', 'failed'):
            # Artifact fields may be None, but if provided, must satisfy coexistence and match.
            if (artifact_bytes is None) != (artifact_sha256 is None):
                raise PredictionArtifactMismatchError(
                    "Both artifact_bytes and artifact_sha256 must be provided together, or both must be None."
                )
            if artifact_bytes is not None:
                if not isinstance(artifact_bytes, (bytes, bytearray, memoryview)) or len(artifact_bytes) == 0:
                    raise PredictionArtifactMismatchError(
                        "If artifact_bytes is provided, it must be non-empty."
                    )
                if not isinstance(artifact_sha256, str) or not artifact_sha256.strip():
                    raise PredictionArtifactMismatchError(
                        "If artifact_bytes is provided, artifact_sha256 must be a non-empty string."
                    )
                clean_sha = artifact_sha256.strip().lower()
                if len(clean_sha) != 64 or not all(c in hex_digits for c in clean_sha):
                    raise PredictionArtifactMismatchError(
                        f"Provided artifact_sha256 '{artifact_sha256}' is not a valid 64-character lowercase hex SHA-256 digest."
                    )
                calc_sha = hashlib.sha256(artifact_bytes).hexdigest().lower()
                if calc_sha != clean_sha:
                    raise PredictionArtifactMismatchError(
                        f"Provided artifact_sha256 '{artifact_sha256}' does not match digest of provided artifact_bytes '{calc_sha}'."
                    )
                artifact_bytes = bytes(artifact_bytes)
                artifact_sha256 = calc_sha

        kwargs: Dict[str, Any] = {
            "evaluation_id": evaluation_id,
            "prediction_id": prediction_id,
            "candidate_id": candidate_id,
            "target_structure_id": target_structure_id,
            "target_chain_id": target_chain_id,
            "candidate_chain_id": candidate_chain_id,
            "evaluation_status": evaluation_status,
            "ca_rmsd_angstrom": ca_rmsd_angstrom,
            "fixed_alignment_tm_score": fixed_alignment_tm_score,
            "tm_score_type": tm_score_type,
            "d0_angstrom": d0_angstrom,
            "sequence_identity": sequence_identity,
            "valid_coordinate_pair_count": valid_coordinate_pair_count,
            "target_coordinate_coverage": target_coordinate_coverage,
            "candidate_coordinate_coverage": candidate_coordinate_coverage,
            "geometry_valid": geometry_valid,
            "rotation_matrix": rotation_matrix,
            "translation_vector": translation_vector,
            "is_mock": is_mock,
            "error_message": error_message,
            "skip_reason": skip_reason,
            "warnings_json": warnings_json,
            "artifact_bytes": artifact_bytes,
            "artifact_sha256": artifact_sha256,
        }
        if created_at is not None:
            kwargs["created_at"] = created_at

        record = StructuralEvaluationModel(**kwargs)
        self._session.add(record)
        self._session.flush()
        return record

    def get_artifact_payload(self, evaluation_id: str) -> Optional[EvaluationArtifactPayload]:
        """
        Retrieve and cryptographically verify the authoritative stored artifact payload.

        Args:
            evaluation_id: Primary key of the structural evaluation.

        Returns:
            EvaluationArtifactPayload containing exact evaluated bytes and digest,
            or None if the evaluation record does not exist or is a legacy record without retained payload.

        Raises:
            PredictionArtifactMismatchError: If the stored record has inconsistent payload/digest presence
                or if the stored byte digest does not match the stored SHA-256.
        """
        record = self.get_by_id(evaluation_id)
        if record is None:
            return None

        if record.artifact_bytes is None and record.artifact_sha256 is None:
            return None

        if record.artifact_bytes is None or record.artifact_sha256 is None:
            raise PredictionArtifactMismatchError(
                f"Evaluation '{evaluation_id}' has inconsistent artifact representation in database: "
                f"bytes={'present' if record.artifact_bytes is not None else 'missing'}, "
                f"sha256={'present' if record.artifact_sha256 is not None else 'missing'}."
            )

        calc_sha = hashlib.sha256(record.artifact_bytes).hexdigest().lower()
        if calc_sha != record.artifact_sha256.lower():
            raise PredictionArtifactMismatchError(
                f"Stored artifact payload digest mismatch for evaluation '{evaluation_id}': "
                f"expected '{record.artifact_sha256}', calculated '{calc_sha}'."
            )

        return EvaluationArtifactPayload(
            artifact_bytes=record.artifact_bytes,
            artifact_sha256=record.artifact_sha256,
        )

    def get_artifact(self, evaluation_id: str) -> Optional[EvaluationArtifactPayload]:
        """Convenience alias for get_artifact_payload."""
        return self.get_artifact_payload(evaluation_id)

    def list_by_candidate(self, candidate_id: str) -> List[StructuralEvaluationModel]:
        """
        Retrieve all structural evaluations for a candidate ordered deterministically.
        
        Primary sort: created_at ascending. Tie-breaker: evaluation_id ascending.
        """
        stmt = (
            select(StructuralEvaluationModel)
            .where(StructuralEvaluationModel.candidate_id == candidate_id)
            .order_by(
                StructuralEvaluationModel.created_at.asc(),
                StructuralEvaluationModel.evaluation_id.asc(),
            )
        )
        return list(self._session.scalars(stmt).all())

    def list_by_prediction(self, prediction_id: str) -> List[StructuralEvaluationModel]:
        """
        Retrieve all structural evaluations for a specific prediction ordered deterministically.
        
        Primary sort: created_at ascending. Tie-breaker: evaluation_id ascending.
        """
        stmt = (
            select(StructuralEvaluationModel)
            .where(StructuralEvaluationModel.prediction_id == prediction_id)
            .order_by(
                StructuralEvaluationModel.created_at.asc(),
                StructuralEvaluationModel.evaluation_id.asc(),
            )
        )
        return list(self._session.scalars(stmt).all())

    def filter_by_status(
        self, candidate_id: str, evaluation_status: str
    ) -> List[StructuralEvaluationModel]:
        """
        Retrieve evaluations for a candidate filtered by evaluation status.
        
        Primary sort: created_at ascending. Tie-breaker: evaluation_id ascending.
        """
        stmt = (
            select(StructuralEvaluationModel)
            .where(
                StructuralEvaluationModel.candidate_id == candidate_id,
                StructuralEvaluationModel.evaluation_status == evaluation_status,
            )
            .order_by(
                StructuralEvaluationModel.created_at.asc(),
                StructuralEvaluationModel.evaluation_id.asc(),
            )
        )
        return list(self._session.scalars(stmt).all())

    def list_history(
        self, candidate_id: str, target_structure_id: Optional[str] = None
    ) -> List[StructuralEvaluationModel]:
        """
        List evaluation history for a candidate, ordered newest first with deterministic tie-breaker.
        
        Primary sort: created_at descending. Tie-breaker: evaluation_id descending.
        Does not overwrite or collapse historical evaluation records.
        """
        stmt = select(StructuralEvaluationModel).where(
            StructuralEvaluationModel.candidate_id == candidate_id
        )
        if target_structure_id is not None:
            stmt = stmt.where(
                StructuralEvaluationModel.target_structure_id == target_structure_id
            )
        stmt = stmt.order_by(
            StructuralEvaluationModel.created_at.desc(),
            StructuralEvaluationModel.evaluation_id.desc(),
        )
        return list(self._session.scalars(stmt).all())

    def list_for_identity(
        self,
        candidate_id: str,
        prediction_id: str,
        target_structure_id: str,
        target_chain_id: str,
        evaluation_status: Optional[str] = "evaluated",
    ) -> List[StructuralEvaluationModel]:
        """
        Retrieve structural evaluation records matching the core evaluation identity,
        ordered deterministically by evaluation_id ascending (never by timestamp).
        """
        stmt = select(StructuralEvaluationModel).where(
            StructuralEvaluationModel.candidate_id == candidate_id,
            StructuralEvaluationModel.prediction_id == prediction_id,
            StructuralEvaluationModel.target_structure_id == target_structure_id,
            StructuralEvaluationModel.target_chain_id == target_chain_id,
        )
        if evaluation_status is not None:
            stmt = stmt.where(
                StructuralEvaluationModel.evaluation_status == evaluation_status
            )
        stmt = stmt.order_by(StructuralEvaluationModel.evaluation_id.asc())
        return list(self._session.scalars(stmt).all())
