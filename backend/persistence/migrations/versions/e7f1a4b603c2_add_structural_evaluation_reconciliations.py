"""add_structural_evaluation_reconciliations

Revision ID: e7f1a4b603c2
Revises: d6e0f3a502b9
Create Date: 2026-12-10 21:45:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e7f1a4b603c2"
down_revision: Union[str, None] = "d6e0f3a502b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "structural_evaluation_reconciliations",
        sa.Column("reconciliation_id", sa.String(length=64), nullable=False),
        sa.Column("generation_id", sa.String(length=64), nullable=False),
        sa.Column("candidate_id", sa.String(length=72), nullable=False),
        sa.Column("prediction_id", sa.String(length=64), nullable=False),
        sa.Column("target_structure_id", sa.String(length=64), nullable=False),
        sa.Column("target_chain_id", sa.String(length=16), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("supersedes_reconciliation_id", sa.String(length=64), nullable=True),
        sa.Column("artifact_sha256", sa.String(length=64), nullable=False),
        sa.Column("target_artifact_sha256", sa.String(length=64), nullable=False),
        sa.Column("canonical_evaluation_id", sa.String(length=64), nullable=False),
        sa.Column("reconciled_evaluation_ids", sa.JSON(), nullable=False),
        sa.Column("reconciled_count", sa.Integer(), nullable=False),
        sa.Column("group_digest_sha256", sa.String(length=64), nullable=False),
        sa.Column("classification", sa.String(length=64), nullable=False),
        sa.Column("verified_evaluation_config", sa.JSON(), nullable=False),
        sa.Column("provenance_anchor_verification_id", sa.String(length=64), nullable=True),
        sa.Column("operator_id", sa.String(length=128), nullable=False),
        sa.Column("audit_reason", sa.Text(), nullable=False),
        sa.Column("verification_summary", sa.JSON(), nullable=True),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("reconciliation_id"),
        sa.ForeignKeyConstraint(
            ["generation_id"],
            ["generations.generation_id"],
            name="fk_ser_generation",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.candidate_id"],
            name="fk_ser_candidate",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["prediction_id", "candidate_id"],
            ["structure_predictions.prediction_id", "structure_predictions.candidate_id"],
            name="fk_ser_pred_cand",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["canonical_evaluation_id"],
            ["structural_evaluations.evaluation_id"],
            name="fk_ser_canonical_eval",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["provenance_anchor_verification_id"],
            ["structural_candidate_verifications.verification_id"],
            name="fk_ser_anchor_scv",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_reconciliation_id"],
            ["structural_evaluation_reconciliations.reconciliation_id"],
            name="fk_ser_supersedes",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "revision_number >= 1",
            name="chk_ser_revision_positive",
        ),
        sa.CheckConstraint(
            "(revision_number = 1 AND supersedes_reconciliation_id IS NULL) OR (revision_number > 1 AND supersedes_reconciliation_id IS NOT NULL)",
            name="chk_ser_revision_root_link",
        ),
        sa.CheckConstraint(
            "supersedes_reconciliation_id IS NULL OR supersedes_reconciliation_id != reconciliation_id",
            name="chk_ser_no_self_supersession",
        ),
        sa.CheckConstraint(
            "length(artifact_sha256) = 64 AND NOT (artifact_sha256 GLOB '*[^0-9a-f]*')",
            name="chk_ser_artifact_sha256_format",
        ),
        sa.CheckConstraint(
            "length(target_artifact_sha256) = 64 AND NOT (target_artifact_sha256 GLOB '*[^0-9a-f]*')",
            name="chk_ser_target_sha256_format",
        ),
        sa.CheckConstraint(
            "length(group_digest_sha256) = 64 AND NOT (group_digest_sha256 GLOB '*[^0-9a-f]*')",
            name="chk_ser_group_digest_sha256_format",
        ),
        sa.CheckConstraint(
            "classification IN ('EXACT_EQUIVALENCE_PROVEN', 'LEGACY_REPRODUCED_EQUIVALENT')",
            name="chk_ser_classification",
        ),
        sa.CheckConstraint(
            "reconciled_count >= 2",
            name="chk_ser_reconciled_count",
        ),
        sa.CheckConstraint(
            "json_valid(reconciled_evaluation_ids) AND json_type(reconciled_evaluation_ids) = 'array' AND json_array_length(reconciled_evaluation_ids) = reconciled_count",
            name="chk_ser_eval_ids_json_array",
        ),
        sa.CheckConstraint(
            "json_valid(verified_evaluation_config) AND json_type(verified_evaluation_config) = 'object'",
            name="chk_ser_verified_config_json_obj",
        ),
        sa.CheckConstraint(
            "length(trim(operator_id)) > 0 AND length(trim(operator_id)) <= 128",
            name="chk_ser_operator_nonempty",
        ),
        sa.CheckConstraint(
            "length(trim(audit_reason)) >= 5",
            name="chk_ser_reason_nonempty",
        ),
        sa.CheckConstraint(
            "length(trim(canonical_evaluation_id)) > 0",
            name="chk_ser_canonical_eval_nonempty",
        ),
        sa.CheckConstraint(
            "length(trim(target_structure_id)) > 0 AND length(trim(target_chain_id)) > 0",
            name="chk_ser_target_nonempty",
        ),
        sa.UniqueConstraint(
            "generation_id",
            "candidate_id",
            "prediction_id",
            "target_structure_id",
            "target_chain_id",
            "revision_number",
            name="uq_ser_group_revision",
        ),
        sa.UniqueConstraint(
            "supersedes_reconciliation_id",
            name="uq_ser_single_successor",
        ),
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_ser_single_root
        ON structural_evaluation_reconciliations (
            generation_id,
            candidate_id,
            prediction_id,
            target_structure_id,
            target_chain_id
        )
        WHERE supersedes_reconciliation_id IS NULL
        """
    )
    op.create_index("idx_ser_generation", "structural_evaluation_reconciliations", ["generation_id"])
    op.create_index("idx_ser_candidate", "structural_evaluation_reconciliations", ["candidate_id"])
    op.create_index(
        "idx_ser_lookup",
        "structural_evaluation_reconciliations",
        ["generation_id", "candidate_id", "prediction_id", "target_structure_id", "target_chain_id"],
    )
    op.create_index(
        "idx_ser_canonical_eval",
        "structural_evaluation_reconciliations",
        ["canonical_evaluation_id"],
    )
    op.create_index(
        "idx_ser_group_digest",
        "structural_evaluation_reconciliations",
        ["group_digest_sha256"],
    )

    op.execute("""
        CREATE TRIGGER trg_ser_no_update
        BEFORE UPDATE ON structural_evaluation_reconciliations
        BEGIN
            SELECT RAISE(ABORT, 'structural_evaluation_reconciliations is append-only: UPDATE operations are strictly prohibited');
        END;
    """)
    op.execute("""
        CREATE TRIGGER trg_ser_no_delete
        BEFORE DELETE ON structural_evaluation_reconciliations
        BEGIN
            SELECT RAISE(ABORT, 'structural_evaluation_reconciliations is append-only: DELETE operations are strictly prohibited');
        END;
    """)
    op.execute("""
        CREATE TRIGGER trg_ser_validate_supersession
        BEFORE INSERT ON structural_evaluation_reconciliations
        WHEN NEW.supersedes_reconciliation_id IS NOT NULL
        BEGIN
            SELECT CASE
                WHEN NOT EXISTS (
                    SELECT 1 FROM structural_evaluation_reconciliations parent
                    WHERE parent.reconciliation_id = NEW.supersedes_reconciliation_id
                ) THEN RAISE(ABORT, 'Superseded parent reconciliation_id does not exist')
                WHEN NOT EXISTS (
                    SELECT 1 FROM structural_evaluation_reconciliations parent
                    WHERE parent.reconciliation_id = NEW.supersedes_reconciliation_id
                      AND parent.generation_id = NEW.generation_id
                      AND parent.candidate_id = NEW.candidate_id
                      AND parent.prediction_id = NEW.prediction_id
                      AND parent.target_structure_id = NEW.target_structure_id
                      AND parent.target_chain_id = NEW.target_chain_id
                      AND parent.revision_number = NEW.revision_number - 1
                ) THEN RAISE(ABORT, 'Child revision must match parent scientific identity and equal parent revision_number + 1')
            END;
        END;
    """)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "structural_evaluation_reconciliations" in inspector.get_table_names():
        row_count = bind.execute(
            sa.text("SELECT COUNT(*) FROM structural_evaluation_reconciliations")
        ).scalar_one()
        if row_count > 0:
            raise RuntimeError(
                f"Refusing Alembic downgrade of 'structural_evaluation_reconciliations': "
                f"{row_count} append-only reconciliation audit record(s) exist. "
                "Archive the audit ledger through an explicitly approved archival procedure before rolling back."
            )

    op.execute("DROP TRIGGER IF EXISTS trg_ser_validate_supersession")
    op.execute("DROP TRIGGER IF EXISTS trg_ser_no_delete")
    op.execute("DROP TRIGGER IF EXISTS trg_ser_no_update")

    op.drop_index("idx_ser_group_digest", table_name="structural_evaluation_reconciliations")
    op.drop_index("idx_ser_canonical_eval", table_name="structural_evaluation_reconciliations")
    op.drop_index("idx_ser_lookup", table_name="structural_evaluation_reconciliations")
    op.drop_index("idx_ser_candidate", table_name="structural_evaluation_reconciliations")
    op.drop_index("idx_ser_generation", table_name="structural_evaluation_reconciliations")
    op.execute("DROP INDEX IF EXISTS uq_ser_single_root")
    op.drop_table("structural_evaluation_reconciliations")
