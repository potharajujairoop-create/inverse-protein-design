"""ORM models for durable structural provenance verification of batch archives and candidates."""

from typing import Any, Dict, List, Optional, TYPE_CHECKING
from sqlalchemy import (
    String,
    Text,
    Integer,
    BigInteger,
    Boolean,
    DateTime,
    JSON,
    ForeignKey,
    ForeignKeyConstraint,
    UniqueConstraint,
    CheckConstraint,
    Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.persistence.models.base import Base, utc_now

if TYPE_CHECKING:
    from backend.persistence.models.generation import GenerationModel, CandidateModel
    from backend.persistence.models.structure import StructurePredictionModel
    from backend.persistence.models.structural_evaluation import StructuralEvaluationModel


class StructuralBatchArchiveModel(Base):
    """
    Represents an authoritative, verified external batch export ZIP archive container.
    
    Persists the full outer-archive SHA-256 digest, canonical relative path,
    generation linkage, manifest hash, and verification lifecycle metadata.
    Acts as the persistent reference anchor for detecting whole-archive tampering or substitution.
    """

    __tablename__ = "structural_batch_archives"

    archive_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    generation_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("generations.generation_id", ondelete="RESTRICT"),
        nullable=False,
    )
    canonical_archive_path: Mapped[str] = mapped_column(Text, nullable=False)
    archive_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    archive_size_bytes: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    verifier_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    verification_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="verified",
    )
    manifest_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    candidate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    verified_at: Mapped[Any] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    created_at: Mapped[Any] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    __table_args__ = (
        CheckConstraint(
            "length(archive_sha256) = 64 AND NOT (archive_sha256 GLOB '*[^0-9a-f]*')",
            name="chk_sba_sha256_format",
        ),
        CheckConstraint(
            "manifest_sha256 IS NULL OR (length(manifest_sha256) = 64 AND NOT (manifest_sha256 GLOB '*[^0-9a-f]*'))",
            name="chk_sba_manifest_sha256_format",
        ),
        CheckConstraint(
            "verification_status IN ('verified', 'failed', 'digest_mismatch')",
            name="chk_sba_status",
        ),
        CheckConstraint(
            "candidate_count >= 0",
            name="chk_sba_candidate_count",
        ),
        UniqueConstraint(
            "generation_id",
            "canonical_archive_path",
            name="uq_sba_gen_canonical_path",
        ),
        Index("idx_sba_generation", "generation_id"),
        Index("idx_sba_archive_sha256", "archive_sha256"),
    )

    # Relationships
    generation: Mapped["GenerationModel"] = relationship()
    candidate_verifications: Mapped[List["StructuralCandidateVerificationModel"]] = relationship(
        back_populates="archive",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    reanchor_history: Mapped[List["StructuralBatchArchiveHistoryModel"]] = relationship(
        back_populates="archive",
        cascade="all",
        order_by="StructuralBatchArchiveHistoryModel.reanchored_at.desc()",
    )


class StructuralCandidateVerificationModel(Base):
    """
    Represents durable candidate-level structural provenance verification evidence.
    
    Links an individual candidate sequence to its verified container archive,
    underlying structure prediction attempt, 3D structural evaluation record,
    target structure, C-alpha coordinate hashes, and explicit evidence tier.
    """

    __tablename__ = "structural_candidate_verifications"

    verification_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    archive_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("structural_batch_archives.archive_id", ondelete="CASCADE"),
        nullable=False,
    )
    generation_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("generations.generation_id", ondelete="RESTRICT"),
        nullable=False,
    )
    candidate_id: Mapped[str] = mapped_column(
        String(72),
        ForeignKey("candidates.candidate_id", ondelete="RESTRICT"),
        nullable=False,
    )
    sequence_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    prediction_id: Mapped[str] = mapped_column(String(64), nullable=False)
    structural_evaluation_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("structural_evaluations.evaluation_id", ondelete="RESTRICT"),
        nullable=False,
    )
    target_structure_id: Mapped[str] = mapped_column(String(64), nullable=False)
    target_chain_id: Mapped[str] = mapped_column(String(16), nullable=False)
    candidate_pdb_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    manifest_member_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    evidence_level: Mapped[str] = mapped_column(String(32), nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_execution_authenticated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    execution_authenticity_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="verified")
    verified_checks: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    failed_checks: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    machine_readable_exclusion_codes: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)

    verified_at: Mapped[Any] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    created_at: Mapped[Any] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["prediction_id", "candidate_id"],
            ["structure_predictions.prediction_id", "structure_predictions.candidate_id"],
            ondelete="RESTRICT",
            name="fk_scv_pred_cand",
        ),
        CheckConstraint(
            "length(sequence_sha256) = 64 AND NOT (sequence_sha256 GLOB '*[^0-9a-f]*')",
            name="chk_scv_seq_sha256_format",
        ),
        CheckConstraint(
            "length(candidate_pdb_sha256) = 64 AND NOT (candidate_pdb_sha256 GLOB '*[^0-9a-f]*')",
            name="chk_scv_pdb_sha256_format",
        ),
        CheckConstraint(
            "manifest_member_sha256 IS NULL OR (length(manifest_member_sha256) = 64 AND NOT (manifest_member_sha256 GLOB '*[^0-9a-f]*'))",
            name="chk_scv_manifest_sha256_format",
        ),
        CheckConstraint(
            "evidence_level IN ('adapter_verified', 'batch_integrity_verified', 'attested_execution', 'unverified')",
            name="chk_scv_evidence_level",
        ),
        CheckConstraint(
            "verification_status IN ('verified', 'failed')",
            name="chk_scv_status",
        ),
        CheckConstraint(
            "is_execution_authenticated IN (0, 1)",
            name="chk_scv_exec_auth_bool",
        ),
        CheckConstraint(
            "(verification_status = 'verified' AND is_verified = 1) OR (verification_status = 'failed' AND is_verified = 0)",
            name="chk_scv_status_is_verified_match",
        ),
        CheckConstraint(
            "(evidence_level IN ('adapter_verified', 'batch_integrity_verified', 'unverified') AND is_execution_authenticated = 0) OR (evidence_level = 'attested_execution' AND is_execution_authenticated = 0)",
            name="chk_scv_exec_auth_evidence_level",
        ),
        UniqueConstraint(
            "archive_id",
            "candidate_id",
            name="uq_scv_archive_candidate",
        ),
        Index("idx_scv_candidate", "candidate_id"),
        Index("idx_scv_archive", "archive_id"),
        Index("idx_scv_lookup", "generation_id", "candidate_id", "verification_status"),
    )

    # Relationships
    archive: Mapped["StructuralBatchArchiveModel"] = relationship(back_populates="candidate_verifications")
    candidate: Mapped["CandidateModel"] = relationship()
    prediction: Mapped["StructurePredictionModel"] = relationship(
        foreign_keys=[prediction_id, candidate_id],
        primaryjoin="and_(StructuralCandidateVerificationModel.prediction_id == StructurePredictionModel.prediction_id, StructuralCandidateVerificationModel.candidate_id == StructurePredictionModel.candidate_id)",
        overlaps="candidate",
    )
    evaluation: Mapped["StructuralEvaluationModel"] = relationship(
        foreign_keys=[structural_evaluation_id],
    )


class StructuralBatchArchiveHistoryModel(Base):
    """
    Append-only audit history of administrative archive re-anchoring events.
    
    Persists historical cryptographic baselines, previous and new archive digests,
    operator identities, timestamps, and audit justification reasons.
    Protected against SQL UPDATE and DELETE operations by database triggers.
    """

    __tablename__ = "structural_batch_archive_history"

    history_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    archive_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("structural_batch_archives.archive_id", ondelete="RESTRICT"),
        nullable=False,
    )
    generation_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("generations.generation_id", ondelete="RESTRICT"),
        nullable=False,
    )
    previous_archive_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    new_archive_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    operator_id: Mapped[str] = mapped_column(String(128), nullable=False)
    audit_reason: Mapped[str] = mapped_column(Text, nullable=False)
    audit_metadata: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    reanchored_at: Mapped[Any] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    __table_args__ = (
        CheckConstraint(
            "length(previous_archive_sha256) = 64 AND NOT (previous_archive_sha256 GLOB '*[^0-9a-f]*')",
            name="chk_sbah_prev_sha256_format",
        ),
        CheckConstraint(
            "length(new_archive_sha256) = 64 AND NOT (new_archive_sha256 GLOB '*[^0-9a-f]*')",
            name="chk_sbah_new_sha256_format",
        ),
        CheckConstraint(
            "length(trim(operator_id)) > 0",
            name="chk_sbah_operator_nonempty",
        ),
        CheckConstraint(
            "length(trim(audit_reason)) > 0",
            name="chk_sbah_reason_nonempty",
        ),
        CheckConstraint(
            "previous_archive_sha256 != new_archive_sha256",
            name="chk_sbah_digest_changed",
        ),
        Index("idx_sbah_archive", "archive_id"),
        Index("idx_sbah_generation", "generation_id"),
        Index("idx_sbah_reanchored_at", "reanchored_at"),
    )

    # Relationships
    archive: Mapped["StructuralBatchArchiveModel"] = relationship(back_populates="reanchor_history")
    generation: Mapped["GenerationModel"] = relationship()

