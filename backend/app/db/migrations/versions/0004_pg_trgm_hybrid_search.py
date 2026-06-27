"""enable pg_trgm + GIN trigram indexes for hybrid keyword recall

借鑑 CodeGraph 的「向量 + 全文」混合召回。中文無空格，tsvector 斷詞不可靠，
改用 pg_trgm（字元三連）— 對書名／人名／專有名詞召回最準，並讓既有 ILIKE 查詢走索引。

Revision ID: 0004
Revises: 0003
Create Date: 2026-06-27
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    # title / summary 為專有名詞密度最高、長度有界的欄位 — trigram 召回主力。
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_notes_title_trgm "
        "ON notes USING gin (title gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_notes_summary_trgm "
        "ON notes USING gin (summary gin_trgm_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_notes_summary_trgm")
    op.execute("DROP INDEX IF EXISTS ix_notes_title_trgm")
    # 不 DROP EXTENSION pg_trgm：可能有其他物件依賴，保留無害。
