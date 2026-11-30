"""add_structural_provenance_persistence

Revision ID: c5d9e2f401a8
Revises: b4e8c1f302d9
Create Date: 2026-11-23 15:30:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c5d9e2f401a8"
down_revision: Union[str, None] = "b4e8c1f302d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create structural_batch_archives table
    op.create_table(
        "structural_batch_archives",
        sa.Column("archive_id", sa.String(length=64), nullable=False),
        sa.Column("generation_id", sa.String(length=64), nullable=False),
        sa.Column("canonical_archive_path", sa.Text(), nullable=False),
        sa.Column("archive_sha256", sa.String(length=64), nullable=False),
        sa.Column("archive_size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("verifier_version", sa.String(length=32), nullable=False, server_default="1.0.0"),
        sa.Column("schema_version", sa.String(length=32), nullable=False, server_default="1.0.0"),
        sa.Column("verification_status", sa.String(length=32), nullable=False, server_default="verified"),
        sa.Column("manifest_sha256", sa.String(length=64), nullable=True),
        sa.Column("candidate_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("archive_id"),
        sa.ForeignKeyConstraint(
            ["generation_id"],
            ["generations.generation_id"],
            name="fk_sba_generation",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "generation_id",
            "canonical_archive_path",
            name="uq_sba_gen_canonical_path",
        ),
        sa.CheckConstraint(
            "length(archive_sha256) = 64 AND NOT (archive_sha256 GLOB '*[^0-9a-f]*')",
            name="chk_sba_sha256_format",
        ),
        sa.CheckConstraint(
            "manifest_sha256 IS NULL OR (length(manifest_sha256) = 64 AND NOT (manifest_sha256 GLOB '*[^0-9a-f]*'))",
            name="chk_sba_manifest_sha256_format",
        ),
        sa.CheckConstraint(
            "verification_status IN ('verified', 'failed', 'digest_mismatch')",
            name="chk_sba_status",
        ),
        sa.CheckConstraint(
            "candidate_count >= 0",
            name="chk_sba_candidate_count",
        ),
    )
    op.create_index("idx_sba_generation", "structural_batch_archives", ["generation_id"])
    op.create_index("idx_sba_archive_sha256", "structural_batch_archives", ["archive_sha256"])

    # 2. Create structural_candidate_verifications table
    op.create_table(
        "structural_candidate_verifications",
        sa.Column("verification_id", sa.String(length=64), nullable=False),
        sa.Column("archive_id", sa.String(length=64), nullable=False),
        sa.Column("generation_id", sa.String(length=64), nullable=False),
        sa.Column("candidate_id", sa.String(length=72), nullable=False),
        sa.Column("sequence_sha256", sa.String(length=64), nullable=False),
        sa.Column("prediction_id", sa.String(length=64), nullable=False),
        sa.Column("structural_evaluation_id", sa.String(length=64), nullable=False),
        sa.Column("target_structure_id", sa.String(length=64), nullable=False),
        sa.Column("target_chain_id", sa.String(length=16), nullable=False),
        sa.Column("candidate_pdb_sha256", sa.String(length=64), nullable=False),
        sa.Column("manifest_member_sha256", sa.String(length=64), nullable=True),
        sa.Column("evidence_level", sa.String(length=32), nullable=False),
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("is_execution_authenticated", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("execution_authenticity_notes", sa.Text(), nullable=True),
        sa.Column("verification_status", sa.String(length=32), nullable=False, server_default="verified"),
        sa.Column("verified_checks", sa.JSON(), nullable=True),
        sa.Column("failed_checks", sa.JSON(), nullable=True),
        sa.Column("machine_readable_exclusion_codes", sa.JSON(), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("verification_id"),
        sa.ForeignKeyConstraint(
            ["archive_id"],
            ["structural_batch_archives.archive_id"],
            name="fk_scv_archive",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["generation_id"],
            ["generations.generation_id"],
            name="fk_scv_generation",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.candidate_id"],
            name="fk_scv_candidate",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["prediction_id", "candidate_id"],
            ["structure_predictions.prediction_id", "structure_predictions.candidate_id"],
            name="fk_scv_pred_cand",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["structural_evaluation_id"],
            ["structural_evaluations.evaluation_id"],
            name="fk_scv_evaluation",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "archive_id",
            "candidate_id",
            name="uq_scv_archive_candidate",
        ),
        sa.CheckConstraint(
            "length(sequence_sha256) = 64 AND NOT (sequence_sha256 GLOB '*[^0-9a-f]*')",
            name="chk_scv_seq_sha256_format",
        ),
        sa.CheckConstraint(
            "length(candidate_pdb_sha256) = 64 AND NOT (candidate_pdb_sha256 GLOB '*[^0-9a-f]*')",
            name="chk_scv_pdb_sha256_format",
        ),
        sa.CheckConstraint(
            "manifest_member_sha256 IS NULL OR (length(manifest_member_sha256) = 64 AND NOT (manifest_member_sha256 GLOB '*[^0-9a-f]*'))",
            name="chk_scv_manifest_sha256_format",
        ),
        sa.CheckConstraint(
            "evidence_level IN ('adapter_verified', 'batch_integrity_verified', 'attested_execution', 'unverified')",
            name="chk_scv_evidence_level",
        ),
        sa.CheckConstraint(
            "verification_status IN ('verified', 'failed')",
            name="chk_scv_status",
        ),
        sa.CheckConstraint(
            "is_execution_authenticated IN (0, 1)",
            name="chk_scv_exec_auth_bool",
        ),
    )
    op.create_index("idx_scv_candidate", "structural_candidate_verifications", ["candidate_id"])
    op.create_index("idx_scv_archive", "structural_candidate_verifications", ["archive_id"])
    op.create_index("idx_scv_lookup", "structural_candidate_verifications", ["generation_id", "candidate_id", "verification_status"])


def downgrade() -> None:
    op.drop_index("idx_scv_lookup", table_name="structural_candidate_verifications")
    op.drop_index("idx_scv_archive", table_name="structural_candidate_verifications")
    op.drop_index("idx_scv_candidate", table_name="structural_candidate_verifications")
    op.drop_table("structural_candidate_verifications")

    op.drop_index("idx_sba_archive_sha256", table_name="structural_batch_archives")
    op.drop_index("idx_sba_generation", table_name="structural_batch_archives")
    op.drop_table("structural_batch_archives")
