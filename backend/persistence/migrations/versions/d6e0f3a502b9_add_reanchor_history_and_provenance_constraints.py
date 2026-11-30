"""add_reanchor_history_and_provenance_constraints

Revision ID: d6e0f3a502b9
Revises: c5d9e2f401a8
Create Date: 2026-11-23 16:30:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d6e0f3a502b9"
down_revision: Union[str, None] = "c5d9e2f401a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create structural_batch_archive_history table (append-only audit log)
    op.create_table(
        "structural_batch_archive_history",
        sa.Column("history_id", sa.String(length=64), nullable=False),
        sa.Column("archive_id", sa.String(length=64), nullable=False),
        sa.Column("generation_id", sa.String(length=64), nullable=False),
        sa.Column("previous_archive_sha256", sa.String(length=64), nullable=False),
        sa.Column("new_archive_sha256", sa.String(length=64), nullable=False),
        sa.Column("operator_id", sa.String(length=128), nullable=False),
        sa.Column("audit_reason", sa.Text(), nullable=False),
        sa.Column("audit_metadata", sa.JSON(), nullable=True),
        sa.Column("reanchored_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("history_id"),
        sa.ForeignKeyConstraint(
            ["archive_id"],
            ["structural_batch_archives.archive_id"],
            name="fk_sbah_archive",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["generation_id"],
            ["generations.generation_id"],
            name="fk_sbah_generation",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "length(previous_archive_sha256) = 64 AND NOT (previous_archive_sha256 GLOB '*[^0-9a-f]*')",
            name="chk_sbah_prev_sha256_format",
        ),
        sa.CheckConstraint(
            "length(new_archive_sha256) = 64 AND NOT (new_archive_sha256 GLOB '*[^0-9a-f]*')",
            name="chk_sbah_new_sha256_format",
        ),
        sa.CheckConstraint(
            "length(trim(operator_id)) > 0",
            name="chk_sbah_operator_nonempty",
        ),
        sa.CheckConstraint(
            "length(trim(audit_reason)) > 0",
            name="chk_sbah_reason_nonempty",
        ),
        sa.CheckConstraint(
            "previous_archive_sha256 != new_archive_sha256",
            name="chk_sbah_digest_changed",
        ),
    )
    op.create_index("idx_sbah_archive", "structural_batch_archive_history", ["archive_id"])
    op.create_index("idx_sbah_generation", "structural_batch_archive_history", ["generation_id"])
    op.create_index("idx_sbah_reanchored_at", "structural_batch_archive_history", ["reanchored_at"])

    # 2. SQLite triggers enforcing append-only semantics on structural_batch_archive_history
    op.execute("""
        CREATE TRIGGER trg_sbah_no_update
        BEFORE UPDATE ON structural_batch_archive_history
        BEGIN
            SELECT RAISE(ABORT, 'structural_batch_archive_history is append-only: UPDATE operations are strictly prohibited');
        END;
    """)
    op.execute("""
        CREATE TRIGGER trg_sbah_no_delete
        BEFORE DELETE ON structural_batch_archive_history
        BEGIN
            SELECT RAISE(ABORT, 'structural_batch_archive_history is append-only: DELETE operations are strictly prohibited');
        END;
    """)

    # 3. Add database-level consistency check constraints to structural_candidate_verifications
    with op.batch_alter_table("structural_candidate_verifications") as batch_op:
        batch_op.create_check_constraint(
            "chk_scv_status_is_verified_match",
            "(verification_status = 'verified' AND is_verified = 1) OR (verification_status = 'failed' AND is_verified = 0)",
        )
        batch_op.create_check_constraint(
            "chk_scv_exec_auth_evidence_level",
            "(evidence_level IN ('adapter_verified', 'batch_integrity_verified', 'unverified') AND is_execution_authenticated = 0) OR (evidence_level = 'attested_execution' AND is_execution_authenticated = 0)",
        )


def downgrade() -> None:
    # 1. Drop check constraints from structural_candidate_verifications
    with op.batch_alter_table("structural_candidate_verifications") as batch_op:
        batch_op.drop_constraint("chk_scv_exec_auth_evidence_level", type_="check")
        batch_op.drop_constraint("chk_scv_status_is_verified_match", type_="check")

    # 2. Drop triggers
    op.execute("DROP TRIGGER IF EXISTS trg_sbah_no_delete")
    op.execute("DROP TRIGGER IF EXISTS trg_sbah_no_update")

    # 3. Drop indices and table
    op.drop_index("idx_sbah_reanchored_at", table_name="structural_batch_archive_history")
    op.drop_index("idx_sbah_generation", table_name="structural_batch_archive_history")
    op.drop_index("idx_sbah_archive", table_name="structural_batch_archive_history")
    op.drop_table("structural_batch_archive_history")
