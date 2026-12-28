"""換語意引擎：全庫在背景重算，算完一次換過去。

- 重算期間照用原本的引擎；新向量先放 note_vectors，中途關程式、斷線都能接續。
- 最後在單一交易裡換掉 notes.embedding 與叢集／領域中心，失敗就整筆回復。
- 舊向量留在 note_vectors，換回來只要補算這段期間新增或改過的筆記。
- 連結、Leiden 主題、linking_version 都不動，不會觸發 Claude 重新驗證。
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from collections import defaultdict
from contextlib import asynccontextmanager

import numpy as np
from sqlalchemy import text

from app.db.vector_sqlite import serialize_vector
from app.services.ai import embedder

logger = logging.getLogger(__name__)

_CHUNK = {"openai": 8, "local": 8}
_MAX_NOTE_FAILURES = 3        # 單一筆記連續失敗幾次就跳過（換過去後由 linking worker 補）
_MAX_IDLE_ROUNDS = 12         # 整批都沒進展，等幾輪後判定失敗
_IDLE_WAIT = 15.0

_task: asyncio.Task | None = None
_state: dict = {"state": "idle", "target": None, "done": 0, "total": 0, "error": None}
_op_lock = asyncio.Lock()      # 開始、停止、整庫還原一次只能有一個


# ── 共享／獨佔閘門 ────────────────────────────────────────
# 「算向量 → 查詢 → 寫回」這段期間引擎不能換，否則會拿新維度去比舊維度。
# 一般工作拿 shared，換引擎的最後一步與整庫還原拿 exclusive。
# exclusive 分兩段等：先等長工作（Stage 2、連結重驗，裡面有 LLM 呼叫，可能很久），
# 這段只擋新的長工作，短查詢（brief：問問、主題寫作的檢索）照常；長工作清空後才全擋，
# 等手上的短查詢結束——全擋之後不會有新的進來，所以不會被一直插隊。

class _Gate:
    def __init__(self) -> None:
        self._long = 0
        self._brief = 0
        self._closing = False      # 有人在等或持有 exclusive：擋新的長工作
        self._sealed = False       # 長工作已清空：連短查詢也擋
        self._waiters: list[asyncio.Future] = []

    @property
    def busy(self) -> bool:
        """現在拿 exclusive 會不會等很久。"""
        return self._closing or self._long > 0

    async def _until(self, ok) -> None:
        while not ok():
            fut = asyncio.get_running_loop().create_future()
            self._waiters.append(fut)
            await fut

    def _wake(self) -> None:
        waiters, self._waiters = self._waiters, []
        for fut in waiters:
            if not fut.done():
                fut.set_result(None)

    @asynccontextmanager
    async def shared(self, brief: bool = False):
        if brief:
            await self._until(lambda: not self._sealed)
            self._brief += 1
        else:
            await self._until(lambda: not self._closing)
            self._long += 1
        try:
            yield
        finally:
            if brief:
                self._brief -= 1
            else:
                self._long -= 1
            self._wake()

    @asynccontextmanager
    async def exclusive(self):
        await self._until(lambda: not self._closing)
        self._closing = True
        try:
            await self._until(lambda: self._long == 0)
            self._sealed = True
            await self._until(lambda: self._brief == 0)
            yield
        finally:
            self._closing = self._sealed = False
            self._wake()


engine_gate = _Gate()


# ── 設定 ────────────────────────────────────────────────

async def _persist(**changes) -> None:
    """寫 config，失敗只記 log：引擎以記憶體為準，重啟時會依筆記庫的向量維度校正。"""
    from app.config import update_config
    try:
        await asyncio.to_thread(update_config, **changes)
    except Exception:
        logger.exception("語意引擎設定寫入失敗（目前執行不受影響）")


async def sync_provider_with_library() -> str:
    """啟動與匯入備份後呼叫：引擎以筆記庫現有向量的維度為準，config 不符就校正。

    庫裡沒有向量：config 有寫照用；沒寫就有 OpenAI 金鑰用 OpenAI，否則用本機
    （電腦跑不動本機模型時退回 OpenAI），並把結果寫死，免得日後填了金鑰就默默換引擎。"""
    from app.config import get_setting, settings
    from app.db.session import AsyncSessionLocal

    by_size = {dim * 4: name for name, dim in embedder.DIMS.items()}
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text(
            "SELECT length(embedding), COUNT(*) FROM notes WHERE embedding IS NOT NULL GROUP BY 1"
        ))).all()
        known = {by_size[size]: n for size, n in rows if size in by_size}
        if known:
            provider = max(known, key=known.get)
            size = embedder.DIMS[provider] * 4
            for table, col in (("notes", "embedding"), ("topic_clusters", "centroid"), ("superclusters", "centroid")):
                res = await db.execute(text(
                    f"UPDATE {table} SET {col} = NULL WHERE {col} IS NOT NULL AND length({col}) != :size"
                ), {"size": size})
                if res.rowcount:
                    logger.warning("%s 有 %d 筆向量維度與筆記庫不符，已清除待重算", table, res.rowcount)
            await db.execute(text("DELETE FROM note_vectors WHERE note_id NOT IN (SELECT id FROM notes)"))
            await db.commit()
        else:
            configured = str(get_setting("embedding_provider", "") or "").strip().lower()
            if configured in embedder.DIMS:
                provider = configured
            elif settings.openai_api_key:
                provider = "openai"
            else:
                from app.services.ai import local_embedder
                provider = "openai" if await asyncio.to_thread(local_embedder.unsupported_reason) else "local"
    from app.config import set_active_embedding_provider
    set_active_embedding_provider(provider)
    if get_setting("embedding_provider", "") != provider:
        await _persist(embedding_provider=provider)
        logger.info("語意引擎：%s", provider)
    return provider


# ── 狀態 ────────────────────────────────────────────────

def status() -> dict:
    return dict(_state)


async def library_vector_count() -> int:
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        return int((await db.execute(text(
            "SELECT COUNT(*) FROM notes WHERE embedding IS NOT NULL"))).scalar() or 0)


# ── 重算 ────────────────────────────────────────────────

def embedding_text(title, summary, processed_text, raw_content) -> str:
    """送去算向量的文字：標題＋摘要＋正文。Stage 2 與換引擎共用同一份，兩邊才比得起來。"""
    parts = [p for p in (title, summary) if p]
    parts.append(processed_text or raw_content or "")
    return "\n".join(parts)


def _hash(s: str) -> str:
    return hashlib.sha1(s[:embedder.MAX_CHARS].encode("utf-8", "replace")).hexdigest()


async def _plan(target: str) -> tuple[list[tuple[str, str, str]], dict[str, str]]:
    """回傳 (還沒算好的 [(id, 文字, 指紋)], 所有有向量筆記的 id -> 指紋)。"""
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text(
            "SELECT id, title, summary, processed_text, raw_content FROM notes WHERE embedding IS NOT NULL"
        ))).all()
        have = dict((await db.execute(text(
            "SELECT note_id, text_hash FROM note_vectors WHERE provider = :p AND length(embedding) = :size"
        ), {"p": target, "size": embedder.DIMS[target] * 4})).all())

    def build():
        todo, hashes = [], {}
        for nid, *cols in rows:
            t = embedding_text(*cols)
            h = hashes[nid] = _hash(t)
            if have.get(nid) != h:
                todo.append((nid, t, h))
        return todo, hashes
    return await asyncio.to_thread(build)


async def _store(target: str, items: list[tuple[str, str, list[float]]]) -> None:
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        await db.execute(text(
            "INSERT OR REPLACE INTO note_vectors (note_id, provider, text_hash, embedding) "
            "SELECT :n, :p, :h, :e WHERE EXISTS (SELECT 1 FROM notes WHERE id = :n)"
        ), [{"n": n, "p": target, "h": h, "e": serialize_vector(v)} for n, h, v in items])
        await db.commit()


async def _wait_while_paused() -> None:
    from app.config import settings
    while settings.processing_paused:      # 匯入備份期間會亮這個旗標，此時不能寫庫
        await asyncio.sleep(2)


async def _swap(target: str, hashes: dict[str, str], skipped=frozenset()) -> None:
    """單一交易：舊向量存底 → 換上新向量 → 重算叢集與領域中心。呼叫端要先拿 exclusive。

    skipped：連續算失敗、允許沒有新向量的筆記。除此之外缺任何一則就放棄，不動庫。"""
    from app.config import set_active_embedding_provider, settings
    from app.db.session import AsyncSessionLocal
    old = settings.embedding_provider
    async with AsyncSessionLocal() as db:
        staged = (await db.execute(text(
            "SELECT note_id, text_hash, length(embedding) FROM note_vectors WHERE provider = :t"), {"t": target})).all()
        good = {n for n, h, size in staged if hashes.get(n) == h and size == embedder.DIMS[target] * 4}
        missing = hashes.keys() - good - set(skipped)
        if missing:
            raise RuntimeError(f"有 {len(missing)} 則筆記的新向量不見了，維持原本的引擎")
        # 指紋對不上的是改稿前的舊存底，不能換上去
        stale = [{"t": target, "n": n} for n, _h, _s in staged if n not in good]
        if stale:
            await db.execute(text("DELETE FROM note_vectors WHERE provider = :t AND note_id = :n"), stale)
        await db.execute(text("DELETE FROM note_vectors WHERE note_id NOT IN (SELECT id FROM notes)"))
        if hashes:
            await db.execute(text(
                "INSERT OR REPLACE INTO note_vectors (note_id, provider, text_hash, embedding) "
                "SELECT id, :o, :h, embedding FROM notes WHERE id = :n AND length(embedding) = :size"
            ), [{"o": old, "h": h, "n": n, "size": embedder.DIMS[old] * 4} for n, h in hashes.items()])
        # 沒算到的（連續失敗被跳過）會變 NULL，linking worker 本來就會撿來補
        await db.execute(text(
            "UPDATE notes SET embedding = (SELECT v.embedding FROM note_vectors v "
            "WHERE v.note_id = notes.id AND v.provider = :t) WHERE embedding IS NOT NULL"), {"t": target})
        await db.execute(text("DELETE FROM note_vectors WHERE provider = :t"), {"t": target})

        clusters = await _recenter(
            db, "topic_clusters",
            "SELECT tcn.cluster_id, n.embedding FROM topic_cluster_notes tcn "
            "JOIN notes n ON n.id = tcn.note_id WHERE n.embedding IS NOT NULL")
        await _recenter(
            db, "superclusters",
            "SELECT supercluster_id, centroid FROM topic_clusters "
            "WHERE supercluster_id IS NOT NULL AND centroid IS NOT NULL")
        await db.commit()
        set_active_embedding_provider(target)      # 庫已經換了，記憶體要立刻跟上，不能等 config 寫成功
    logger.info("語意引擎切換完成：%s → %s（%d 則筆記、%d 個叢集中心）", old, target, len(hashes), clusters)


async def _recenter(db, table: str, member_sql: str) -> int:
    sums: dict = {}
    counts: dict = defaultdict(int)
    for gid, blob in (await db.execute(text(member_sql))).all():
        v = np.frombuffer(blob, dtype=np.float32).astype(np.float64)
        sums[gid] = sums[gid] + v if gid in sums else v
        counts[gid] += 1
    await db.execute(text(f"UPDATE {table} SET centroid = NULL"))
    if sums:
        await db.execute(text(f"UPDATE {table} SET centroid = :c WHERE id = :i"),
                         [{"c": (s / counts[g]).astype(np.float32).tobytes(), "i": g} for g, s in sums.items()])
    return len(sums)


async def _run(target: str) -> None:
    from app.config import settings
    failures: dict[str, int] = defaultdict(int)
    idle = 0
    try:
        while True:
            await _wait_while_paused()
            if settings.embedding_provider == target:      # 匯入的備份本來就是這個引擎
                break
            todo, hashes = await _plan(target)
            todo = [t for t in todo if failures[t[0]] < _MAX_NOTE_FAILURES]
            _state.update(state="running", total=len(hashes), done=len(hashes) - len(todo))
            if not todo:
                async with engine_gate.exclusive():      # 等長工作結束，這段還可以停止
                    if settings.embedding_provider == target:
                        continue
                    _state["state"] = "finalizing"
                    # 等閘門的空檔可能又有筆記寫入，清空後再確認一次
                    todo, hashes = await _plan(target)
                    if any(failures[t[0]] < _MAX_NOTE_FAILURES for t in todo) or settings.processing_paused:
                        _state["state"] = "running"
                        continue
                    if hashes and len(todo) == len(hashes):
                        raise RuntimeError("沒有任何筆記算成功，維持原本的引擎")
                    await _swap(target, hashes, skipped={t[0] for t in todo})
                    await _persist(embedding_provider=target, embedding_switch_target=None)
                embedder.reset()
                break
            size = _CHUNK[target]
            for i in range(0, len(todo), size):
                await _wait_while_paused()
                chunk = todo[i:i + size]
                vecs = await asyncio.gather(*(embedder.embed_with(target, t) for _n, t, _h in chunk))
                ok = [(n, h, v) for (n, _t, h), v in zip(chunk, vecs) if v]
                if ok:
                    await _store(target, ok)
                    _state["done"] += len(ok)
                    idle = 0
                if len(ok) == len(chunk):
                    continue
                progressed = bool(ok)
                if embedder.provider_paused(target):
                    if embedder.provider_hard_paused(target):      # 金鑰失效、模型被刪：等也沒用
                        raise RuntimeError(embedder.provider_pause_reason(target))
                elif ok or await embedder.embed_with(target, "筍記"):
                    # 同批有人成功、或引擎算得動別的字＝問題在這幾則本身
                    for (n, _t, _h), v in zip(chunk, vecs):
                        if not v:
                            failures[n] += 1
                    progressed = True
                if not progressed:      # 沒算成、也判斷不出是哪則的問題＝引擎暫時不能用
                    idle += 1
                    if idle >= _MAX_IDLE_ROUNDS:
                        raise RuntimeError(embedder.provider_pause_reason(target) or "連續失敗，請稍後再接續")
                    await asyncio.sleep(_IDLE_WAIT)
        _state.update(state="idle", target=None, error=None)
        await _persist(embedding_switch_target=None)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.exception("語意引擎切換失敗，維持原本的引擎")
        _state.update(state="error", error=str(exc)[:300])


async def start(target: str) -> None:
    """開始或接續切換。條件不符丟 ValueError（訊息給使用者看）。"""
    async with _op_lock:
        await _start(target)


def _launch(target: str) -> None:
    global _task
    _state.update(state="running", target=target, done=0, total=0, error=None)
    _task = asyncio.create_task(_run(target), name="embedding-switch")


async def _start(target: str) -> None:
    from app.config import set_active_embedding_provider, settings, update_config
    if target not in embedder.DIMS:
        raise ValueError("沒有這個語意引擎")
    running = _task is not None and not _task.done()
    if running:
        if _state["target"] == target:
            return
        raise ValueError("正在切換語意引擎，請先停止")
    if target == settings.embedding_provider:
        await _cancel()
        return
    from app.services.ai import local_embedder
    if target == "local":
        reason = await asyncio.to_thread(local_embedder.unsupported_reason)
        if reason:
            raise ValueError(reason)

    empty = await library_vector_count() == 0
    if empty and not engine_gate.busy:      # 有長工作在跑就走背景，免得這個請求卡住又停不下來
        async with engine_gate.exclusive():
            empty = await library_vector_count() == 0
            if empty:
                set_active_embedding_provider(target)
                await _persist(embedding_provider=target, embedding_switch_target=None)
                _state.update(state="idle", target=None, done=0, total=0, error=None)
                embedder.reset()
                return

    if not empty and target == "local" and not local_embedder.is_installed():
        raise ValueError("請先下載本機模型")
    if not empty and target == "openai" and not settings.openai_api_key:
        raise ValueError("請先填入 OpenAI API Key 並儲存")
    embedder.reset()
    await asyncio.to_thread(update_config, embedding_switch_target=target)
    _launch(target)


async def cancel() -> None:
    """停止重算，維持原引擎；已算好的留在 note_vectors，下次接續。"""
    async with _op_lock:
        await _cancel()


async def _stop_task() -> None:
    _task.cancel()
    try:
        await _task
    except asyncio.CancelledError:
        pass


async def _cancel() -> None:
    from app.config import update_config
    if _task is not None and not _task.done():
        if _state["state"] == "finalizing":
            raise ValueError("已經在換過去的最後一步，請稍等")
        await _stop_task()
    _state.update(state="idle", target=None, done=0, total=0, error=None)
    await asyncio.to_thread(update_config, embedding_switch_target=None)


@asynccontextmanager
async def library_replacement():
    """整庫還原用：停下進行中的切換並獨佔閘門，結束後接著算（新庫本來就是目標引擎時 _run 會自己收工）。"""
    async with _op_lock:
        while _task is not None and not _task.done() and _state["state"] == "finalizing":
            await asyncio.sleep(0.05)      # 正在換庫，等它做完，不能從中間切斷
        target = None
        if _task is not None and not _task.done():
            target = _state["target"]
            await _stop_task()
        try:
            async with engine_gate.exclusive():
                yield
        finally:
            if target:
                _launch(target)


async def resume_pending() -> None:
    """啟動時：上次沒算完就接著算。條件變了（金鑰沒了、模型被刪）就掛成 error 讓使用者決定。"""
    from app.config import get_setting
    target = str(get_setting("embedding_switch_target", "") or "")
    if not target:
        return
    try:
        await start(target)
    except ValueError as exc:
        _state.update(state="error", target=target, error=str(exc))
