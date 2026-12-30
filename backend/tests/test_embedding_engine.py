"""語意引擎（OpenAI／本機）：門檻分流、引擎判定、全庫切換、模型下載。

用暫存 SQLite 與假向量，不碰真模型、不連網、不寫真的 config。
"""
import asyncio
import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config
from app.services.ai import embedder, embedding_switch as sw, local_embedder
from app.services.ai.connector import to_common_scale


@pytest.fixture
def cfg(monkeypatch):
    store: dict = {}
    monkeypatch.setattr(config, "load_config", lambda: dict(store))

    def save(data):
        store.clear()
        store.update(data)
    monkeypatch.setattr(config, "save_config", save)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(config, "_active_embedding_provider", None)
    monkeypatch.setattr(sw, "_task", None)
    monkeypatch.setattr(sw, "engine_gate", sw._Gate())
    monkeypatch.setattr(sw, "_op_lock", asyncio.Lock())
    monkeypatch.setattr(sw, "_IDLE_WAIT", 0)
    sw._state.update(state="idle", target=None, done=0, total=0, error=None)
    embedder.reset()
    return store


# ── 門檻 ────────────────────────────────────────────────

def test_thresholds_follow_engine_and_ignore_the_other_scale(cfg):
    cfg.update(openai_api_key="sk", connection_similarity_threshold=0.61)
    s = config.settings
    assert s.embedding_provider == "openai"            # 舊使用者：有金鑰就維持 OpenAI
    assert s.connection_similarity_threshold == 0.61
    assert s.dedup_similarity_floor == 0.95
    assert s.cross_domain_distance_relaxed == 0.60

    cfg["embedding_provider"] = "local"
    assert s.connection_similarity_threshold == 0.77   # 舊的 0.61 不能套到本機刻度
    cfg["skip_connector_llm_verification"] = False
    assert s.connection_similarity_threshold == 0.74
    cfg["connection_similarity_threshold_local"] = 0.8
    assert s.connection_similarity_threshold == 0.8
    assert s.dedup_similarity_floor == 0.93
    assert s.cross_domain_distance_min < s.cross_domain_distance_max < s.cross_domain_distance_relaxed


def test_common_scale():
    assert to_common_scale(0.7, "openai") == 0.7
    assert to_common_scale(0.768, "local") == pytest.approx(0.60)
    vals = [to_common_scale(i / 100, "local") for i in range(101)]
    assert vals == sorted(vals) and vals[0] == 0 and vals[-1] == pytest.approx(1)


def test_local_engine_paused_until_model_installed(cfg, monkeypatch):
    cfg["embedding_provider"] = "local"
    monkeypatch.setattr(local_embedder, "is_installed", lambda: False)
    assert embedder.embedding_service_paused()
    assert "下載" in embedder.embedding_pause_reason()
    assert not embedder.embedding_paused_by_error()
    monkeypatch.setattr(local_embedder, "is_installed", lambda: True)
    assert not embedder.embedding_service_paused()


# ── 筆記庫 ──────────────────────────────────────────────

def _with_db(tmp_path, monkeypatch, body, notes=3, dim=1536):
    """建一個有 notes / 叢集 / 領域的暫存庫，在裡面跑 body(Session)。"""
    async def main():
        from sqlalchemy import event
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
        from app import models
        from app.db import session as dbs
        from app.db.vector_sqlite import setup_sqlite_connection
        eng = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 't.db').as_posix()}")
        event.listen(eng.sync_engine, "connect", setup_sqlite_connection)
        S = async_sessionmaker(eng, expire_on_commit=False)
        monkeypatch.setattr(dbs, "AsyncSessionLocal", S)
        async with eng.begin() as c:
            await c.run_sync(dbs.Base.metadata.create_all)
        async with S() as db:
            for i in range(notes):
                db.add(models.Note(id=f"n{i}", raw_content=f"內容{i}", source_type="text", status="ready",
                                   embedding=[1.0] + [0.0] * (dim - 1)))
            db.add(models.SuperCluster(id="s", centroid=[1.0] * dim))
            db.add(models.TopicCluster(id="c", centroid=[1.0] * dim, supercluster_id="s"))
            await db.flush()
            db.add(models.TopicClusterNote(cluster_id="c", note_id="n0"))
            db.add(models.TopicClusterNote(cluster_id="c", note_id="n1"))
            await db.commit()
        try:
            await body(S)
        finally:
            await eng.dispose()
    asyncio.run(main())


async def _sizes(S, table="notes", col="embedding"):
    from sqlalchemy import text
    async with S() as db:
        return [r[0] for r in (await db.execute(text(f"SELECT length({col}) FROM {table} ORDER BY id"))).all()]


def test_library_decides_engine_even_if_config_disagrees(cfg, tmp_path, monkeypatch):
    cfg["embedding_provider"] = "local"

    async def body(S):
        assert await sw.sync_provider_with_library() == "openai"
        assert cfg["embedding_provider"] == "openai"
        assert config.settings.embedding_provider == "openai"
    _with_db(tmp_path, monkeypatch, body)


def test_new_library_without_key_defaults_to_local_and_sticks(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(local_embedder, "unsupported_reason", lambda: None)

    async def body(S):
        assert await sw.sync_provider_with_library() == "local"
        cfg["openai_api_key"] = "sk"     # 之後為了 podcast 填金鑰，不能默默換引擎
        assert await sw.sync_provider_with_library() == "local"
    _with_db(tmp_path, monkeypatch, body, notes=0)


def test_unsupported_machine_falls_back_to_openai(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(local_embedder, "unsupported_reason", lambda: "太舊")

    async def body(S):
        assert await sw.sync_provider_with_library() == "openai"
    _with_db(tmp_path, monkeypatch, body, notes=0)


def _fake_engines(monkeypatch, calls, fail=()):
    async def embed_with(provider, text):
        calls.append((provider, text))
        if text in fail:
            return None
        return [0.0, 1.0] + [0.0] * (embedder.DIMS[provider] - 2)
    monkeypatch.setattr(embedder, "embed_with", embed_with)
    monkeypatch.setattr(local_embedder, "is_installed", lambda: True)
    monkeypatch.setattr(local_embedder, "unsupported_reason", lambda: None)


def test_switch_round_trip_keeps_old_vectors(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"
    calls: list = []
    _fake_engines(monkeypatch, calls)

    async def body(S):
        from sqlalchemy import text
        await sw.sync_provider_with_library()
        await sw.start("local")
        await sw._task
        assert sw.status()["state"] == "idle" and config.settings.embedding_provider == "local"
        assert "embedding_switch_target" not in cfg
        assert set(await _sizes(S)) == {768 * 4}
        assert await _sizes(S, "topic_clusters", "centroid") == [768 * 4]
        assert await _sizes(S, "superclusters", "centroid") == [768 * 4]
        assert len(calls) == 3

        # 改過一則再換回去：只補算那一則，其他用存底
        async with S() as db:
            await db.execute(text("UPDATE notes SET raw_content = '新內容' WHERE id = 'n1'"))
            await db.commit()
        calls.clear()
        await sw.start("openai")
        await sw._task
        assert calls == [("openai", "新內容")]
        assert set(await _sizes(S)) == {1536 * 4}
    _with_db(tmp_path, monkeypatch, body)


def test_failed_switch_leaves_library_untouched(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"
    _fake_engines(monkeypatch, [], fail={"內容0", "內容1", "內容2"})

    async def body(S):
        await sw.sync_provider_with_library()
        await sw.start("local")
        await sw._task
        assert sw.status()["state"] == "error"
        assert config.settings.embedding_provider == "openai"
        assert set(await _sizes(S)) == {1536 * 4}
        assert cfg["embedding_switch_target"] == "local"      # 可接續
    _with_db(tmp_path, monkeypatch, body)


def test_one_bad_note_does_not_block_the_switch(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"
    _fake_engines(monkeypatch, [], fail={"內容2"})

    async def body(S):
        await sw.sync_provider_with_library()
        await sw.start("local")
        await asyncio.wait_for(sw._task, 20)
        assert config.settings.embedding_provider == "local", sw.status()
        assert await _sizes(S) == [768 * 4, 768 * 4, None]    # 留給 linking worker 補
    _with_db(tmp_path, monkeypatch, body)


def test_swap_waits_for_work_in_progress(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"
    _fake_engines(monkeypatch, [])

    async def body(S):
        await sw.sync_provider_with_library()
        async with sw.engine_gate.shared():
            await sw.start("local")
            await asyncio.sleep(0.5)
            assert sw.status()["state"] == "running"      # 還在等長工作，可以停止
            assert config.settings.embedding_provider == "openai"
        await asyncio.wait_for(sw._task, 10)
        assert config.settings.embedding_provider == "local"
    _with_db(tmp_path, monkeypatch, body)


def test_switch_requirements(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(local_embedder, "unsupported_reason", lambda: None)
    monkeypatch.setattr(local_embedder, "is_installed", lambda: False)

    async def body(S):
        await sw.sync_provider_with_library()
        with pytest.raises(ValueError, match="下載"):
            await sw.start("local")
    _with_db(tmp_path, monkeypatch, body)


# ── 並行、寫檔失敗、還原（2026-12-29 審查）────────────────

async def _stash(S):
    from sqlalchemy import text
    async with S() as db:
        return [tuple(r) for r in (await db.execute(text(
            "SELECT provider, length(embedding), COUNT(*) FROM note_vectors GROUP BY 1, 2"))).all()]


def test_simultaneous_starts_run_one_switch(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"
    _fake_engines(monkeypatch, [])

    async def body(S):
        await sw.sync_provider_with_library()
        await asyncio.gather(sw.start("local"), sw.start("local"))
        tasks = [t for t in asyncio.all_tasks() if t.get_name() == "embedding-switch"]
        assert len(tasks) == 1
        await asyncio.gather(*tasks)
        assert set(await _sizes(S)) == {768 * 4}
        assert await _stash(S) == [("openai", 1536 * 4, 30)]
    _with_db(tmp_path, monkeypatch, body, notes=30)


def test_exclusive_holders_do_not_overlap():
    async def main():
        gate, inside, peak = sw._Gate(), 0, 0

        async def hold():
            nonlocal inside, peak
            async with gate.exclusive():
                inside += 1
                peak = max(peak, inside)
                await asyncio.sleep(0.01)
                inside -= 1
        await asyncio.wait_for(asyncio.gather(*(hold() for _ in range(4))), 5)
        assert peak == 1
        async with gate.shared():      # 全部放掉後閘門要是開的
            pass
    asyncio.run(main())


def test_swap_refuses_when_staged_vectors_are_gone(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"

    async def body(S):
        await sw.sync_provider_with_library()
        _todo, hashes = await sw._plan("local")
        with pytest.raises(RuntimeError, match="不見"):
            await sw._swap("local", hashes)
        assert set(await _sizes(S)) == {1536 * 4}
        assert config.settings.embedding_provider == "openai"
    _with_db(tmp_path, monkeypatch, body)


def test_config_write_failure_after_commit_keeps_engine_and_stash(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"
    _fake_engines(monkeypatch, [])

    async def body(S):
        await sw.sync_provider_with_library()
        await sw.start("local")
        good = config.save_config

        def locked(_data):
            raise PermissionError("config.json 被鎖")
        monkeypatch.setattr(config, "save_config", locked)
        await sw._task
        assert set(await _sizes(S)) == {768 * 4}
        assert config.settings.embedding_provider == "local" and sw.status()["state"] == "idle"

        monkeypatch.setattr(config, "save_config", good)
        await sw.start("local")      # 使用者再按一次，不能把 768 維當成 openai 存底
        assert await _stash(S) == [("openai", 1536 * 4, 3)]
    _with_db(tmp_path, monkeypatch, body)


def test_wrong_size_vectors_never_enter_or_leave_the_stash(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"
    calls: list = []
    _fake_engines(monkeypatch, calls)

    async def body(S):
        from sqlalchemy import text
        await sw.sync_provider_with_library()
        _todo, hashes = await sw._plan("local")
        await sw._store("local", [(n, h, [1.0] * 1536) for n, h in hashes.items()])      # 標錯引擎的存底
        async with S() as db:
            await db.execute(text("UPDATE notes SET embedding = zeroblob(3072) WHERE id = 'n0'"))
            await db.commit()
        await sw.start("local")
        await sw._task
        assert len(calls) == 3      # 維度不對的存底不取用，全部重算
        assert set(await _sizes(S)) == {768 * 4}
        assert await _stash(S) == [("openai", 1536 * 4, 2)]
    _with_db(tmp_path, monkeypatch, body)


def test_stale_stash_is_not_swapped_in(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"
    fail: set = set()
    _fake_engines(monkeypatch, [], fail)

    async def body(S):
        from sqlalchemy import text
        await sw.sync_provider_with_library()
        await sw.start("local")
        await sw._task
        async with S() as db:
            await db.execute(text("UPDATE notes SET raw_content = '新' WHERE id = 'n1'"))
            await db.commit()
        fail.add("新")
        await sw.start("openai")
        await asyncio.wait_for(sw._task, 20)
        assert await _sizes(S) == [1536 * 4, None, 1536 * 4]
    _with_db(tmp_path, monkeypatch, body)


def test_outage_after_a_note_failure_waits_then_reports(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"
    _fake_engines(monkeypatch, [])
    tries = 0

    async def embed_with(provider, text):
        nonlocal tries
        if text == "內容2":
            tries += 1
            return None
        return [0.0, 1.0] + [0.0] * 766
    monkeypatch.setattr(embedder, "embed_with", embed_with)
    monkeypatch.setattr(embedder, "provider_paused", lambda p: tries >= 2)      # 第一次失敗後斷網
    monkeypatch.setattr(embedder, "provider_hard_paused", lambda p: False)
    monkeypatch.setattr(embedder, "provider_pause_reason", lambda p: "連續呼叫失敗")

    async def body(S):
        await sw.sync_provider_with_library()
        await sw.start("local")
        await asyncio.wait_for(asyncio.shield(sw._task), 5)
        assert sw.status()["state"] == "error" and "連續呼叫失敗" in sw.status()["error"]
        assert tries <= sw._MAX_IDLE_ROUNDS + 2
        assert set(await _sizes(S)) == {1536 * 4}
    _with_db(tmp_path, monkeypatch, body)


def test_chat_works_and_cancel_allowed_while_switch_waits(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"
    _fake_engines(monkeypatch, [])

    async def body(S):
        from app.services.ai import chat_rag, topic_writer
        monkeypatch.setattr(chat_rag, "engine_gate", sw.engine_gate)
        await sw.sync_provider_with_library()
        async with sw.engine_gate.shared():      # 一篇正在等 LLM 的 Stage 2／重驗
            await sw.start("local")
            await asyncio.sleep(0.3)
            async with S() as db:
                await asyncio.wait_for(chat_rag.retrieve_context(db, "q"), 3)
                await asyncio.wait_for(topic_writer._retrieve_notes(db, ["q"]), 3)

            entered = asyncio.Event()

            async def another_long():
                async with sw.engine_gate.shared():
                    entered.set()
            t = asyncio.create_task(another_long())
            await asyncio.sleep(0.05)
            assert not entered.is_set()      # 新的長工作要等，不然永遠換不了
            await asyncio.wait_for(sw.cancel(), 3)
            await asyncio.wait_for(t, 3)      # 停止後閘門要放開
        assert sw.status()["state"] == "idle"
        assert config.settings.embedding_provider == "openai"
        assert set(await _sizes(S)) == {1536 * 4}
    _with_db(tmp_path, monkeypatch, body)


def test_brief_queries_cannot_starve_the_swap():
    async def main():
        gate, stop = sw._Gate(), False

        async def chatter():
            while not stop:
                async with gate.shared(brief=True):
                    await asyncio.sleep(0.01)
        ts = [asyncio.create_task(chatter()) for _ in range(5)]
        await asyncio.sleep(0.03)

        async def swap():
            async with gate.exclusive():
                assert gate._brief == 0
        await asyncio.wait_for(swap(), 3)
        stop = True
        await asyncio.gather(*ts)
    asyncio.run(main())


def test_empty_library_switch_behind_long_work_can_be_cancelled(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"
    _fake_engines(monkeypatch, [])

    async def body(S):
        await sw.sync_provider_with_library()
        async with sw.engine_gate.shared():
            await asyncio.wait_for(sw.start("local"), 3)
            await asyncio.wait_for(sw.cancel(), 3)
            await asyncio.wait_for(sw.start("local"), 3)
        await asyncio.wait_for(sw._task, 5)
        assert config.settings.embedding_provider == "local"
    _with_db(tmp_path, monkeypatch, body, notes=0)


def _import(monkeypatch, tmp_path, S, on_restore=lambda: None, fail=False):
    """跑真的 import_backup，只把 zip 解包與檔案還原換成「灌進一個 768 維的庫」。"""
    import io
    import sqlite3
    from fastapi import UploadFile
    from app.api.v1 import backup
    from app.db import session as dbs

    async def no_init():
        pass

    def restore(_db, _uploads, *_):
        on_restore()
        con = sqlite3.connect(tmp_path / "t.db", timeout=10)
        con.execute("UPDATE notes SET embedding = zeroblob(3072) WHERE embedding IS NOT NULL")
        con.commit()
        con.close()
        if fail:
            raise OSError("uploads 複製失敗")
    monkeypatch.setattr(dbs, "init_db", no_init)
    monkeypatch.setattr(backup, "_restore", restore)
    monkeypatch.setattr(backup, "_validate_and_extract", lambda z, w: (z, None, {"notes": 3, "drafts": 0}))
    if hasattr(backup, "_SETTLE_SECONDS"):
        monkeypatch.setattr(backup, "_SETTLE_SECONDS", 0)
    monkeypatch.setattr(backup, "_lock", asyncio.Lock())
    return backup.import_backup(UploadFile(io.BytesIO(b"zip"), filename="b.zip"))


def test_import_waits_for_vectors_in_flight(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"

    async def body(S):
        from sqlalchemy import text
        from app.models import Note
        from app.workers.tasks import process_note as pn
        await sw.sync_provider_with_library()
        async with S() as db:
            await db.execute(text("UPDATE notes SET embedding = NULL WHERE id = 'n2'"))
            await db.commit()
        reply = asyncio.Event()

        async def slow(_text):
            await reply.wait()
            return [1.0] * 1536
        monkeypatch.setattr(embedder, "generate_embedding", slow)

        async def stage2():
            async with sw.engine_gate.shared():
                async with S() as db:
                    await pn._run_embedding(db, await db.get(Note, "n2"))
                    await db.commit()
        paused_at_sync = []
        real_sync = sw.sync_provider_with_library

        async def sync():
            paused_at_sync.append(cfg.get("processing_paused"))
            return await real_sync()
        monkeypatch.setattr(sw, "sync_provider_with_library", sync)

        work = asyncio.create_task(stage2())
        await asyncio.sleep(0.1)
        imp = asyncio.create_task(_import(monkeypatch, tmp_path, S))
        await asyncio.wait({imp}, timeout=4)
        reply.set()
        await work
        await asyncio.wait_for(imp, 10)
        assert set(await _sizes(S)) == {768 * 4}
        assert config.settings.embedding_provider == "local"
        assert paused_at_sync == [True] and cfg["processing_paused"] is False
    _with_db(tmp_path, monkeypatch, body)


def test_import_during_switch_stops_it_and_adopts_the_backup(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"
    _fake_engines(monkeypatch, [])
    never = {"wait": True}

    async def embed_with(provider, _text):
        while never["wait"]:
            await asyncio.sleep(0.01)
        return [0.0, 1.0] + [0.0] * (embedder.DIMS[provider] - 2)
    monkeypatch.setattr(embedder, "embed_with", embed_with)
    alive = []

    async def body(S):
        await sw.sync_provider_with_library()
        await sw.start("local")
        await asyncio.sleep(0.1)
        old = sw._task
        await asyncio.wait_for(
            _import(monkeypatch, tmp_path, S, on_restore=lambda: alive.append(not old.done())), 10)
        assert alive == [False]      # 還原時切換工作已停，不會寫庫
        never["wait"] = False
        await asyncio.wait_for(sw._task, 10)      # 備份本來就是目標引擎，自己收工
        assert sw.status()["state"] == "idle" and "embedding_switch_target" not in cfg
        assert config.settings.embedding_provider == "local"
        assert set(await _sizes(S)) == {768 * 4}
    _with_db(tmp_path, monkeypatch, body)


def test_failed_import_still_matches_engine_to_library(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"

    async def body(S):
        await sw.sync_provider_with_library()
        with pytest.raises(OSError):
            await _import(monkeypatch, tmp_path, S, fail=True)
        assert config.settings.embedding_provider == "local"
        assert cfg["processing_paused"] is False
        async with sw.engine_gate.shared():
            pass
    _with_db(tmp_path, monkeypatch, body)


def test_supercluster_update_does_not_straddle_a_swap(cfg, tmp_path, monkeypatch):
    cfg["openai_api_key"] = "sk"
    _fake_engines(monkeypatch, [])

    async def body(S):
        from sqlalchemy import text
        from app.services import vector_search
        from app.services.ai import supercluster
        await sw.sync_provider_with_library()
        async with S() as db:
            await db.execute(text("UPDATE topic_clusters SET supercluster_id = NULL, name = '主題', concept_score = 99"))
            await db.commit()
        real = vector_search.find_similar_superclusters
        reading = asyncio.Event()

        async def slow(*a, **k):
            out = await real(*a, **k)
            reading.set()
            await asyncio.sleep(0.5)      # 這段期間切換想換庫
            return out
        monkeypatch.setattr(vector_search, "find_similar_superclusters", slow)
        t = asyncio.create_task(supercluster.assign_to_supercluster("c"))
        await reading.wait()
        await sw.start("local")
        assert await t is True
        await asyncio.wait_for(sw._task, 10)
        assert await _sizes(S, "superclusters", "centroid") == [768 * 4]
        async with S() as db:      # 換完的中心是新引擎的向量，不是舊向量截短
            assert (await real(db, [0.0, 1.0] + [0.0] * 766, threshold=0.99))[0]["id"] == "s"
    _with_db(tmp_path, monkeypatch, body)


# ── config 併發 ─────────────────────────────────────────

def test_concurrent_config_writers_keep_each_others_keys(tmp_path, monkeypatch):
    import json
    from concurrent.futures import ThreadPoolExecutor
    from app.api.v1 import settings as settings_api
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")

    def change(i):
        if i % 2:
            config.update_config(**{f"k{i}": i})
        else:
            asyncio.run(settings_api.update_settings(settings_api.SettingsPayload(max_connections_per_note=5)))
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(change, range(60)))
    saved = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert saved == {"max_connections_per_note": 5, **{f"k{i}": i for i in range(1, 60, 2)}}


def test_dedup_script_floor_follows_library(cfg):
    from scripts.dedup_near_duplicates import _default_sim
    cfg["embedding_provider"] = "openai"
    assert _default_sim(768) == 0.93
    assert _default_sim(1536) == 0.95


# ── 模型檔損壞 ──────────────────────────────────────────

def _model_files(monkeypatch, tmp_path, good: bool):
    data = b"\0" * 5
    digest = hashlib.sha256(data if good else b"other").hexdigest()
    ok = hashlib.sha256(b"tok").hexdigest()
    monkeypatch.setattr(local_embedder, "model_dir", lambda: tmp_path)
    monkeypatch.setattr(local_embedder, "FILES",
                        {"tokenizer.json": ("a", 3, ok), "model_int8.onnx": ("b", 5, digest)})
    (tmp_path / "tokenizer.json").write_bytes(b"tok")
    (tmp_path / "model_int8.onnx").write_bytes(data)

    def boom():
        raise RuntimeError("載入失敗")
    monkeypatch.setattr(local_embedder, "_load", boom)


def test_corrupt_model_file_goes_back_to_not_installed(cfg, monkeypatch, tmp_path):
    import threading
    cfg["embedding_provider"] = "local"
    _model_files(monkeypatch, tmp_path, good=False)
    hashed_on = []
    real = local_embedder._sha256
    monkeypatch.setattr(local_embedder, "_sha256",
                        lambda p: (hashed_on.append(threading.current_thread()), real(p))[1])
    assert local_embedder.is_installed()
    assert asyncio.run(embedder.generate_embedding("x")) is None
    assert not local_embedder.is_installed()
    assert (tmp_path / "tokenizer.json").exists()      # 好的那個留著，不用重下
    assert "下載" in embedder.embedding_pause_reason()
    assert threading.main_thread() not in hashed_on      # 不擋事件迴圈


def test_intact_model_file_survives_load_failure(cfg, monkeypatch, tmp_path):
    cfg["embedding_provider"] = "local"
    _model_files(monkeypatch, tmp_path, good=True)
    assert asyncio.run(embedder.generate_embedding("x")) is None
    assert local_embedder.is_installed()


# ── 下載 ────────────────────────────────────────────────

def _download(monkeypatch, tmp_path, served: bytes, expected: bytes, part: bytes = b""):
    import httpx
    ranges = []

    def handler(req):
        r = req.headers.get("range")
        ranges.append(r)
        return httpx.Response(206, content=served[int(r[6:-1]):]) if r else httpx.Response(200, content=served)

    monkeypatch.setattr(local_embedder, "model_dir", lambda: tmp_path)
    monkeypatch.setattr(local_embedder, "FILES",
                        {"m.bin": ("m.bin", len(expected), hashlib.sha256(expected).hexdigest())})
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(handler), **k))
    if part:
        (tmp_path / "m.bin.part").write_bytes(part)
    asyncio.run(local_embedder._download_all())
    return ranges, local_embedder.download_status()


def test_download_resumes_and_verifies(monkeypatch, tmp_path):
    ranges, st = _download(monkeypatch, tmp_path, b"abcdef", b"abcdef", part=b"abc")
    assert ranges == ["bytes=3-"] and st["state"] == "done"
    assert (tmp_path / "m.bin").read_bytes() == b"abcdef" and local_embedder.is_installed()


def test_resumed_download_reports_what_is_already_on_disk(monkeypatch, tmp_path):
    """續傳一開始就要算進硬碟上已有的部分，畫面才不會看起來像從頭來。"""
    monkeypatch.setattr(local_embedder, "FILES", {"a": ("a", 4, ""), "b": ("b", 10, ""), "c": ("c", 5, "")})
    monkeypatch.setattr(local_embedder, "model_dir", lambda: tmp_path)
    assert local_embedder._resume_point() == 0
    (tmp_path / "a").write_bytes(b"x" * 4)
    (tmp_path / "b.part").write_bytes(b"x" * 6)
    assert local_embedder._resume_point() == 10
    (tmp_path / "b.part").write_bytes(b"x" * 11)      # 比原檔大的殘檔會丟掉重抓
    assert local_embedder._resume_point() == 4


def test_tampered_download_is_rejected(monkeypatch, tmp_path):
    _r, st = _download(monkeypatch, tmp_path, b"abcdeX", b"abcdef")
    assert st["state"] == "error"
    assert not (tmp_path / "m.bin").exists() and not (tmp_path / "m.bin.part").exists()


def test_status_reports_missing_model(cfg, monkeypatch):
    from app.api.v1 import system
    from app.workers import analysis_circuit

    async def counts():
        return {}
    cfg["embedding_provider"] = "local"
    monkeypatch.setattr(system, "_queue_counts", counts)
    monkeypatch.setattr(config, "ai_backend_available", lambda: True)
    monkeypatch.setattr(local_embedder, "is_installed", lambda: False)
    analysis_circuit.reset()
    out = asyncio.run(system.system_status())
    assert [r["code"] for r in out["reasons"]] == ["no_embedding_model"]
