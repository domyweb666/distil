"""add label column to draft_versions（記錄該快照關聯的動作，如潤飾用的風格名）

Revision ID: 0006
Revises: 0005
Create Date: 2026-07-06
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "draft_versions",
        sa.Column("label", sa.String(120), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("draft_versions", "label")
