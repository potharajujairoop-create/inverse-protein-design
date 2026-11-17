"""add_structural_evaluation_artifact_payload

Revision ID: f7a281c901e4
Revises: e51466dc8605
Create Date: 2026-11-17 02:30:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f7a281c901e4"
down_revision: Union[str, None] = "e51466dc8605"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("structural_evaluations", schema=None) as batch_op:
        batch_op.add_column(sa.Column("artifact_bytes", sa.LargeBinary(), nullable=True))
        batch_op.add_column(sa.Column("artifact_sha256", sa.String(length=64), nullable=True))
        batch_op.create_index("idx_seval_artifact_sha256", ["artifact_sha256"], unique=False)
        batch_op.create_check_constraint(
            "chk_seval_artifact_sha256_format",
            "artifact_sha256 IS NULL OR (length(artifact_sha256) = 64 AND NOT (artifact_sha256 GLOB '*[^0-9a-f]*'))",
        )
        batch_op.create_check_constraint(
            "chk_seval_artifact_payload_sha256_coexistence",
            "(artifact_bytes IS NULL AND artifact_sha256 IS NULL) OR (artifact_bytes IS NOT NULL AND artifact_sha256 IS NOT NULL)",
        )


def downgrade() -> None:
    with op.batch_alter_table("structural_evaluations", schema=None) as batch_op:
        batch_op.drop_constraint("chk_seval_artifact_payload_sha256_coexistence", type_="check")
        batch_op.drop_constraint("chk_seval_artifact_sha256_format", type_="check")
        batch_op.drop_index("idx_seval_artifact_sha256")
        batch_op.drop_column("artifact_sha256")
        batch_op.drop_column("artifact_bytes")
