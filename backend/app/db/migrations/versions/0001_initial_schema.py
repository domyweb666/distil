"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-03-22
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB


revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS \"uuid-ossp\"")
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "notes",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuid_generate_v4()")),
        sa.Column("raw_content", sa.Text, nullable=False),
        sa.Column("processed_text", sa.Text, nullable=True),
        sa.Column("summary", sa.Text, nullable=True),
        sa.Column("source_type", sa.Enum("text", "pdf", "image", "youtube", "podcast", "url", name="sourcetype"), nullable=False, server_default="text"),
        sa.Column("source_url", sa.String(2048), nullable=True),
        sa.Column("file_path", sa.String(1024), nullable=True),
        sa.Column("embedding", sa.Text, nullable=True),  # stored as text, cast to vector in queries
        sa.Column("concept_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("abstract_weight", sa.Float, nullable=False, server_default="0"),
        sa.Column("word_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("status", sa.Enum("pending", "processing", "ready", "error", name="notestatus"), nullable=False, server_default="pending"),
        sa.Column("error_message", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),
    )

    # Add vector column properly
    op.execute("ALTER TABLE notes ADD COLUMN IF NOT EXISTS embedding vector(1536)")
    op.execute("CREATE INDEX IF NOT EXISTS notes_embedding_idx ON notes USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)")

    op.create_table(
        "tags",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuid_generate_v4()")),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
    )
    op.create_index("ix_tags_name", "tags", ["name"])

    op.create_table(
        "note_tags",
        sa.Column("note_id", UUID(as_uuid=True), sa.ForeignKey("notes.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("tag_id", UUID(as_uuid=True), sa.ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("weight", sa.Float, nullable=False, server_default="1.0"),
    )

    op.create_table(
        "connections",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuid_generate_v4()")),
        sa.Column("source_note_id", UUID(as_uuid=True), sa.ForeignKey("notes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_note_id", UUID(as_uuid=True), sa.ForeignKey("notes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("connection_type", sa.String(50), nullable=False),
        sa.Column("strength", sa.Float, nullable=False),
        sa.Column("explanation", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),
        sa.UniqueConstraint("source_note_id", "target_note_id", name="uq_connections_pair"),
    )

    op.create_table(
        "topic_clusters",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuid_generate_v4()")),
        sa.Column("name", sa.String(255), nullable=True),
        sa.Column("concept_score", sa.Float, nullable=False, server_default="0"),
        sa.Column("status", sa.Enum("growing", "ready", "drafted", name="clusterstatus"), nullable=False, server_default="growing"),
        sa.Column("last_updated", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),
    )
    op.execute("ALTER TABLE topic_clusters ADD COLUMN IF NOT EXISTS centroid vector(1536)")
    op.execute("CREATE INDEX IF NOT EXISTS clusters_centroid_idx ON topic_clusters USING hnsw (centroid vector_cosine_ops) WITH (m = 16, ef_construction = 64)")

    op.create_table(
        "topic_cluster_notes",
        sa.Column("cluster_id", UUID(as_uuid=True), sa.ForeignKey("topic_clusters.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("note_id", UUID(as_uuid=True), sa.ForeignKey("notes.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("membership", sa.Float, nullable=False, server_default="1.0"),
    )

    op.create_table(
        "drafts",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuid_generate_v4()")),
        sa.Column("cluster_id", UUID(as_uuid=True), sa.ForeignKey("topic_clusters.id"), nullable=False),
        sa.Column("title", sa.String(500), nullable=True),
        sa.Column("content", sa.Text, nullable=True),
        sa.Column("status", sa.Enum("pending", "generated", "user_editing", "published", name="draftstatus"), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),
    )

    op.create_table(
        "notifications",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuid_generate_v4()")),
        sa.Column("type", sa.Enum("article_ready", "new_connection", "processing_complete", "error", name="notificationtype"), nullable=False),
        sa.Column("payload", JSONB, nullable=False, server_default="{}"),
        sa.Column("read", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),
    )


def downgrade() -> None:
    op.drop_table("notifications")
    op.drop_table("drafts")
    op.drop_table("topic_cluster_notes")
    op.drop_table("topic_clusters")
    op.drop_table("connections")
    op.drop_table("note_tags")
    op.drop_table("tags")
    op.drop_table("notes")
    op.execute("DROP TYPE IF EXISTS notificationtype")
    op.execute("DROP TYPE IF EXISTS draftstatus")
    op.execute("DROP TYPE IF EXISTS clusterstatus")
    op.execute("DROP TYPE IF EXISTS notestatus")
    op.execute("DROP TYPE IF EXISTS sourcetype")
