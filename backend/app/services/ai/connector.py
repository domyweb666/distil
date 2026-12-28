"""
連結器：候選召回 + Haiku 批次驗證。一段程式碼管三種情況：新筆記（Stage 2）、
全庫重驗（relink worker）、使用者按「重新連結」。

  Phase 1：向量 + 關鍵字（trigram）召回候選，RRF 融合，排掉已經連著的鄰居
  Phase 2：Claude 批次驗證，一篇一次呼叫；skip_connector_llm_verification=True 時
           退回純向量／關鍵字建邊（省額度、品質差，見 docs/tuning.md）

版本戳：notes.linking_version < LINKING_VERSION 的筆記視為「還沒用現行規則連過」，
由 queue_manager 的 relink worker 低優先逐篇補跑（reverify=True：先刪該篇身上未驗證的邊，
驗證過的留著不重驗）。改了召回或驗證規則就把 LINKING_VERSION +1，全庫會自己慢慢重驗。

背景（docs/linking_audit_2026-11-07.md）：舊版門檻 0.72、每篇 6 個候選，但這批筆記第 6 近鄰
相似度中位數只有 0.664，多數筆記只送 1～2 個候選給 Haiku，三成一的筆記一條驗證邊都沒有；
洞由每週維護補純向量邊，Leiden 看到的圖六成三沒驗證過。
"""
import logging

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.connection import Connection
from app.models.note import Note
from app.services.ai.claude_code_client import run_once
from app.services.ai.json_extract import extract_json
from app.services.ai.llm_prompts import BATCH_VERIFY_PROMPT
from app.services.keyword_search import find_notes_by_keyword, reciprocal_rank_fusion
from app.services.vector_search import find_similar_notes

logger = logging.getLogger(__name__)

# 連結規則版本。2 = 召回 0.60 取 10 候選、Haiku 批次驗證（2026-11-08）。
LINKING_VERSION = 2

# 未經 LLM 驗證的邊，explanation 一律以全形左括號開頭（純向量／關鍵字／舊 backfill 都是）。
UNVERIFIED_PREFIX = "（"

_VECTOR_ONLY_EXPLANATION = "（僅依向量相似度建立，未經 LLM 驗證；可於設定關閉「略過連結驗證」恢復）"
_KEYWORD_ONLY_EXPLANATION = "（依關鍵字／專有名詞字面共現建立，未經 LLM 驗證；可於設定關閉「略過連結驗證」恢復）"


def is_unverified_explanation(explanation: str | None) -> bool:
    return (explanation or "").startswith(UNVERIFIED_PREFIX)


# ── 純函式 ─────────────────────────────────────────────────

# 本機分數 → OpenAI 刻度：兩邊各自「同樣比例的隨機配對會過關」的分數（2026-12-28 實測）
_LOCAL_SCALE = (
    (0.0, 0.0), (0.634, 0.35), (0.663, 0.40), (0.690, 0.45), (0.716, 0.50), (0.742, 0.55),
    (0.768, 0.60), (0.796, 0.65), (0.825, 0.70), (0.967, 0.95), (1.0, 1.0),
)


def to_common_scale(similarity: float, provider: str) -> float:
    if provider != "local":
        return similarity
    s = min(1.0, max(0.0, similarity))
    for (x0, y0), (x1, y1) in zip(_LOCAL_SCALE, _LOCAL_SCALE[1:]):
        if s <= x1:
            return y0 + (y1 - y0) * (s - x0) / (x1 - x0)
    return 1.0


def pick_candidates(
    vector_hits: list[dict],
    keyword_hits: list[dict],
    exclude_ids,
    cap: int,
) -> list[dict]:
    """兩通道融合、排除已連著的、截到 cap。純函式。

    vector_hits / keyword_hits 是 find_similar_notes / find_notes_by_keyword 的回傳格式。
    回傳每筆帶 id / summary / processed_text（給 LLM 看）、similarity（給 strength）、
    keyword_only（只有關鍵字通道命中，向量為 0）。"""
    exclude = set(exclude_ids or ())
    vec = [c for c in vector_hits if c["id"] not in exclude]
    kw = [c for c in (keyword_hits or []) if c["id"] not in exclude]

    # 純向量（關鍵字通道關閉或無命中）→ 直接沿用，省去融合開銷
    if not kw:
        return [
            {**c, "similarity": float(c.get("similarity", 0.0)), "keyword_only": False}
            for c in vec[:cap]
        ]

    meta: dict[str, dict] = {}
    for c in vec:
        meta[c["id"]] = {
            "id": c["id"],
            "summary": c.get("summary"),
            "processed_text": c.get("processed_text"),
            "vector_sim": float(c.get("similarity", 0.0)),
            "kw_score": 0.0,
        }
    for c in kw:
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

    fused = reciprocal_rank_fusion([[c["id"] for c in vec], [c["id"] for c in kw]])
    ordered_ids = sorted(fused, key=lambda i: fused[i], reverse=True)[:cap]

    out: list[dict] = []
    for cid in ordered_ids:
        m = meta[cid]
        # strength 取兩通道較強者：向量 cosine 與 trigram 字面相似不同尺度，
        # 純關鍵字命中（向量為 0）落在較低強度，符合「字面共現是較弱訊號」。
        m["similarity"] = max(m["vector_sim"], m["kw_score"])
        m["keyword_only"] = m["vector_sim"] == 0.0
        out.append(m)
    return out


def _build_verify_prompt(note_text: str, candidates: list[dict]) -> str:
    lines = []
    for i, c in enumerate(candidates):
        c_text = c.get("summary") or (c.get("processed_text") or "")[:500]
        lines.append(f"候選 {i}：\n{c_text}")
    return (
        BATCH_VERIFY_PROMPT
        .replace("{n}", str(len(candidates)))
        .replace("{note_a}", note_text)
        .replace("{candidates}", "\n\n".join(lines))
    )


# ── DB 小工具（刻意拆成模組層函式，smoke test 可以整顆換掉）─────────

async def _existing_edges(db: AsyncSession, note_id: str) -> list[tuple[str, str, str]]:
    """這篇身上所有的邊：(edge_id, 對面筆記 id, explanation)。"""
    rows = (await db.execute(text(
        "SELECT id, source_note_id, target_note_id, explanation FROM connections "
        "WHERE source_note_id = :n OR target_note_id = :n"
    ), {"n": note_id})).all()
    return [
        (str(r[0]), str(r[2] if str(r[1]) == note_id else r[1]), r[3] or "")
        for r in rows
    ]


async def _delete_edges(db: AsyncSession, edge_ids: list[str]) -> None:
    for eid in edge_ids:
        await db.execute(text("DELETE FROM connections WHERE id = :id"), {"id": eid})


async def _recall_candidates(db: AsyncSession, note: Note, exclude_ids) -> list[dict]:
    """混合召回：向量通道 + 關鍵字通道。多撈一些再排掉已連著的，候選才補得滿。"""
    cap = settings.max_connections_per_note
    over = min(50, cap * 2 + len(exclude_ids))

    vector_hits = await find_similar_notes(
        db,
        embedding=note.embedding,
        exclude_id=note.id,
        threshold=settings.connection_similarity_threshold,
        top_k=over,
    )
    # 連結強度跟關鍵字分數、Leiden 權重共用一個刻度（OpenAI 的），本機分數先換算回去
    vector_hits = [
        {**h, "similarity": to_common_scale(float(h.get("similarity", 0.0)), settings.embedding_provider)}
        for h in vector_hits
    ]

    keyword_hits: list[dict] = []
    if settings.connector_hybrid_keyword:
        query_text = " ".join(
            p for p in (note.title, note.summary) if p
        ).strip() or (note.processed_text or note.raw_content or "")[:300]
        try:
            # SAVEPOINT 隔離：關鍵字查詢若失敗只回滾到此 savepoint，不波及外層交易與狀態機。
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

    return pick_candidates(vector_hits, keyword_hits, exclude_ids, cap)


async def _add_edge(
    db: AsyncSession,
    note_id: str,
    other_id: str,
    connection_type: str,
    strength: float,
    explanation: str,
) -> bool:
    """建一條邊；兩個方向任一已存在就不重建（回 False）。"""
    existing = await db.execute(
        select(Connection.id).where(
            ((Connection.source_note_id == note_id) & (Connection.target_note_id == other_id))
            | ((Connection.source_note_id == other_id) & (Connection.target_note_id == note_id))
        ).limit(1)
    )
    if existing.scalar_one_or_none():
        return False
    db.add(Connection(
        source_note_id=note_id,
        target_note_id=other_id,
        connection_type=connection_type,
        strength=min(1.0, max(0.0, float(strength))),
        explanation=explanation,
    ))
    return True


# ── 主流程 ─────────────────────────────────────────────────

async def detect_connections(
    db: AsyncSession,
    note: Note,
    token_stats: dict | None = None,
    *,
    reverify: bool = False,
    strict: bool = False,
    notify: bool = True,
) -> dict:
    """為 note 建連結。不 commit，呼叫端決定交易邊界與版本戳。

    reverify：先刪掉這篇身上未驗證的邊（驗證過的留著、不重驗），再召回補位。
    strict：  LLM 呼叫失敗或回傳解析不了就往上拋，讓呼叫端不要蓋 linking_version；
              False 時只記 warning 回統計（舊行為，Stage 2 以外少用）。
    notify：  新邊要不要廣播 SSE（全庫重驗時關掉，幾千條會洗版）。
    回傳統計 dict：candidates / added / dropped_unverified / verified（有沒有真的問過 LLM）。"""
    stats = {"candidates": 0, "added": 0, "dropped_unverified": 0, "verified": False, "already_connected": 0}
    if note.embedding is None:
        return stats
    note_id = str(note.id)

    edges = await _existing_edges(db, note_id)
    # reverify：未驗證的邊要刪，但先只記下來、等 LLM 回來才刪——DELETE 會開寫入交易，
    # 抱著 SQLite 寫鎖等 40 秒的 Haiku 回覆，其他 worker 全部「database is locked」（2026-11-08 實錄）。
    drop: list[str] = []
    if reverify:
        drop = [eid for eid, _other, ex in edges if is_unverified_explanation(ex)]
        edges = [e for e in edges if not is_unverified_explanation(e[2])]
    connected = {other for _eid, other, _ex in edges}
    stats["already_connected"] = len(connected)

    async def _drop_unverified() -> None:
        if drop:
            await _delete_edges(db, drop)
            stats["dropped_unverified"] = len(drop)

    candidates = await _recall_candidates(db, note, connected)
    stats["candidates"] = len(candidates)
    if not candidates:
        await _drop_unverified()
        await db.flush()
        return stats

    # Phase 2a：僅向量（省呼叫）— 略過 Claude 驗證
    if settings.skip_connector_llm_verification:
        await _drop_unverified()
        for c in candidates:
            if c.get("keyword_only"):
                conn_type, explanation = "keyword", _KEYWORD_ONLY_EXPLANATION
            else:
                conn_type, explanation = "semantic", _VECTOR_ONLY_EXPLANATION
            if await _add_edge(db, note_id, c["id"], conn_type, float(c.get("similarity", 0.5)), explanation):
                stats["added"] += 1
        await db.flush()
        return stats

    # Phase 2b：Claude 批次驗證 — 全部候選一次呼叫
    note_text = note.summary or (note.processed_text or note.raw_content or "")[:500]
    prompt = _build_verify_prompt(note_text, candidates)
    try:
        raw = await run_once(
            prompt,
            model=settings.connector_model,
            tier="low",
            max_tokens=1024,
            token_stats=token_stats,
            # 結構化判斷不需要 extended thinking：開著一次 70 秒、燒 8,600 個 thinking token，
            # 關掉 4 秒、200 token，判斷結果看不出差別（2026-11-08 實測）
            max_thinking_tokens=0,
        )
    except Exception as exc:
        if strict:
            raise
        logger.warning("Batch connection verification failed for note=%s: %s", note_id, exc)
        return stats

    results = extract_json((raw or "").strip(), "array")
    if not isinstance(results, list):
        msg = f"連結驗證回傳不是 JSON 陣列（note={note_id[:8]}）：{(raw or '')[:120]!r}"
        if strict:
            raise RuntimeError(msg)
        logger.warning(msg)
        return stats

    stats["verified"] = True
    # LLM 回來了才動 DB：先刪舊的未驗證邊（否則 _add_edge 的「已存在」檢查會擋掉新驗證邊），再建新邊
    await _drop_unverified()
    for item in results:
        if not isinstance(item, dict):
            continue
        # 新格式只列有意義的候選、短鍵（i/t/s/e，省輸出 token＝省時間）；
        # 舊格式（index/is_meaningful/connection_type/strength/explanation）也吃，相容舊 prompt 的回覆
        idx = item.get("i", item.get("index"))
        if isinstance(idx, str) and idx.strip().isdigit():
            idx = int(idx)
        if not isinstance(idx, int) or isinstance(idx, bool) or idx < 0 or idx >= len(candidates):
            continue
        if item.get("is_meaningful") is False:
            continue
        try:
            strength = float(item.get("s", item.get("strength", 0)) or 0)
        except (TypeError, ValueError):
            continue
        if strength <= 0.3:
            continue
        c = candidates[idx]
        explanation = str(item.get("e") or item.get("explanation") or "")
        added = await _add_edge(
            db, note_id, c["id"],
            str(item.get("t") or item.get("connection_type") or "semantic")[:50],
            strength,
            explanation,
        )
        if not added:
            continue
        stats["added"] += 1
        if notify:
            from app.services.notifications import notification_manager
            await notification_manager.broadcast({
                "type": "new_connection",
                "source_note_id": note_id,
                "target_note_id": c["id"],
                "explanation": explanation,
            })

    await db.flush()
    return stats
