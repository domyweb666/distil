"""
Plan B 階段 3c：從 Leiden 子題生成草稿（Option C 平行路徑）。

與舊的 per-cluster 草稿觸發完全並存：
  - 舊路徑：TopicCluster.concept_score >= article_threshold → _generate_from_cluster
  - 新路徑（本檔）：Leiden (領域, 子題) 配對筆記數 >= 門檻 → 從 leiden_assignments 抓筆記生草稿

定址一律用 (domain_idx, subtopic_idx) 複合鍵：領域與子題是兩次獨立的 Leiden 分割，
同一個 subtopic_idx 會橫跨多個領域（distinct subtopic 84 個 vs 配對 170 個），
只用 subtopic_idx 會把不同領域的筆記混進同一篇草稿。

Leiden 草稿用 Draft.cluster_id = NULL + cluster_ids = ["leiden-{domain}-sub-{sub}"] 標記。
去重主判準是 Draft.meta 的 note 集合覆蓋率（不是 marker 字串）：Leiden 重建後編號會
整批漂移，marker 比對會雙向錯位（同內容重生 / 新配對撞舊編號被誤判已生成）；
「這些筆記是否已被文章用過」不吃編號。marker 只對沒有 meta 的舊草稿當 fallback。

超過 MAX_NOTES_IN_PROMPT 的巨無霸配對不再「任取前 72 則、其餘 85% 永不參與」：
先用 leiden_chunker 在配對的 connections 子圖上切成 ≤72 則的主題塊，每塊各生一篇，
再由領域綜述（domain_synthesis）往上合。article 生成後接力 gap / contradiction /
跨領域 insight，與舊路徑 generate_draft.py 的鏈式生成對齊；差別是這裡同步 await
（standalone 腳本的 event loop 會在 main 結束時關閉，fire-and-forget 的 create_task
會被砍掉）。

預設 dry_run：只回報「會生哪些配對」，不呼叫 LLM、不寫 Draft。
"""
import asyncio
import logging

from sqlalchemy import text, select, bindparam
from app.db.session import AsyncSessionLocal
from app.services.ai.claude_code_client import ClaudeUsageLimitError

logger = logging.getLogger(__name__)

LEIDEN_MARKER_PREFIX = "leiden-"
DEFAULT_MIN_NOTES = 8   # 配對至少幾則筆記才值得生草稿
MIN_PEER_NOTES = 3      # 跨領域 insight 的 peer 配對至少要有幾則筆記

# 分析類（gap/contradiction/insight）的去重門檻：配對筆記被既有分析的 covers 覆蓋
# ≥ 此比例就不補生。低於它代表素材有實質成長（或重建後洗出新組合），值得重分析。
# 文章不用比例：配對的「未覆蓋筆記數 ≥ DEFAULT_MIN_NOTES」才 pending（見 _pair_pending），
# 生成時也只把未覆蓋的筆記切塊成文——比例制會讓尾端缺塊在聚合覆蓋率過線後永久擱淺。
COVERAGE_DONE_RATIO = 0.8
# 讓位門檻：新文章把某篇舊機生文章的素材蓋住 ≥ 此比例，舊文自動歸檔（不刪），
# 避免「配對長大重生 / 重建後重生」留下一堆近重複文章——這正是使用者最怕的重複。
SUPERSEDE_RATIO = 0.9


def _should_supersede(old_meta: dict, new_note_ids: set[str],
                      ratio: float = SUPERSEDE_RATIO) -> bool:
    """舊機生稿的素材是否被新稿幾乎整篇蓋住（≥ ratio）→ 該讓位歸檔。

    純函式（抽出來給測試釘邊界）：covers_note_ids 優先於 note_ids；空集合不歸檔
    （沒有代表素材無從判斷，寧留勿誤殺）。"""
    ids = (old_meta or {}).get("covers_note_ids") or (old_meta or {}).get("note_ids") or []
    id_set = {str(x) for x in ids}
    if not id_set:
        return False
    return len(id_set & {str(x) for x in new_note_ids}) / len(id_set) >= ratio


def _marker(domain_idx: int, subtopic_idx: int) -> str:
    return f"leiden-{domain_idx}-sub-{subtopic_idx}"


# Claude 訂閱用量耗盡時 CLI 回的錯誤字樣（實例：2026-07-08 "You're out of extra usage ·
# resets Jul 11, 2pm"，當時每 3 秒失敗一輪、前台卻顯示一切正常）。撞到代表本輪剩下
# 每一篇都會同樣失敗：立刻收手並回報 usage_limited，讓 worker 冷卻、前台看得到原因。
_USAGE_LIMIT_MARKERS = (
    "out of extra usage", "usage limit reached", "hit your usage limit", "rate limit",
    "用量已達上限",
)


def _is_usage_limit_error(exc: BaseException) -> bool:
    from app.services.ai.claude_code_client import ClaudeUsageLimitError
    if isinstance(exc, ClaudeUsageLimitError):
        return True
    msg = str(exc).lower()
    return any(m in msg for m in _USAGE_LIMIT_MARKERS)


# ── 去重狀態（覆蓋率為主、marker 為 fallback）──────────────────


async def _metaless_markers(db, draft_type: str) -> set[str]:
    """沒有 meta 溯源的舊 Leiden 草稿 marker 集合（相容 fallback）。

    帶 meta 的草稿一律走 note 集合覆蓋率判定；這裡只兜住「meta 還沒回填」的
    歷史草稿（例如使用者從備份還原的舊稿），讓它們至少維持舊的 marker 去重。"""
    from app.models.draft import Draft
    rows = (await db.execute(
        select(Draft.cluster_ids)
        .where(Draft.cluster_id.is_(None))
        .where(Draft.cluster_ids.isnot(None))
        .where(Draft.meta.is_(None))
        .where(Draft.draft_type == draft_type)
    )).scalars().all()
    out: set[str] = set()
    for ids in rows:
        if isinstance(ids, list):
            for x in ids:
                if isinstance(x, str) and x.startswith(LEIDEN_MARKER_PREFIX):
                    out.add(x)
    return out


async def _covered_note_ids(db, draft_type: str) -> set[str]:
    """既有 Leiden 草稿（帶 meta）已代表的 note id 聯集。

    article 用 note_ids（實際餵進 prompt 的塊/配對全集）；分析類用 covers_note_ids
    （分析代表整個配對，即使 prompt 只餵了抽樣）。"""
    from app.models.draft import Draft
    rows = (await db.execute(
        select(Draft.meta)
        .where(Draft.cluster_id.is_(None))
        .where(Draft.draft_type == draft_type)
        .where(Draft.meta.isnot(None))
    )).scalars().all()
    out: set[str] = set()
    for m in rows:
        if isinstance(m, dict):
            ids = m.get("covers_note_ids") or m.get("note_ids")
            if isinstance(ids, list):
                out.update(str(x) for x in ids)
    return out


def _coverage(note_ids, covered: set[str]) -> float:
    ids = {str(x) for x in note_ids}
    if not ids:
        return 1.0
    return len(ids & covered) / len(ids)


# 每配對的覆蓋率統計（單發 SQL，給高頻輪詢的 scan_status / 掃描用；
# covered = 帶 meta 的 article 草稿 note_ids 聯集，在 DB 端直接 join 掉）
_PAIR_COVERAGE_SQL = """
WITH covered AS (
    SELECT DISTINCT je.value AS nid
    FROM drafts, json_each(drafts.meta, '$.note_ids') AS je
    WHERE cluster_id IS NULL AND draft_type = 'article' AND meta IS NOT NULL
      AND json_type(drafts.meta, '$.note_ids') = 'array'
)
SELECT la.domain_idx, la.subtopic_idx, COUNT(*) AS total, COUNT(c.nid) AS cov
FROM leiden_assignments la
LEFT JOIN covered c ON c.nid = la.note_id
GROUP BY la.domain_idx, la.subtopic_idx
HAVING COUNT(*) >= :m
ORDER BY COUNT(*) DESC
"""


async def _pair_coverage_rows(db, min_notes: int) -> list[tuple[int, int, int, int]]:
    rows = (await db.execute(text(_PAIR_COVERAGE_SQL), {"m": min_notes})).all()
    return [(int(d), int(s), int(total), int(cov)) for d, s, total, cov in rows]


def _pair_pending(total: int, cov: int, marker: str, metaless: set[str],
                  min_notes: int = DEFAULT_MIN_NOTES) -> bool:
    """配對還缺文章嗎？＝未覆蓋筆記數夠不夠寫至少一篇小文章。

    不用聚合比例（cov/total ≥ 0.8 就算 done）：80 則配對切 [72, 8] 兩塊、
    第二塊失敗時聚合覆蓋率 90% 會把缺塊永久擱淺。未覆蓋數 < min_notes 的
    小尾巴（配對微幅成長）不重生，跟「配對 ≥ min_notes 才生」同一套哲學。"""
    if marker in metaless:
        return False
    return (total - cov) >= min_notes


async def _pair_note_map(db, min_notes: int) -> dict[tuple[int, int], list[str]]:
    """(domain, subtopic) -> 全部 note id。給 Phase B 的分析覆蓋率判定用。"""
    rows = (await db.execute(text(
        "SELECT domain_idx, subtopic_idx, group_concat(note_id) "
        "FROM leiden_assignments GROUP BY domain_idx, subtopic_idx "
        "HAVING COUNT(*) >= :m"
    ), {"m": min_notes})).all()
    # group_concat 不保證順序（SQLite 3.44 才支援聚合內 ORDER BY），Python 端排序
    return {(int(d), int(s)): sorted(str(ids).split(",")) for d, s, ids in rows}


# ── 筆記抓取（質心距離排序＋分層抽樣）──────────────────────────


async def _fetch_pair_notes(db, domain_idx: int, subtopic_idx: int):
    """抓配對筆記，按「與配對質心的 cosine 距離」升冪排（決定性）。

    排前面的最能代表配對主題；下游截斷取 [:cap] 拿到的是核心素材，
    _stratified_sample 均勻取樣則同時覆蓋核心與邊緣。無 embedding 的排最後。
    質心與距離在 Python 端算（SQLite 無向量 AVG 聚合），排序決定性不變。"""
    from app.models.note import Note
    from app.db.vector_sqlite import cosine_distance_py, mean_vector
    pool = (await db.execute(text(
        "SELECT note_id FROM leiden_assignments"
        " WHERE domain_idx = :d AND subtopic_idx = :s"
    ), {"d": domain_idx, "s": subtopic_idx})).scalars().all()
    if not pool:
        return []
    notes = (await db.execute(
        select(Note).where(Note.id.in_([str(x) for x in pool]))
    )).scalars().all()
    cent = mean_vector([n.embedding for n in notes])

    def _key(n):
        has_dist = n.embedding is not None and cent is not None
        dist = cosine_distance_py(n.embedding, cent) if has_dist else 0.0
        return (0 if has_dist else 1, dist, str(n.id))

    return sorted(notes, key=_key)


def _stratified_sample(items: list, cap: int) -> list:
    """從已按代表性排序的清單均勻取 cap 個（決定性、頭尾都覆蓋）。

    items 已按「距質心距離」升冪排：均勻取樣讓抽出的素材同時涵蓋核心與邊緣，
    比裸 [:cap]（只拿最核心）或舊版無排序切片（等於亂抽）更能代表整個配對。"""
    n = len(items)
    if n <= cap:
        return list(items)
    if cap <= 1:
        return [items[0]]
    return [items[i * n // cap] for i in range(cap)]


async def _fetch_pair_edges(db, note_ids: list[str]) -> list[tuple[str, str, float]]:
    """配對內部的 connections 邊（兩端都在配對內），給切塊器當子圖輸入。

    ORDER BY 讓邊序決定性：切塊器的「同輸入同輸出」保證不必依賴
    leidenalg 對邊序不敏感這種未成文行為。"""
    if not note_ids:
        return []
    stmt = text(
        "SELECT source_note_id, target_note_id, strength FROM connections "
        "WHERE source_note_id IN :ids AND target_note_id IN :ids "
        "ORDER BY source_note_id, target_note_id"
    ).bindparams(bindparam("ids", expanding=True))
    rows = (await db.execute(stmt, {"ids": list(note_ids)})).all()
    return [(str(s), str(t), float(w) if w is not None else 1.0) for s, t, w in rows]


async def _community_name(db, level: str, idx: int,
                          domain_idx: int | None = None) -> str | None:
    """查社群名。子題名跟著 (domain, subtopic) 配對走（每列一配對）；
    找不到配對列時 fallback 舊全域列（domain_idx IS NULL，轉換前的殘留）。"""
    if level == "subtopic" and domain_idx is not None:
        return (await db.execute(text(
            "SELECT name FROM leiden_communities "
            "WHERE level = 'subtopic' AND idx = :idx "
            "  AND (domain_idx = :d OR domain_idx IS NULL) "
            "ORDER BY (domain_idx IS NULL) LIMIT 1"
        ), {"idx": idx, "d": domain_idx})).scalar()
    return (await db.execute(text(
        "SELECT name FROM leiden_communities WHERE level = :lv AND idx = :idx"
    ), {"lv": level, "idx": idx})).scalar()


def _note_dict(n) -> dict:
    return {"id": str(n.id), "title": n.title or "", "summary": n.summary,
            "processed_text": n.processed_text, "raw_content": n.raw_content}


async def _save_draft(*, title: str, content: str, draft_type: str,
                      cluster_ids: list[str], meta: dict | None = None,
                      notify: bool = True) -> str:
    """建 Draft + ai_generated 版本，回傳 draft id。

    notify=True 時 commit 後廣播 {draft_type}_ready，讓前端 toast / 清單即時更新
    （現役 Leiden 路徑過去只有 insight 有通知，article/gap/contradiction/compilation
    全靜默入庫、只能靠輪詢，2026-07-11 補齊）。insight 由呼叫端自行廣播更豐富的事件，
    故傳 notify=False 避免重複。"""
    from app.models.draft import Draft
    from app.models.draft_version import DraftVersion
    async with AsyncSessionLocal() as db:
        draft = Draft(
            cluster_id=None,
            title=title,
            content=content,
            draft_type=draft_type,
            status="generated",
            cluster_ids=cluster_ids,
            meta=meta,
        )
        db.add(draft)
        await db.flush()
        db.add(DraftVersion(draft_id=draft.id, title=draft.title,
                            content=draft.content, version_type="ai_generated"))
        await db.commit()
        draft_id = str(draft.id)

    if notify:
        from app.services.notifications import notification_manager
        notification_type = {
            "article": "article_ready",
            "gap": "gap_analysis_ready",
            "contradiction": "contradiction_analysis_ready",
            "compilation": "compilation_ready",
        }.get(draft_type, "article_ready")
        await notification_manager.broadcast({
            "type": notification_type,
            "draft_id": draft_id,
            "draft_type": draft_type,
            "title": title,
        })
    return draft_id


async def _archive_superseded(new_note_ids: set[str], new_draft_id: str,
                              draft_type: str = "article") -> int:
    """新草稿把某篇同類型舊機生稿的素材幾乎整篇蓋住（≥ SUPERSEDE_RATIO）時，舊稿歸檔。

    場景：Leiden 重建後同主題重生、分析類因配對成長重分析。舊稿留著就是近重複，
    自動讓位（歸檔不刪，可撈回）。只動 status='generated' 的機生稿，
    使用者編輯過（user_editing / published）的不碰。比對用該稿「代表」的集合
    （分析類是 covers_note_ids＝生成當時的配對全集）。"""
    from sqlalchemy.orm import load_only
    from app.models.draft import Draft
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(Draft)
            # 只讀 id/status/meta：判準只看 meta，過去 select(Draft) 會把每篇機生稿全文
            # 都載回（切塊配對一次生 7 篇就重複做 7 次全載），2026-07-11 收斂
            .options(load_only(Draft.id, Draft.status, Draft.meta))
            .where(Draft.cluster_id.is_(None))
            .where(Draft.draft_type == draft_type)
            .where(Draft.status == "generated")
            .where(Draft.meta.isnot(None))
            .where(Draft.id != new_draft_id)
        )).scalars().all()
        archived = 0
        for d in rows:
            meta = d.meta if isinstance(d.meta, dict) else {}
            if _should_supersede(meta, new_note_ids):
                d.status = "archived"
                archived += 1
                logger.info("Leiden 舊 %s 讓位歸檔：%s（素材被新稿 %s 覆蓋）",
                            draft_type, d.id, new_draft_id)
        if archived:
            await db.commit()
    return archived


# 正在生成中的配對 marker（防競態重複生成）。同一後端行程內，多輪同時搶到同一
# (領域,子題) 時，只有第一個能認領、其餘跳過。認領到整配對生成結束（含多塊）才釋放。
# 2026-07-07：反覆觸發 + concurrency>1 讓同一子題被生成 4-5 次的競態，就是這裡沒認領。
_INFLIGHT_ARTICLE_MARKERS: set[str] = set()


async def generate_draft_for_leiden_subtopic(domain_idx: int, subtopic_idx: int,
                                             dry_run: bool = True,
                                             chain: bool = True) -> dict:
    """從單一 Leiden (領域, 子題) 配對生草稿。dry_run=True 只回報，不呼叫 LLM、不寫 DB。

    只對「尚未被任何文章覆蓋」的筆記生成：未覆蓋 < DEFAULT_MIN_NOTES 就跳過
    （微幅成長不重生）；超過 MAX_NOTES_IN_PROMPT 就切成主題塊、每塊一篇。
    已入文的筆記不會再進任何文章 prompt（從源頭杜絕重複）；中斷後重跑時
    未覆蓋的就是缺的塊，天然只補缺、不必依賴切塊決定性。
    chain=True 時文章完成後接力 gap / contradiction / 跨領域 insight（配對層級）。"""
    from app.services.ai.draft_generator import MAX_NOTES_IN_PROMPT, generate_draft as ai_generate
    from app.services.ai.leiden_chunker import split_into_chunks
    from app.services.token_tracker import token_tracker
    from app.config import settings as _settings

    async with AsyncSessionLocal() as db:
        notes = await _fetch_pair_notes(db, domain_idx, subtopic_idx)
        sub_name = await _community_name(db, "subtopic", subtopic_idx, domain_idx)
        dom_name = await _community_name(db, "domain", domain_idx)

    notes_data = [_note_dict(n) for n in notes]
    ordered_ids = [nd["id"] for nd in notes_data]
    base = {"domain": domain_idx, "subtopic": subtopic_idx,
            "domain_name": dom_name, "name": sub_name, "notes": len(notes_data)}
    marker = _marker(domain_idx, subtopic_idx)

    async def _plan_chunks() -> tuple[list[list[str]], set[str]] | str:
        """算這次要生成的塊（只含未覆蓋筆記）。回傳 (塊清單, covered) 或 skip 原因字串。"""
        async with AsyncSessionLocal() as db:
            covered = await _covered_note_ids(db, "article")
            metaless = await _metaless_markers(db, "article")
            if marker in metaless:
                return "done"
            uncovered = [nid for nid in ordered_ids if nid not in covered]
            if len(uncovered) < DEFAULT_MIN_NOTES:
                return "done"
            if len(uncovered) > MAX_NOTES_IN_PROMPT:
                edges = await _fetch_pair_edges(db, uncovered)
                uncov_set = set(uncovered)
                embeddings = {str(n.id): n.embedding for n in notes
                              if str(n.id) in uncov_set
                              and getattr(n, "embedding", None) is not None}
                chunks = split_into_chunks(
                    uncovered, edges, embeddings,
                    max_size=MAX_NOTES_IN_PROMPT, min_size=DEFAULT_MIN_NOTES,
                )
            else:
                chunks = [uncovered]
        return chunks, covered

    if dry_run:
        plan = await _plan_chunks()
        if isinstance(plan, str):
            return {**base, "generated": False, "parts": 0, "skipped": plan}
        return {**base, "generated": False, "parts": len(plan[0])}

    # ── 認領（同步 check-and-add，中間無 await → asyncio 下為原子操作）──
    if marker in _INFLIGHT_ARTICLE_MARKERS:
        logger.info("Leiden (%s,%s) 正在生成中，跳過以防重複", domain_idx, subtopic_idx)
        return {**base, "generated": False, "skipped": "inflight"}
    _INFLIGHT_ARTICLE_MARKERS.add(marker)
    try:
        # 認領後才算計畫（處理前一輪已 commit 的情況；認領只擋同時、這條擋先後）
        plan = await _plan_chunks()
        if isinstance(plan, str):
            logger.info("Leiden (%s,%s) 未覆蓋素材不足一篇或已有舊稿，跳過以防重複",
                        domain_idx, subtopic_idx)
            return {**base, "generated": False, "skipped": plan}
        chunk_id_lists, covered = plan

        from app.workers.queue_manager import mark_topic_generating
        gen_label = sub_name or dom_name or f"主題 {domain_idx}-{subtopic_idx}"

        note_by_id = {nd["id"]: nd for nd in notes_data}
        threshold = _settings.draft_small_cluster_threshold
        articles_made = 0
        titles: list[str] = []
        total_parts = len(chunk_id_lists)

        for part_idx, chunk_ids in enumerate(chunk_id_lists):
            # 切塊器在「碎塊要併入但所有塊都滿」的極端情況可能讓塊微幅超過上限；
            # 截斷到實際會餵進 prompt 的量，meta.note_ids 才不會記到沒用過的筆記（假覆蓋）
            chunk_ids = chunk_ids[:MAX_NOTES_IN_PROMPT]
            chunk_notes = [note_by_id[c] for c in chunk_ids if c in note_by_id]
            if not chunk_notes:
                continue
            draft_model = (_settings.draft_small_cluster_model
                           if threshold > 0 and len(chunk_notes) < threshold
                           else _settings.draft_model)

            # 登記「正在生成」主題名，讓筆記頁狀態列即時攤出現在跑的是哪一篇
            label = gen_label if total_parts == 1 else f"{gen_label}（{part_idx + 1}/{total_parts}）"
            mark_topic_generating(marker, label)

            stats: dict = {}
            generated = await ai_generate(chunk_notes, token_stats=stats, model=draft_model)
            if stats:
                token_tracker.record("draft", stats)
            if not generated:
                logger.warning("Leiden 配對 (%s,%s) 第 %d/%d 塊生成回傳 None",
                               domain_idx, subtopic_idx, part_idx + 1, total_parts)
                continue

            meta: dict = {"pair": [domain_idx, subtopic_idx],
                          "note_ids": [str(c) for c in chunk_ids]}
            if total_parts > 1:
                meta["part"] = part_idx
                meta["parts_total"] = total_parts
            source_section = _build_source(chunk_notes)
            draft_id = await _save_draft(
                title=generated["title"],
                content=generated["content"] + "\n\n" + source_section,
                draft_type="article",
                cluster_ids=[marker],
                meta=meta,
            )
            await _archive_superseded({str(c) for c in chunk_ids}, draft_id)
            articles_made += 1
            titles.append(generated["title"])
            logger.info("Leiden 配對 (%s,%s) 草稿生成（%d/%d）：%s",
                        domain_idx, subtopic_idx, part_idx + 1, total_parts, generated["title"])

        if chain and articles_made:
            sample = _stratified_sample(notes_data, MAX_NOTES_IN_PROMPT)
            chain_model = (_settings.draft_small_cluster_model
                           if threshold > 0 and len(sample) < threshold
                           else _settings.draft_model)
            await _chain_analyses(domain_idx, subtopic_idx, marker, sample,
                                  ordered_ids, sub_name or dom_name, chain_model)

        return {**base, "generated": articles_made > 0,
                "articles": articles_made, "titles": titles,
                **({"title": titles[0]} if titles else {})}
    finally:
        _INFLIGHT_ARTICLE_MARKERS.discard(marker)
        from app.workers.queue_manager import clear_topic_generating
        clear_topic_generating(marker)


async def _chain_analyses(domain_idx: int, subtopic_idx: int, marker: str,
                          notes_for_ai: list[dict], pair_note_ids: list[str],
                          seed_name: str | None, draft_model: str) -> None:
    """article 完成後的接力棒：gap / contradiction / 跨領域 insight。

    分析是「配對層級」：素材吃整配對的分層抽樣（notes_for_ai），meta 的
    covers_note_ids 記整配對全集（分析代表整個配對，不是抽到的那幾則）。
    對齊舊路徑 _generate_from_cluster 的自動鏈式生成；任一棒失敗只記 log 不中斷。"""
    from app.services.ai.draft_generator import (
        generate_gap_analysis as ai_generate_gap,
        generate_contradiction_analysis as ai_generate_contradiction,
    )
    from app.services.token_tracker import token_tracker
    from app.config import settings as _settings

    # 缺漏/矛盾比文章需要更多筆記才有料，否則只是硬湊；跨領域 insight 不受此限（另有 peer 條件）。
    enough_for_analysis = len(notes_for_ai) >= _settings.analysis_min_notes
    if not enough_for_analysis:
        logger.info("Leiden (%s,%s) 筆記 %d < 分析門檻 %d，跳過缺漏/矛盾",
                    domain_idx, subtopic_idx, len(notes_for_ai), _settings.analysis_min_notes)

    analysis_meta = {"pair": [domain_idx, subtopic_idx],
                     "note_ids": [n["id"] for n in notes_for_ai],
                     "covers_note_ids": [str(x) for x in pair_note_ids]}

    for draft_type, fn in (("gap", ai_generate_gap),
                           ("contradiction", ai_generate_contradiction)):
        if not enough_for_analysis:
            continue
        try:
            stats: dict = {}
            generated = await fn(notes_for_ai, token_stats=stats, model=draft_model)
            if stats:
                token_tracker.record("draft", stats)
            if not generated:
                logger.warning("Leiden %s (%s,%s) 生成回傳 None", draft_type, domain_idx, subtopic_idx)
                continue
            new_id = await _save_draft(
                title=generated["title"],
                content=generated["content"] + "\n\n" + _build_source(notes_for_ai),
                draft_type=draft_type,
                cluster_ids=[marker],
                meta=dict(analysis_meta),
            )
            # 配對成長/重建會讓舊分析重生；舊的近重複分析要讓位歸檔，不然會累積
            await _archive_superseded(set(analysis_meta["covers_note_ids"]), new_id,
                                      draft_type=draft_type)
            logger.info("Leiden %s (%s,%s): %s", draft_type, domain_idx, subtopic_idx, generated["title"])
        except ClaudeUsageLimitError:
            raise  # 額度耗盡浮上去，不吞
        except Exception as exc:
            logger.error("Leiden %s (%s,%s) failed: %s", draft_type, domain_idx, subtopic_idx, exc)

    try:
        await _generate_cross_domain_insight_for_pair(domain_idx, subtopic_idx, marker, seed_name)
    except ClaudeUsageLimitError:
        raise  # 額度耗盡浮上去，不吞
    except Exception as exc:
        logger.error("Leiden cross_domain_insight (%s,%s) failed: %s", domain_idx, subtopic_idx, exc)


async def _find_peer_pairs(db, domain_idx: int, subtopic_idx: int,
                           dist_min: float, dist_max: float, k: int) -> list[dict]:
    """用「配對筆記 embedding 平均」當質心，找不同領域、距離落在帶內的 peer 配對。

    質心與距離在 Python 端算（SQLite 無向量 AVG 聚合）；一次撈出全部有
    embedding 的 assignment 做分組平均，數千筆規模毫秒級。"""
    import numpy as np
    from app.db.vector_sqlite import cosine_distance_py
    rows = (await db.execute(text(
        "SELECT la.domain_idx, la.subtopic_idx, n.embedding "
        "FROM leiden_assignments la JOIN notes n ON n.id = la.note_id "
        "WHERE n.embedding IS NOT NULL"
    ))).all()

    sums: dict[tuple[int, int], np.ndarray] = {}
    counts: dict[tuple[int, int], int] = {}
    for d, s, blob in rows:
        key = (int(d), int(s))
        vec = np.frombuffer(blob, dtype=np.float32).astype(np.float64)
        if key in sums:
            sums[key] += vec
        else:
            sums[key] = vec
        counts[key] = counts.get(key, 0) + 1

    seed_key = (int(domain_idx), int(subtopic_idx))
    if seed_key not in sums:
        return []
    seed_c = sums[seed_key] / counts[seed_key]

    peers = []
    for key, total in sums.items():
        if key[0] == int(domain_idx):
            continue
        if counts[key] < MIN_PEER_NOTES:
            continue
        dist = cosine_distance_py(total / counts[key], seed_c)
        if dist_min <= dist <= dist_max:
            peers.append({"domain": key[0], "subtopic": key[1],
                          "notes": counts[key], "distance": float(dist)})
    peers.sort(key=lambda p: p["distance"])
    return peers[:k]


async def _generate_cross_domain_insight_for_pair(domain_idx: int, subtopic_idx: int,
                                                  marker: str, seed_name: str | None) -> bool:
    """Leiden 版跨領域抽象連結：seed 配對 + K 個「不同領域」的 peer 配對。

    對齊舊路徑 generate_cross_domain_insight（那邊以 SuperCluster 界定跨領域，
    這邊以 Leiden domain_idx 界定）。找不到 peer 時放寬距離上限一次，再沒有就 skip。

    回傳是否真的落庫一篇 insight：無 peer / AI 空回應等靜默 skip 時回 False，
    讓呼叫端不要虛報進度、也讓 Phase C 的穩態判斷正確（2026-07-11）。"""
    from app.services.ai.draft_generator import generate_cross_domain_insight as ai_generate_cdi
    from app.services.token_tracker import token_tracker
    from app.workers.tasks.generate_draft import _build_cross_domain_source_section
    from app.services.notifications import notification_manager
    from app.config import settings as _settings

    async with AsyncSessionLocal() as db:
        peers = await _find_peer_pairs(
            db, domain_idx, subtopic_idx,
            _settings.cross_domain_distance_min,
            _settings.cross_domain_distance_max,
            _settings.cross_domain_peer_k,
        )
        if not peers:
            logger.info("Leiden cdi (%s,%s): 帶內無 peer，放寬 max→0.60", domain_idx, subtopic_idx)
            peers = await _find_peer_pairs(
                db, domain_idx, subtopic_idx,
                _settings.cross_domain_distance_min,
                max(_settings.cross_domain_distance_max, 0.60),
                max(2, _settings.cross_domain_peer_k - 1),
            )
        if not peers:
            logger.info("Leiden cdi (%s,%s): no_cross_domain_peer, skip", domain_idx, subtopic_idx)
            return False

        seed_notes = await _fetch_pair_notes(db, domain_idx, subtopic_idx)
        if len(seed_notes) < 2:
            return False
        seed_cap = _settings.cross_domain_seed_notes_cap
        peer_cap = _settings.cross_domain_peer_notes_cap

        # covers：seed + 各 peer 的「整配對」note id（insight 代表這幾個配對都參與過，
        # 之後 Phase B 不再以其中任何一個為 seed 補生近重複的 insight）
        covers_ids: set[str] = {str(n.id) for n in seed_notes}
        pairs_meta: list[list[int]] = [[domain_idx, subtopic_idx]]

        domains: list[dict] = [{
            "code": "A",
            "name": seed_name or "(未命名)",
            "notes": [_note_dict(n) for n in seed_notes[:seed_cap]],
        }]
        markers: list[str] = [marker]
        code_ord = ord("B")
        for peer in peers:
            peer_notes = await _fetch_pair_notes(db, peer["domain"], peer["subtopic"])
            if not peer_notes:
                continue
            peer_name = (await _community_name(db, "subtopic", peer["subtopic"], peer["domain"])
                         or await _community_name(db, "domain", peer["domain"]))
            domains.append({
                "code": chr(code_ord),
                "name": peer_name or "(未命名)",
                "notes": [_note_dict(n) for n in peer_notes[:peer_cap]],
            })
            markers.append(_marker(peer["domain"], peer["subtopic"]))
            covers_ids.update(str(n.id) for n in peer_notes)
            pairs_meta.append([peer["domain"], peer["subtopic"]])
            code_ord += 1

    if len(domains) < 2:
        logger.info("Leiden cdi (%s,%s): peers 無筆記, skip", domain_idx, subtopic_idx)
        return False

    logger.info(
        "Leiden cdi: seed=(%s,%s) peers=%s distances=%s",
        domain_idx, subtopic_idx,
        [(p["domain"], p["subtopic"]) for p in peers],
        [f"{p['distance']:.2f}" for p in peers],
    )

    token_stats: dict = {}
    generated = await ai_generate_cdi(domains, token_stats=token_stats,
                                      model=_settings.draft_model)
    if token_stats:
        token_tracker.record("draft", token_stats)
    if not generated:
        logger.warning("Leiden cdi (%s,%s): AI returned None", domain_idx, subtopic_idx)
        return False

    source_section = _build_cross_domain_source_section(generated["flat_notes"])
    draft_id = await _save_draft(
        title=generated["title"],
        content=generated["content"] + "\n\n" + source_section,
        draft_type="insight",
        cluster_ids=markers,
        meta={"pairs": pairs_meta,
              "note_ids": [n["id"] for n in generated["flat_notes"]],
              "covers_note_ids": sorted(covers_ids)},
        notify=False,  # 下方自行廣播含 cross_domain/note_count 的更豐富事件
    )
    # 同組配對的舊 insight（覆蓋率衰減後重生的前一版）讓位歸檔，避免近重複累積
    await _archive_superseded(covers_ids, draft_id, draft_type="insight")
    logger.info("Leiden cross-domain insight created: %s (seed=(%s,%s) + %d peers)",
                generated["title"], domain_idx, subtopic_idx, len(markers) - 1)
    await notification_manager.broadcast({
        "type": "insight_analysis_ready",
        "draft_id": draft_id,
        "draft_type": "insight",
        "title": generated["title"],
        "note_count": len(generated["flat_notes"]),
        "cross_domain": True,
        "cluster_ids": markers,
    })
    return True


def _build_source(notes_for_ai: list[dict]) -> str:
    from app.workers.tasks.generate_draft import _build_source_section
    return _build_source_section(notes_for_ai)


async def scan_and_trigger(min_notes: int = DEFAULT_MIN_NOTES, dry_run: bool = True,
                           limit: int | None = None, chain: bool = True,
                           concurrency: int = 1) -> dict:
    """掃描所有 Leiden (領域, 子題) 配對，對「筆記數 >= min_notes 且素材尚未被覆蓋」者生草稿。
    limit 非 None 時只取前 N 個（依筆記數 desc），用來先小批測試品質。
    concurrency > 1 時多配對並發生成（有界，避免搶爆 claude.exe）——舊模式又快又多靠的就是並發。"""
    async with AsyncSessionLocal() as db:
        rows = await _pair_coverage_rows(db, min_notes)
        metaless = await _metaless_markers(db, "article")

    candidates = [(d, s) for d, s, total, cov in rows
                  if _pair_pending(total, cov, _marker(d, s), metaless, min_notes)]
    if limit is not None:
        candidates = candidates[:limit]

    if dry_run:
        results = [await generate_draft_for_leiden_subtopic(d, s, dry_run=True, chain=chain)
                   for d, s in candidates]
    else:
        sem = asyncio.Semaphore(max(1, concurrency))
        # 撞到額度上限就收手：剩下的配對必然同樣失敗，繼續只是每個都空 spawn claude.exe
        # 一遍（全量 --apply 尤其痛）。對齊 run_auto_generation 的 usage_limited 短路（2026-07-11）。
        usage_limited = {"hit": False}

        async def _one(d: int, s: int):
            async with sem:
                if usage_limited["hit"]:
                    return {"domain": d, "subtopic": s, "generated": False, "skipped": "usage_limited"}
                try:
                    return await generate_draft_for_leiden_subtopic(d, s, dry_run=False, chain=chain)
                except Exception as exc:  # 單篇失敗不拖垮整批；error 帶回去讓心跳/前台看得到原因
                    if _is_usage_limit_error(exc):
                        usage_limited["hit"] = True
                        logger.warning("Leiden 配對 (%s,%s) 撞到用量上限，剩餘配對本次不再嘗試", d, s)
                    else:
                        logger.error("Leiden 配對 (%s,%s) 生成失敗：%s", d, s, exc)
                    return {"domain": d, "subtopic": s, "generated": False, "error": str(exc)}

        results = await asyncio.gather(*[_one(d, s) for d, s in candidates])

    return {
        "eligible_pairs": len(rows),
        "already_done": len(rows) - len([1 for d, s, total, cov in rows
                                         if _pair_pending(total, cov, _marker(d, s), metaless, min_notes)]),
        "to_generate": len(candidates),
        "dry_run": dry_run,
        "results": results,
    }


async def scan_status(min_notes: int = DEFAULT_MIN_NOTES) -> dict:
    """唯讀狀態：成熟配對數 / 已生成 / 待生成。

    單發 SQL 算每配對覆蓋率 + 一次 marker fallback 查詢，不呼叫 LLM、不寫 DB、
    也不逐配對抓筆記，給筆記頁狀態列高頻輪詢用。"""
    async with AsyncSessionLocal() as db:
        rows = await _pair_coverage_rows(db, min_notes)
        metaless = await _metaless_markers(db, "article")
    pending = sum(1 for d, s, total, cov in rows
                  if _pair_pending(total, cov, _marker(d, s), metaless, min_notes))
    return {
        "eligible_pairs": len(rows),
        "already_done": len(rows) - pending,
        "pending": pending,
    }


# 正在補分析中的配對 marker（同 _INFLIGHT_ARTICLE_MARKERS 的道理：
# 手動觸發輪 + Stage 6 worker 輪重疊時，同配對別雙倍生成分析）
_INFLIGHT_ANALYSIS_MARKERS: set[str] = set()


async def backfill_analyses_for_pair(domain_idx: int, subtopic_idx: int, missing: set[str]) -> dict:
    """為『已有文章但缺分析』的配對補生缺的 gap / contradiction / 跨領域 insight。

    idempotent：只生 missing 集合裡的類型；上輪失敗的分析下輪會再被叫進來補，不永久漏。"""
    marker = _marker(domain_idx, subtopic_idx)
    if marker in _INFLIGHT_ANALYSIS_MARKERS:
        logger.info("Leiden (%s,%s) 分析補生進行中，跳過以防重複", domain_idx, subtopic_idx)
        return {"generated": [], "skipped": "inflight"}
    _INFLIGHT_ANALYSIS_MARKERS.add(marker)
    try:
        return await _backfill_analyses_inner(domain_idx, subtopic_idx, missing, marker)
    finally:
        _INFLIGHT_ANALYSIS_MARKERS.discard(marker)


async def _backfill_analyses_inner(domain_idx: int, subtopic_idx: int,
                                   missing: set[str], marker: str) -> dict:
    from app.services.ai.draft_generator import (
        MAX_NOTES_IN_PROMPT,
        generate_gap_analysis as ai_generate_gap,
        generate_contradiction_analysis as ai_generate_contradiction,
    )
    from app.services.token_tracker import token_tracker
    from app.config import settings as _settings
    async with AsyncSessionLocal() as db:
        notes = await _fetch_pair_notes(db, domain_idx, subtopic_idx)
        sub_name = await _community_name(db, "subtopic", subtopic_idx, domain_idx)
        dom_name = await _community_name(db, "domain", domain_idx)
    if len(notes) < 2:
        return {"generated": []}

    notes_data = [_note_dict(n) for n in notes]
    notes_for_ai = _stratified_sample(notes_data, MAX_NOTES_IN_PROMPT)
    threshold = _settings.draft_small_cluster_threshold
    draft_model = (_settings.draft_small_cluster_model
                   if threshold > 0 and len(notes_for_ai) < threshold
                   else _settings.draft_model)

    # 缺漏/矛盾需比文章更多筆記，否則只是硬湊（與 _chain_analyses 同門檻）。
    enough_for_analysis = len(notes_for_ai) >= _settings.analysis_min_notes

    analysis_meta = {"pair": [domain_idx, subtopic_idx],
                     "note_ids": [n["id"] for n in notes_for_ai],
                     "covers_note_ids": [nd["id"] for nd in notes_data]}

    generated: list[str] = []
    for dtype, fn in (("gap", ai_generate_gap), ("contradiction", ai_generate_contradiction)):
        if dtype not in missing or not enough_for_analysis:
            continue
        try:
            stats: dict = {}
            result = await fn(notes_for_ai, token_stats=stats, model=draft_model)
            if stats:
                token_tracker.record("draft", stats)
            if result:
                new_id = await _save_draft(
                    title=result["title"],
                    content=result["content"] + "\n\n" + _build_source(notes_for_ai),
                    draft_type=dtype,
                    cluster_ids=[marker],
                    meta=dict(analysis_meta),
                )
                # 覆蓋率衰減重生的舊分析讓位歸檔，避免近重複累積
                await _archive_superseded(set(analysis_meta["covers_note_ids"]), new_id,
                                          draft_type=dtype)
                generated.append(dtype)
        except ClaudeUsageLimitError:
            raise  # 額度耗盡要浮上去給 _guarded 設 usage_limited、觸發冷卻，不能吞成本輪 log
        except Exception as exc:
            logger.error("Leiden backfill %s (%s,%s) failed: %s", dtype, domain_idx, subtopic_idx, exc)

    if "insight" in missing:
        # 無 peer 的配對這裡會走 skip（只做一次便宜的向量查詢、不呼叫 LLM），可安全地每輪重試。
        # 只在真的落庫時才記進 generated（回傳 bool）——否則 analyses_made 會虛報進度、
        # 且無 peer 配對會讓 Phase C 穩態判斷永遠不成立（2026-07-11）。
        try:
            if await _generate_cross_domain_insight_for_pair(
                domain_idx, subtopic_idx, marker, sub_name or dom_name,
            ):
                generated.append("insight")
        except ClaudeUsageLimitError:
            raise  # 額度耗盡要浮上去給 _guarded 設 usage_limited，不能吞
        except Exception as exc:
            logger.error("Leiden backfill insight (%s,%s) failed: %s", domain_idx, subtopic_idx, exc)

    return {"generated": generated}


async def run_auto_generation(
    article_limit: int = 3,
    analysis_limit: int = 3,
    min_notes: int = DEFAULT_MIN_NOTES,
    call_timeout: float | None = 240.0,
    compilation_limit: int = 1,
    should_abort=None,
) -> dict:
    """自動生成主流程（三型並行，按「各自就緒」推進；2026-07-17 拆掉全域閘門）。

    每輪配額＝article_limit 篇文章＋analysis_limit 篇分析＋compilation_limit 篇綜述，
    三型同輪混跑，共用 draft_generation_concurrency 並發上限：
    Phase A：對『素材未被覆蓋』的成熟配對生文章（chain=False）。
    Phase B：對『自己已有文章但缺分析』的配對補 gap/contradiction/insight——
             按配對就緒即跑，不再等全部文章追平（過去 221 配對要等四十幾輪才見分析）。
    Phase C：對『自己已完工（文章齊、真實分析齊）且缺綜述/已過期』的領域合綜述——
             按領域就緒即跑；還在長文章或補分析的領域先排除，避免合了馬上過期重燒。
    分析的缺漏判定同樣走覆蓋率（covers_note_ids），Leiden 重建後不會因編號漂移
    把舊分析認成新配對的、也不會重複補生。

    `should_abort`：回傳 True 時本輪收手——已在寫的那幾篇會寫完，還沒開跑的
    （含 Phase B/C）全部跳過。自動 worker 拿它對使用者「中途關掉開關」即時反應；
    過去開關只在輪與輪之間檢查，關掉後同一輪還會繼續開新文章（2026-07-11 實錄，
    一輪最多 article+analysis+compilation 篇都燒下去）。手動觸發路徑不傳＝不受影響。
    """
    async with AsyncSessionLocal() as db:
        cov_rows = await _pair_coverage_rows(db, min_notes)
        pair_notes = await _pair_note_map(db, min_notes)
        art_metaless = await _metaless_markers(db, "article")
        type_cov: dict[str, set[str]] = {}
        type_metaless: dict[str, set[str]] = {}
        for t in ("gap", "contradiction", "insight"):
            type_cov[t] = await _covered_note_ids(db, t)
            type_metaless[t] = await _metaless_markers(db, t)

    # 本輪失敗收集：worker 心跳靠這個把「每篇都在失敗」攤到前台（不再吞掉只寫 log）。
    errors: list[str] = []
    usage_limited = {"hit": False}

    def _aborted() -> bool:
        return bool(should_abort and should_abort())

    async def _guarded(coro, tag: str, d: int, s: int, timeout):
        # 不再用 asyncio.wait_for 包：claude-agent-sdk 底層是 anyio，用 asyncio.wait_for
        # 把它的 query() 丟到另一個 task 跑會破壞 anyio 的 cancel scope / task group，
        # 造成當場 deadlock（2026-07-06 自動生成卡死後端的真因）。手動路徑本來就沒包、能跑，
        # 這裡對齊：直接 await，靠單篇 try/except 隔離失敗即可（timeout 參數保留但不再使用）。
        try:
            return await coro
        except Exception as exc:
            errors.append(f"{tag} ({d},{s}): {exc}")
            if _is_usage_limit_error(exc):
                usage_limited["hit"] = True
                logger.warning("Leiden %s (%s,%s) 撞到 Claude 用量上限，本輪剩餘配對不再嘗試：%s",
                               tag, d, s, exc)
            else:
                logger.error("Leiden %s (%s,%s) failed: %s", tag, d, s, exc)
        return None

    # ── Phase A：文章優先（有界並發，快速把文章冒出來）──
    from app.config import settings as _settings
    need_article = [(d, s) for d, s, total, cov in cov_rows
                    if _pair_pending(total, cov, _marker(d, s), art_metaless, min_notes)]
    articles_made = 0
    sem = asyncio.Semaphore(max(1, _settings.draft_generation_concurrency))

    async def _one_article(d: int, s: int):
        async with sem:
            if usage_limited["hit"] or _aborted():
                return None  # 用量已耗盡／使用者已關掉開關，這輪不再白燒 claude.exe
            return await _guarded(
                generate_draft_for_leiden_subtopic(d, s, dry_run=False, chain=False),
                "article", d, s, call_timeout,
            )

    a_results = await asyncio.gather(*[_one_article(d, s) for d, s in need_article[:article_limit]])
    articles_made = sum((r or {}).get("articles", 0) for r in a_results if r)
    pairs_done = sum(1 for r in a_results if r and r.get("generated"))

    # ── Phase B：按配對就緒補分析（可續生；不等其他配對的文章）──
    # 候選迴圈本來就會跳過「自己還缺文章」的配對（含本輪剛生的，快照未反映、留到下輪），
    # 所以拆掉全域「文章全部追平」閘門後，順序保證仍然成立。
    analyses_made = 0
    compilations_made = 0
    cands: list[tuple[int, int, set[str]]] = []
    if not _aborted():
        for d, s, total, cov in cov_rows:
            if _pair_pending(total, cov, _marker(d, s), art_metaless, min_notes):
                continue  # 還缺文章的配對不補分析（剛生的這輪 marker/meta 尚未反映，留到下輪）
            mk = _marker(d, s)
            ids = pair_notes.get((d, s), [])
            # 生成端對 gap/contradiction 有 analysis_min_notes 門檻（_backfill_analyses_inner），
            # 筆記數不足的配對永遠生不出這兩型、覆蓋率永遠 <1 → 過去會永久留在 cands、
            # 把 Phase C 的 `not cands` 閘門永久卡死（2026-07-11 修）。這裡對齊門檻：
            # 不足的配對只把 insight 視為可補（有 peer 就能生），gap/contradiction 直接視為 done。
            enough_for_analysis = len(ids) >= _settings.analysis_min_notes
            missing = set()
            for t in ("gap", "contradiction", "insight"):
                if t in ("gap", "contradiction") and not enough_for_analysis:
                    continue
                if mk in type_metaless[t]:
                    continue
                if _coverage(ids, type_cov[t]) >= COVERAGE_DONE_RATIO:
                    continue
                missing.add(t)
            if missing:
                cands.append((d, s, missing))
        # 缺 gap/contradiction（要真的跑 LLM）排前面；只缺 insight 的排後面（多半是無 peer 的便宜 skip）
        cands.sort(key=lambda c: 0 if (c[2] & {"gap", "contradiction"}) else 1)

        async def _one_backfill(d: int, s: int, missing: set[str]):
            async with sem:  # 與文章共用同一個並發上限：draft_generation_concurrency
                if usage_limited["hit"] or _aborted():
                    return None
                return await _guarded(
                    backfill_analyses_for_pair(d, s, missing),
                    "analyses", d, s, (call_timeout * 3 if call_timeout else None),
                )

        b_results = await asyncio.gather(
            *[_one_backfill(d, s, m) for d, s, m in cands[:analysis_limit]]
        )
        for res in b_results:
            if res:
                analyses_made += len(res.get("generated", []))

    # ── Phase C：按領域就緒補綜述（設計文件 P2）──
    # 每輪最多 compilation_limit 篇；來源沒變的領域 up_to_date 便宜跳過、不燒 token。
    # 「就緒」＝該領域自己沒有待生的文章、也沒有真實待補的 gap/contradiction——
    # 還在長的領域先排除，避免合了馬上過期重燒（全域「等全部追平」的閘門已拆）。
    # 排除判定刻意不看 insight：無跨領域 peer 的配對 insight 永遠生不出來，
    # 看了會讓那些領域永久卡住、綜述一次都不會自動跑（2026-07-11 同型教訓）。
    pending_domains = {d for d, s in need_article}
    pending_domains |= {d for d, s, missing in cands if missing & {"gap", "contradiction"}}
    if compilation_limit > 0 and not usage_limited["hit"] and not _aborted():
        from app.workers.tasks.domain_synthesis import (
            generate_compilation_for_domain, pick_next_domain,
        )
        for _ in range(compilation_limit):
            d_idx = await pick_next_domain(exclude=pending_domains)
            if d_idx is None:
                break
            res = await _guarded(
                generate_compilation_for_domain(d_idx, dry_run=False),
                "compilation", d_idx, -1, None,
            )
            if not (res and res.get("generated")):
                break  # skipped / 失敗都停，別在同一輪空轉
            compilations_made += 1

    return {
        "articles_made": articles_made,
        "analyses_made": analyses_made,
        "compilations_made": compilations_made,
        "articles_pending": max(0, len(need_article) - pairs_done),
        "errors": len(errors),
        "last_error": errors[-1] if errors else None,
        "usage_limited": usage_limited["hit"],
    }
