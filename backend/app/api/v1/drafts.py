import asyncio
import logging
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from pydantic import BaseModel

from app.db.session import get_db
from app.models.draft import Draft
from app.models.draft_version import DraftVersion
from app.models.cluster import TopicCluster, TopicClusterNote
from app.models.writing_style import WritingStyle
from app.schemas.draft import DraftList, DraftOut, DraftUpdate
from app.schemas.writing_style import ApplyStyleIn
from app.config import settings

logger = logging.getLogger(__name__)
router = APIRouter()

ALLOWED_DRAFT_STATUSES = frozenset(
    {"pending", "generated", "user_editing", "published", "archived"}
)


# ── helpers ──────────────────────────────────────────────

async def _cluster_stats_map(db: AsyncSession, cluster_ids: list[str]) -> dict[str, tuple[int, float]]:
    """cluster_id -> (note_count, concept_score)；固定 2 次查詢，供 list_drafts 批次使用。"""
    uniq = list(dict.fromkeys(cid for cid in cluster_ids if cid))
    if not uniq:
        return {}
    counts: dict[str, int] = {}
    count_rows = await db.execute(
        select(TopicClusterNote.cluster_id, func.count())
        .where(TopicClusterNote.cluster_id.in_(uniq))
        .group_by(TopicClusterNote.cluster_id)
    )
    for cid, cnt in count_rows.all():
        counts[str(cid)] = int(cnt or 0)
    scores: dict[str, float] = {}
    score_rows = await db.execute(
        select(TopicCluster.id, TopicCluster.concept_score).where(TopicCluster.id.in_(uniq))
    )
    for cid, cs in score_rows.all():
        scores[str(cid)] = float(cs or 0.0)
    return {cid: (counts.get(cid, 0), scores.get(cid, 0.0)) for cid in uniq}


async def _cluster_names_map(db: AsyncSession, cluster_ids: list[str]) -> dict[str, str]:
    """cluster_id -> name。給跨領域 insight draft 的 linked_clusters 欄位使用。"""
    uniq = list({cid for cid in cluster_ids if cid})
    if not uniq:
        return {}
    rows = await db.execute(
        select(TopicCluster.id, TopicCluster.name).where(TopicCluster.id.in_(uniq))
    )
    return {str(r[0]): (r[1] or "") for r in rows.all()}


# 來源筆記區塊每則帶 data-note-id="<uuid>"（見 workers/tasks/generate_draft.py 的
# _build_source_section）。空 id（data-note-id=""）不算，避免把佔位符計入。
_SOURCE_NOTE_ID_RE = re.compile(r'data-note-id="[^"]+"')


def _count_source_notes(content: str | None) -> int:
    """數草稿引用了幾則來源筆記 = 內文 data-note-id 標記數。空殼草稿自然回 0。"""
    if not content:
        return 0
    return len(_SOURCE_NOTE_ID_RE.findall(content))


def _draft_dict_from_row(
    draft: Draft,
    stats: dict[str, tuple[int, float]] | None,
    cluster_names: dict[str, str] | None = None,
) -> dict:
    # note_count 一律數草稿實際引用的來源筆記（內文 data-note-id），對舊質心草稿、
    # Leiden 草稿、跨領域 insight 都一致。舊寫法只認 draft.cluster_id 的叢集 stats，
    # 導致 cluster_id 為 NULL 的 Leiden 草稿永遠顯示 0。
    # compilation 的來源是文章不是筆記（內文無 data-note-id），改數 meta 的來源文章數。
    note_count = _count_source_notes(draft.content)
    draft_meta = getattr(draft, "meta", None)
    if (getattr(draft, "draft_type", "") or "") == "compilation" and isinstance(draft_meta, dict):
        note_count = len(draft_meta.get("source_draft_ids") or []) or note_count
    concept_score = 0.0
    if draft.cluster_id and stats is not None:
        _, concept_score = stats.get(draft.cluster_id, (0, 0.0))
    threshold = settings.article_threshold
    threshold_progress = min(1.0, concept_score / threshold) if threshold > 0 else 0.0

    raw_cids = getattr(draft, "cluster_ids", None)
    cluster_ids_list: list[str] | None = None
    linked_clusters: list[dict] | None = None
    if isinstance(raw_cids, list) and raw_cids:
        cluster_ids_list = [str(cid) for cid in raw_cids]
        if cluster_names is not None:
            linked_clusters = [
                {"id": cid, "name": cluster_names.get(cid, "")}
                for cid in cluster_ids_list
            ]

    return {
        "id": draft.id,
        "cluster_id": draft.cluster_id,
        "cluster_ids": cluster_ids_list,
        "linked_clusters": linked_clusters,
        "title": draft.title,
        "content": draft.content,
        "draft_type": getattr(draft, "draft_type", "article") or "article",
        "status": draft.status,
        "note_count": note_count,
        "concept_score": round(concept_score, 1),
        "threshold_progress": round(threshold_progress, 3),
        "meta": getattr(draft, "meta", None),
        "is_stale": None,  # compilation 清單/單篇端點會另行填入
        "created_at": draft.created_at,
        "updated_at": draft.updated_at,
    }


async def _draft_to_out(draft: Draft, db: AsyncSession) -> dict:
    """將 Draft ORM 轉成含 note_count / concept_score 的 dict（單筆：最多 3 次查詢）。"""
    stats: dict[str, tuple[int, float]] = {}
    if draft.cluster_id:
        stats = await _cluster_stats_map(db, [draft.cluster_id])
    # 跨領域 insight：解析 cluster_ids → 叢集名
    cluster_names: dict[str, str] = {}
    raw_cids = getattr(draft, "cluster_ids", None)
    if isinstance(raw_cids, list) and raw_cids:
        cluster_names = await _cluster_names_map(db, [str(c) for c in raw_cids])
    return _draft_dict_from_row(draft, stats, cluster_names)


# 與前端 lib/draftContent.ts splitDraftContent 對齊：把「來源筆記」區塊從正文切出，
# 讓風格潤飾只改正文，來源清單（含 [n] 註腳與 note id）原封不動。
_SOURCES_MD_RE = re.compile(r"\n---\s*\n+\s*##\s*來源筆記\s*\n", re.IGNORECASE)
_SOURCES_H2_RE = re.compile(r"<h2[^>]*>\s*來源筆記\s*</h2>", re.IGNORECASE)


def _split_sources(raw: str) -> tuple[str, str]:
    """回傳 (正文, 來源區塊)；沒有來源區塊時來源為空字串。"""
    if not raw:
        return "", ""
    m = _SOURCES_MD_RE.search(raw)
    if m:
        rest = raw[m.end():].lstrip()
        return raw[:m.start()].rstrip(), f"---\n\n## 來源筆記\n\n{rest}"
    h = _SOURCES_H2_RE.search(raw)
    if h:
        return raw[:h.start()].rstrip(), raw[h.start():].lstrip()
    return raw, ""


_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MD_HEADING_RE = re.compile(r"#+\s")


def _content_preview(raw: str | None, limit: int = 200) -> str:
    """清單用預覽：去掉來源筆記區塊與 markdown/HTML 標記後取前 limit 字。"""
    if not raw:
        return ""
    body, _ = _split_sources(raw)
    plain = _HTML_TAG_RE.sub("", body)
    plain = _MD_HEADING_RE.sub("", plain)
    plain = re.sub(r"\s+", " ", plain).strip()
    return plain[:limit]


async def _save_version(
    db: AsyncSession, draft: Draft, version_type: str = "auto", label: str | None = None
):
    """儲存一筆草稿版本；label 記該快照關聯的動作（如潤飾用的風格名）。"""
    version = DraftVersion(
        draft_id=draft.id,
        title=draft.title,
        content=draft.content,
        version_type=version_type,
        label=label,
    )
    db.add(version)


# 每篇草稿保留的 user_edit 版本上限。autosave（打字停 1.2 秒即 PATCH）每次都存一筆
# 全文快照，無上限會讓版本表無限增生、且把有意義的還原點（潤飾前/還原前/AI 初稿）
# 擠出最近 50 筆的可見窗。只修剪 user_edit，其他型別永久保留（2026-07-11）。
_USER_EDIT_VERSION_KEEP = 20


async def _prune_user_edit_versions(db: AsyncSession, draft_id: str, keep: int = _USER_EDIT_VERSION_KEEP):
    from sqlalchemy import select, delete as sql_delete
    rows = (await db.execute(
        select(DraftVersion.id)
        .where(DraftVersion.draft_id == draft_id)
        .where(DraftVersion.version_type == "user_edit")
        .order_by(DraftVersion.created_at.desc(), DraftVersion.id.desc())
    )).scalars().all()
    if len(rows) > keep:
        await db.execute(sql_delete(DraftVersion).where(DraftVersion.id.in_(rows[keep:])))


# ── Manual trigger ───────────────────────────────────────

@router.post("/generate-analysis")
async def generate_analysis_drafts(db: AsyncSession = Depends(get_db)):
    """Lazy-generate gap + contradiction + insight drafts for all ready clusters that don't have them yet.

    Called when the user opens /gaps, /contradictions, or /insights so we only pay for AI
    when someone actually looks at the analysis — not on every cluster threshold crossing.

    舊路徑落日（legacy_draft_auto_trigger=False）時整支停用：這個 endpoint 沒有走
    debounce/門檻判斷，使用者一開分析頁就會批次幫「所有」缺分析的舊叢集補生成，
    會持續跟 Leiden 新路徑搶 claude.exe 資源。
    """
    if not settings.legacy_draft_auto_trigger:
        return {"queued": 0, "already_exists": 0, "skipped": "legacy_draft_auto_trigger disabled"}

    from sqlalchemy import select, and_
    from app.models.cluster import TopicCluster
    import asyncio

    # Find clusters that already have a completed article draft.
    # （早期版本依賴 cluster.status == "ready"，但 article 完成後叢集會被翻成
    #  "drafted"，"ready" 只存在於生成中的短暫窗口，導致 analysis 永遠抓不到。）
    article_drafts_result = await db.execute(
        select(Draft.cluster_id).where(
            Draft.draft_type == "article",
            Draft.status != "pending",
            Draft.cluster_id.isnot(None),
        )
    )
    ready_ids = list({str(r[0]) for r in article_drafts_result.fetchall() if r[0]})

    if not ready_ids:
        return {"queued": 0, "already_exists": 0}

    analysis_types = ("gap", "contradiction", "insight")

    # Find which of those already have analysis drafts.
    # 注意：insight 只有「跨領域版」(cluster_ids IS NOT NULL) 才算已生成；
    # 舊版單叢集 insight (cluster_ids IS NULL) 不擋路，讓新版有機會生成。
    existing_result = await db.execute(
        select(Draft.cluster_id, Draft.draft_type, Draft.cluster_ids)
        .where(Draft.cluster_id.in_(ready_ids))
        .where(Draft.draft_type.in_(analysis_types))
    )
    existing: dict[str, set[str]] = {}
    for cid, dtype, cids in existing_result.fetchall():
        if dtype == "insight" and not cids:
            continue  # 舊版單叢集 insight，不算「已生成」
        existing.setdefault(str(cid), set()).add(dtype)

    from app.workers.tasks.generate_draft import (
        generate_gap_for_cluster,
        generate_contradiction_for_cluster,
        generate_cross_domain_insight,
    )

    generators = {
        "gap": generate_gap_for_cluster,
        "contradiction": generate_contradiction_for_cluster,
        # insight 使用新版跨叢集：輸入 seed_cluster_id，內部自己挑 peers
        "insight": generate_cross_domain_insight,
    }

    queued = 0
    already_exists = 0
    for cid in ready_ids:
        has = existing.get(cid, set())
        for dtype in analysis_types:
            if dtype not in has:
                asyncio.create_task(generators[dtype](cid))
                queued += 1
            else:
                already_exists += 1

    logger.info("generate-analysis: queued=%d, already_exists=%d", queued, already_exists)
    return {"queued": queued, "already_exists": already_exists}


@router.get("/insight-stats")
async def get_insight_stats(db: AsyncSession = Depends(get_db)):
    """insight 頁專用統計：有文章草稿的叢集數、已有跨領域 insight 的叢集數、尚未生成數。"""
    # 有 article draft 的叢集
    article_ids_result = await db.execute(
        select(Draft.cluster_id).where(
            Draft.draft_type == "article",
            Draft.status != "pending",
            Draft.cluster_id.isnot(None),
        )
    )
    total_with_article = len({str(r[0]) for r in article_ids_result.fetchall() if r[0]})

    # 已有跨領域 insight（cluster_ids IS NOT NULL）的種子叢集數
    cross_result = await db.execute(
        select(Draft.cluster_id).where(
            Draft.draft_type == "insight",
            Draft.cluster_id.isnot(None),
            Draft.cluster_ids.isnot(None),
        )
    )
    cross_domain_count = len({str(r[0]) for r in cross_result.fetchall() if r[0]})

    return {
        "total_with_article": total_with_article,
        "cross_domain_insight": cross_domain_count,
        "pending_insight": max(0, total_with_article - cross_domain_count),
    }


@router.post("/generate")
async def generate_drafts_now():
    """手動觸發一次性草稿掃描（跳過 10 分鐘 debounce）。

    與背景 `_draft_worker` 共用邏輯，但 force_bypass_debounce=True 表示不等待
    冷靜期。回傳本次掃描的統計，讓前端 UI 能顯示「為什麼沒產出」的診斷訊息。
    """
    from app.workers.queue_manager import run_draft_check_once
    result = await run_draft_check_once(force_bypass_debounce=True)
    logger.info("Manual draft generation triggered: %s", result)
    return result


class LeidenGenIn(BaseModel):
    limit: int | None = 1        # 一次生幾篇（依子題筆記數 desc）；None = 全部符合的
    min_notes: int | None = None  # 子題至少幾則筆記才生；None = 用預設


@router.post("/generate-leiden")
async def generate_leiden(body: LeidenGenIn):
    """從新的 Leiden 領域/子題配對生成文章草稿（背景執行、不阻塞請求）。

    預設一次生 1 篇（筆記數最多、尚未生過的子題）；每篇約 30–60 秒，
    完成後自動接力 gap/contradiction/跨領域 insight，並出現在草稿列表。
    """
    import asyncio
    from app.workers.tasks.leiden_draft import scan_and_trigger, DEFAULT_MIN_NOTES

    min_notes = body.min_notes if (body.min_notes and body.min_notes > 0) else DEFAULT_MIN_NOTES
    preview = await scan_and_trigger(min_notes=min_notes, dry_run=True, limit=body.limit)
    to_gen = preview.get("to_generate", 0)
    concurrency = settings.draft_generation_concurrency

    if to_gen > 0:
        async def _bg():
            from app.workers.queue_manager import (
                mark_manual_generation_start, mark_manual_generation_end,
                bump_generated_session, set_last_generation_error,
            )
            # 更新共用心跳，讓筆記頁狀態列即時顯示「生成中…（已生成 N 篇）」，計數不再卡 0
            mark_manual_generation_start()
            try:
                # chain=False：只生文章（快），對齊舊模式「只自動生 article、分析延後」；
                # gap/contradiction/insight 由背景 Phase B 之後補上。concurrency>1 多篇並發。
                res = await scan_and_trigger(
                    min_notes=min_notes, dry_run=False, limit=body.limit,
                    chain=False, concurrency=concurrency,
                )
                # 巨無霸配對會切塊生多篇，計「篇數」而非「配對數」
                made = sum(r.get("articles", 1 if r.get("generated") else 0)
                           for r in res.get("results", []))
                bump_generated_session(made)
                errs = [r.get("error") for r in res.get("results", []) if r.get("error")]
                set_last_generation_error(errs[-1] if errs else None)
                logger.info("Leiden 手動生成完成 %s 篇（min_notes=%s, limit=%s, 並發=%s）",
                            made, min_notes, body.limit, concurrency)
            except Exception as exc:  # 背景任務例外要自己吞＋記錄，否則靜默丟失
                set_last_generation_error(str(exc))
                logger.error("Leiden 草稿背景生成失敗：%s", exc)
            finally:
                mark_manual_generation_end()
        asyncio.create_task(_bg())
        logger.info("Leiden 生成已排入 %s 篇（min_notes=%s, limit=%s, 並發=%s）",
                    to_gen, min_notes, body.limit, concurrency)

    return {
        "queued": to_gen,
        "eligible_pairs": preview.get("eligible_pairs", 0),
        "already_done": preview.get("already_done", 0),
        "min_notes": min_notes,
    }


# ── 自動生成文章開關（筆記頁）────────────────────────────

class AutoGenIn(BaseModel):
    enabled: bool


@router.get("/auto-generation")
async def get_auto_generation():
    """讀「自動生成文章」開關狀態（筆記頁開關用）。"""
    return {"enabled": settings.auto_article_generation}


@router.get("/auto-generation/status")
async def get_auto_generation_status():
    """唯讀：自動生成的即時狀態（筆記頁狀態列用）。

    含開關、成熟主題待生成數，以及背景 worker 心跳（上次/下次掃描、是否生成中、
    本次啟動累計生成數）。掃描為純唯讀計數，不呼叫 LLM、不寫 DB。"""
    import time as _time
    from app.workers.tasks.leiden_draft import scan_status, DEFAULT_MIN_NOTES
    from app.workers.queue_manager import (
        get_auto_draft_status, get_now_generating, _usage_guard_active, _AUTO_DRAFT_POLL,
    )
    from app.services.ai.claude_code_client import get_rate_limit_snapshot
    try:
        counts = await scan_status(min_notes=DEFAULT_MIN_NOTES)
    except Exception as exc:
        logger.warning("auto-generation status 掃描失敗：%s", exc)
        counts = {"eligible_pairs": 0, "already_done": 0, "pending": 0}
    hb = get_auto_draft_status()
    snap = get_rate_limit_snapshot()
    usage_paused = bool(
        settings.draft_pause_on_usage_warning and _usage_guard_active(snap, _time.time())
    )
    return {
        "enabled": settings.auto_article_generation,
        "eligible_pairs": counts["eligible_pairs"],
        "pending": counts["pending"],
        "already_done": counts["already_done"],
        "running": hb["running"],
        "last_run_at": hb["last_run_at"],
        "next_run_at": hb["next_run_at"],
        "generated_session": hb["generated_session"],
        # 現在正在生成的主題名（可能多篇並發）；空清單代表這一刻沒有文章在跑
        "now_generating": get_now_generating(),
        # 上一輪生成的最後一筆錯誤（None＝上輪全部成功）。額度耗盡、逾時等原因
        # 都會出現在這裡，讓前台能解釋「為什麼開著卻沒有新文章」。
        "last_error": hb["last_error"],
        # 訂閱額度快照（CLI 每次呼叫回報；null＝本次啟動後還沒有 LLM 呼叫）
        # 與「額度警戒讓路中」旗標——警戒時自動生成暫停，把額度留給互動工作
        "usage": snap or None,
        "usage_paused": usage_paused,
        "poll_seconds": _AUTO_DRAFT_POLL,
    }


@router.post("/auto-generation")
async def set_auto_generation(body: AutoGenIn):
    """設「自動生成文章」開關。

    開＝Stage 6 worker 定期小批把 Leiden 成熟子題生成文章（含 gap/矛盾/連結接力）；
    關＝完全不自動生成。兩種情況都一併關掉舊質心自動路徑（legacy_draft_auto_trigger），
    避免新舊兩套並跑。手動「生成新草稿」按鈕不受此開關影響。
    """
    from app.config import load_config, save_config, ai_backend_available
    cfg = load_config()
    cfg["auto_article_generation"] = bool(body.enabled)
    cfg["legacy_draft_auto_trigger"] = False  # 退休舊質心自動路徑（不影響手動 API）
    save_config(cfg)
    logger.info("自動生成文章開關 = %s（舊質心自動路徑一併關閉）", bool(body.enabled))

    # 開啟時立刻觸發一輪，不用等背景 worker 睡滿 3 分鐘（原本迴圈是先 sleep 再跑）
    if bool(body.enabled) and not settings.processing_paused and ai_backend_available():
        import asyncio
        from app.workers.queue_manager import (
            mark_manual_generation_start, mark_manual_generation_end,
            bump_generated_session, set_last_generation_error, _AUTO_DRAFT_CALL_TIMEOUT,
        )
        from app.workers.tasks.leiden_draft import run_auto_generation

        async def _kick():
            mark_manual_generation_start()
            try:
                res = await run_auto_generation(
                    article_limit=settings.draft_article_batch,
                    analysis_limit=settings.draft_analysis_batch,
                    call_timeout=_AUTO_DRAFT_CALL_TIMEOUT,
                )
                bump_generated_session(res.get("articles_made", 0) or 0)
                set_last_generation_error(res.get("last_error"))
                logger.info("開啟自動生成→即時觸發：文章 %s 篇", res.get("articles_made", 0))
            except Exception as exc:
                set_last_generation_error(str(exc))
                logger.error("開啟自動生成後的即時觸發失敗：%s", exc)
            finally:
                mark_manual_generation_end()
        asyncio.create_task(_kick())

    return {"enabled": bool(body.enabled)}


# ── 領域綜述（compilation）────────────────────────────────

@router.get("/compilations/status")
async def get_compilations_status():
    """每個「有子題文章」領域的綜述現況：文章數、是否達門檻、既有綜述與是否過期。

    唯讀、不呼叫 LLM。給草稿頁「生成領域綜述」入口顯示可合成的領域。"""
    from app.workers.tasks.domain_synthesis import compilation_status
    items = await compilation_status()
    return {"items": items, "min_articles": settings.compilation_min_articles}


class CompilationGenIn(BaseModel):
    domain_idx: int | None = None  # None = 自動挑最值得合成的領域（文章最多且缺綜述/已過期）


@router.post("/generate-compilation")
async def generate_compilation_endpoint(body: CompilationGenIn):
    """生成（或重生）一篇領域綜述：把該領域的子題文章骨架合成領域級長文（背景執行）。

    來源未變（fingerprint 相同）會直接跳過不燒 token；重生時舊綜述自動歸檔讓位。"""
    import asyncio as _asyncio
    from app.workers.tasks.domain_synthesis import (
        _INFLIGHT_COMPILATIONS, generate_compilation_for_domain, pick_next_domain,
    )

    domain_idx = body.domain_idx
    if domain_idx is None:
        domain_idx = await pick_next_domain()
        if domain_idx is None:
            return {"queued": 0, "reason": "no_eligible_domain",
                    "min_articles": settings.compilation_min_articles}

    # 已在合成中就別回 queued=1（背景會默默跳過，使用者會以為又排了一篇）
    if domain_idx in _INFLIGHT_COMPILATIONS:
        return {"queued": 0, "domain_idx": domain_idx, "skipped": "inflight"}

    preview = await generate_compilation_for_domain(domain_idx, dry_run=True)
    if preview.get("skipped"):
        return {"queued": 0, "domain_idx": domain_idx, **preview}

    async def _bg():
        from app.workers.queue_manager import (
            mark_manual_generation_start, mark_manual_generation_end,
            bump_generated_session, set_last_generation_error,
        )
        mark_manual_generation_start()
        try:
            res = await generate_compilation_for_domain(domain_idx, dry_run=False)
            if res.get("generated"):
                bump_generated_session(1)
            set_last_generation_error(res.get("error"))
            logger.info("領域綜述背景生成完成：%s", res)
        except Exception as exc:  # 背景任務例外要自己吞＋記錄，否則靜默丟失
            set_last_generation_error(str(exc))
            logger.error("領域綜述背景生成失敗：%s", exc)
        finally:
            mark_manual_generation_end()

    _asyncio.create_task(_bg())
    return {"queued": 1, "domain_idx": domain_idx,
            "domain_name": preview.get("domain_name"),
            "articles": preview.get("articles")}


# ── CRUD ─────────────────────────────────────────────────

@router.get("", response_model=DraftList)
async def list_drafts(
    type: str = Query("article", description="Filter by draft_type: article, gap, contradiction, insight"),
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """分頁回傳已完成生成的草稿（不含 pending 與 archived），可按 type 篩選。

    archived 是「讓位歸檔」的舊機生稿（素材被新文覆蓋，見 leiden_draft._archive_superseded）
    與手動歸檔稿——不進清單，否則新舊近重複並排、讓位等於沒發生（對齊 discoveries 頁慣例）。
    清單只含 preview（前 200 字），全文走 GET /drafts/{id}。
    """
    filters = (Draft.status.notin_(("pending", "archived")), Draft.draft_type == type)
    total = (
        await db.execute(select(func.count()).select_from(Draft).where(*filters))
    ).scalar() or 0
    result = await db.execute(
        select(Draft)
        .where(*filters)
        .order_by(Draft.created_at.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    drafts = result.scalars().all()
    cluster_ids = [d.cluster_id for d in drafts if d.cluster_id]
    stats = await _cluster_stats_map(db, cluster_ids)
    # 預取所有跨領域 draft 參照到的叢集名，避免 N+1
    all_linked: list[str] = []
    for d in drafts:
        raw = getattr(d, "cluster_ids", None)
        if isinstance(raw, list):
            all_linked.extend(str(cid) for cid in raw)
    cluster_names = await _cluster_names_map(db, all_linked) if all_linked else {}
    # compilation 清單順便標過期（一次算完整批，不逐篇查）
    stale_map: dict[str, bool] = {}
    if type == "compilation" and drafts:
        from app.workers.tasks.domain_synthesis import stale_map_for_drafts
        try:
            stale_map = await stale_map_for_drafts()
        except Exception as exc:
            logger.warning("compilation stale map 計算失敗：%s", exc)
    items = []
    for d in drafts:
        row = _draft_dict_from_row(d, stats, cluster_names)
        row.pop("content", None)
        row["preview"] = _content_preview(d.content)
        if d.id in stale_map:
            row["is_stale"] = stale_map[d.id]
        items.append(row)
    return {"items": items, "total": int(total), "page": page, "size": size}


@router.get("/{draft_id}", response_model=DraftOut)
async def get_draft(draft_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Draft).where(Draft.id == draft_id))
    draft = result.scalar_one_or_none()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    out = await _draft_to_out(draft, db)
    if (getattr(draft, "draft_type", "") or "") == "compilation":
        from app.workers.tasks.domain_synthesis import stale_map_for_drafts
        try:
            out["is_stale"] = (await stale_map_for_drafts()).get(str(draft.id))
        except Exception as exc:
            logger.warning("compilation stale 計算失敗：%s", exc)
    return out


@router.get("/{draft_id}/related")
async def get_related_drafts(draft_id: str, db: AsyncSession = Depends(get_db)):
    """Find article drafts related to this one via cluster centroid similarity."""
    # 1. Load the draft and its cluster centroid
    draft_result = await db.execute(select(Draft).where(Draft.id == draft_id))
    draft = draft_result.scalar_one_or_none()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if not draft.cluster_id:
        return {"related": []}

    cluster_result = await db.execute(
        select(TopicCluster.centroid, TopicCluster.name)
        .where(TopicCluster.id == draft.cluster_id)
    )
    cluster_row = cluster_result.first()
    if not cluster_row or cluster_row.centroid is None:
        return {"related": []}

    centroid = list(cluster_row.centroid)

    # 2. Find similar clusters (any status) by cosine distance
    from sqlalchemy import text
    similar_result = await db.execute(
        select(
            TopicCluster.id,
            TopicCluster.name,
            TopicCluster.centroid.cosine_distance(centroid).label("distance"),
        )
        .where(TopicCluster.id != draft.cluster_id)
        .where(TopicCluster.centroid.isnot(None))
        .where(TopicCluster.centroid.cosine_distance(centroid) <= 0.50)
        .order_by(TopicCluster.centroid.cosine_distance(centroid))
        .limit(8)
    )
    similar_clusters = similar_result.fetchall()

    if not similar_clusters:
        return {"related": []}

    similar_ids = [row.id for row in similar_clusters]
    sim_map = {row.id: (1.0 - float(row.distance), row.name) for row in similar_clusters}

    # 3. Fetch article drafts from those clusters (most recent per cluster)
    related_drafts_result = await db.execute(
        select(Draft)
        .where(Draft.cluster_id.in_(similar_ids))
        .where(Draft.draft_type == "article")
        .where(Draft.status != "pending")
        .order_by(Draft.updated_at.desc())
    )
    all_related = related_drafts_result.scalars().all()

    # Deduplicate: one per cluster, highest similarity first
    seen_clusters: set[str] = set()
    related = []
    for d in sorted(all_related, key=lambda x: sim_map.get(x.cluster_id, (0, None))[0], reverse=True):
        if d.cluster_id not in seen_clusters:
            seen_clusters.add(d.cluster_id)
            sim, cluster_name = sim_map.get(d.cluster_id, (0.0, None))
            related.append({
                "id": d.id,
                "title": d.title,
                "cluster_label": cluster_name or d.cluster_id[:8],
                "similarity": round(sim, 3),
                "updated_at": d.updated_at,
            })
        if len(related) >= 5:
            break

    return {"related": related}


@router.patch("/{draft_id}", response_model=DraftOut)
async def update_draft(draft_id: str, payload: DraftUpdate, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Draft).where(Draft.id == draft_id))
    draft = result.scalar_one_or_none()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")

    changed = False
    touched = False
    if payload.title is not None and payload.title != draft.title:
        draft.title = payload.title
        changed = True
        touched = True
    if payload.content is not None and payload.content != draft.content:
        draft.content = payload.content
        changed = True
        touched = True
    if payload.status is not None:
        if payload.status not in ALLOWED_DRAFT_STATUSES:
            raise HTTPException(status_code=400, detail="Invalid draft status")
        if payload.status != draft.status:
            draft.status = payload.status
            touched = True

    # 有實質內容改動才存版本（avoid：autosave 只在內容變動時觸發，仍會很密）
    if changed:
        await _save_version(db, draft, version_type="user_edit")
        await _prune_user_edit_versions(db, draft.id)

    if touched:
        draft.updated_at = datetime.utcnow().isoformat()

    await db.commit()
    await db.refresh(draft)
    return await _draft_to_out(draft, db)


# ── 風格潤飾背景 job ─────────────────────────────────────
# 早期版本在 request 內同步潤飾：強風格 2-3 次 LLM 呼叫動輒數分鐘，前端逾時斷線後
# 後端還在跑並默默覆寫草稿，使用者以為「沒變化」（2026-07-16 真實踩坑）。
# 改為入列即回 + SSE 通知（style_polish_done / style_polish_failed），
# 前端另可用 /apply-style/jobs/{job_id} 輪詢兜底。註冊表純記憶體、重啟歸零。

_STYLE_JOBS: dict[str, dict] = {}
_MAX_STYLE_JOBS = 50


def _create_style_job(draft_id: str, style_name: str, mode: str) -> str:
    import uuid

    job_id = uuid.uuid4().hex
    _STYLE_JOBS[job_id] = {
        "status": "running",
        "draft_id": draft_id,
        "style_name": style_name,
        "mode": mode,
        "error": None,
        "created_at": datetime.utcnow().isoformat(),
    }
    while len(_STYLE_JOBS) > _MAX_STYLE_JOBS:
        _STYLE_JOBS.pop(next(iter(_STYLE_JOBS)))
    return job_id


def _style_job_running_for(draft_id: str) -> bool:
    return any(
        job["draft_id"] == draft_id and job["status"] == "running"
        for job in _STYLE_JOBS.values()
    )


async def _run_style_polish_job(
    job_id: str, draft_id: str, style_id: str, mode: str
) -> None:
    """背景潤飾一篇草稿。所有例外收斂成 job 狀態 + SSE 事件，不往外拋。"""
    from app.db.session import AsyncSessionLocal
    from app.services.ai.claude_code_client import ClaudeUsageLimitError
    from app.services.ai.writing_style_service import effective_user_rules, polish_draft
    from app.services.notifications import notification_manager

    error_message: str | None = None
    done_payload: dict | None = None
    try:
        # 讀資料就關 session：LLM 要跑數分鐘，不佔著連線
        async with AsyncSessionLocal() as db:
            draft = (await db.execute(select(Draft).where(Draft.id == draft_id))).scalar_one_or_none()
            style = (await db.execute(select(WritingStyle).where(WritingStyle.id == style_id))).scalar_one_or_none()
            if not draft or not style:
                raise RuntimeError("草稿或風格已被刪除")
            original_content = draft.content or ""
            style_name = style.name or style_id[:8]
            style_profile = style.style_profile
            sample_text = style.sample_text or ""
            user_rules = effective_user_rules(style.user_rules, style.style_profile)

        # 只潤飾正文；來源筆記區塊（[n] 註腳、note id）原封不動接回
        body, sources_block = _split_sources(original_content)
        styled_body = await polish_draft(
            style_profile,
            body,
            sample_text=sample_text,
            mode=mode,
            user_rules=user_rules,
        )
        if not styled_body:
            error_message = "風格潤飾未通過內容保護或模型呼叫失敗，已保留原文"
        else:
            styled = f"{styled_body}\n\n{sources_block}" if sources_block else styled_body
            async with AsyncSessionLocal() as db:
                draft = (await db.execute(select(Draft).where(Draft.id == draft_id))).scalar_one_or_none()
                if not draft:
                    raise RuntimeError("草稿在潤飾期間被刪除")
                # 潤飾期間使用者若編輯過，不能拿舊底稿的改寫結果蓋掉新修改
                if (draft.content or "") != original_content:
                    error_message = "草稿在潤飾期間被編輯過，為避免蓋掉你的修改，這次結果未套用，請再潤一次"
                else:
                    # 潤飾前備份 + 潤飾成品各存一版：成品以風格名命名，之後不管怎麼
                    # 還原、再潤飾，每一次的成品都找得回來（不再只活在下個動作的備份裡）
                    await _save_version(db, draft, version_type="before_style_polish", label=style_name)
                    draft.content = styled
                    draft.updated_at = datetime.utcnow().isoformat()
                    await _save_version(db, draft, version_type="style_polished", label=style_name)
                    await db.commit()
                    done_payload = {
                        "type": "style_polish_done",
                        "job_id": job_id,
                        "draft_id": draft_id,
                        "title": draft.title,
                        "style_name": style_name,
                        "mode": mode,
                    }
                    logger.info("風格潤飾完成：draft=%s style=%s", draft_id[:8], style_name)
    except ClaudeUsageLimitError as exc:
        error_message = str(exc) or "AI 額度已達上限，請等額度重置後再試一次"
    except Exception as exc:  # noqa: BLE001 — 背景 task 例外沒人接，必須自己收斂
        logger.error("風格潤飾背景 job 失敗：draft=%s: %s", draft_id[:8], exc, exc_info=True)
        error_message = f"風格潤飾失敗：{exc}"

    job = _STYLE_JOBS.get(job_id)
    if done_payload:
        if job is not None:
            job.update(status="done")
        await notification_manager.broadcast(done_payload)
    else:
        if job is not None:
            job.update(status="failed", error=error_message)
        await notification_manager.broadcast({
            "type": "style_polish_failed",
            "job_id": job_id,
            "draft_id": draft_id,
            "message": error_message or "風格潤飾失敗",
        })


@router.post("/{draft_id}/apply-style", status_code=202)
async def apply_style(draft_id: str, payload: ApplyStyleIn, db: AsyncSession = Depends(get_db)):
    """用指定風格重寫草稿內文：只換聲音、不動資訊。舊內容存進版本歷史可還原。

    入列即回：潤飾在背景跑，完成後以 SSE 通知，前端可用 job_id 輪詢兜底。
    """
    result = await db.execute(select(Draft).where(Draft.id == draft_id))
    draft = result.scalar_one_or_none()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if not (draft.content or "").strip():
        raise HTTPException(status_code=400, detail="草稿沒有內容可潤飾")
    if _style_job_running_for(draft_id) or _rewrite_job_running_for(draft_id):
        raise HTTPException(status_code=409, detail="這篇草稿已經在潤飾或改稿中，等它完成再試")

    style_result = await db.execute(
        select(WritingStyle).where(WritingStyle.id == payload.style_id)
    )
    style = style_result.scalar_one_or_none()
    if not style:
        raise HTTPException(status_code=404, detail="Writing style not found")
    # 舊 bug 會讓「只存了固定規則、沒訓練過」的風格帶著 {"user_rules": [...]} 假畫像，
    # 所以不能只看 truthy——要看畫像有沒有實質內容
    profile = style.style_profile if isinstance(style.style_profile, dict) else {}
    if not any(key != "user_rules" and value for key, value in profile.items()):
        raise HTTPException(status_code=400, detail="此風格尚未訓練，請先在風格頁完成訓練")

    job_id = _create_style_job(draft_id, style.name or style.id[:8], payload.mode)
    asyncio.create_task(
        _run_style_polish_job(job_id, draft_id, payload.style_id, payload.mode),
        name=f"style-polish-{job_id}",
    )
    return {"job_id": job_id, "draft_id": draft_id}


@router.get("/apply-style/jobs/{job_id}")
async def style_job_status(job_id: str):
    job = _STYLE_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到這個潤飾任務（後端可能已重啟）")
    return dict(job)


# ── 改稿流水線背景 job（三站：古典風格 → 反AI＋刪字 → 套風格）──────────
# 站序移植自使用者的 domi-auto-rewrite skill，順序鎖死：先刪字再古典會白刪
# （古典站會補邏輯），先套聲音再刪字會誤殺語氣字。任何一站失敗整條中止、
# 草稿不落任何變更；成功才一次寫入，每站產物各存一筆 DraftVersion 供還原。

_REWRITE_JOBS: dict[str, dict] = {}
_MAX_REWRITE_JOBS = 50

_REWRITE_STAGE_LABELS = {1: "古典風格", 2: "反AI刪字", 3: "套風格"}


def _create_rewrite_job(draft_id: str, style_name: str | None, stages_total: int) -> str:
    import uuid

    job_id = uuid.uuid4().hex
    _REWRITE_JOBS[job_id] = {
        "status": "running",
        "draft_id": draft_id,
        "style_name": style_name,
        "stage": 1,
        "stages_total": stages_total,
        "error": None,
        "created_at": datetime.utcnow().isoformat(),
    }
    while len(_REWRITE_JOBS) > _MAX_REWRITE_JOBS:
        _REWRITE_JOBS.pop(next(iter(_REWRITE_JOBS)))
    return job_id


def _rewrite_job_running_for(draft_id: str) -> bool:
    return any(
        job["draft_id"] == draft_id and job["status"] == "running"
        for job in _REWRITE_JOBS.values()
    )


async def _run_rewrite_pipeline_job(job_id: str, draft_id: str, style_id: str | None) -> None:
    """背景跑三站改稿。所有例外收斂成 job 狀態 + SSE 事件，不往外拋。"""
    from app.db.session import AsyncSessionLocal
    from app.services.ai.claude_code_client import ClaudeUsageLimitError
    from app.services.ai.rewrite_pipeline import classic_pass, deai_trim_pass
    from app.services.ai.writing_style_service import effective_user_rules, polish_draft
    from app.services.notifications import notification_manager

    async def announce_stage(stage: int) -> None:
        job = _REWRITE_JOBS.get(job_id)
        if job is not None:
            job["stage"] = stage
        await notification_manager.broadcast({
            "type": "rewrite_pipeline_progress",
            "job_id": job_id,
            "draft_id": draft_id,
            "stage": stage,
            "stages_total": (job or {}).get("stages_total", 3),
            "stage_label": _REWRITE_STAGE_LABELS.get(stage, ""),
        })

    error_message: str | None = None
    done_payload: dict | None = None
    try:
        # 讀資料就關 session：三站 LLM 要跑數分鐘，不佔著連線
        async with AsyncSessionLocal() as db:
            draft = (await db.execute(select(Draft).where(Draft.id == draft_id))).scalar_one_or_none()
            if not draft:
                raise RuntimeError("草稿已被刪除")
            original_content = draft.content or ""
            style_name = None
            style_profile = None
            sample_text = ""
            user_rules: list[str] = []
            if style_id:
                style = (await db.execute(
                    select(WritingStyle).where(WritingStyle.id == style_id)
                )).scalar_one_or_none()
                if not style:
                    raise RuntimeError("指定的風格已被刪除")
                style_name = style.name or style_id[:8]
                style_profile = style.style_profile
                sample_text = style.sample_text or ""
                user_rules = effective_user_rules(style.user_rules, style.style_profile)

        # 只改正文；來源筆記區塊（[n] 註腳、note id）原封不動接回
        body, sources_block = _split_sources(original_content)

        stage1, why1 = await classic_pass(body)
        if not stage1:
            raise RuntimeError(f"第一站（古典風格）失敗：{why1}。草稿未變更")

        await announce_stage(2)
        stage2, why2 = await deai_trim_pass(body, stage1)
        if not stage2:
            raise RuntimeError(f"第二站（反AI＋刪字）失敗：{why2}。草稿未變更")

        final_body = stage2
        if style_id:
            await announce_stage(3)
            styled = await polish_draft(
                style_profile, stage2,
                sample_text=sample_text, mode="strong", user_rules=user_rules,
            )
            if not styled:
                raise RuntimeError("第三站（套風格）未通過內容保護或模型呼叫失敗，草稿未變更")
            final_body = styled

        def with_sources(text: str) -> str:
            return f"{text}\n\n{sources_block}" if sources_block else text

        async with AsyncSessionLocal() as db:
            draft = (await db.execute(select(Draft).where(Draft.id == draft_id))).scalar_one_or_none()
            if not draft:
                raise RuntimeError("草稿在改稿期間被刪除")
            # 改稿期間使用者若編輯過，不能拿舊底稿的改寫結果蓋掉新修改
            if (draft.content or "") != original_content:
                error_message = "草稿在改稿期間被編輯過，為避免蓋掉你的修改，這次結果未套用，請再跑一次"
            else:
                # 改稿前備份 + 每站產物各存一版：使用者可逐站檢視、還原到任一站
                await _save_version(db, draft, version_type="before_rewrite_pipeline", label=style_name)
                draft.content = with_sources(stage1)
                await _save_version(db, draft, version_type="rewrite_stage", label="第 1 站：古典風格")
                draft.content = with_sources(stage2)
                await _save_version(db, draft, version_type="rewrite_stage", label="第 2 站：反AI刪字")
                draft.content = with_sources(final_body)
                draft.updated_at = datetime.utcnow().isoformat()
                await _save_version(
                    db, draft, version_type="rewrite_pipeline",
                    label=f"第 3 站：{style_name}" if style_id else "成稿（未套風格）",
                )
                await db.commit()
                done_payload = {
                    "type": "rewrite_pipeline_done",
                    "job_id": job_id,
                    "draft_id": draft_id,
                    "title": draft.title,
                    "style_name": style_name,
                }
                logger.info("改稿流水線完成：draft=%s style=%s", draft_id[:8], style_name or "（未套風格）")
    except ClaudeUsageLimitError as exc:
        error_message = str(exc) or "AI 額度已達上限，請等額度重置後再試一次"
    except Exception as exc:  # noqa: BLE001 — 背景 task 例外沒人接，必須自己收斂
        logger.error("改稿流水線背景 job 失敗：draft=%s: %s", draft_id[:8], exc, exc_info=True)
        error_message = f"{exc}"

    job = _REWRITE_JOBS.get(job_id)
    if done_payload:
        if job is not None:
            job.update(status="done")
        await notification_manager.broadcast(done_payload)
    else:
        if job is not None:
            job.update(status="failed", error=error_message)
        await notification_manager.broadcast({
            "type": "rewrite_pipeline_failed",
            "job_id": job_id,
            "draft_id": draft_id,
            "message": error_message or "改稿流水線失敗",
        })


class RewritePipelineIn(BaseModel):
    # 不帶 style_id 時只跑前兩站（還沒訓練風格也能用）
    style_id: str | None = None


@router.post("/{draft_id}/rewrite-pipeline", status_code=202)
async def rewrite_pipeline(draft_id: str, payload: RewritePipelineIn, db: AsyncSession = Depends(get_db)):
    """三站改稿流水線：古典風格 → 反AI＋刪字 →（可選）套風格。

    入列即回：背景跑，每站完成以 SSE 通知進度，前端可用 job_id 輪詢兜底。
    任何一站失敗整條中止，草稿保持原樣。
    """
    result = await db.execute(select(Draft).where(Draft.id == draft_id))
    draft = result.scalar_one_or_none()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if not (draft.content or "").strip():
        raise HTTPException(status_code=400, detail="草稿沒有內容可改")
    if _rewrite_job_running_for(draft_id) or _style_job_running_for(draft_id):
        raise HTTPException(status_code=409, detail="這篇草稿已經在改稿或潤飾中，等它完成再試")

    style_name: str | None = None
    if payload.style_id:
        style_result = await db.execute(
            select(WritingStyle).where(WritingStyle.id == payload.style_id)
        )
        style = style_result.scalar_one_or_none()
        if not style:
            raise HTTPException(status_code=404, detail="Writing style not found")
        profile = style.style_profile if isinstance(style.style_profile, dict) else {}
        if not any(key != "user_rules" and value for key, value in profile.items()):
            raise HTTPException(status_code=400, detail="此風格尚未訓練，請先在風格頁完成訓練")
        style_name = style.name or style.id[:8]

    stages_total = 3 if payload.style_id else 2
    job_id = _create_rewrite_job(draft_id, style_name, stages_total)
    asyncio.create_task(
        _run_rewrite_pipeline_job(job_id, draft_id, payload.style_id),
        name=f"rewrite-pipeline-{job_id}",
    )
    return {"job_id": job_id, "draft_id": draft_id, "stages_total": stages_total}


@router.get("/rewrite-pipeline/jobs/{job_id}")
async def rewrite_pipeline_job_status(job_id: str):
    job = _REWRITE_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到這個改稿任務（後端可能已重啟）")
    return dict(job)


# ── 選取段落的快速改寫（草稿頁「快速動作」）────────────────────────

class TransformIn(BaseModel):
    text: str
    action: str


_TRANSFORM_INSTRUCTIONS = {
    "rewrite": "改寫這段文字，讓它更清楚、更有力，但保持原意。",
    "casual":  "把這段文字改寫得更口語、更好讀，像在跟人講話，但保留原本的重點。",
    "bridge":  "這段文字與前後文銜接不順。改寫它，讓它更流暢地承接上下文。",
    "bullets": "把這段文字整理成條列式要點，每點一行、用「- 」開頭，抓出重點、去掉冗字。",
}

_TRANSFORM_SYSTEM = (
    "你是繁體中文編輯助手。使用者會給你一段文字和一個改寫指令，"
    "只回傳改寫後的文字本身，不要加任何前言、說明、引號或標記。"
    "保持作者原本的語氣，不要堆砌華麗詞藻或空洞的形容詞。"
)


@router.post("/transform")
async def transform_text(body: TransformIn):
    """改寫使用者在編輯器裡選取的一段文字；回傳純文字，前端直接替換選取範圍。"""
    from app.services.ai.claude_code_client import run_once

    text = (body.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="沒有選取文字")
    instruction = _TRANSFORM_INSTRUCTIONS.get(body.action)
    if not instruction:
        raise HTTPException(status_code=400, detail="未知的改寫動作")

    prompt = f"{instruction}\n\n---\n\n{text}"
    try:
        result = await run_once(prompt, system=_TRANSFORM_SYSTEM, model=settings.transform_model)
    except Exception as exc:
        logger.error("transform failed: %s", exc)
        raise HTTPException(status_code=502, detail=f"改寫失敗：{exc}")
    result = (result or "").strip()
    if not result:
        raise HTTPException(status_code=502, detail="改寫失敗（AI 沒有回傳內容）")
    return {"result": result}


@router.delete("/{draft_id}", status_code=204)
async def delete_draft(draft_id: str, db: AsyncSession = Depends(get_db)):
    from sqlalchemy import delete as sql_delete
    result = await db.execute(select(Draft).where(Draft.id == draft_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Draft not found")
    await db.execute(sql_delete(Draft).where(Draft.id == draft_id))
    await db.commit()


# ── 版本歷史 ────────────────────────────────────────────

class VersionOut(BaseModel):
    id: str
    title: str | None
    version_type: str
    # 該快照關聯的動作補充（如潤飾用的風格名）；舊資料為 None
    label: str | None = None
    created_at: str


class VersionDetailOut(VersionOut):
    content: str | None


@router.get("/{draft_id}/versions", response_model=list[VersionOut])
async def list_versions(draft_id: str, db: AsyncSession = Depends(get_db)):
    """取得草稿的版本歷史（不含 content，節省流量）"""
    result = await db.execute(
        select(DraftVersion)
        .where(DraftVersion.draft_id == draft_id)
        .order_by(DraftVersion.created_at.desc())
        .limit(50)
    )
    versions = result.scalars().all()
    return [
        VersionOut(
            id=v.id,
            title=v.title,
            version_type=v.version_type,
            label=v.label,
            created_at=v.created_at,
        )
        for v in versions
    ]


@router.get("/{draft_id}/versions/{version_id}", response_model=VersionDetailOut)
async def get_version(draft_id: str, version_id: str, db: AsyncSession = Depends(get_db)):
    """取得特定版本的完整內容"""
    result = await db.execute(
        select(DraftVersion)
        .where(DraftVersion.id == version_id, DraftVersion.draft_id == draft_id)
    )
    version = result.scalar_one_or_none()
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")
    return VersionDetailOut(
        id=version.id,
        title=version.title,
        content=version.content,
        version_type=version.version_type,
        label=version.label,
        created_at=version.created_at,
    )


@router.post("/{draft_id}/versions/{version_id}/restore", response_model=DraftOut)
async def restore_version(draft_id: str, version_id: str, db: AsyncSession = Depends(get_db)):
    """還原到指定版本"""
    # 找到版本
    ver_result = await db.execute(
        select(DraftVersion)
        .where(DraftVersion.id == version_id, DraftVersion.draft_id == draft_id)
    )
    version = ver_result.scalar_one_or_none()
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")

    # 找到草稿
    draft_result = await db.execute(select(Draft).where(Draft.id == draft_id))
    draft = draft_result.scalar_one_or_none()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")

    # 先存當前版本
    await _save_version(db, draft, version_type="before_restore")

    # 還原
    draft.title = version.title
    draft.content = version.content
    # 還原也是一次內容變更，不更新的話列表排序與「更新時間」會停在舊時間
    draft.updated_at = datetime.utcnow().isoformat()
    await db.commit()
    await db.refresh(draft)

    logger.info("還原草稿版本：draft=%s version=%s", draft_id[:8], version_id[:8])
    return await _draft_to_out(draft, db)
