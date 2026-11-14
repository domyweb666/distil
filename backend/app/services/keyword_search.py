"""
關鍵字 / 全文召回（trigram 字面相似度）與 RRF 融合 — 混合檢索的詞彙通道。

向量召回擅長「語意相近」，但會把專有名詞、書名、人名、罕見術語平滑掉；
trigram 召回補的就是這塊「字面共現」。兩條通道用 Reciprocal Rank Fusion 合併。
"""
import logging
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import note_trigram_index

logger = logging.getLogger(__name__)


async def find_notes_by_keyword(
    db: AsyncSession,
    query_text: str,
    exclude_id: str | None = None,
    threshold: float = 0.12,
    top_k: int = 10,
    statuses: tuple[str, ...] = ("ready", "linking_pending"),
) -> list[dict]:
    """以 trigram 字面相似度召回筆記。

    分數 = max(similarity(title, q), similarity(summary, q))，公式同 pg_trgm。
    正常走 trigram 側表（note_trigram_index，純 SQL 聚合）；啟動同步還沒跑完時
    退回舊的 similarity() UDF 逐列計算——分數相同，只是慢。
    query_text 可以是使用者搜尋字串，也可以是另一則筆記的 title+summary（連結器用）。
    回傳依分數降序，含 summary / processed_text 供後續 LLM 驗證或 RRF 融合。
    """
    q = (query_text or "").strip()
    if not q:
        return []

    params = {
        "statuses": list(statuses),
        "exclude_id": exclude_id,
        "threshold": threshold,
        "top_k": top_k,
    }
    if note_trigram_index.is_ready():
        tri_params = note_trigram_index.trigram_query_params(q)
        if tri_params is None:
            return []
        sql = _INDEXED_SQL
        params.update(tri_params)
    else:
        sql = _UDF_SQL
        params["q"] = q

    rows = (await db.execute(sql, params)).all()
    return [
        {
            "id": str(r.id),
            "summary": r.summary,
            "processed_text": r.processed_text,
            "kw_score": float(r.score or 0.0),
        }
        for r in rows
    ]


# 側表版：同分時用 id 排，結果才固定
_INDEXED_SQL = text(
    note_trigram_index.SCORED_CTE
    + """
    SELECT n.id, n.summary, n.processed_text, scored.score
    FROM scored JOIN notes n ON n.id = scored.note_id
    WHERE n.status IN :statuses
      AND (:exclude_id IS NULL OR n.id <> :exclude_id)
      AND scored.score >= :threshold
    ORDER BY scored.score DESC, n.id
    LIMIT :top_k
    """
).bindparams(bindparam("statuses", expanding=True))

# 舊版（側表還沒就緒時的退路，也是測試的標準答案）：
# similarity() / greatest() 由 vector_sqlite 在每條 SQLite 連線註冊，每列呼叫一次 Python。
_UDF_SQL = text(
    """
    SELECT id, summary, processed_text,
           GREATEST(
               similarity(coalesce(title, ''),   :q),
               similarity(coalesce(summary, ''), :q)
           ) AS score
    FROM notes
    WHERE status IN :statuses
      AND (:exclude_id IS NULL OR id <> :exclude_id)
      AND GREATEST(
               similarity(coalesce(title, ''),   :q),
               similarity(coalesce(summary, ''), :q)
          ) >= :threshold
    ORDER BY score DESC, id
    LIMIT :top_k
    """
).bindparams(bindparam("statuses", expanding=True))


def reciprocal_rank_fusion(
    ranked_lists: list[list[str]],
    k: int = 60,
    weights: list[float] | None = None,
) -> dict[str, float]:
    """Reciprocal Rank Fusion：把多條已排序的 id 清單融成單一分數表。

    score(d) = Σ_lists  weight_i / (k + rank_i(d))，rank 由 0 起算。
    回傳 {id: fused_score}，分數越高越相關。純函式，無 I/O。
    """
    if weights is None:
        weights = [1.0] * len(ranked_lists)
    fused: dict[str, float] = {}
    for lst, w in zip(ranked_lists, weights):
        for rank, doc_id in enumerate(lst):
            fused[doc_id] = fused.get(doc_id, 0.0) + w / (k + rank)
    return fused
