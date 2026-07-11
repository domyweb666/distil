"""一次性搬遷：Postgres(pgvector) → SQLite(sqlite-vec)。

用法（在 backend/ 下）：
    .venv/Scripts/python -X utf8 scripts/migrate_pg_to_sqlite.py            # 試跑（dry-run，只報表）
    .venv/Scripts/python -X utf8 scripts/migrate_pg_to_sqlite.py --apply    # 真搬
    .venv/Scripts/python -X utf8 scripts/migrate_pg_to_sqlite.py --apply --force  # 目標已存在時覆蓋

- 來源：--pg-url，預設 docker-compose 的 postgresql://ainote:ainote_pass@localhost:5432/ainote
- 目標：app 設定的 database_url（config.py fallback = data_dir/ainote.db）
- schema 由 Base.metadata.create_all 建（與 init_db 同源），只搬兩邊都有的欄位
- vector 欄位（notes.embedding / *_clusters.centroid）從 pgvector 文字表示
  轉成 float32 BLOB；搬完逐表核對筆數 + 抽驗向量維度
- 需要 asyncpg（Postgres 時代裝的還在 venv；requirements 已不含它，屬一次性工具）
"""
import argparse
import asyncio
import json
import sys
import uuid as uuid_mod
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

BATCH = 1000
DEFAULT_PG = "postgresql://ainote:ainote_pass@localhost:5432/ainote"
SKIP_TABLES = {"alembic_version"}


def _convert(value, is_vector: bool):
    from app.db.vector_sqlite import serialize_vector
    if value is None:
        return None
    if is_vector:
        if isinstance(value, str):  # pgvector 文字表示 "[0.1,0.2,...]"
            value = json.loads(value)
        return serialize_vector(list(value))
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, uuid_mod.UUID):
        return str(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


async def _pg_columns(conn, table: str) -> list[str]:
    rows = await conn.fetch(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema='public' AND table_name=$1", table)
    return [r[0] for r in rows]


async def run(pg_url: str, apply: bool, force: bool) -> int:
    try:
        import asyncpg
    except ImportError:
        print("需要 asyncpg（一次性工具）：.venv/Scripts/python -m pip install asyncpg")
        return 1

    from app.config import settings
    from app.db.session import Base
    from app.db.vector_sqlite import Vector, setup_sqlite_connection
    from app import models  # noqa: F401
    from sqlalchemy import create_engine, event, text

    target_url = settings.database_url
    if not target_url.startswith("sqlite"):
        print(f"目標不是 SQLite（{target_url}），中止。請確認 DATABASE_URL 未指向 Postgres。")
        return 1
    db_path = Path(target_url.split("///", 1)[1])
    if db_path.exists() and apply and not force:
        print(f"目標已存在：{db_path}\n確定要覆蓋請加 --force（會先改名成 .bak 保留）。")
        return 1

    pg = await asyncpg.connect(pg_url)
    print(f"來源 Postgres：{pg_url}")
    print(f"目標 SQLite：{db_path}{'' if apply else '（dry-run，不寫入）'}\n")

    if apply and db_path.exists():
        bak = db_path.with_suffix(".db.bak")
        if bak.exists():
            bak.unlink()
        db_path.rename(bak)
        print(f"既有目標已改名保留：{bak}")

    engine = None
    if apply:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(f"sqlite:///{db_path.as_posix()}")
        event.listen(engine, "connect", setup_sqlite_connection)
        Base.metadata.create_all(engine)

    total_rows = 0
    report: list[tuple[str, int, int]] = []
    for table in Base.metadata.sorted_tables:
        name = table.name
        if name in SKIP_TABLES:
            continue
        pg_cols = await _pg_columns(pg, name)
        if not pg_cols:
            report.append((name, 0, 0))
            continue
        cols = [c.name for c in table.columns if c.name in pg_cols]
        vector_flags = [isinstance(table.columns[c].type, Vector) for c in cols]
        src_count = await pg.fetchval(f'SELECT COUNT(*) FROM "{name}"')

        copied = 0
        if apply and src_count:
            col_sql = ", ".join(f'"{c}"' for c in cols)
            placeholders = ", ".join(f":{c}" for c in cols)
            insert_sql = text(f'INSERT OR REPLACE INTO "{name}" ({col_sql}) VALUES ({placeholders})')
            with engine.begin() as sconn:
                async with pg.transaction():
                    batch = []
                    async for rec in pg.cursor(f'SELECT {col_sql} FROM "{name}"'):
                        batch.append({c: _convert(rec[i], vector_flags[i])
                                      for i, c in enumerate(cols)})
                        if len(batch) >= BATCH:
                            sconn.execute(insert_sql, batch)
                            copied += len(batch)
                            batch = []
                    if batch:
                        sconn.execute(insert_sql, batch)
                        copied += len(batch)
        total_rows += copied
        report.append((name, int(src_count), copied))
        print(f"  {name:24s} 來源 {src_count:>7,d}  {'已搬 ' + format(copied, ',d') if apply else ''}")

    await pg.close()

    if apply:
        print("\n── 核對 ──")
        ok = True
        with engine.connect() as sconn:
            for name, src, _ in report:
                dst = sconn.execute(text(f'SELECT COUNT(*) FROM "{name}"')).scalar()
                mark = "✓" if dst == src else "✗"
                if dst != src:
                    ok = False
                print(f"  {mark} {name:24s} {src:,d} → {dst:,d}")
            # 抽驗向量：維度正確 + 自身 cosine 距離為 0
            row = sconn.execute(text(
                "SELECT embedding, vec_distance_cosine(embedding, embedding) "
                "FROM notes WHERE embedding IS NOT NULL LIMIT 1")).first()
            if row is not None:
                dim = len(row[0]) // 4
                print(f"  向量抽驗：dim={dim}, self-distance={row[1]}")
                ok = ok and dim == 1536 and abs(row[1]) < 1e-6
        engine.dispose()
        print(f"\n{'✅ 全部一致' if ok else '❌ 有不一致，勿切換'}：共 {total_rows:,d} 列 → {db_path}")
        return 0 if ok else 2
    print(f"\ndry-run 完成（來源共 {sum(s for _, s, _ in report):,d} 列）。加 --apply 執行搬遷。")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pg-url", default=DEFAULT_PG)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    raise SystemExit(asyncio.run(run(a.pg_url, a.apply, a.force)))
