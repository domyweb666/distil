from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def _make_engine():
    from app.config import settings
    return create_async_engine(
        settings.database_url,
        echo=False,
    )


def _make_session_factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


# These are recreated if the data dir changes (via restart)
_engine = _make_engine()
_session_factory = _make_session_factory(_engine)
AsyncSessionLocal = _session_factory


async def get_db():
    session = AsyncSessionLocal()
    try:
        yield session
    except GeneratorExit:
        pass
    finally:
        try:
            await session.close()
        except Exception:
            pass


async def init_db():
    """Create all tables on startup, and migrate new columns if needed."""
    from sqlalchemy import text
    # Ensure all models are registered on Base.metadata before create_all
    from app import models  # noqa: F401

    # 建立 pgvector / pg_trgm extension（僅 PostgreSQL；SQLite 無此功能，跳過即可）
    # pg_trgm 供混合召回與搜尋框的 similarity()；缺了它 /api/v1/search 會直接 500
    for ext_sql in (
        "CREATE EXTENSION IF NOT EXISTS vector",
        "CREATE EXTENSION IF NOT EXISTS pg_trgm",
    ):
        try:
            async with _engine.begin() as conn:
                await conn.execute(text(ext_sql))
        except Exception:
            pass

    # Step 0: migrate drafts table to allow nullable cluster_id (must happen BEFORE create_all)
    try:
        async with _engine.begin() as conn:
            # Check if drafts table exists and has the old NOT NULL constraint
            result = await conn.execute(text("SELECT sql FROM sqlite_master WHERE type='table' AND name='drafts'"))
            row = result.fetchone()
            if row and row[0] and "cluster_id" in row[0] and "NOT NULL" in row[0].upper():
                # Recreate table with nullable cluster_id
                await conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS drafts_new (
                        id VARCHAR(36) PRIMARY KEY,
                        cluster_id VARCHAR(36) REFERENCES topic_clusters(id),
                        title VARCHAR(500),
                        content TEXT,
                        status VARCHAR(20) DEFAULT 'pending',
                        created_at VARCHAR(32),
                        updated_at VARCHAR(32)
                    )
                """))
                await conn.execute(text("INSERT OR IGNORE INTO drafts_new SELECT * FROM drafts"))
                await conn.execute(text("DROP TABLE drafts"))
                await conn.execute(text("ALTER TABLE drafts_new RENAME TO drafts"))
    except Exception:
        pass  # 已是新格式，跳過

    # Step 1: create tables
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Step 2: add new columns in separate connections (each ALTER TABLE is its own tx)
    import logging
    _mig_logger = logging.getLogger(__name__)

    new_columns = [
        ("notes", "title", "TEXT"),
        ("notes", "error_message", "TEXT"),
        ("notes", "text_cleaned", "BOOLEAN"),
        ("notes", "content_hash", "VARCHAR(64)"),
        ("drafts", "draft_type", "VARCHAR(20) DEFAULT 'article'"),
        ("drafts", "cluster_ids", "JSON"),
        ("drafts", "meta", "JSON"),
        ("topic_clusters", "supercluster_id", "VARCHAR(36)"),
        ("superclusters", "coverage_report", "JSON"),
        ("superclusters", "coverage_generated_at", "VARCHAR(32)"),
        ("leiden_communities", "domain_idx", "INTEGER"),
        # 0006 只進了 alembic 軌、沒進這裡；啟動流程不跑 alembic，沒手動升級過的 DB
        # 會讓草稿生成寫 label 時 UndefinedColumn。補上兜底（schema 真相是 init_db）。
        ("draft_versions", "label", "VARCHAR(120)"),
    ]
    for table, column, col_type in new_columns:
        try:
            async with _engine.begin() as conn:
                await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}"))
            _mig_logger.info("Migration: added column %s.%s (%s)", table, column, col_type)
        except Exception as exc:
            if "duplicate column" in str(exc).lower() or "already exists" in str(exc).lower():
                pass  # 欄位已存在，正常跳過
            else:
                _mig_logger.warning("Migration: failed to add %s.%s: %s", table, column, exc)

    # 確保 text_cleaned 欄位存在後，設定初始值：
    # - NULL → false（尚未經清理文字流程）
    # - 已完成分析的 ready 筆記 → true（舊版程式碼下已成功處理，應標記為已清理）
    try:
        async with _engine.begin() as conn:
            await conn.execute(text("UPDATE notes SET text_cleaned = false WHERE text_cleaned IS NULL"))
            # 已完成分析的筆記（status=ready）顯然已清理過，確保標為 true
            result = await conn.execute(
                text("UPDATE notes SET text_cleaned = true WHERE status = 'ready' AND text_cleaned = false")
            )
            if result.rowcount:
                _mig_logger.info("Migration: marked %d ready notes as text_cleaned=true", result.rowcount)
    except Exception as exc:
        _mig_logger.warning("Migration: failed to update text_cleaned defaults: %s", exc)

    # Step 2b: 回填既有筆記的 content_hash（統一匯入去重用）。
    # Python 端計算（SQLite 無 sha256，故不走 SQL），分批處理；空內容存 '' 避免重掃無限迴圈。
    try:
        from app.services.ingestion.text_cleaner import content_hash as _chash
        total_filled = 0
        while True:
            async with _engine.begin() as conn:
                rows = (await conn.execute(
                    text("SELECT id, raw_content FROM notes WHERE content_hash IS NULL LIMIT 500")
                )).fetchall()
                if not rows:
                    break
                params = [{"h": (_chash(raw or "") or ""), "id": rid} for rid, raw in rows]
                # 一次 executemany，避免逐筆 round-trip（近萬筆時明顯較快）
                await conn.execute(text("UPDATE notes SET content_hash = :h WHERE id = :id"), params)
                total_filled += len(rows)
                if len(rows) < 500:
                    break
        if total_filled:
            _mig_logger.info("Migration: backfilled content_hash for %d notes", total_filled)
    except Exception as exc:
        _mig_logger.warning("Migration: content_hash backfill failed: %s", exc)

    # Step 3: 建立索引，加速刪除和查詢
    indexes = [
        "CREATE INDEX IF NOT EXISTS idx_connections_source ON connections(source_note_id)",
        "CREATE INDEX IF NOT EXISTS idx_connections_target ON connections(target_note_id)",
        "CREATE INDEX IF NOT EXISTS idx_cluster_notes_note ON topic_cluster_notes(note_id)",
        "CREATE INDEX IF NOT EXISTS idx_cluster_notes_cluster ON topic_cluster_notes(cluster_id)",
        "CREATE INDEX IF NOT EXISTS idx_note_tags_note ON note_tags(note_id)",
        "CREATE INDEX IF NOT EXISTS idx_notes_status ON notes(status)",
        "CREATE INDEX IF NOT EXISTS idx_notes_content_hash ON notes(content_hash)",
        "CREATE INDEX IF NOT EXISTS idx_notes_text_cleaned ON notes(text_cleaned)",
        "CREATE INDEX IF NOT EXISTS idx_notes_status_cleaned ON notes(status, text_cleaned)",
        "CREATE INDEX IF NOT EXISTS idx_notes_embedding ON notes(status) WHERE embedding IS NULL",
        "CREATE INDEX IF NOT EXISTS idx_notes_created_at ON notes(created_at)",
        "CREATE INDEX IF NOT EXISTS idx_notes_updated_at ON notes(updated_at)",
        "CREATE INDEX IF NOT EXISTS ix_notes_title_trgm ON notes USING gin (title gin_trgm_ops)",
        "CREATE INDEX IF NOT EXISTS ix_notes_summary_trgm ON notes USING gin (summary gin_trgm_ops)",
        # HNSW 向量索引：alembic 0001 有定義但實際 DB 靠 create_all 建表、沒跑過 migration，這裡兜底
        "CREATE INDEX IF NOT EXISTS notes_embedding_idx ON notes USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)",
        "CREATE INDEX IF NOT EXISTS clusters_centroid_idx ON topic_clusters USING hnsw (centroid vector_cosine_ops) WITH (m = 16, ef_construction = 64)",
        "CREATE INDEX IF NOT EXISTS idx_drafts_status_type ON drafts(status, draft_type)",
        "CREATE INDEX IF NOT EXISTS idx_drafts_cluster ON drafts(cluster_id)",
        "CREATE INDEX IF NOT EXISTS idx_clusters_status ON topic_clusters(status)",
        "CREATE INDEX IF NOT EXISTS idx_clusters_concept_score ON topic_clusters(concept_score)",
        "CREATE INDEX IF NOT EXISTS idx_clusters_supercluster ON topic_clusters(supercluster_id)",
        "CREATE INDEX IF NOT EXISTS idx_learning_paths_sc ON learning_paths(supercluster_id)",
        "CREATE INDEX IF NOT EXISTS idx_draft_prereq_source ON draft_prerequisites(source_draft_id)",
        "CREATE INDEX IF NOT EXISTS idx_draft_prereq_target ON draft_prerequisites(target_draft_id)",
    ]
    async with _engine.begin() as conn:
        for idx_sql in indexes:
            try:
                await conn.execute(text(idx_sql))
            except Exception:
                pass
