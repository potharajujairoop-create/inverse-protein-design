"""add_pareto_ranking_tables

Revision ID: a3f9e2b104c8
Revises: f7a281c901e4
Create Date: 2026-11-19 04:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a3f9e2b104c8"
down_revision: Union[str, None] = "f7a281c901e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create ranking_runs table
    op.create_table(
        "ranking_runs",
        sa.Column("ranking_run_id", sa.String(length=64), nullable=False),
        sa.Column("generation_id", sa.String(length=64), nullable=False),
        sa.Column("profile_id", sa.String(length=64), nullable=False),
        sa.Column("profile_name", sa.String(length=128), nullable=False),
        sa.Column("algorithm_version", sa.String(length=32), nullable=False, server_default="deb_fast_non_dominated_sort_v1"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="completed"),
        sa.Column("total_candidates", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unique_sequences", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("eligible_candidates", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ineligible_candidates", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_fronts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("front_counts", sa.JSON(), nullable=True),
        sa.Column("allow_mock", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("warnings", sa.JSON(), nullable=True),
        sa.Column("execution_metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("ranking_run_id"),
        sa.ForeignKeyConstraint(
            ["generation_id"],
            ["generations.generation_id"],
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "status IN ('completed', 'failed', 'no_eligible_candidates')",
            name="chk_ranking_run_status",
        ),
        sa.CheckConstraint("total_candidates >= 0", name="chk_ranking_run_total_cands"),
        sa.CheckConstraint("unique_sequences >= 0", name="chk_ranking_run_unique_seqs"),
        sa.CheckConstraint("eligible_candidates >= 0", name="chk_ranking_run_eligible_cands"),
        sa.CheckConstraint("ineligible_candidates >= 0", name="chk_ranking_run_ineligible_cands"),
        sa.CheckConstraint("total_fronts >= 0", name="chk_ranking_run_total_fronts"),
    )
    with op.batch_alter_table("ranking_runs", schema=None) as batch_op:
        batch_op.create_index("idx_ranking_runs_gen", ["generation_id"], unique=False)
        batch_op.create_index("idx_ranking_runs_created", ["created_at"], unique=False)

    # 2. Create candidate_ranking_results table
    op.create_table(
        "candidate_ranking_results",
        sa.Column("ranking_result_id", sa.String(length=64), nullable=False),
        sa.Column("ranking_run_id", sa.String(length=64), nullable=False),
        sa.Column("generation_id", sa.String(length=64), nullable=False),
        sa.Column("candidate_id", sa.String(length=72), nullable=False),
        sa.Column("sequence_sha256", sa.String(length=64), nullable=False),
        sa.Column("sequence_length", sa.Integer(), nullable=False),
        sa.Column("pareto_rank", sa.Integer(), nullable=True),
        sa.Column("pareto_status", sa.String(length=32), nullable=False),
        sa.Column("eligibility_status", sa.String(length=32), nullable=False),
        sa.Column("exclusion_reason", sa.Text(), nullable=True),
        sa.Column("solubility_score", sa.Float(), nullable=True),
        sa.Column("melting_temperature_score", sa.Float(), nullable=True),
        sa.Column("raw_objectives", sa.JSON(), nullable=True),
        sa.Column("missing_objectives", sa.JSON(), nullable=True),
        sa.Column("occurrence_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_duplicate", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("aggregated_candidate_ids", sa.JSON(), nullable=True),
        sa.Column("source_models", sa.JSON(), nullable=True),
        sa.Column("is_mock", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("provenance_snapshot", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("ranking_result_id"),
        sa.ForeignKeyConstraint(
            ["ranking_run_id"],
            ["ranking_runs.ranking_run_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.candidate_id"],
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "pareto_status IN ('pareto_optimal', 'dominated', 'unranked')",
            name="chk_crank_pareto_status",
        ),
        sa.CheckConstraint(
            "eligibility_status IN ('eligible', 'ineligible')",
            name="chk_crank_elig_status",
        ),
        sa.CheckConstraint(
            "(eligibility_status = 'eligible' AND pareto_rank IS NOT NULL) OR (eligibility_status = 'ineligible' AND pareto_rank IS NULL)",
            name="chk_crank_elig_rank_consistency",
        ),
        sa.CheckConstraint("occurrence_count >= 1", name="chk_crank_occurrence_count"),
    )
    with op.batch_alter_table("candidate_ranking_results", schema=None) as batch_op:
        batch_op.create_index("idx_crank_run", ["ranking_run_id"], unique=False)
        batch_op.create_index("idx_crank_cand", ["candidate_id"], unique=False)
        batch_op.create_index("idx_crank_lookup", ["ranking_run_id", "pareto_rank"], unique=False)
        batch_op.create_index("idx_crank_gen", ["generation_id"], unique=False)


def downgrade() -> None:
    op.drop_table("candidate_ranking_results")
    op.drop_table("ranking_runs")
