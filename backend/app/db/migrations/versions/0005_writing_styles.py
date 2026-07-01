"""add writing_styles table

Revision ID: 0005
Revises: 0004
Create Date: 2026-07-01
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "writing_styles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(100), nullable=True),
        sa.Column("sample_text", sa.Text, nullable=True),
        sa.Column("sample_char_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("style_profile", sa.JSON, nullable=True),
        sa.Column("readiness", sa.Float, nullable=False, server_default="0"),
        sa.Column("readiness_note", sa.Text, nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("created_at", sa.String(32), nullable=False),
        sa.Column("updated_at", sa.String(32), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("writing_styles")
