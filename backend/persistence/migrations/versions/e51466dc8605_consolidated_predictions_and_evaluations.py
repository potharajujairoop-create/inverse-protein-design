"""consolidated_predictions_and_evaluations

Revision ID: e51466dc8605
Revises: 5b6a8b1d5927
Create Date: 2026-11-16 21:50:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e51466dc8605"
down_revision: Union[str, None] = "5b6a8b1d5927"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create property_predictions table (Milestone 1C-A)
    op.create_table(
        "property_predictions",
        sa.Column("property_prediction_id", sa.String(length=64), nullable=False),
        sa.Column("candidate_id", sa.String(length=72), nullable=False),
        sa.Column("prediction_type", sa.String(length=32), nullable=False),
        sa.Column("predictor_name", sa.String(length=64), nullable=False),
        sa.Column("predictor_version", sa.String(length=32), nullable=False),
        sa.Column("model_variant", sa.String(length=64), nullable=True),
        sa.Column("checkpoint_version", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("raw_score", sa.Float(), nullable=True),
        sa.Column("normalized_score", sa.Float(), nullable=True),
        sa.Column("auxiliary_score", sa.Float(), nullable=True),
        sa.Column("units", sa.String(length=32), nullable=True),
        sa.Column("higher_is_better", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("method_category", sa.String(length=32), nullable=False, server_default="computational_ml"),
        sa.Column("score_interpretation", sa.Text(), nullable=True),
        sa.Column("is_mock", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("execution_metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("property_prediction_id"),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.candidate_id"],
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "prediction_type IN ('thermostability', 'solubility', 'melting_temperature')",
            name="chk_ppred_type",
        ),
        sa.CheckConstraint(
            "status IN ('predicted', 'skipped', 'failed')",
            name="chk_ppred_status",
        ),
        sa.CheckConstraint(
            "method_category IN ('computational_ml', 'computational_heuristic')",
            name="chk_ppred_category",
        ),
        sa.CheckConstraint(
            "(status = 'predicted' AND raw_score IS NOT NULL) OR (status IN ('failed', 'skipped') AND raw_score IS NULL)",
            name="chk_ppred_raw_score_status",
        ),
        sa.CheckConstraint(
            "normalized_score IS NULL OR (normalized_score >= 0.0 AND normalized_score <= 1.0)",
            name="chk_ppred_norm_range",
        ),
        sa.CheckConstraint(
            "auxiliary_score IS NULL OR (auxiliary_score >= 0.0 AND auxiliary_score <= 1.0)",
            name="chk_ppred_usability_range",
        ),
        sa.CheckConstraint(
            "prediction_type != 'solubility' OR (raw_score IS NULL OR (raw_score >= 0.0 AND raw_score <= 1.0))",
            name="chk_ppred_solubility_range",
        ),
        sa.CheckConstraint(
            "prediction_type != 'melting_temperature' OR (raw_score IS NULL OR (raw_score >= -50.0 AND raw_score <= 150.0))",
            name="chk_ppred_tm_range",
        ),
    )
    with op.batch_alter_table("property_predictions", schema=None) as batch_op:
        batch_op.create_index("idx_ppred_candidate", ["candidate_id"], unique=False)
        batch_op.create_index("idx_ppred_type", ["candidate_id", "prediction_type"], unique=False)
        batch_op.create_index("idx_ppred_lookup", ["candidate_id", "predictor_name", "status"], unique=False)

    # 2. Create structure_predictions table (Milestone 1C-B)
    op.create_table(
        "structure_predictions",
        sa.Column("prediction_id", sa.String(length=64), nullable=False),
        sa.Column("candidate_id", sa.String(length=72), nullable=False),
        sa.Column("predictor_name", sa.String(length=64), nullable=False),
        sa.Column("predictor_version", sa.String(length=32), nullable=False),
        sa.Column("checkpoint_version", sa.String(length=64), nullable=True),
        sa.Column("prediction_parameters", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("output_structure_path", sa.Text(), nullable=True),
        sa.Column("output_structure_format", sa.String(length=16), nullable=True),
        sa.Column("structure_file_sha256", sa.String(length=64), nullable=True),
        sa.Column("mean_plddt", sa.Float(), nullable=True),
        sa.Column("confidence_provenance", sa.String(length=32), nullable=True),
        sa.Column("has_pae", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("pae_matrix_path", sa.Text(), nullable=True),
        sa.Column("is_mock", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("execution_metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("prediction_id"),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.candidate_id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "prediction_id",
            "candidate_id",
            name="uq_spred_prediction_candidate",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'cancelled')",
            name="chk_spred_status",
        ),
        sa.CheckConstraint(
            "output_structure_format IS NULL OR output_structure_format IN ('pdb', 'mmcif')",
            name="chk_spred_format",
        ),
        sa.CheckConstraint(
            "confidence_provenance IS NULL OR confidence_provenance IN ('adapter_verified', 'user_declared', 'unverified')",
            name="chk_spred_confidence_provenance",
        ),
        sa.CheckConstraint(
            "mean_plddt IS NULL OR (mean_plddt >= 0.0 AND mean_plddt <= 100.0)",
            name="chk_spred_plddt_range",
        ),
        sa.CheckConstraint(
            "structure_file_sha256 IS NULL OR (length(structure_file_sha256) = 64 AND NOT (structure_file_sha256 GLOB '*[^0-9a-f]*'))",
            name="chk_spred_structure_sha256_format",
        ),
        sa.CheckConstraint(
            "status != 'completed' OR (output_structure_path IS NOT NULL AND output_structure_format IS NOT NULL)",
            name="chk_spred_completed_artifacts",
        ),
        sa.CheckConstraint(
            "status NOT IN ('pending', 'running') OR (output_structure_path IS NULL AND structure_file_sha256 IS NULL)",
            name="chk_spred_pending_running_no_artifacts",
        ),
    )
    with op.batch_alter_table("structure_predictions", schema=None) as batch_op:
        batch_op.create_index("idx_spred_candidate", ["candidate_id"], unique=False)
        batch_op.create_index("idx_spred_predictor", ["candidate_id", "predictor_name"], unique=False)
        batch_op.create_index("idx_spred_lookup", ["candidate_id", "status"], unique=False)

    # 3. Create structural_evaluations table (Milestone 1C-C)
    op.create_table(
        "structural_evaluations",
        sa.Column("evaluation_id", sa.String(length=64), nullable=False),
        sa.Column("prediction_id", sa.String(length=64), nullable=False),
        sa.Column("candidate_id", sa.String(length=72), nullable=False),
        sa.Column("target_structure_id", sa.String(length=64), nullable=False),
        sa.Column("target_chain_id", sa.String(length=16), nullable=False),
        sa.Column("candidate_chain_id", sa.String(length=16), nullable=True),
        sa.Column("evaluation_status", sa.String(length=32), nullable=False),
        sa.Column("ca_rmsd_angstrom", sa.Float(), nullable=True),
        sa.Column("fixed_alignment_tm_score", sa.Float(), nullable=True),
        sa.Column(
            "tm_score_type",
            sa.String(length=64),
            nullable=False,
            server_default="fixed_alignment_tm_score",
        ),
        sa.Column("d0_angstrom", sa.Float(), nullable=True),
        sa.Column("sequence_identity", sa.Float(), nullable=True),
        sa.Column("valid_coordinate_pair_count", sa.Integer(), nullable=True),
        sa.Column("target_coordinate_coverage", sa.Float(), nullable=True),
        sa.Column("candidate_coordinate_coverage", sa.Float(), nullable=True),
        sa.Column("geometry_valid", sa.Boolean(), nullable=True),
        sa.Column("rotation_matrix", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("translation_vector", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("is_mock", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("skip_reason", sa.Text(), nullable=True),
        sa.Column("warnings_json", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("evaluation_id"),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.candidate_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["prediction_id", "candidate_id"],
            ["structure_predictions.prediction_id", "structure_predictions.candidate_id"],
            ondelete="RESTRICT",
            name="fk_seval_prediction_candidate",
        ),
        sa.CheckConstraint(
            "evaluation_status IN ('evaluated', 'skipped', 'failed')",
            name="chk_seval_status",
        ),
        sa.CheckConstraint(
            "tm_score_type = 'fixed_alignment_tm_score'",
            name="chk_seval_tm_type",
        ),
        sa.CheckConstraint(
            "ca_rmsd_angstrom IS NULL OR ca_rmsd_angstrom >= 0.0",
            name="chk_seval_rmsd_range",
        ),
        sa.CheckConstraint(
            "fixed_alignment_tm_score IS NULL OR (fixed_alignment_tm_score >= 0.0 AND fixed_alignment_tm_score <= 1.0)",
            name="chk_seval_tm_range",
        ),
        sa.CheckConstraint(
            "sequence_identity IS NULL OR (sequence_identity >= 0.0 AND sequence_identity <= 1.0)",
            name="chk_seval_seq_id_range",
        ),
        sa.CheckConstraint(
            "target_coordinate_coverage IS NULL OR (target_coordinate_coverage >= 0.0 AND target_coordinate_coverage <= 1.0)",
            name="chk_seval_target_cov",
        ),
        sa.CheckConstraint(
            "candidate_coordinate_coverage IS NULL OR (candidate_coordinate_coverage >= 0.0 AND candidate_coordinate_coverage <= 1.0)",
            name="chk_seval_cand_cov",
        ),
        sa.CheckConstraint(
            "d0_angstrom IS NULL OR d0_angstrom > 0.0",
            name="chk_seval_d0_range",
        ),
        sa.CheckConstraint(
            "valid_coordinate_pair_count IS NULL OR valid_coordinate_pair_count >= 0",
            name="chk_seval_coord_count",
        ),
        sa.CheckConstraint(
            "geometry_valid IS NULL OR geometry_valid IN (0, 1)",
            name="chk_seval_geom_bool",
        ),
        sa.CheckConstraint(
            "rotation_matrix IS NULL OR json_valid(rotation_matrix)",
            name="chk_seval_rot_json",
        ),
        sa.CheckConstraint(
            "translation_vector IS NULL OR json_valid(translation_vector)",
            name="chk_seval_trans_json",
        ),
        sa.CheckConstraint(
            "warnings_json IS NULL OR json_valid(warnings_json)",
            name="chk_seval_warn_json",
        ),
        sa.CheckConstraint(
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
        sa.CheckConstraint(
            "evaluation_status NOT IN ('failed', 'skipped') OR ("
            "ca_rmsd_angstrom IS NULL AND "
            "fixed_alignment_tm_score IS NULL AND "
            "rotation_matrix IS NULL AND "
            "translation_vector IS NULL"
            ")",
            name="chk_seval_failed_metrics",
        ),
    )
    with op.batch_alter_table("structural_evaluations", schema=None) as batch_op:
        batch_op.create_index("idx_seval_candidate", ["candidate_id"], unique=False)
        batch_op.create_index("idx_seval_prediction", ["prediction_id"], unique=False)
        batch_op.create_index("idx_seval_lookup", ["candidate_id", "evaluation_status"], unique=False)
        batch_op.create_index("idx_seval_target", ["target_structure_id", "target_chain_id"], unique=False)


def downgrade() -> None:
    # Drop in reverse dependency order
    with op.batch_alter_table("structural_evaluations", schema=None) as batch_op:
        batch_op.drop_index("idx_seval_target")
        batch_op.drop_index("idx_seval_lookup")
        batch_op.drop_index("idx_seval_prediction")
        batch_op.drop_index("idx_seval_candidate")

    op.drop_table("structural_evaluations")

    with op.batch_alter_table("structure_predictions", schema=None) as batch_op:
        batch_op.drop_index("idx_spred_lookup")
        batch_op.drop_index("idx_spred_predictor")
        batch_op.drop_index("idx_spred_candidate")

    op.drop_table("structure_predictions")

    with op.batch_alter_table("property_predictions", schema=None) as batch_op:
        batch_op.drop_index("idx_ppred_lookup")
        batch_op.drop_index("idx_ppred_type")
        batch_op.drop_index("idx_ppred_candidate")

    op.drop_table("property_predictions")
