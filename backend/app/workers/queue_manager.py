"""
Background queue manager — two-stage worker pool.

Stage 1 Workers (analysis):
  Pick pending notes → run Claude analysis → note becomes "ready".

Stage 2 Workers (linking):
  Pick "ready" notes without embeddings → run OpenAI embedding +
  connection detection + clustering + threshold check → auto-generate drafts.

This separation means:
  - "Reanalyze" only costs Claude (Stage 1), NOT OpenAI.
  - Linking runs automatically in the background.
  - When enough notes cluster together, drafts are auto-generated.
"""
import asyncio
import logging
import time

from app.workers import analysis_circuit

logger = logging.getLogger(__name__)

# Stage 1：並行分析 worker 數量。
# 3 可將吞吐量提升 3x，同時仍保有足夠的 rate-limit 緩衝。
# 若 Claude 回傳 429（rate_limit）熔斷器會自動暫停整列。
ANALYSIS_CONCURRENCY = 5
_LINKING_CONCURRENCY = 1     # Stage 2 — 一次只跑一個，避免資料庫鎖定
_ANALYSIS_POLL        = 3     # seconds between polls for pending notes
_LINKING_POLL          = 10    # seconds between polls for unlinked notes

_started = False


def _processing_paused() -> bool:
    """讀 config flag（每次重讀檔案）：True 時所有 worker 閒置，免重啟即可切換。"""
    from app.config import settings
    return settings.processing_paused


async def start():
    """Call once from FastAPI lifespan on startup."""
    global _started
    if _started:
        return
    _started = True

    await _reset_stuck_notes()

    # Stage 1 workers: Claude analysis
    for i in range(ANALYSIS_CONCURRENCY):
        asyncio.create_task(_analysis_worker(i), name=f"analysis-worker-{i}")

    # Stage 2 workers: OpenAI linking
    for i in range(_LINKING_CONCURRENCY):
        asyncio.create_task(_linking_worker(i), name=f"linking-worker-{i}")

    # Stage 3 workers: Draft checker
    asyncio.create_task(_draft_worker(), name="draft-worker-0")

    # Stage 4 worker: SuperCluster auto-assign
    asyncio.create_task(_supercluster_worker(), name="supercluster-worker-0")

    # Stage 5 worker: Leiden 週期性維護（預設關閉，靠 config 開啟）
    asyncio.create_task(_leiden_maintenance_worker(), name="leiden-maintenance-0")

    # Stage 6 worker: Leiden 自動生成文章（預設關閉，靠筆記頁「自動生成文章」開關）
    asyncio.create_task(_leiden_auto_draft_worker(), name="leiden-auto-draft-0")

    # Stage 7 workers: 連結重驗（linking_version 落後的筆記低優先逐篇補跑；config 可關、可調路數）
    from app.config import settings as _settings
    for i in range(_settings.relink_concurrency):
        asyncio.create_task(_relink_worker(i), name=f"relink-worker-{i}")

    logger.info(
        "Queue manager started (%d analysis workers, %d linking workers, 1 draft worker, 1 supercluster worker)",
        ANALYSIS_CONCURRENCY, _LINKING_CONCURRENCY
    )


async def _count_unassigned_ready_notes() -> int:
    """ready 但還沒進 Leiden 地圖（leiden_assignments 沒座位）的筆記數。"""
    from sqlalchemy import text
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        return int((await db.execute(text(
            "SELECT COUNT(*) FROM notes n WHERE n.status = 'ready' "
            "AND NOT EXISTS (SELECT 1 FROM leiden_assignments la WHERE la.note_id = n.id)"
        ))).scalar() or 0)


async def _leiden_maintenance_worker():
    """Stage 5：Leiden 地圖維護（回補孤兒邊 → 重建 → 命名新社群）。

    兩個觸發，同一個開關（config.leiden_auto_maintain_hours，0 = 全關）：
      - 啟動觸發：開機 120 秒後，發現有 ready 筆記還沒進地圖就跑一次；
        沒有新筆記就跳過，不白白重建。去重已改 note 集合覆蓋率（2026-07-11），
        重建造成的編號洗牌不會再讓文章重複生成或漏生。
      - 週期觸發：每 hours 小時跑一次（建議 168 = 每週）。
    關閉狀態仍存活，每小時重讀 config，改設定後免重啟即可生效。
    """
    from app.config import settings

    # ── 啟動觸發 ──
    try:
        await asyncio.sleep(120)  # 讓開機安頓、analyzer 先消化一點佇列
        if settings.leiden_auto_maintain_hours > 0 and not settings.processing_paused:
            unassigned = await _count_unassigned_ready_notes()
            if unassigned > 0 and await _relink_in_progress():
                logger.info("Leiden 啟動維護先跳過：連結還在重新驗證，等它跑完再重建地圖")
            elif unassigned > 0:
                logger.info("Leiden 啟動維護：%d 則 ready 筆記還沒進地圖，開始重建", unassigned)
                from app.services.ai.leiden_maintain import run_maintenance
                await run_maintenance()
                logger.info("Leiden 啟動維護完成")
    except Exception as exc:
        logger.error("Leiden startup maintenance error: %s", exc)

    # ── 週期觸發 ──
    while True:
        hours = settings.leiden_auto_maintain_hours
        if hours <= 0:
            await asyncio.sleep(3600)  # 關閉狀態：每小時回來看 config 有沒有被打開
            continue
        await asyncio.sleep(hours * 3600)
        try:
            # 連結重驗還沒跑完就不重建：半驗證的圖切出來的地圖只是過渡態，每小時回來看一次
            while await _relink_in_progress():
                logger.info("Leiden 週期維護等待：連結還在重新驗證")
                await asyncio.sleep(3600)
            from app.services.ai.leiden_maintain import run_maintenance
            await run_maintenance()
        except Exception as exc:
            logger.error("Leiden maintenance worker error: %s", exc)


_AUTO_DRAFT_POLL = 180          # 每 3 分鐘巡一次（原 30 分太久，感覺像沒在動）
# 已退役：單次生成的逾時現由 settings.claude_call_timeout_seconds（anyio.move_on_after）
# 統一控制；此常數仍傳進 run_auto_generation 但 _guarded 不再使用（保留只為簽名相容）。
# 別再把這個 240 當成「4 分鐘就砍」——真實逾時是 config 的 1800（2026-07-11 澄清）。
_AUTO_DRAFT_CALL_TIMEOUT = 240
_USAGE_LIMIT_COOLDOWN = 1800    # 撞到 Claude 用量上限後的冷卻秒數：額度沒回來前每輪都會
                                # 全滅，密集重試只是白 spawn claude.exe（2026-07-08 實例）。
                                # 快照有 resets_at 時改用精準冷卻（睡到重置，上限 1h 再確認）
_USAGE_COOLDOWN_MAX = 3600      # 精準冷卻上限：週額度的重置可能在數天後，最多睡 1h 就再確認
                                # 一次（加購額度可能中途補買、5h 窗口也可能先回來）
_FIVE_HOURS = 5 * 3600
_USAGE_WARNING_UTILIZATION = 0.8  # allowed_warning 要同時 utilization ≥ 0.8 才讓路：
                                  # CLI 在 seven_day 只用 29% 時也發過 allowed_warning
                                  # （2026-07-11 實錄），只信 status 字串會讓自動生成
                                  # 平白停到下週的 resets_at。rejected（真撞牆）不受此限。


# 讓路訊息用常數：寫入與「警戒解除時清除」都比對同一份字串，措辭改了也不會漏清
_USAGE_YIELD_MESSAGE = (
    "Claude 額度接近上限，自動生成先讓路（把剩餘額度留給你的對話與分析；"
    "額度重置後自動續跑）")


def _clear_stale_yield_notice(status: dict) -> None:
    """警戒解除後清掉殘留的「讓路」訊息。

    讓路訊息塞在 last_error 裡，而 last_error 要等整輪生成跑完才被覆寫——
    一輪可能長達 10-20 分鐘，期間前台同時顯示「正在生成」和舊警示，
    看起來像壞掉（2026-07-17 使用者實際困惑）。真正的錯誤訊息不清，
    只清讓路這句。"""
    if status.get("last_error") == _USAGE_YIELD_MESSAGE:
        status["last_error"] = None


def _usage_guard_active(snap: dict, now: float) -> bool:
    """額度警戒中？True = 自動生成該讓路（撞牆前把剩餘額度留給互動工作）。

    讓路 = 真撞牆（rejected），或警戒（allowed_warning）且 utilization 確實逼近
    上限（≥ _USAGE_WARNING_UTILIZATION）；兩者都要求加購額度不是 allowed
    （有加購額度可燒就不用讓）。快照的 resets_at 已過、或無 resets_at 且距擷取
    超過一個 5h 窗口，視為失效不憑它擋人——避免「最後一筆事件永遠卡住生成」。"""
    if not snap:
        return False
    resets_at = snap.get("resets_at")
    if resets_at and now >= float(resets_at):
        return False
    if not resets_at and now - float(snap.get("captured_at") or 0) > _FIVE_HOURS:
        return False
    status = snap.get("status")
    if status not in ("allowed_warning", "rejected"):
        return False
    if status == "allowed_warning":
        util = snap.get("utilization")
        if util is None or float(util) < _USAGE_WARNING_UTILIZATION:
            return False
    return snap.get("overage_status") != "allowed"


def _usage_cooldown_seconds(snap: dict, now: float) -> int:
    """撞額度後該睡多久：有 resets_at 睡到重置（夾在 60s~1h），沒有就用固定冷卻。"""
    resets_at = snap.get("resets_at")
    if resets_at:
        return int(min(max(float(resets_at) - now, 60), _USAGE_COOLDOWN_MAX))
    return _USAGE_LIMIT_COOLDOWN
# 每輪文章/分析批次改由 config.json 控（settings.draft_article_batch / draft_analysis_batch，
# 每輪重讀免重啟）；並發上限走 settings.draft_generation_concurrency

# 自動生成 worker 的即時心跳（筆記頁狀態列讀）：上次/下次掃描、是否正在生成、本次啟動累計生成數。
# 純記憶體，重啟歸零 — 只為讓使用者「看得到它活著」，不是持久統計。
_auto_draft_status: dict = {
    "running": False,
    "last_run_at": None,
    "next_run_at": None,
    "generated_session": 0,
    "last_error": None,
}


# 正在生成中的文章主題名（marker -> 顯示名）。concurrency>1 時可同時有多篇，故用 dict。
# 純記憶體，只為讓筆記頁狀態列即時攤出「現在正在跑哪一篇」，重啟歸零。
_now_generating: dict[str, str] = {}


def mark_topic_generating(marker: str, label: str) -> None:
    """認領一篇文章開始生成：把主題名登記進「正在生成」清單（狀態列即時顯示）。"""
    _now_generating[marker] = label


def clear_topic_generating(marker: str) -> None:
    """一篇文章生成結束（成功/失敗/逾時皆呼叫）：從「正在生成」清單移除。"""
    _now_generating.pop(marker, None)


def get_now_generating() -> list[str]:
    """目前正在生成的文章主題名（依登記順序）。"""
    return list(_now_generating.values())


def get_auto_draft_status() -> dict:
    """回傳自動生成 worker 的即時心跳（供 /drafts/auto-generation/status 端點）。"""
    return dict(_auto_draft_status)


def mark_manual_generation_start() -> None:
    """手動觸發（立即檢查 / 生成新草稿）開始生成：讓狀態列顯示「生成中」。

    與自動 worker 共用同一份心跳，使用者手動生成時筆記頁狀態列也能即時反映，
    計數不再永遠停在 0。"""
    _auto_draft_status["running"] = True


def bump_generated_session(n: int) -> None:
    """手動生成完成 n 篇文章：累加到本次啟動計數。"""
    _auto_draft_status["generated_session"] += max(0, int(n))


def set_last_generation_error(err: str | None) -> None:
    """手動觸發路徑也把最後一筆錯誤寫進心跳（None＝清除），與自動 worker 一致。"""
    _auto_draft_status["last_error"] = err


def mark_manual_generation_end() -> None:
    """手動生成結束：清掉「生成中」並更新上次生成時間。"""
    _auto_draft_status["running"] = False
    _auto_draft_status["last_run_at"] = _iso_from_now()


def _iso_from_now(seconds: int = 0) -> str:
    from datetime import datetime, timedelta
    return (datetime.utcnow() + timedelta(seconds=seconds)).isoformat()


async def _leiden_auto_draft_worker():
    """Stage 6：auto_article_generation=True 時，定期小批把 Leiden 成熟子題生成文章。

    預設關閉（worker 仍存活，每輪重讀 config，改設定後免重啟）。leiden_draft 的 _is_done
    標記確保已生過的配對不重生；追平後自然閒置。processing_paused / AI 後端不可用時跳過。
    每輪更新 _auto_draft_status 心跳，讓筆記頁狀態列看得到它在做什麼。
    """
    from app.config import settings, ai_backend_available
    _auto_draft_status["next_run_at"] = _iso_from_now(_AUTO_DRAFT_POLL)
    cooldown = 0
    while True:
        await asyncio.sleep(_AUTO_DRAFT_POLL + cooldown)
        cooldown = 0
        try:
            if not settings.auto_article_generation:
                continue
            if _processing_paused() or not ai_backend_available():
                continue
            from app.services.ai.claude_code_client import get_rate_limit_snapshot
            if settings.draft_pause_on_usage_warning and _usage_guard_active(
                    get_rate_limit_snapshot(), time.time()):
                _auto_draft_status["last_error"] = _USAGE_YIELD_MESSAGE
                continue
            # 警戒解除就立刻撤下讓路警示，不等這輪（可能 10-20 分鐘）跑完
            _clear_stale_yield_notice(_auto_draft_status)
            _auto_draft_status["running"] = True
            from app.workers.tasks.leiden_draft import run_auto_generation
            result = await run_auto_generation(
                article_limit=settings.draft_article_batch,
                analysis_limit=settings.draft_analysis_batch,
                call_timeout=_AUTO_DRAFT_CALL_TIMEOUT,
                # 使用者中途關掉開關：已在寫的寫完、還沒開跑的整輪收手，
                # 不再等到下一輪才反應（一輪可能連燒 7 篇）
                should_abort=lambda: not settings.auto_article_generation,
            )
            made = result.get("articles_made", 0) or 0
            _auto_draft_status["generated_session"] += made
            _auto_draft_status["last_run_at"] = _iso_from_now()
            # 單篇失敗不再被吞掉：最後一筆錯誤攤到心跳（前台狀態列看得到）。
            # 2026-07-08 教訓：額度耗盡時每篇都失敗，這裡卻回報「無錯誤」，
            # 使用者只看到永遠 running、草稿數不動，完全無從得知原因。
            _auto_draft_status["last_error"] = result.get("last_error")
            if result.get("usage_limited"):
                # 撞牆的那次呼叫已把 RateLimitEvent 記進快照，可拿 resets_at 精準睡
                cooldown = _usage_cooldown_seconds(get_rate_limit_snapshot(), time.time())
                logger.warning("自動生成：Claude 用量達上限，冷卻 %d 分鐘後再試",
                               cooldown // 60)
            if made or result.get("analyses_made"):
                logger.info("自動生成：文章 %s 篇、分析 %s 篇（Leiden）",
                            made, result.get("analyses_made", 0))
        except Exception as exc:
            _auto_draft_status["last_error"] = str(exc)
            logger.error("Leiden auto-draft worker error: %s", exc)
        finally:
            _auto_draft_status["running"] = False
            _auto_draft_status["next_run_at"] = _iso_from_now(_AUTO_DRAFT_POLL + cooldown)


async def enqueue(note_id: str):
    """Called by create_note / 單筆 reanalyze — 盡快跑 Stage 1（熔斷開啟時略過，交給 worker 稍後重試）。"""
    # claim=True：直接跑前先原子認領（pending→processing），否則輪詢 worker 會在
    # Claude 分析的 5-30 秒內看到同一筆 pending、再跑一次完整 Stage 1（雙倍燒 token）。
    asyncio.create_task(_run_analysis(note_id, claim=True), name=f"note-{note_id}")


async def _claim_pending(note_id: str) -> bool:
    """原子認領一筆 pending → processing。回傳是否認領成功（False＝已被 worker 撿走）。"""
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from sqlalchemy import update

    async with AsyncSessionLocal() as db:
        r = await db.execute(
            update(Note)
            .where(Note.id == note_id)
            .where(Note.status == "pending")
            .values(status="processing")
        )
        await db.commit()
        return r.rowcount > 0


async def enqueue_linking(note_id: str):
    """Manually trigger Stage 2 for a specific note."""
    asyncio.create_task(_run_linking(note_id), name=f"link-{note_id}")


# ──────────────────────────────────────────────
# Stage 1: Analysis Workers
# ──────────────────────────────────────────────

async def _analysis_worker(worker_id: int):
    """Persistent worker: pick pending → Stage 1 → pick next."""
    while True:
        try:
            if _processing_paused():
                await asyncio.sleep(10)
                continue
            from app.config import ai_backend_available
            if not ai_backend_available():
                await asyncio.sleep(_ANALYSIS_POLL)
                continue
            if analysis_circuit.is_open():
                await asyncio.sleep(min(30.0, max(5.0, analysis_circuit.seconds_remaining() or 5.0)))
                continue
            note_id = await _pick_one_pending()
            if note_id:
                await _run_analysis(note_id)
            else:
                await asyncio.sleep(_ANALYSIS_POLL)
        except Exception as exc:
            logger.error("Analysis worker %d error: %s", worker_id, exc)
            await asyncio.sleep(2)


async def _revert_processing_to_pending(note_id: str) -> None:
    """熔斷期間不應讓筆記卡在 processing。"""
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Note).where(Note.id == note_id))
        note = result.scalar_one_or_none()
        if note and note.status == "processing":
            note.status = "pending"
            await db.commit()


async def _run_analysis(note_id: str, claim: bool = False):
    """Run Stage 1 (Claude analysis) for a single note.

    claim=True（enqueue 直通路徑）：先原子認領 pending→processing，認領失敗代表
    輪詢 worker 已撿走，直接返回避免雙重分析。worker 路徑（_pick_one_pending 已認領）
    傳 claim=False。"""
    try:
        from app.config import ai_backend_available
        if not ai_backend_available():
            return
        if analysis_circuit.is_open():
            await _revert_processing_to_pending(note_id)
            return
        if claim and not await _claim_pending(note_id):
            return  # 已被輪詢 worker 認領
        from app.workers.tasks.process_note import _process_stage1
        await _process_stage1(note_id, skip_status_set=True)
        analysis_circuit.record_success()
    except Exception as exc:
        analysis_circuit.record_failure(exc)
        logger.error("Stage 1 failed for note %s: %s", note_id, exc)


async def _pick_one_pending() -> str | None:
    """Atomically claim one pending note → mark it 'processing'.

    單發 UPDATE ... RETURNING：SQLite 寫入序列化（單寫者），外層再帶
    status='pending' 守門，5 個 worker 在佇列由空轉非空的瞬間不會撿到
    同一筆（舊版 SELECT 再讀後改會重複認領；PG 時代靠 FOR UPDATE SKIP LOCKED，
    SQLite 靠寫鎖 + 子查詢在同一語句內重新求值）。"""
    from app.db.session import AsyncSessionLocal
    from sqlalchemy import text

    async with AsyncSessionLocal() as db:
        row = (await db.execute(text(
            "UPDATE notes SET status = 'processing' "
            "WHERE status = 'pending' AND id = ("
            "  SELECT id FROM notes"
            "  WHERE status = 'pending' AND text_cleaned = true"
            "  ORDER BY created_at LIMIT 1"
            ") RETURNING id"
        ))).first()
        await db.commit()
        return str(row[0]) if row else None


# ──────────────────────────────────────────────
# Stage 2: Linking Workers
# ──────────────────────────────────────────────

async def _linking_worker(worker_id: int):
    """Persistent worker: pick unlinked ready notes → Stage 2 → pick next."""
    # 啟動後等一下，讓 Stage 1 先跑
    await asyncio.sleep(8)

    # 重置 embedder（避免上次啟動時被停用）
    try:
        from app.services.ai.embedder import reset as reset_embedder
        reset_embedder()
    except Exception:
        pass

    logger.info("Linking worker %d: started, polling every %ds", worker_id, _LINKING_POLL)

    # 啟動時先報告待處理數量
    try:
        from app.db.session import AsyncSessionLocal
        from app.models.note import Note
        from sqlalchemy import select, func
        async with AsyncSessionLocal() as db:
            linking_pending_count = (await db.execute(
                select(func.count()).select_from(Note)
                .where(Note.status == "linking_pending")
            )).scalar_one()
            unlinked = (await db.execute(
                select(func.count()).select_from(Note)
                .where(Note.status == "ready")
                .where(Note.embedding.is_(None))
            )).scalar_one()
            linked = (await db.execute(
                select(func.count()).select_from(Note)
                .where(Note.status == "ready")
                .where(Note.embedding.isnot(None))
            )).scalar_one()
            logger.info(
                "Linking worker %d: linking_pending=%d, ready=%d (linked=%d, legacy_unlinked=%d)",
                worker_id, linking_pending_count, linked + unlinked, linked, unlinked,
            )
    except Exception:
        pass

    while True:
        try:
            if _processing_paused():
                await asyncio.sleep(10)
                continue
            from app.services.ai import embedder
            if embedder.embedding_service_paused():
                logger.warning(
                    "Linking worker %d: OpenAI embedding 已暫停（%s），稍後再試",
                    worker_id,
                    embedder.embedding_pause_reason() or "原因不明",
                )
                await asyncio.sleep(30)
                continue
            note_id = await _pick_one_unlinked()
            if note_id:
                logger.info("Linking worker %d: start linking note=%s", worker_id, note_id[:8])
                await _run_linking(note_id)
                logger.info("Linking worker %d: done linking note=%s", worker_id, note_id[:8])
            else:
                await asyncio.sleep(_LINKING_POLL)
        except Exception as exc:
            logger.error("Linking worker %d error: %s", worker_id, exc)
            await asyncio.sleep(5)


async def _run_linking(note_id: str):
    """Run Stage 2 (embedding + connections + clustering) for a single note."""
    try:
        from app.workers.tasks.process_note import process_linking
        await process_linking(note_id)
    except Exception as exc:
        logger.error("Stage 2 failed for note %s: %s", note_id, exc)


async def _pick_one_unlinked() -> str | None:
    """Find a note waiting for Stage 2 (linking_pending first, then legacy ready-without-embedding)."""
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from sqlalchemy import select, func, or_

    from sqlalchemy import and_

    async with AsyncSessionLocal() as db:
        # linking_pending：不論 embedding 有無都取——Step 5 先 commit embedding、之後 Step 6/7
        # 失敗的筆記會停在 linking_pending 但 embedding 已非 NULL，舊版硬要 embedding IS NULL
        # 會讓它成為死狀態、只能靠重啟救。Stage 2 冪等（_run_embedding 見既有 embedding 直接
        # 略過），直接重撿續跑即可（2026-07-11）。ready 仍只取無 embedding 的舊版資料。
        result = await db.execute(
            select(Note.id, Note.status)
            .where(or_(
                Note.status == "linking_pending",
                and_(Note.status == "ready", Note.embedding.is_(None)),
            ))
            .order_by(
                # linking_pending 優先（status 字母序 l < r）
                Note.status.asc(),
                Note.updated_at.desc(),
                Note.id.desc(),
            )
            .limit(1)
        )
        row = result.first()
        if not row:
            return None
        return str(row[0])


# ──────────────────────────────────────────────
# Stage 7: Relink Workers（連結重驗）
# ──────────────────────────────────────────────

_RELINK_START_DELAY = 90       # 開機先讓 Stage 1 / 2 安頓
_RELINK_POLL = 30              # 沒事做時的輪詢間隔
_RELINK_PAUSE = 2.0            # 每則之間停一下，讓路給使用者互動用的 Claude Code
_RELINK_BATCH = 20             # 一次挑幾則（挑選要算驗證邊數，別每則都算一次）
_RELINK_MAX_FAILURES = 3       # 同一則連續失敗幾次就蓋戳跳過，免得一篇壞筆記卡住整列
_RELINK_YIELD_MESSAGE = "Claude 額度接近上限，連結重驗先讓路（額度重置後自動續跑）"

_relink_claimed: set[str] = set()          # 多路 worker 時避免兩路撿到同一則
_relink_failures: dict[str, int] = {}
_relink_status: dict = {
    "running": False,
    "done_session": 0,
    "failed_session": 0,
    "last_note_id": None,
    "last_error": None,
    "cooldown_until": None,
}


def get_relink_status() -> dict:
    """relink worker 即時心跳（純記憶體，重啟歸零）。待重驗數另由 /notes/stats 查 DB。"""
    return dict(_relink_status)


def classify_relink_failure(exc: BaseException) -> str:
    """一次重驗失敗該怎麼處置：
    usage   = 撞額度上限 → 整列冷卻（照草稿那套）
    garbage = LLM 回了解析不了的東西 → 算這一篇的，連續三次才蓋戳跳過
    other   = 401、CLI 起不來、逾時等全域問題 → 交給 analysis_circuit 熔斷，這篇不計、不蓋戳
    教訓（2026-11-08）：第一版把所有失敗都算在該篇頭上，shell 沒 token 時三次 401 就把筆記蓋成「已重驗」。"""
    from app.workers.tasks.leiden_draft import _is_usage_limit_error
    if _is_usage_limit_error(exc):
        return "usage"
    if "不是 JSON 陣列" in str(exc):
        return "garbage"
    return "other"


async def _relink_pending_count() -> int:
    """linking_version 落後的 ready 筆記數。"""
    from sqlalchemy import text
    from app.db.session import AsyncSessionLocal
    from app.services.ai.connector import LINKING_VERSION
    async with AsyncSessionLocal() as db:
        return int((await db.execute(text(
            "SELECT COUNT(*) FROM notes WHERE status = 'ready' AND embedding IS NOT NULL "
            "AND COALESCE(linking_version, 0) < :v"
        ), {"v": LINKING_VERSION})).scalar() or 0)


async def _relink_in_progress() -> bool:
    """重驗開著且還有筆記沒跑完 → Leiden 維護先讓路（半驗證的圖切出來的地圖只是過渡態）。"""
    from app.config import settings
    if not settings.relink_enabled:
        return False
    return await _relink_pending_count() > 0


async def _pick_relink_batch(limit: int = _RELINK_BATCH) -> list[str]:
    """挑一批待重驗的筆記：驗證邊最少的先（零驗證邊的最需要），再按建立時間。"""
    from sqlalchemy import text
    from app.db.session import AsyncSessionLocal
    from app.services.ai.connector import LINKING_VERSION
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text("""
            SELECT n.id FROM notes n
            WHERE n.status = 'ready' AND n.embedding IS NOT NULL
              AND COALESCE(n.linking_version, 0) < :v
            ORDER BY (
                (SELECT COUNT(*) FROM connections c
                  WHERE c.source_note_id = n.id AND substr(c.explanation, 1, 1) != '（')
              + (SELECT COUNT(*) FROM connections c
                  WHERE c.target_note_id = n.id AND substr(c.explanation, 1, 1) != '（')
            ) ASC, n.created_at ASC
            LIMIT :lim
        """), {"v": LINKING_VERSION, "lim": limit + len(_relink_claimed)})).all()
    return [str(r[0]) for r in rows if str(r[0]) not in _relink_claimed]


async def _stamp_relink_version(note_id: str) -> None:
    from sqlalchemy import text
    from app.db.session import AsyncSessionLocal
    from app.services.ai.connector import LINKING_VERSION
    async with AsyncSessionLocal() as db:
        await db.execute(text("UPDATE notes SET linking_version = :v WHERE id = :nid"),
                         {"v": LINKING_VERSION, "nid": note_id})
        await db.commit()


async def _relink_worker(worker_id: int):
    """Stage 7：把 linking_version 落後的 ready 筆記逐篇重跑連結（reverify）。

    低優先：開機延遲起跑、每則之間停 _RELINK_PAUSE、額度警戒時讓路、processing_paused /
    relink_enabled=False 時閒置。撞額度上限照草稿那套冷卻；單則連續失敗 _RELINK_MAX_FAILURES
    次就蓋戳跳過並記在心跳 last_error。"""
    from app.config import settings, ai_backend_available
    from app.services.ai.claude_code_client import get_rate_limit_snapshot
    from app.workers.tasks.leiden_draft import _is_usage_limit_error

    await asyncio.sleep(_RELINK_START_DELAY)
    try:
        logger.info("Relink worker %d: started, %d notes pending", worker_id, await _relink_pending_count())
    except Exception:
        pass

    batch: list[str] = []
    while True:
        try:
            if _processing_paused() or not settings.relink_enabled or not ai_backend_available():
                _relink_status["running"] = False
                await asyncio.sleep(_RELINK_POLL)
                continue
            if analysis_circuit.is_open():
                # 分析線的熔斷同一顆：401 / 模型不存在 / 429 這類全域錯誤，等它自己恢復
                _relink_status["running"] = False
                await asyncio.sleep(min(60.0, max(5.0, analysis_circuit.seconds_remaining() or 5.0)))
                continue
            if (not settings.skip_connector_llm_verification
                    and settings.draft_pause_on_usage_warning
                    and _usage_guard_active(get_rate_limit_snapshot(), time.time())):
                _relink_status["running"] = False
                _relink_status["last_error"] = _RELINK_YIELD_MESSAGE
                await asyncio.sleep(60)
                continue
            if _relink_status.get("last_error") == _RELINK_YIELD_MESSAGE:
                _relink_status["last_error"] = None

            if not batch:
                batch = await _pick_relink_batch()
                if not batch:
                    _relink_status["running"] = False
                    await asyncio.sleep(_RELINK_POLL)
                    continue
            nid = batch.pop(0)
            if nid in _relink_claimed:
                continue
            _relink_claimed.add(nid)
            _relink_status["running"] = True
            _relink_status["last_note_id"] = nid
            try:
                from app.workers.tasks.process_note import process_relink
                await process_relink(nid)
                _relink_status["done_session"] += 1
                _relink_failures.pop(nid, None)
                analysis_circuit.record_success()
            except Exception as exc:
                kind = classify_relink_failure(exc)
                if kind == "usage":
                    cooldown = _usage_cooldown_seconds(get_rate_limit_snapshot(), time.time())
                    _relink_status["last_error"] = f"Claude 額度達上限，連結重驗冷卻 {cooldown // 60} 分鐘"
                    _relink_status["cooldown_until"] = _iso_from_now(cooldown)
                    _relink_status["running"] = False
                    batch.clear()
                    logger.warning("Relink worker %d: 用量達上限，冷卻 %d 分鐘", worker_id, cooldown // 60)
                    await asyncio.sleep(cooldown)
                    _relink_status["cooldown_until"] = None
                elif kind == "garbage":
                    n = _relink_failures.get(nid, 0) + 1
                    _relink_failures[nid] = n
                    _relink_status["failed_session"] += 1
                    _relink_status["last_error"] = f"{nid[:8]}: {exc}"[:300]
                    logger.error("Relink worker %d: note %s 回覆解析失敗第 %d 次: %s", worker_id, nid[:8], n, exc)
                    if n >= _RELINK_MAX_FAILURES:
                        await _stamp_relink_version(nid)
                        _relink_failures.pop(nid, None)
                        logger.warning("Relink worker %d: note %s 連續 %d 次解析失敗，蓋版本戳跳過",
                                       worker_id, nid[:8], n)
                    await asyncio.sleep(10)
                else:
                    # 全域問題（401 / CLI 掛掉 / 逾時）：這篇不計、不蓋戳，交給熔斷器決定停多久
                    analysis_circuit.record_failure(exc)
                    _relink_status["failed_session"] += 1
                    _relink_status["last_error"] = f"{exc}"[:300]
                    logger.error("Relink worker %d: note %s 失敗（全域，稍後重試）: %s", worker_id, nid[:8], exc)
                    batch.clear()
                    await asyncio.sleep(30)
            finally:
                _relink_claimed.discard(nid)
            await asyncio.sleep(_RELINK_PAUSE)
        except Exception as exc:
            logger.error("Relink worker %d error: %s", worker_id, exc)
            await asyncio.sleep(10)


# ──────────────────────────────────────────────
# Stage 3: Draft Debounce Worker
# ──────────────────────────────────────────────

async def run_draft_check_once(*, force_bypass_debounce: bool = False, limit: int = 5) -> dict:
    """Scan growing clusters once and trigger draft generation for any that meet thresholds.

    Returns a diagnostic dict with four counters so callers (manual trigger endpoint
    or the background worker loop) can report what happened.

    - ``force_bypass_debounce``: when True, ignores the ``draft_debounce_minutes``
      cutoff. Used by the manual-trigger API; background worker keeps debounce.
    - ``limit``: max clusters to process per invocation (guards against a flood of
      Claude calls when many clusters happen to cross threshold simultaneously).
    """
    from app.config import settings
    from app.db.session import AsyncSessionLocal
    from sqlalchemy import select, func
    from app.models.cluster import TopicCluster, TopicClusterNote
    from datetime import datetime, timedelta

    clusters_scanned = 0
    clusters_queued = 0
    clusters_below_threshold = 0
    clusters_in_debounce = 0

    async with AsyncSessionLocal() as db:
        debounce_cutoff = (datetime.utcnow() - timedelta(minutes=settings.draft_debounce_minutes)).isoformat()

        # Candidate query: growing clusters above the concept threshold
        stmt = (
            select(TopicCluster)
            .where(TopicCluster.status == "growing")
            .where(TopicCluster.concept_score >= settings.article_threshold)
        )
        if not force_bypass_debounce:
            stmt = stmt.where(TopicCluster.last_updated < debounce_cutoff)
        stmt = stmt.limit(limit)

        result = await db.execute(stmt)
        clusters = result.scalars().all()

        # If bypassing, we still want to know how many would have been skipped by debounce
        if force_bypass_debounce:
            debounce_count_stmt = (
                select(func.count())
                .select_from(TopicCluster)
                .where(TopicCluster.status == "growing")
                .where(TopicCluster.concept_score >= settings.article_threshold)
                .where(TopicCluster.last_updated >= debounce_cutoff)
            )
            clusters_in_debounce = (await db.execute(debounce_count_stmt)).scalar_one()

        for cluster in clusters:
            clusters_scanned += 1
            note_cnt = (
                await db.execute(
                    select(func.count())
                    .select_from(TopicClusterNote)
                    .where(TopicClusterNote.cluster_id == cluster.id)
                )
            ).scalar_one()
            min_notes = settings.min_cluster_notes_for_draft
            if note_cnt < min_notes:
                clusters_below_threshold += 1
                logger.info(
                    "Draft check: skip cluster=%s (notes=%d < min=%d)",
                    cluster.id[:8], note_cnt, min_notes,
                )
                continue

            logger.info("Draft check: 觸發草稿生成 cluster=%s (force=%s)", cluster.id[:8], force_bypass_debounce)
            cluster.status = "ready"
            await db.flush()
            await db.commit()

            from app.workers.tasks.generate_draft import generate_draft_for_cluster
            # Only auto-generate the article draft; gap + contradiction are generated
            # lazily when the user opens /gaps or /contradictions pages.
            asyncio.create_task(generate_draft_for_cluster(cluster.id))
            clusters_queued += 1

    return {
        "clusters_scanned": clusters_scanned,
        "clusters_queued": clusters_queued,
        "clusters_below_threshold": clusters_below_threshold,
        "clusters_in_debounce": clusters_in_debounce,
    }


async def _draft_worker():
    """Background loop: poll for clusters past debounce and trigger draft generation."""
    # 啟動後等待 15 秒，避免與其他初始化搶奪資源
    await asyncio.sleep(15)

    logger.info("Draft worker 0: started")

    legacy_off_logged = False
    while True:
        try:
            if _processing_paused():
                await asyncio.sleep(10)
                continue
            from app.config import settings as _settings
            if not _settings.legacy_draft_auto_trigger:
                # 舊質心路徑落日：草稿改走 Leiden 手動觸發（leiden_draft_trigger.py）。
                # 手動 API（/drafts/generate）不經此迴圈，不受影響。
                if not legacy_off_logged:
                    logger.info("Draft worker 0: legacy_draft_auto_trigger=False，舊路徑自動觸發已停用")
                    legacy_off_logged = True
                await asyncio.sleep(60)
                continue
            legacy_off_logged = False
            await run_draft_check_once(force_bypass_debounce=False)
        except Exception as exc:
            logger.error("Draft worker 0 error: %s", exc)

        # 每分鐘巡邏一次
        await asyncio.sleep(60)


# ──────────────────────────────────────────────
# Startup helpers
# ──────────────────────────────────────────────

async def auto_name_unnamed_clusters(limit: int) -> int:
    """自動命名一批未命名叢集（≥2 篇筆記、概念分高者優先）。

    取代 /clusters 頁「AI 命名」按鈕的日常角色（按鈕保留當救援）。
    逐個 await（name_cluster 內部有 semaphore + 冪等跳過已命名），
    每輪上限由 config 控制，避免一次灌爆 Claude 費用。
    Returns 實際排入命名的叢集數。
    """
    from app.db.session import AsyncSessionLocal
    from app.models.cluster import TopicCluster, TopicClusterNote
    from app.config import settings
    from sqlalchemy import select, func

    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(TopicClusterNote.cluster_id)
            .join(TopicCluster, TopicCluster.id == TopicClusterNote.cluster_id)
            .where(TopicCluster.name.is_(None))
            .group_by(TopicClusterNote.cluster_id, TopicCluster.concept_score)
            .having(func.count() >= 2)
            .order_by(TopicCluster.concept_score.desc())
            .limit(limit)
        )).scalars().all()

    if not rows:
        return 0

    from app.workers.tasks.generate_draft import name_cluster
    done = 0
    for cluster_id in rows:
        if _processing_paused() or analysis_circuit.is_open():
            break
        # 生成優先：草稿生成進行中就讓路，命名延到下一輪，避免命名連續 spawn claude.exe
        # 把生成的資源餓死（使用者反映命名 worker 狂跑擠掉生成）
        if _auto_draft_status.get("running"):
            logger.info("命名讓路：偵測到草稿生成進行中，本輪剩餘 %d 個延後", len(rows) - done)
            break
        await name_cluster(cluster_id)
        done += 1
        # 每個之間喘一下，別把 claude.exe 佔滿；讓其他 worker 有空檔
        await asyncio.sleep(settings.auto_name_gap_seconds)
    return done


async def _supercluster_worker():
    """Background loop: every 30 minutes, name unnamed clusters then assign to superclusters.

    順序刻意是「先命名、後指派」：auto_assign_unassigned 只吃已命名叢集
    （name IS NOT NULL 是領域品質的硬約束），先補命名才能讓指派吃到新叢集。
    On first boot, if there are >= 20 unassigned clusters and no superclusters exist,
    this triggers a full rebuild to bootstrap the domain map. After that, incremental
    assignment handles new clusters one-by-one without resetting existing assignments.
    """
    # 啟動後等 90 秒，讓其他 worker 先初始化（embedding / clustering 先跑）
    await asyncio.sleep(90)
    logger.info("Supercluster worker 0: started, polling every 30 min")

    while True:
        try:
            if _processing_paused():
                await asyncio.sleep(30)
                continue

            from app.config import ai_backend_available, settings as _settings

            # 維護第一步：自動命名未命名叢集（可用 auto_cluster_maintenance=false 關閉）
            if (
                _settings.auto_cluster_maintenance
                and ai_backend_available()
                and not analysis_circuit.is_open()
            ):
                named = await auto_name_unnamed_clusters(_settings.auto_name_batch_per_cycle)
                if named:
                    logger.info("Supercluster worker: auto-named %d clusters", named)

            # 維護第二步：把已命名、達門檻的叢集指派進領域
            from app.services.ai.supercluster import auto_assign_unassigned
            result = await auto_assign_unassigned()
            if result.get("rebuilt"):
                logger.info("Supercluster worker: triggered bootstrap full rebuild")
            elif result.get("assigned", 0) > 0:
                logger.info("Supercluster worker: %s", result)
        except Exception as exc:
            logger.error("Supercluster worker error: %s", exc)

        await asyncio.sleep(1800)  # 30 分鐘


async def _reset_stuck_notes():
    """Reset notes left in transient states from a previous crash back to pending."""
    from app.db.session import AsyncSessionLocal
    from app.models.note import Note
    from sqlalchemy import update

    async with AsyncSessionLocal() as db:
        # processing: Stage 1 was in progress → 退回 pending 重跑（Stage 1 尚未落庫任何結果）
        r1 = await db.execute(
            update(Note)
            .where(Note.status == "processing")
            .values(status="pending")
        )
        # linking_pending 不再退回 pending：Stage 1（已付費的 Claude 分析）早已完成，
        # 退回 pending 會在每次重啟（Windows 上很頻繁）把整批積壓的分析重燒一遍。
        # linking worker 的 _pick_one_unlinked 本來就會續接 Stage 2（冪等），交給它即可。
        await db.commit()
        total = r1.rowcount
        if r1.rowcount:
            logger.info("Reset %d stuck-processing notes → pending", r1.rowcount)
