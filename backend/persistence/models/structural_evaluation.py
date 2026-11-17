"""ORM model for candidate 3D structural evaluation and reference comparison records."""

from typing import Optional, Dict, Any, List, TYPE_CHECKING
from sqlalchemy import (
    String,
    Text,
    Float,
    Integer,
    Boolean,
    DateTime,
    JSON,
    LargeBinary,
    ForeignKey,
    ForeignKeyConstraint,
    CheckConstraint,
    Index,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.persistence.models.base import Base, utc_now

if TYPE_CHECKING:
    from backend.persistence.models.generation import CandidateModel
    from backend.persistence.models.structure import StructurePredictionModel


class StructuralEvaluationModel(Base):
    """
    Represents an individual 3D structural evaluation comparing a candidate's predicted structure
    against a target reference structure.
    
    Preserves aligned RMSD, fixed-alignment TM-like score, Kabsch superposition transformations,
    coverage metrics, and full audit diagnostics.
    
    Supports multiple evaluations per candidate and prediction without overwrites.
    """

    __tablename__ = "structural_evaluations"

    evaluation_id: Mapped[str] = mapped_column(String(64), primary_key=True, nullable=False)
    prediction_id: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_id: Mapped[str] = mapped_column(
        String(72),
        ForeignKey("candidates.candidate_id", ondelete="RESTRICT"),
        nullable=False,
    )

    # Reference structure coordinates
    target_structure_id: Mapped[str] = mapped_column(String(64), nullable=False)
    target_chain_id: Mapped[str] = mapped_column(String(16), nullable=False)
    candidate_chain_id: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)

    # Lifecycle tracking: evaluated, skipped, failed
    evaluation_status: Mapped[str] = mapped_column(String(32), nullable=False)

    # Structural metrics (Ångströms & scores)
    ca_rmsd_angstrom: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fixed_alignment_tm_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    tm_score_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="fixed_alignment_tm_score",
    )
    d0_angstrom: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sequence_identity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    valid_coordinate_pair_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    target_coordinate_coverage: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    candidate_coordinate_coverage: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # Mathematical transformation & validity
    geometry_valid: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    rotation_matrix: Mapped[Optional[Any]] = mapped_column(JSON(none_as_null=True), nullable=True)
    translation_vector: Mapped[Optional[Any]] = mapped_column(JSON(none_as_null=True), nullable=True)

    # Operational & diagnostic provenance
    is_mock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    skip_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    warnings_json: Mapped[Optional[Any]] = mapped_column(JSON(none_as_null=True), nullable=True)

    # Database-backed durable exact artifact persistence (Step 7O)
    artifact_bytes: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True, deferred=True)
    artifact_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    # Timestamps
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    @property
    def evaluated_artifact_bytes(self) -> Optional[bytes]:
        """Convenience property for accessing authoritative stored artifact bytes."""
        return self.artifact_bytes

    @property
    def evaluated_artifact_sha256(self) -> Optional[str]:
        """Convenience property for accessing authoritative stored artifact SHA-256."""
        return self.artifact_sha256

    def verify_artifact_integrity(self) -> bool:
        """Independently verify stored artifact bytes against stored SHA-256 digest."""
        if self.artifact_bytes is None and self.artifact_sha256 is None:
            return True  # Legacy record without artifact payload
        if self.artifact_bytes is None or self.artifact_sha256 is None:
            return False
        import hashlib
        return hashlib.sha256(self.artifact_bytes).hexdigest().lower() == self.artifact_sha256.lower()

    __table_args__ = (
        ForeignKeyConstraint(
            ["prediction_id", "candidate_id"],
            ["structure_predictions.prediction_id", "structure_predictions.candidate_id"],
            ondelete="RESTRICT",
            name="fk_seval_prediction_candidate",
        ),
        CheckConstraint(
            "evaluation_status IN ('evaluated', 'skipped', 'failed')",
            name="chk_seval_status",
        ),
        CheckConstraint(
            "tm_score_type = 'fixed_alignment_tm_score'",
            name="chk_seval_tm_type",
        ),
        CheckConstraint(
            "ca_rmsd_angstrom IS NULL OR ca_rmsd_angstrom >= 0.0",
            name="chk_seval_rmsd_range",
        ),
        CheckConstraint(
            "fixed_alignment_tm_score IS NULL OR (fixed_alignment_tm_score >= 0.0 AND fixed_alignment_tm_score <= 1.0)",
            name="chk_seval_tm_range",
        ),
        CheckConstraint(
            "sequence_identity IS NULL OR (sequence_identity >= 0.0 AND sequence_identity <= 1.0)",
            name="chk_seval_seq_id_range",
        ),
        CheckConstraint(
            "target_coordinate_coverage IS NULL OR (target_coordinate_coverage >= 0.0 AND target_coordinate_coverage <= 1.0)",
            name="chk_seval_target_cov",
        ),
        CheckConstraint(
            "candidate_coordinate_coverage IS NULL OR (candidate_coordinate_coverage >= 0.0 AND candidate_coordinate_coverage <= 1.0)",
            name="chk_seval_cand_cov",
        ),
        CheckConstraint(
            "d0_angstrom IS NULL OR d0_angstrom > 0.0",
            name="chk_seval_d0_range",
        ),
        CheckConstraint(
            "valid_coordinate_pair_count IS NULL OR valid_coordinate_pair_count >= 0",
            name="chk_seval_coord_count",
        ),
        CheckConstraint(
            "geometry_valid IS NULL OR geometry_valid IN (0, 1)",
            name="chk_seval_geom_bool",
        ),
        CheckConstraint(
            "rotation_matrix IS NULL OR json_valid(rotation_matrix)",
            name="chk_seval_rot_json",
        ),
        CheckConstraint(
            "translation_vector IS NULL OR json_valid(translation_vector)",
            name="chk_seval_trans_json",
        ),
        CheckConstraint(
            "warnings_json IS NULL OR json_valid(warnings_json)",
            name="chk_seval_warn_json",
        ),
        CheckConstraint(
            "evaluation_status != 'evaluated' OR ("
            "ca_rmsd_angstrom IS NOT NULL AND "
            "fixed_alignment_tm_score IS NOT NULL AND "
            "valid_coordinate_pair_count IS NOT NULL AND "
            "valid_coordinate_pair_count >= 3 AND "
            "geometry_valid IS NOT NULL AND "
            "geometry_valid = 1 AND "
            "rotation_matrix IS NOT NULL AND "
            "translation_vector IS NOT NULL"
            ")",
            name="chk_seval_evaluated_metrics",
        ),
        CheckConstraint(
            "evaluation_status NOT IN ('failed', 'skipped') OR ("
            "ca_rmsd_angstrom IS NULL AND "
            "fixed_alignment_tm_score IS NULL AND "
            "rotation_matrix IS NULL AND "
            "translation_vector IS NULL"
            ")",
            name="chk_seval_failed_metrics",
        ),
        CheckConstraint(
            "artifact_sha256 IS NULL OR (length(artifact_sha256) = 64 AND NOT (artifact_sha256 GLOB '*[^0-9a-f]*'))",
            name="chk_seval_artifact_sha256_format",
        ),
        CheckConstraint(
            "(artifact_bytes IS NULL AND artifact_sha256 IS NULL) OR (artifact_bytes IS NOT NULL AND artifact_sha256 IS NOT NULL)",
            name="chk_seval_artifact_payload_sha256_coexistence",
        ),
        Index("idx_seval_candidate", "candidate_id"),
        Index("idx_seval_prediction", "prediction_id"),
        Index("idx_seval_lookup", "candidate_id", "evaluation_status"),
        Index("idx_seval_target", "target_structure_id", "target_chain_id"),
        Index("idx_seval_artifact_sha256", "artifact_sha256"),
    )

    # Relationships
    candidate: Mapped["CandidateModel"] = relationship(
        back_populates="structural_evaluations",
        foreign_keys=[candidate_id],
        overlaps="prediction,structural_evaluations",
    )
    prediction: Mapped["StructurePredictionModel"] = relationship(
        back_populates="structural_evaluations",
        foreign_keys=[prediction_id, candidate_id],
        overlaps="candidate,structural_evaluations",
    )
