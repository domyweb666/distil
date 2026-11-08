"""
連結器重寫（連結層重做第 2 步）的 smoke test：不需 DB、不需真 LLM。

涵蓋：未驗證邊的判定、候選挑選（排除已連著的、RRF 融合、keyword_only 標記）、
reverify 只刪未驗證邊並把驗證過的鄰居排除在候選外、strict 模式失敗往上拋、
非 strict 吞錯回統計、skip 驗證時走純向量建邊。

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_connector_reverify.py -q`
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai import connector


# ─── 純函式 ───────────────────────────────────────────────────────────

def test_is_unverified_explanation():
    assert connector.is_unverified_explanation("（backfill 回補：依向量相似度補連，未經 LLM 驗證）")
    assert connector.is_unverified_explanation("（僅依向量相似度建立，未經 LLM 驗證）")
    assert not connector.is_unverified_explanation("兩則筆記共享同一個因果鏈")
    assert not connector.is_unverified_explanation("")
    assert not connector.is_unverified_explanation(None)


def _vec(*pairs):
    return [{"id": i, "similarity": s, "summary": f"摘要 {i}", "processed_text": ""} for i, s in pairs]


def test_pick_candidates_vector_only_excludes_and_caps():
    hits = _vec(("a", 0.9), ("b", 0.8), ("c", 0.7), ("d", 0.65))
    out = connector.pick_candidates(hits, [], exclude_ids={"b"}, cap=2)
    assert [c["id"] for c in out] == ["a", "c"]
    assert all(c["keyword_only"] is False for c in out)
    assert out[0]["similarity"] == 0.9


def test_pick_candidates_fuses_keyword_channel_and_marks_keyword_only():
    vec = _vec(("a", 0.8), ("b", 0.7))
    kw = [{"id": "b", "kw_score": 0.5, "summary": None, "processed_text": None},
          {"id": "k", "kw_score": 0.4, "summary": "關鍵字命中", "processed_text": None}]
    out = connector.pick_candidates(vec, kw, exclude_ids=set(), cap=3)
    ids = [c["id"] for c in out]
    assert ids[0] == "b"                      # 兩通道都命中 → RRF 最高
    assert set(ids) == {"a", "b", "k"}
    by_id = {c["id"]: c for c in out}
    assert by_id["k"]["keyword_only"] is True and by_id["k"]["similarity"] == 0.4
    assert by_id["b"]["keyword_only"] is False and by_id["b"]["similarity"] == 0.7
    # 排除也要作用在關鍵字通道
    out2 = connector.pick_candidates(vec, kw, exclude_ids={"k"}, cap=3)
    assert "k" not in [c["id"] for c in out2]


# ─── detect_connections（DB 小工具與 LLM 整顆換掉）────────────────────

class _Note:
    id = "n1"
    embedding = [0.1, 0.2]
    title = "主筆記"
    summary = "主筆記摘要"
    processed_text = "主筆記全文"
    raw_content = "主筆記全文"


class _DB:
    def __init__(self):
        self.flushed = 0

    async def flush(self):
        self.flushed += 1


def _wire(monkeypatch, *, edges, skip_llm=False, llm_reply=None, llm_exc=None):
    """接上假的 DB 小工具與假 LLM，回傳可檢視的紀錄器。"""
    rec = {"deleted": [], "added": [], "exclude_seen": None, "prompts": []}

    async def fake_existing(db, nid):
        return list(edges)

    async def fake_delete(db, ids):
        rec["deleted"].extend(ids)

    async def fake_recall(db, note, exclude_ids):
        rec["exclude_seen"] = set(exclude_ids)
        return [
            {"id": "c0", "summary": "候選零", "processed_text": "", "similarity": 0.70, "keyword_only": False},
            {"id": "c1", "summary": "候選一", "processed_text": "", "similarity": 0.66, "keyword_only": True},
        ]

    async def fake_add(db, note_id, other_id, conn_type, strength, explanation):
        rec["added"].append((other_id, conn_type, round(strength, 2), explanation))
        return True

    async def fake_run_once(prompt, **kw):
        rec["prompts"].append(prompt)
        if llm_exc:
            raise llm_exc
        return llm_reply

    monkeypatch.setattr(connector, "_existing_edges", fake_existing)
    monkeypatch.setattr(connector, "_delete_edges", fake_delete)
    monkeypatch.setattr(connector, "_recall_candidates", fake_recall)
    monkeypatch.setattr(connector, "_add_edge", fake_add)
    monkeypatch.setattr(connector, "run_once", fake_run_once)
    monkeypatch.setattr("app.config.load_config", lambda: {"skip_connector_llm_verification": skip_llm})
    return rec


EDGES = [
    ("e-unverified", "n2", "（backfill 回補：依向量相似度補連，未經 LLM 驗證）"),
    ("e-verified", "n3", "兩則筆記共享同一個因果鏈"),
]
# 新格式：只列有意義的候選、短鍵
GOOD_REPLY = '[{"i": 0, "t": "causal", "s": 0.82, "e": "因果"}]'
# 舊格式：每個候選一項、長鍵、is_meaningful 旗標（相容）
LEGACY_REPLY = (
    '```json\n[{"index": 0, "is_meaningful": true, "strength": 0.82, "connection_type": "causal", "explanation": "因果"},'
    ' {"index": 1, "is_meaningful": false, "strength": 0.2, "connection_type": "semantic", "explanation": "表面"}]\n```'
)


@pytest.mark.asyncio
async def test_legacy_reply_format_still_parses(monkeypatch):
    rec = _wire(monkeypatch, edges=[], llm_reply=LEGACY_REPLY)
    stats = await connector.detect_connections(_DB(), _Note(), strict=True, notify=False)
    assert stats["verified"] is True and stats["added"] == 1
    assert rec["added"] == [("c0", "causal", 0.82, "因果")]


@pytest.mark.asyncio
async def test_empty_array_means_no_meaningful_links(monkeypatch):
    rec = _wire(monkeypatch, edges=[], llm_reply="[]")
    stats = await connector.detect_connections(_DB(), _Note(), strict=True, notify=False)
    assert stats["verified"] is True and stats["added"] == 0 and rec["added"] == []


@pytest.mark.asyncio
async def test_reverify_drops_only_unverified_and_excludes_verified_neighbors(monkeypatch):
    rec = _wire(monkeypatch, edges=EDGES, llm_reply=GOOD_REPLY)
    stats = await connector.detect_connections(_DB(), _Note(), reverify=True, strict=True, notify=False)
    assert rec["deleted"] == ["e-unverified"]
    assert rec["exclude_seen"] == {"n3"}          # 驗證過的鄰居不再進候選
    assert stats["dropped_unverified"] == 1 and stats["already_connected"] == 1
    assert stats["verified"] is True and stats["added"] == 1
    assert rec["added"] == [("c0", "causal", 0.82, "因果")]
    assert "候選 0" in rec["prompts"][0] and "候選 1" in rec["prompts"][0]


@pytest.mark.asyncio
async def test_non_reverify_keeps_unverified_edges_but_excludes_them_from_candidates(monkeypatch):
    rec = _wire(monkeypatch, edges=EDGES, llm_reply=GOOD_REPLY)
    stats = await connector.detect_connections(_DB(), _Note(), reverify=False, strict=True, notify=False)
    assert rec["deleted"] == []
    assert rec["exclude_seen"] == {"n2", "n3"}
    assert stats["dropped_unverified"] == 0 and stats["added"] == 1


@pytest.mark.asyncio
async def test_strict_raises_on_llm_failure_and_on_garbage_reply(monkeypatch):
    _wire(monkeypatch, edges=[], llm_exc=RuntimeError("cli down"))
    with pytest.raises(RuntimeError, match="cli down"):
        await connector.detect_connections(_DB(), _Note(), strict=True, notify=False)

    rec = _wire(monkeypatch, edges=[], llm_reply="抱歉，我無法判斷。")
    with pytest.raises(RuntimeError, match="不是 JSON 陣列"):
        await connector.detect_connections(_DB(), _Note(), strict=True, notify=False)
    assert rec["added"] == []


@pytest.mark.asyncio
async def test_non_strict_swallows_failure_and_reports_unverified(monkeypatch):
    rec = _wire(monkeypatch, edges=[], llm_exc=RuntimeError("cli down"))
    stats = await connector.detect_connections(_DB(), _Note(), strict=False, notify=False)
    assert stats["verified"] is False and stats["added"] == 0 and stats["candidates"] == 2
    assert rec["added"] == []


@pytest.mark.asyncio
async def test_skip_llm_builds_vector_and_keyword_edges_without_calling_llm(monkeypatch):
    rec = _wire(monkeypatch, edges=[], skip_llm=True, llm_exc=AssertionError("不該呼叫 LLM"))
    stats = await connector.detect_connections(_DB(), _Note(), strict=True, notify=False)
    assert stats["added"] == 2 and stats["verified"] is False
    types = [(o, t) for o, t, _s, _e in rec["added"]]
    assert types == [("c0", "semantic"), ("c1", "keyword")]
    assert all(connector.is_unverified_explanation(e) for *_rest, e in rec["added"])
    assert rec["prompts"] == []
