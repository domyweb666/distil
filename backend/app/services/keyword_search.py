"""
關鍵字 / 全文召回（pg_trgm）與 RRF 融合 — 混合檢索的詞彙通道。

向量召回擅長「語意相近」，但會把專有名詞、書名、人名、罕見術語平滑掉；
trigram 召回補的就是這塊「字面共現」。兩條通道用 Reciprocal Rank Fusion 合併。
"""
import logging
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


async def find_notes_by_keyword(
    db: AsyncSession,
    query_text: str,
    exclude_id: str | None = None,
    threshold: float = 0.12,
    top_k: int = 10,
    statuses: tuple[str, ...] = ("ready", "linking_pending"),
) -> list[dict]:
    """以 pg_trgm 字面相似度召回筆記。

    分數 = max(similarity(title, q), similarity(summary, q))，走 GIN trigram 索引。
    query_text 可以是使用者搜尋字串，也可以是另一則筆記的 title+summary（連結器用）。
    回傳依分數降序，含 summary / processed_text 供後續 LLM 驗證或 RRF 融合。
    """
    q = (query_text or "").strip()
    if not q:
        return []

    status_list = list(statuses)
    # similarity() / greatest() 由 vector_sqlite 在每條 SQLite 連線註冊（pg_trgm 相容實作）；
    # IN :statuses 用 expanding bindparam 取代 PG 的 = ANY(...)
    sql = text(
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
        ORDER BY score DESC
        LIMIT :top_k
        """
    ).bindparams(bindparam("statuses", expanding=True))
    rows = (
        await db.execute(
            sql,
            {
                "q": q,
                "statuses": status_list,
                "exclude_id": exclude_id,
                "threshold": threshold,
                "top_k": top_k,
            },
        )
    ).all()

    return [
        {
            "id": str(r.id),
            "summary": r.summary,
            "processed_text": r.processed_text,
            "kw_score": float(r.score or 0.0),
        }
        for r in rows
    ]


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
