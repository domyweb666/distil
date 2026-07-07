"""
混合召回 + 2 階段語意連結偵測：
  Phase 1: 向量(pgvector) + 關鍵字(pg_trgm) 召回候選，RRF 融合
  Phase 2: 僅向量建連結（省呼叫）或 Claude 批次驗證
"""
import json
import logging
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.config import settings
from app.models.note import Note
from app.models.connection import Connection
from app.services.vector_search import find_similar_notes
from app.services.keyword_search import find_notes_by_keyword, reciprocal_rank_fusion
from app.services.ai.llm_prompts import BATCH_VERIFY_PROMPT
from app.services.ai.claude_code_client import run_once

logger = logging.getLogger(__name__)


async def _recall_candidates(db: AsyncSession, note: Note) -> list[dict]:
    """混合召回：向量通道 + 關鍵字通道，RRF 融合後截斷到 max_connections_per_note。

    向量補語意相近、關鍵字補字面共現（專有名詞／書名／人名）。關鍵字通道
    可由 config 旗標關閉，關閉時等同舊的純向量召回。回傳的每筆含
    summary / processed_text（供 LLM 驗證）與 similarity（供 strength）。
    """
    cap = settings.max_connections_per_note
    over = max(cap * 2, cap)

    vector_hits = await find_similar_notes(
        db,
        embedding=note.embedding,
        exclude_id=note.id,
        threshold=settings.connection_similarity_threshold,
        top_k=over,
    )

    keyword_hits: list[dict] = []
    if settings.connector_hybrid_keyword:
        query_text = " ".join(
            p for p in (note.title, note.summary) if p
        ).strip() or (note.processed_text or note.raw_content or "")[:300]
        try:
            # SAVEPOINT 隔離：關鍵字查詢若失敗（如 pg_trgm 尚未安裝／migration 0004 未跑），
            # 只回滾到此 savepoint，不波及外層 worker 交易與 note 狀態機。
            async with db.begin_nested():
                keyword_hits = await find_notes_by_keyword(
                    db,
                    query_text=query_text,
                    exclude_id=note.id,
                    threshold=settings.connector_keyword_threshold,
                    top_k=over,
                )
        except Exception as exc:
            logger.warning("keyword recall channel unavailable, falling back to vector-only: %s", exc)
            keyword_hits = []

    # 純向量（關鍵字通道關閉或無命中）→ 直接沿用，省去融合開銷
    if not keyword_hits:
        return vector_hits[:cap]

    # 合併兩通道的中繼資料
    meta: dict[str, dict] = {}
    for c in vector_hits:
        meta[c["id"]] = {
            "id": c["id"],
            "summary": c.get("summary"),
            "processed_text": c.get("processed_text"),
            "vector_sim": float(c.get("similarity", 0.0)),
            "kw_score": 0.0,
        }
    for c in keyword_hits:
        m = meta.setdefault(c["id"], {
            "id": c["id"],
            "summary": c.get("summary"),
            "processed_text": c.get("processed_text"),
            "vector_sim": 0.0,
            "kw_score": 0.0,
        })
        m["kw_score"] = float(c.get("kw_score", 0.0))
        if m.get("summary") is None:
            m["summary"] = c.get("summary")
        if m.get("processed_text") is None:
            m["processed_text"] = c.get("processed_text")

    fused = reciprocal_rank_fusion(
        [[c["id"] for c in vector_hits], [c["id"] for c in keyword_hits]]
    )
    ordered_ids = sorted(fused, key=lambda i: fused[i], reverse=True)[:cap]

    out: list[dict] = []
    for cid in ordered_ids:
        m = meta[cid]
        # strength 取兩通道較強者：向量 cosine 與 trigram 字面相似不同尺度，
        # 純關鍵字命中(向量為 0)會落在較低強度，符合「字面共現是較弱訊號」。
        m["similarity"] = max(m["vector_sim"], m["kw_score"])
        m["keyword_only"] = m["vector_sim"] == 0.0
        out.append(m)
    return out


async def detect_connections(db: AsyncSession, note: Note, token_stats: dict | None = None):
    if note.embedding is None:
        return

    # Phase 1: 混合召回（向量 + 關鍵字，RRF 融合）
    candidates = await _recall_candidates(db, note)

    if not candidates:
        return

    # Phase 2a：僅向量（省呼叫）— 略過 Claude 逐對驗證
    if settings.skip_connector_llm_verification:
        for candidate in candidates:
            existing = await db.execute(
                select(Connection).where(
                    (
                        (Connection.source_note_id == note.id) & (Connection.target_note_id == candidate["id"])
                    )
                    | (
                        (Connection.source_note_id == candidate["id"]) & (Connection.target_note_id == note.id)
                    )
                )
            )
            if existing.scalar_one_or_none():
                continue
            sim = float(candidate.get("similarity", 0.5))
            if candidate.get("keyword_only"):
                conn_type = "keyword"
                explanation = "（依關鍵字／專有名詞字面共現建立，未經 LLM 驗證；可於設定關閉「略過連結驗證」恢復）"
            else:
                conn_type = "semantic"
                explanation = "（僅依向量相似度建立，未經 LLM 驗證；可於設定關閉「略過連結驗證」恢復）"
            db.add(
                Connection(
                    source_note_id=note.id,
                    target_note_id=candidate["id"],
                    connection_type=conn_type,
                    strength=min(1.0, max(0.0, sim)),
                    explanation=explanation,
                )
            )
        await db.flush()
        return

    # Phase 2b: Claude batch verification — all candidates in a single call
    note_text = note.summary or (note.processed_text or note.raw_content or "")[:500]

    # Filter out already-connected candidates first
    to_verify = []
    for candidate in candidates:
        existing = await db.execute(
            select(Connection).where(
                (
                    (Connection.source_note_id == note.id) & (Connection.target_note_id == candidate["id"])
                ) | (
                    (Connection.source_note_id == candidate["id"]) & (Connection.target_note_id == note.id)
                )
            )
        )
        if not existing.scalar_one_or_none():
            to_verify.append(candidate)

    if not to_verify:
        return

    # Build numbered candidates block
    candidate_lines = []
    for i, c in enumerate(to_verify):
        c_text = c.get("summary") or (c.get("processed_text") or "")[:500]
        candidate_lines.append(f"候選 {i}：\n{c_text}")
    candidates_block = "\n\n".join(candidate_lines)

    try:
        prompt = (
            BATCH_VERIFY_PROMPT
            .replace("{n}", str(len(to_verify)))
            .replace("{note_a}", note_text)
            .replace("{candidates}", candidates_block)
        )
        raw = await run_once(
            prompt,
            model=settings.connector_model,
            tier="low",
            max_tokens=512,
            token_stats=token_stats,
        )
        raw = raw.strip()

        # Extract JSON array from response
        start = raw.find("[")
        end = raw.rfind("]") + 1
        if start == -1 or end <= start:
            logger.warning("Batch connection verification: no JSON array in response for note=%s", note.id)
            return

        results = json.loads(raw[start:end])
        if not isinstance(results, list):
            logger.warning("Batch connection verification: expected list, got %s", type(results))
            return

        from app.services.notifications import notification_manager
        for item in results:
            idx = item.get("index")
            if not isinstance(idx, int) or idx >= len(to_verify):
                continue
            if item.get("is_meaningful") and float(item.get("strength", 0)) > 0.3:
                candidate = to_verify[idx]
                db.add(Connection(
                    source_note_id=note.id,
                    target_note_id=candidate["id"],
                    connection_type=item.get("connection_type", "semantic"),
                    strength=min(1.0, max(0.0, float(item.get("strength", candidate.get("similarity", 0.5))))),
                    explanation=item.get("explanation", ""),
                ))
                await notification_manager.broadcast({
                    "type": "new_connection",
                    "source_note_id": note.id,
                    "target_note_id": candidate["id"],
                    "explanation": item.get("explanation", ""),
                })

    except Exception as exc:
        logger.warning("Batch connection verification failed for note=%s: %s", note.id, exc)

    await db.flush()
