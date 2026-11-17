"""ORM model for computational candidate property predictions (thermostability and solubility)."""

from typing import Optional, Dict, Any, TYPE_CHECKING
from sqlalchemy import (
    String,
    Text,
    Float,
    Boolean,
    DateTime,
    JSON,
    ForeignKey,
    CheckConstraint,
    Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.persistence.models.base import Base, utc_now

if TYPE_CHECKING:
    from backend.persistence.models.generation import CandidateModel


class PropertyPredictionModel(Base):
    """
    Represents an individual in silico computational property prediction attempt for a candidate sequence.
    
    Preserves model provenance, predictor version, status, and predictor-specific numerical outputs.
    Supports multiple predictions per candidate without accidental overwrites.
    """

    __tablename__ = "property_predictions"

    property_prediction_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    candidate_id: Mapped[str] = mapped_column(
        String(72),
        ForeignKey("candidates.candidate_id", ondelete="RESTRICT"),
        nullable=False,
    )
    prediction_type: Mapped[str] = mapped_column(String(32), nullable=False)
    predictor_name: Mapped[str] = mapped_column(String(64), nullable=False)
    predictor_version: Mapped[str] = mapped_column(String(32), nullable=False)
    model_variant: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    checkpoint_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)

    # Predictor-specific numerical outputs
    # For TmProt: predicted melting temperature in °C
    # For NetSolP: predicted solubility probability in [0.0, 1.0]
    raw_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    normalized_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    auxiliary_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # Score semantics and units
    units: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    higher_is_better: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    method_category: Mapped[str] = mapped_column(String(32), nullable=False, default="computational_ml")
    score_interpretation: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Operational and execution provenance
    is_mock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    execution_metadata: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)

    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    completed_at: Mapped[Optional[Any]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('predicted', 'skipped', 'failed')",
            name="chk_ppred_status",
        ),
        CheckConstraint(
            "prediction_type IN ('thermostability', 'solubility', 'melting_temperature')",
            name="chk_ppred_type",
        ),
        CheckConstraint(
            "method_category IN ('computational_ml', 'computational_heuristic')",
            name="chk_ppred_category",
        ),
        CheckConstraint(
            "(status = 'predicted' AND raw_score IS NOT NULL) OR (status IN ('failed', 'skipped') AND raw_score IS NULL)",
            name="chk_ppred_raw_score_status",
        ),
        CheckConstraint(
            "prediction_type != 'solubility' OR status != 'predicted' OR (raw_score >= 0.0 AND raw_score <= 1.0)",
            name="chk_ppred_solubility_range",
        ),
        CheckConstraint(
            "auxiliary_score IS NULL OR (auxiliary_score >= 0.0 AND auxiliary_score <= 1.0)",
            name="chk_ppred_usability_range",
        ),
        Index("idx_ppred_candidate", "candidate_id"),
        Index("idx_ppred_type", "candidate_id", "prediction_type"),
        Index("idx_ppred_lookup", "candidate_id", "predictor_name", "status"),
    )

    candidate: Mapped["CandidateModel"] = relationship(back_populates="property_predictions")
