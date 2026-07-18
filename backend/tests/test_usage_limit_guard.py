"""
Smoke test：Claude 用量上限的偵測與回報防線。

回歸情境（2026-07-08~11）：訂閱額度耗盡時有兩種表現——
  (a) CLI 直接回錯 "You're out of extra usage · resets Jul 11, 2pm"
  (b) CLI 無聲重試、長輸出呼叫像卡死，直到 timeout
過去 run_auto_generation 的 _guarded 把每篇失敗吞掉只寫 log，worker 心跳
last_error 永遠是 None → 前台顯示「running、無錯誤」但草稿數永遠不動。

修正後：
  - _is_usage_limit_error 能認出額度類錯誤（含 ClaudeUsageLimitError 與錯誤字樣）
  - run_once 收到 RateLimitEvent(status=rejected) 立刻拋 ClaudeUsageLimitError
  - run_auto_generation 回傳 last_error / errors / usage_limited，撞額度整輪收手

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_usage_limit_guard.py -q`
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai.claude_code_client import ClaudeUsageLimitError
from app.workers.tasks import leiden_draft as ld


def test_is_usage_limit_error_matches_known_shapes():
    # (a) CLI 直接回錯的字樣（2026-07-08 .uvicorn.log 實錄）
    assert ld._is_usage_limit_error(RuntimeError(
        "Claude Code SDK returned error: You're out of extra usage · resets Jul 11, 2pm"))
    # run_once 主動拋的型別
    assert ld._is_usage_limit_error(ClaudeUsageLimitError("Claude 用量已達上限（five_hour）"))
    # 其他常見字樣
    assert ld._is_usage_limit_error(RuntimeError("API rate limit exceeded"))
    # 非額度錯誤不可誤判
    assert not ld._is_usage_limit_error(RuntimeError("connection refused"))
    assert not ld._is_usage_limit_error(TimeoutError("[run_once] Claude 呼叫超過 300s 未完成"))


@pytest.mark.asyncio
async def test_run_once_raises_on_rejected_rate_limit(monkeypatch):
    from app.services.ai import claude_code_client as ccc
    from app.config import settings
    from claude_agent_sdk import RateLimitEvent
    from claude_agent_sdk.types import RateLimitInfo

    def fake_query(*, prompt, options):
        async def gen():
            yield RateLimitEvent(
                rate_limit_info=RateLimitInfo(
                    status="rejected", rate_limit_type="five_hour",
                    resets_at=1_800_000_000, overage_status="rejected",
                ),
                uuid="u", session_id="s",
            )
        return gen()

    # 這支測試驗 Claude SDK 分支，不應受使用者 config.json 目前選的 provider 影響。
    monkeypatch.setattr(type(settings), "ai_mode", property(lambda self: "claude_code"))
    monkeypatch.setattr(ccc, "query", fake_query)
    with pytest.raises(ClaudeUsageLimitError) as ei:
        await ccc.run_once("hi")
    # resets_at 要帶在例外上（worker 精準冷卻用），事件也要進快照（讓路判斷用）
    assert ei.value.resets_at == 1_800_000_000
    snap = ccc.get_rate_limit_snapshot()
    assert snap["status"] == "rejected"
    assert snap["resets_at"] == 1_800_000_000
    assert snap["overage_status"] == "rejected"


def test_overage_rejected_log_distinguishes_reasons(caplog):
    """org_level_disabled 只是帳號沒開加購（固定設定），不能當「額度耗盡」warning
    整天誤報；其他原因（真的燒完加購額度）才 warning。兩者都只記一次。

    回歸情境（2026-07-18）：Max 方案額度還很充裕，log 卻每次呼叫都喊
    「訂閱加購額度耗盡」，使用者被嚇到以為額度出事。"""
    from app.services.ai import claude_code_client as ccc

    ccc._OVERAGE_LOGGED.clear()
    with caplog.at_level("INFO", logger="app.services.ai.claude_code_client"):
        ccc._log_overage_rejected("org_level_disabled")
        ccc._log_overage_rejected("org_level_disabled")   # 重複原因不再記
        ccc._log_overage_rejected("out_of_extra_usage")

    infos = [r for r in caplog.records if r.levelname == "INFO"]
    warns = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(infos) == 1 and "未啟用加購" in infos[0].getMessage()
    assert len(warns) == 1 and "out_of_extra_usage" in warns[0].getMessage()
    assert "耗盡" not in infos[0].getMessage()
    ccc._OVERAGE_LOGGED.clear()


def test_usage_guard_active_logic():
    """警戒讓路的判斷矩陣：真撞牆或（警戒＋utilization 逼近上限）＋無加購額度才擋。

    回歸情境（2026-07-11）：CLI 在 seven_day 只用 29% 時也回報 allowed_warning，
    當時只看 status 字串 → 自動生成被平白擋到下週 resets_at。"""
    from app.workers.queue_manager import _usage_guard_active
    now = 1_000_000.0
    warn = {"status": "allowed_warning", "overage_status": "rejected",
            "utilization": 0.9, "resets_at": now + 3600, "captured_at": now}

    assert not _usage_guard_active({}, now)                                  # 沒快照
    assert _usage_guard_active(warn, now)                                    # 警戒＋util 0.9＋overage 不可用
    assert _usage_guard_active({**warn, "status": "rejected"}, now)          # 已撞牆
    assert not _usage_guard_active({**warn, "overage_status": "allowed"}, now)  # 有加購額度可燒
    assert not _usage_guard_active({**warn, "status": "allowed"}, now)       # 一切正常
    assert not _usage_guard_active({**warn, "resets_at": now - 1}, now)      # 窗口已重置
    stale = {**warn, "resets_at": None, "captured_at": now - 6 * 3600}
    assert not _usage_guard_active(stale, now)                               # 無重置時間且快照太舊
    assert _usage_guard_active({**stale, "captured_at": now - 60}, now)      # 無重置時間但快照還新

    # 2026-07-11 誤判實錄：allowed_warning 但額度才用 29% → 不該讓路
    assert not _usage_guard_active({**warn, "utilization": 0.29}, now)
    # utilization 缺失時的 allowed_warning 不足採信（不擋）；rejected 不看 utilization 照擋
    assert not _usage_guard_active({**warn, "utilization": None}, now)
    assert _usage_guard_active(
        {**warn, "status": "rejected", "utilization": None}, now)


def test_usage_cooldown_seconds():
    """精準冷卻：有 resets_at 睡到重置（夾 60s~1h），沒有就固定 30 分。"""
    from app.workers.queue_manager import _usage_cooldown_seconds, _USAGE_LIMIT_COOLDOWN
    now = 1_000_000.0
    assert _usage_cooldown_seconds({"resets_at": now + 600}, now) == 600
    assert _usage_cooldown_seconds({"resets_at": now + 10}, now) == 60       # 下限
    assert _usage_cooldown_seconds({"resets_at": now + 86400}, now) == 3600  # 上限：最多 1h 再確認
    assert _usage_cooldown_seconds({}, now) == _USAGE_LIMIT_COOLDOWN


class _FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def _patch_pair_state(monkeypatch, cov_rows):
    """DB 層 monkeypatch：配對覆蓋率列 + 空的 meta/marker 狀態（全部未生成過）。"""
    async def fake_cov_rows(db, min_notes):
        return cov_rows

    async def fake_note_map(db, min_notes):
        return {}

    async def fake_metaless(db, draft_type):
        return set()

    async def fake_covered(db, draft_type):
        return set()

    monkeypatch.setattr(ld, "_pair_coverage_rows", fake_cov_rows)
    monkeypatch.setattr(ld, "_pair_note_map", fake_note_map)
    monkeypatch.setattr(ld, "_metaless_markers", fake_metaless)
    monkeypatch.setattr(ld, "_covered_note_ids", fake_covered)
    monkeypatch.setattr(ld, "AsyncSessionLocal", lambda: _FakeSession())


@pytest.mark.asyncio
async def test_run_auto_generation_surfaces_usage_limit(monkeypatch):
    """撞額度：第一篇失敗後整輪收手，回傳 usage_limited + last_error。"""
    calls = {"n": 0}

    async def fake_generate(d, s, dry_run=True, chain=True):
        calls["n"] += 1
        raise ClaudeUsageLimitError("Claude 用量已達上限（five_hour），07/11 14:00 重置")

    monkeypatch.setattr(ld, "generate_draft_for_leiden_subtopic", fake_generate)
    # 三個成熟配對、覆蓋率 0（全部未生成過）
    _patch_pair_state(monkeypatch, [(0, 1, 20, 0), (2, 3, 15, 0), (4, 5, 10, 0)])

    result = await ld.run_auto_generation(article_limit=3, analysis_limit=0)

    assert result["usage_limited"] is True
    assert result["errors"] >= 1
    assert "用量已達上限" in (result["last_error"] or "")
    assert result["articles_made"] == 0
    # 並發下（semaphore 內先檢查旗標）最多前幾篇會真的打出去，
    # 但旗標亮起後剩餘配對必須收手，不可 3 篇全打
    assert calls["n"] <= 3


@pytest.mark.asyncio
async def test_run_auto_generation_aborts_when_switch_turned_off(monkeypatch):
    """使用者中途關掉開關：should_abort 亮起後，還沒開跑的配對整輪收手。

    回歸情境（2026-07-11）：過去開關只在輪與輪之間檢查，關掉後同一輪
    照樣繼續開新文章（now_generating 從 3 篇長到 5 篇的實錄）。"""
    calls = {"n": 0}

    async def fake_generate(d, s, dry_run=True, chain=True):
        calls["n"] += 1
        return {"domain": d, "subtopic": s, "generated": True, "articles": 1}

    monkeypatch.setattr(ld, "generate_draft_for_leiden_subtopic", fake_generate)
    _patch_pair_state(monkeypatch, [(0, 1, 20, 0), (2, 3, 15, 0), (4, 5, 10, 0)])

    result = await ld.run_auto_generation(article_limit=3, analysis_limit=3,
                                          compilation_limit=1,
                                          should_abort=lambda: True)

    # 開關已關：一篇都不開跑，Phase B/C 也不進
    assert calls["n"] == 0
    assert result["articles_made"] == 0
    assert result["analyses_made"] == 0
    assert result["compilations_made"] == 0


@pytest.mark.asyncio
async def test_run_auto_generation_clean_round_reports_no_error(monkeypatch):
    """正常輪：last_error=None、usage_limited=False（心跳不殘留舊錯誤）。"""

    async def fake_generate(d, s, dry_run=True, chain=True):
        return {"domain": d, "subtopic": s, "generated": True, "articles": 1, "title": "t"}

    monkeypatch.setattr(ld, "generate_draft_for_leiden_subtopic", fake_generate)
    _patch_pair_state(monkeypatch, [(0, 1, 20, 0)])

    result = await ld.run_auto_generation(article_limit=1, analysis_limit=0,
                                          compilation_limit=0)

    assert result["articles_made"] == 1
    assert result["usage_limited"] is False
    assert result["last_error"] is None
    assert result["errors"] == 0


@pytest.mark.asyncio
async def test_run_auto_generation_phase_c_compiles_when_caught_up(monkeypatch):
    """Phase C：文章與分析都追平後補領域綜述；up_to_date（generated=False）就停。"""
    from app.workers.tasks import domain_synthesis as ds

    async def fake_generate(d, s, dry_run=True, chain=True):
        return {"domain": d, "subtopic": s, "generated": True, "articles": 1}

    picked = {"n": 0}

    async def fake_pick(exclude=None):
        picked["n"] += 1
        return 7 if picked["n"] == 1 else None

    compiled = {"n": 0}

    async def fake_compile(domain_idx, dry_run=False):
        compiled["n"] += 1
        assert domain_idx == 7 and dry_run is False
        return {"generated": True, "title": "t"}

    monkeypatch.setattr(ld, "generate_draft_for_leiden_subtopic", fake_generate)
    monkeypatch.setattr(ds, "pick_next_domain", fake_pick)
    monkeypatch.setattr(ds, "generate_compilation_for_domain", fake_compile)
    # 配對已全覆蓋（uncovered=0 → 不 pending）→ Phase A/B 無事 → 進 Phase C
    _patch_pair_state(monkeypatch, [(0, 1, 20, 20)])

    result = await ld.run_auto_generation(article_limit=1, analysis_limit=1,
                                          compilation_limit=2)

    assert result["compilations_made"] == 1  # 第二次 pick 回 None 即停
    assert compiled["n"] == 1
    assert result["errors"] == 0
