"""ORM model for protein structure prediction attempts and artifact provenance."""

from typing import Optional, Dict, Any, List, TYPE_CHECKING
from sqlalchemy import (
    String,
    Text,
    Float,
    Boolean,
    DateTime,
    JSON,
    ForeignKey,
    CheckConstraint,
    UniqueConstraint,
    Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.persistence.models.base import Base, utc_now

if TYPE_CHECKING:
    from backend.persistence.models.generation import CandidateModel
    from backend.persistence.models.structural_evaluation import StructuralEvaluationModel


class StructurePredictionModel(Base):
    """
    Represents an individual in silico structural prediction attempt for a candidate sequence.
    
    Preserves predictor provenance, execution status, artifact paths, checksums,
    and confidence metrics (e.g. pLDDT, PAE provenance).
    Supports multiple predictions per candidate and repeated attempts without overwrites.
    """

    __tablename__ = "structure_predictions"

    prediction_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    candidate_id: Mapped[str] = mapped_column(
        String(72),
        ForeignKey("candidates.candidate_id", ondelete="RESTRICT"),
        nullable=False,
    )
    predictor_name: Mapped[str] = mapped_column(String(64), nullable=False)
    predictor_version: Mapped[str] = mapped_column(String(32), nullable=False)
    checkpoint_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    prediction_parameters: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)

    # Lifecycle tracking: pending, running, completed, failed, cancelled
    status: Mapped[str] = mapped_column(String(32), nullable=False)

    # Output artifact references and integrity
    output_structure_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    output_structure_format: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    structure_file_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    # Confidence metadata
    mean_plddt: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    confidence_provenance: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    has_pae: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    pae_matrix_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Operational & execution metadata
    is_mock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    execution_metadata: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)

    # Timestamps
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    started_at: Mapped[Optional[Any]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[Any]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'cancelled')",
            name="chk_spred_status",
        ),
        CheckConstraint(
            "output_structure_format IS NULL OR output_structure_format IN ('pdb', 'mmcif')",
            name="chk_spred_format",
        ),
        CheckConstraint(
            "confidence_provenance IS NULL OR confidence_provenance IN ('adapter_verified', 'user_declared', 'unverified')",
            name="chk_spred_confidence_provenance",
        ),
        CheckConstraint(
            "mean_plddt IS NULL OR (mean_plddt >= 0.0 AND mean_plddt <= 100.0)",
            name="chk_spred_plddt_range",
        ),
        CheckConstraint(
            "structure_file_sha256 IS NULL OR (length(structure_file_sha256) = 64 AND NOT (structure_file_sha256 GLOB '*[^0-9a-f]*'))",
            name="chk_spred_structure_sha256_format",
        ),
        CheckConstraint(
            "status != 'completed' OR (output_structure_path IS NOT NULL AND output_structure_format IS NOT NULL)",
            name="chk_spred_completed_artifacts",
        ),
        CheckConstraint(
            "status NOT IN ('pending', 'running') OR (output_structure_path IS NULL AND structure_file_sha256 IS NULL)",
            name="chk_spred_pending_running_no_artifacts",
        ),
        Index("idx_spred_candidate", "candidate_id"),
        Index("idx_spred_predictor", "candidate_id", "predictor_name"),
        Index("idx_spred_lookup", "candidate_id", "status"),
        UniqueConstraint("prediction_id", "candidate_id", name="uq_spred_prediction_candidate"),
    )

    candidate: Mapped["CandidateModel"] = relationship(back_populates="structure_predictions")
    structural_evaluations: Mapped[List["StructuralEvaluationModel"]] = relationship(
        back_populates="prediction",
        foreign_keys="[StructuralEvaluationModel.prediction_id, StructuralEvaluationModel.candidate_id]",
        passive_deletes=True,
    )
