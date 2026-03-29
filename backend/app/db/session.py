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

    # 建立 pgvector extension
    async with _engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))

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
    new_columns = [
        ("notes", "title", "TEXT"),
        ("notes", "error_message", "TEXT"),
        ("notes", "text_cleaned", "BOOLEAN"),
    ]
    for table, column, col_type in new_columns:
        try:
            async with _engine.begin() as conn:
                await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}"))
        except Exception:
            pass  # 欄位已存在，正常跳過

    # 做法 A（全真）：NULL 視為「尚未經清理文字流程」— 須跑清理／正規化後才會進 Stage 1
    try:
        async with _engine.begin() as conn:
            await conn.execute(text("UPDATE notes SET text_cleaned = false WHERE text_cleaned IS NULL"))
    except Exception:
        pass

    # Step 3: 建立索引，加速刪除和查詢
    indexes = [
        "CREATE INDEX IF NOT EXISTS idx_connections_source ON connections(source_note_id)",
        "CREATE INDEX IF NOT EXISTS idx_connections_target ON connections(target_note_id)",
        "CREATE INDEX IF NOT EXISTS idx_cluster_notes_note ON topic_cluster_notes(note_id)",
        "CREATE INDEX IF NOT EXISTS idx_cluster_notes_cluster ON topic_cluster_notes(cluster_id)",
        "CREATE INDEX IF NOT EXISTS idx_note_tags_note ON note_tags(note_id)",
        "CREATE INDEX IF NOT EXISTS idx_notes_status ON notes(status)",
        "CREATE INDEX IF NOT EXISTS idx_notes_embedding ON notes(status) WHERE embedding IS NULL",
    ]
    async with _engine.begin() as conn:
        for idx_sql in indexes:
            try:
                await conn.execute(text(idx_sql))
            except Exception:
                pass
