"""add_cohort_fingerprint_and_composite_fk

Revision ID: b4e8c1f302d9
Revises: a3f9e2b104c8
Create Date: 2026-11-19 04:45:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b4e8c1f302d9"
down_revision: Union[str, None] = "a3f9e2b104c8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Update ranking_runs: add cohort_fingerprint and unique constraint on (ranking_run_id, generation_id)
    with op.batch_alter_table("ranking_runs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("cohort_fingerprint", sa.String(length=64), nullable=True))
        batch_op.create_unique_constraint("uq_ranking_runs_run_gen", ["ranking_run_id", "generation_id"])

    # 2. Update candidate_ranking_results: add composite foreign key referencing ranking_runs(ranking_run_id, generation_id)
    with op.batch_alter_table("candidate_ranking_results", schema=None) as batch_op:
        batch_op.create_foreign_key(
            "fk_crank_run_generation",
            "ranking_runs",
            ["ranking_run_id", "generation_id"],
            ["ranking_run_id", "generation_id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    # 1. Remove composite foreign key from candidate_ranking_results
    with op.batch_alter_table("candidate_ranking_results", schema=None) as batch_op:
        batch_op.drop_constraint("fk_crank_run_generation", type_="foreignkey")

    # 2. Remove unique constraint and cohort_fingerprint from ranking_runs
    with op.batch_alter_table("ranking_runs", schema=None) as batch_op:
        batch_op.drop_constraint("uq_ranking_runs_run_gen", type_="unique")
        batch_op.drop_column("cohort_fingerprint")
