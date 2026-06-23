"""
Plan B 階段 3a：Leiden 領域 / 子題自動命名。

把 leiden_communities 裡 name=NULL 的領域 / 子題，抽幾則代表筆記丟給 LLM
命名（4–8 字繁中）。LLM 一律走統一入口 run_once（CLAUDE.md 風格鐵律 #2），
模型用便宜的 analyzer_model（Haiku）。

只動 leiden_communities.name 一欄；不碰 assignment、不碰舊 cluster / draft。
"""
import asyncio
import logging

import zhconv
from sqlalchemy import text

from app.config import settings
from app.db.session import AsyncSessionLocal
from app.services.ai.claude_code_client import run_once

logger = logging.getLogger(__name__)

_NAME_SEM: "asyncio.Semaphore | None" = None
LEVEL_COL = {"domain": "domain_idx", "subtopic": "subtopic_idx"}
SAMPLE_NOTES = 6


def _sem() -> asyncio.Semaphore:
    global _NAME_SEM
    if _NAME_SEM is None:
        _NAME_SEM = asyncio.Semaphore(5)
    return _NAME_SEM


async def _name_one(level: str, idx: int) -> None:
    col = LEVEL_COL[level]
    async with _sem():
        try:
            async with AsyncSessionLocal() as db:
                rows = (await db.execute(text(f"""
                    SELECT n.title, n.summary
                    FROM leiden_assignments la
                    JOIN notes n ON n.id = la.note_id
                    WHERE la.{col} = :idx
                    ORDER BY (la.source = 'leiden') DESC
                    LIMIT :k
                """), {"idx": idx, "k": SAMPLE_NOTES})).all()
                if not rows:
                    return

                block = "\n".join(
                    f"- {(t or '(untitled)')}: {(s or '')[:100]}" for t, s in rows
                )
                kind = "領域（較大的主題範疇）" if level == "domain" else "子題（領域底下的細分主題）"
                prompt = (
                    f"以下是同一{kind}的筆記摘要，請用 4–8 個繁體中文字（台灣用字）為此群命名，"
                    "只回傳名稱，不加任何說明。禁止使用簡體字，若素材含簡體請轉為繁體再命名：\n\n"
                    + block
                )
                raw = await run_once(prompt, model=settings.analyzer_model, max_tokens=32)
                name = zhconv.convert((raw or "").strip(), "zh-hant")[:100]
                if not name:
                    return
                await db.execute(
                    text("UPDATE leiden_communities SET name = :nm "
                         "WHERE level = :lv AND idx = :idx"),
                    {"nm": name, "lv": level, "idx": idx},
                )
                await db.commit()
                logger.info("Leiden %s %s 命名: %s", level, idx, name)
        except Exception as exc:
            logger.error("命名 %s %s 失敗: %s", level, idx, exc)


async def name_all_communities(only_unnamed: bool = True) -> int:
    """命名所有（或僅未命名的）領域 / 子題。回傳處理數量。"""
    async with AsyncSessionLocal() as db:
        q = "SELECT level, idx FROM leiden_communities"
        if only_unnamed:
            q += " WHERE name IS NULL"
        rows = (await db.execute(text(q))).all()

    await asyncio.gather(*[_name_one(lv, int(idx)) for lv, idx in rows])
    return len(rows)
