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
            assert sw.status()["state"] == "finalizing"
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
