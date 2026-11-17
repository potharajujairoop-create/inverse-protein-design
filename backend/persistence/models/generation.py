"""ORM models for generations, candidates, and generation-candidate provenance."""

from typing import List, Optional, Any, Dict, TYPE_CHECKING
from sqlalchemy import (
    String,
    Text,
    Integer,
    Float,
    BigInteger,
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
    from backend.persistence.models.property import PropertyPredictionModel
    from backend.persistence.models.structure import StructurePredictionModel
    from backend.persistence.models.structural_evaluation import StructuralEvaluationModel


class GenerationModel(Base):
    """Represents a multi-model sequence generation batch run."""

    __tablename__ = "generations"

    generation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    prompt_source: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    total_candidates: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[Any] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed')",
            name="chk_gen_status",
        ),
        CheckConstraint("total_candidates >= 0", name="chk_gen_total"),
    )

    # Relationship to candidate provenance events
    provenance_records: Mapped[List["GenerationCandidateModel"]] = relationship(
        back_populates="generation",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class CandidateModel(Base):
    """Represents an immutable, deduplicated candidate amino acid sequence."""

    __tablename__ = "candidates"

    candidate_id: Mapped[str] = mapped_column(String(72), primary_key=True)
    sequence_sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    sequence_text: Mapped[str] = mapped_column(Text, nullable=False)
    sequence_length: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    __table_args__ = (
        CheckConstraint(
            "candidate_id = ('cand_' || sequence_sha256)",
            name="chk_cand_id_format",
        ),
        CheckConstraint(
            "length(sequence_sha256) = 64 AND NOT (sequence_sha256 GLOB '*[^0-9a-f]*')",
            name="chk_cand_sha256_format",
        ),
        CheckConstraint(
            "sequence_length > 0 AND sequence_length = length(sequence_text)",
            name="chk_cand_seq_len",
        ),
        Index("idx_candidates_length", "sequence_length"),
    )

    # Relationship to provenance events
    provenance_records: Mapped[List["GenerationCandidateModel"]] = relationship(
        back_populates="candidate",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    # Relationship to property predictions
    property_predictions: Mapped[List["PropertyPredictionModel"]] = relationship(
        back_populates="candidate",
        passive_deletes=True,
    )

    # Relationship to structure predictions
    structure_predictions: Mapped[List["StructurePredictionModel"]] = relationship(
        back_populates="candidate",
        passive_deletes=True,
    )

    # Relationship to structural evaluations
    structural_evaluations: Mapped[List["StructuralEvaluationModel"]] = relationship(
        back_populates="candidate",
        foreign_keys="StructuralEvaluationModel.candidate_id",
        overlaps="prediction,structural_evaluations",
        passive_deletes=True,
    )


class GenerationCandidateModel(Base):
    """Represents the provenance of an individual candidate generation event."""

    __tablename__ = "generation_candidates"

    provenance_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    generation_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("generations.generation_id", ondelete="CASCADE"),
        nullable=False,
    )
    candidate_id: Mapped[str] = mapped_column(
        String(72),
        ForeignKey("candidates.candidate_id", ondelete="CASCADE"),
        nullable=False,
    )
    generator_name: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[str] = mapped_column(String(32), nullable=False)
    temperature: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    seed: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    raw_metadata: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    __table_args__ = (
        UniqueConstraint(
            "generation_id",
            "candidate_id",
            "generator_name",
            "attempt_number",
            name="uq_generation_candidate_provenance",
        ),
        CheckConstraint("attempt_number >= 1", name="chk_gen_cand_attempt"),
        CheckConstraint("temperature IS NULL OR temperature >= 0.0", name="chk_gen_cand_temp"),
        Index("idx_gen_cand_lookup", "candidate_id", "generation_id"),
    )

    generation: Mapped["GenerationModel"] = relationship(back_populates="provenance_records")
    candidate: Mapped["CandidateModel"] = relationship(back_populates="provenance_records")
