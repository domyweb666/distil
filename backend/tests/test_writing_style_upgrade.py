"""寫作風格升級 smoke tests：取樣、內容保護、強風格二次校對。"""

import pytest

from app.schemas.writing_style import ApplyStyleIn, WritingStyleUpdate
from app.services.ai import writing_style_service as service


def test_voice_sampling_covers_multiple_documents_and_middle():
    doc_a = "A開頭" + "甲" * 160 + "A中段" + "乙" * 160 + "A結尾"
    doc_b = "B開頭" + "丙" * 160 + "B中段" + "丁" * 160 + "B結尾"
    sampled = service.sample_voice_excerpts(f"{doc_a}\n\n---\n\n{doc_b}", 300)

    assert len(sampled) <= 300
    assert "A開頭" in sampled and "A中段" in sampled and "A結尾" in sampled
    assert "B開頭" in sampled and "B中段" in sampled and "B結尾" in sampled


def test_profile_text_includes_richer_voice_fields():
    text = service.profile_to_text({
        "reasoning_cadence": "先下判斷，再舉例反問",
        "unlike_author": ["空泛總結"],
        "verbatim_anchors": ["問題就在這裡"],
        "user_rules": ["不用破折號"],
    })
    assert "推演節奏" in text
    assert "不像作者" in text
    assert "逐字模仿錨點" in text
    # user_rules 不再攤進畫像——它由 build_polish_prompt 獨立成最高優先區塊
    assert "使用者固定規則" not in text


def test_effective_user_rules_prefers_column_and_falls_back_to_legacy_profile():
    assert service.effective_user_rules(["  規則A "], {"user_rules": ["舊規則"]}) == ["規則A"]
    assert service.effective_user_rules(None, {"user_rules": ["舊規則", " "]}) == ["舊規則"]
    assert service.effective_user_rules([], {"tone": "直接"}) == []
    assert service.effective_user_rules(None, None) == []


def test_user_rules_rendered_as_top_priority_block_in_prompts():
    from app.services.ai.writing_style_prompts import build_polish_prompt, build_voice_review_prompt

    polish = build_polish_prompt("畫像", "草稿", user_rules=["不用破折號", "結尾不硬下金句"])
    assert "使用者硬性規則" in polish
    assert "- 不用破折號" in polish
    assert "- 結尾不硬下金句" in polish
    review = build_voice_review_prompt("畫像", "舊文", "草稿", "候選", user_rules=["不用破折號"])
    assert "使用者硬性規則" in review

    # 沒有規則時不留空區塊標題
    assert "使用者硬性規則" not in build_polish_prompt("畫像", "草稿")


def test_content_protection_reports_specific_changes():
    original = """## 一個標題

這本《測試書》有 42% 的案例，詳見 https://example.com/a 與註腳 [1]。

- 第一項
- 第二項
"""
    broken = """### 一個標題

這本《另一本書》有 43% 的案例，詳見 https://example.com/b。

- 第一項
"""
    issues = service.validate_polished_draft(original, broken)
    joined = "\n".join(issues)
    assert "書名不一致" in joined
    assert "數字或百分比不一致" in joined
    assert "網址不一致" in joined
    assert "註腳不一致" in joined
    assert "標題層級不一致" in joined
    assert "清單數量不一致" in joined


def test_content_protection_tolerates_number_formatting_differences():
    original = "研究指出有 42% 的人如此，樣本共 1,200 人，機率 3.5 成。"
    reformatted = "研究指出有４２％的人如此，樣本共 1,200 人，機率 3.5 成。"
    issues = service.validate_polished_draft(original, reformatted + "補足最短長度用的尾巴文字。")
    assert not any("數字或百分比" in issue for issue in issues)

    spaced = original.replace("42%", "42 %")
    issues = service.validate_polished_draft(original, spaced + "補足最短長度用的尾巴文字。")
    assert not any("數字或百分比" in issue for issue in issues)

    # 真的改動數值仍要抓到
    issues = service.validate_polished_draft(original, original.replace("42%", "43%"))
    assert any("數字或百分比" in issue for issue in issues)


def test_apply_style_schema_defaults_to_strong():
    """UI 只提供強風格（2026-07-17 拍板），API 預設值必須跟著是 strong。"""
    assert ApplyStyleIn(style_id="style-1").mode == "strong"
    assert ApplyStyleIn(style_id="style-1", mode="faithful").mode == "faithful"
    assert WritingStyleUpdate(user_rules=["不用破折號"]).user_rules == ["不用破折號"]


def test_legacy_rules_migration_moves_rules_and_cleans_fake_profile():
    from app.api.v1.writing_styles import _migrate_legacy_rules
    from app.models.writing_style import WritingStyle

    # 舊 bug：只存規則、沒訓練的風格帶著 {"user_rules": [...]} 假畫像
    fake = WritingStyle(style_profile={"user_rules": ["不用破折號"]}, user_rules=None)
    _migrate_legacy_rules(fake)
    assert fake.user_rules == ["不用破折號"]
    assert fake.style_profile is None

    # 已訓練的舊資料：規則搬到欄位，畫像其餘內容保留
    trained = WritingStyle(style_profile={"tone": "直接", "user_rules": ["舊規"]}, user_rules=None)
    _migrate_legacy_rules(trained)
    assert trained.user_rules == ["舊規"]
    assert trained.style_profile == {"tone": "直接"}

    # 新欄位已有值時不被舊畫像覆蓋
    both = WritingStyle(style_profile={"tone": "直接", "user_rules": ["舊規"]}, user_rules=["新規"])
    _migrate_legacy_rules(both)
    assert both.user_rules == ["新規"]


@pytest.mark.asyncio
async def test_strong_mode_runs_rewrite_then_voice_review(monkeypatch):
    original = "這是一段足夠長的原始內容，用來確認強風格模式確實先改寫，再進行第二次聲音校對，而且不會遺失原稿資訊。" * 2
    rewritten = original + "改寫後的收尾句。"  # 有改寫、保護項目完好
    calls: list[str] = []

    async def fake_run(prompt, **kwargs):
        calls.append(prompt)
        return rewritten

    monkeypatch.setattr(service, "run_once", fake_run)
    result = await service.polish_draft(
        {"tone": "直接"}, original, sample_text="這是真實舊文。" * 1000, mode="strong"
    )

    assert result == rewritten
    assert len(calls) == 2
    assert "第一次改寫" in calls[1]
    assert "真實舊文節錄" in calls[0]


@pytest.mark.asyncio
async def test_strong_mode_falls_back_to_first_rewrite_when_review_breaks_protection(monkeypatch):
    original = "原稿有 42% 的資料，這段內容需要足夠長度，讓內容保護機制能正確判斷候選稿是否改動了受保護項目。" * 2
    rewritten = original + "改寫後的收尾句。"
    outputs = [rewritten, rewritten.replace("42%", "99%")]  # 第一次改寫 OK、聲音校對弄壞數字
    calls: list[str] = []

    async def fake_run(prompt, **kwargs):
        calls.append(prompt)
        return outputs.pop(0)

    monkeypatch.setattr(service, "run_once", fake_run)
    result = await service.polish_draft({"tone": "直接"}, original, mode="strong")

    # 退回第一次改寫，不燒第三次重試呼叫
    assert result == rewritten
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_validation_failure_retries_once_then_accepts(monkeypatch):
    original = "## 標題\n\n這份資料有 42% 的結果，而且這一段需要保留足夠長度，不能被模型任意截斷或改掉重要數字。" * 2
    rewritten = original + "改寫後的收尾句。"
    outputs = [original.replace("42%", "43%"), rewritten]
    calls: list[str] = []

    async def fake_run(prompt, **kwargs):
        calls.append(prompt)
        return outputs.pop(0)

    monkeypatch.setattr(service, "run_once", fake_run)
    result = await service.polish_draft({"tone": "直接"}, original)

    assert result == rewritten
    assert len(calls) == 2
    assert "上次輸出未通過內容保護" in calls[1]


@pytest.mark.asyncio
async def test_identical_output_counts_as_failure(monkeypatch):
    """模型原樣吐回＝沒改寫：不能當成功寫回（2026-07-16「沒變化」踩坑防線）。"""
    original = "這段內容夠長，用來確認模型把原文一字不動吐回來時，會觸發重試而不是被當成潤飾成功。" * 2
    calls: list[str] = []

    async def fake_run(prompt, **kwargs):
        calls.append(prompt)
        return original

    monkeypatch.setattr(service, "run_once", fake_run)
    result = await service.polish_draft({"tone": "直接"}, original)

    assert result is None
    assert len(calls) == 2
    assert "輸出與原文完全相同" in calls[1]


def test_content_protection_ignores_added_numbers():
    """單向保護：原文的數字不能丟，但改寫多出來的數字（三個→3 個）不罰。"""
    original = "研究指出有 42% 的人如此，其中三個案例特別明顯，內容長度需要足夠通過截短檢查。"
    rewritten = "研究指出有 42% 的人如此，其中 3 個案例特別明顯，內容長度需要足夠通過截短檢查。"
    assert not service.validate_polished_draft(original, rewritten)


def test_content_protection_tolerates_merged_repeat_mentions():
    """重複提及合併不判死：原文 50%×2、[1]×2，強風格重組後各只提一次是正常改寫。
    整個 token 消失（42% 不見）才要擋（2026-07-26 失敗率過高的修正）。"""
    original = (
        "上半年成長 50%，其中如註腳所述 [1] 有 42% 來自舊客，"
        "下半年一樣成長 50%，細節同樣見 [1]，內容長度需要足夠通過截短檢查。"
    )
    merged = (
        "兩個半年都各成長 50%，其中有 42% 來自舊客，細節見 [1]，"
        "內容長度需要足夠通過截短檢查，補足最短長度用的尾巴文字。"
    )
    assert not service.validate_polished_draft(original, merged)

    # 相異 token 整個消失仍要抓：42% 不見了
    dropped = (
        "兩個半年都各成長 50%，細節見 [1]，內容長度需要足夠通過截短檢查，"
        "補足最短長度用的尾巴文字，再多一點字數。"
    )
    issues = service.validate_polished_draft(original, dropped)
    assert any("42%" in issue for issue in issues)


@pytest.mark.asyncio
async def test_flawed_output_is_kept_with_warnings(monkeypatch):
    """成品永不丟棄（2026-07-26 使用者拍板）：兩次都沒過保護時，
    只要產出非空、非原樣，就套用問題最少的那份，並在 warnings 帶出具體風險。"""
    original = "原稿保留數字 42%，而且內容長度足夠讓保護機制判斷模型是否意外改動了重要資料。" * 3
    flawed = original.replace("42%", "99%")

    async def fake_run(prompt, **kwargs):
        return flawed

    monkeypatch.setattr(service, "run_once", fake_run)
    reasons: list[str] = []
    warnings: list[str] = []
    result = await service.polish_draft(
        {"tone": "直接"}, original, failure_reasons=reasons, warnings=warnings
    )
    assert result == flawed
    assert any("42%" in warning for warning in warnings)
    # failure_reasons 仍留過程紀錄供 log；成敗以回傳值與 warnings 為準
    assert any("42%" in reason for reason in reasons)


@pytest.mark.asyncio
async def test_truncated_output_is_kept_with_warning(monkeypatch):
    """異常截短也不丟棄：套用＋警告（改寫前原文有版本備份可還原）。"""
    original = "這段原文的長度刻意拉得很長，確保截短檢查會觸發，讓我們驗證截短成品仍會被保留並附上警告。" * 4
    truncated = "只剩這麼一小段的改寫結果，明顯短於原文一半，用來觸發截短警告的字數。"

    async def fake_run(prompt, **kwargs):
        return truncated

    monkeypatch.setattr(service, "run_once", fake_run)
    warnings: list[str] = []
    result = await service.polish_draft({"tone": "直接"}, original, warnings=warnings)
    assert result == truncated
    assert any("截短" in warning for warning in warnings)


@pytest.mark.asyncio
async def test_all_calls_failing_returns_none_with_reasons(monkeypatch):
    """真的一無所獲（呼叫全逾時）才回 None，reasons 說清楚是呼叫失敗。"""
    original = "這段內容夠長，用來確認兩次呼叫都逾時、完全沒有產出時，才會真的宣告失敗。" * 2

    async def fake_run(prompt, **kwargs):
        raise TimeoutError("Claude 呼叫超過 600s 未完成，放棄本次")

    monkeypatch.setattr(service, "run_once", fake_run)
    reasons: list[str] = []
    result = await service.polish_draft({"tone": "直接"}, original, failure_reasons=reasons)
    assert result is None
    assert any("模型呼叫失敗" in reason for reason in reasons)
    assert any("重試呼叫失敗" in reason for reason in reasons)


@pytest.mark.asyncio
async def test_call_failure_retries_without_misleading_feedback(monkeypatch):
    """第一次呼叫逾時（沒有候選稿）時：重試 prompt 不該帶「上次輸出未通過內容保護」
    的假回饋，failure_reasons 要說是模型呼叫失敗而不是內容保護。"""
    original = "這段內容夠長，用來確認第一次呼叫逾時之後，保護性重試會用乾淨的提示詞重新改寫。" * 2
    rewritten = original + "改寫後的收尾句。"
    calls: list[str] = []

    async def fake_run(prompt, **kwargs):
        calls.append(prompt)
        if len(calls) == 1:
            raise TimeoutError("Claude 呼叫超過 600s 未完成，放棄本次")
        return rewritten

    monkeypatch.setattr(service, "run_once", fake_run)
    reasons: list[str] = []
    result = await service.polish_draft(
        {"tone": "直接"}, original, failure_reasons=reasons
    )
    assert result == rewritten
    assert len(calls) == 2
    assert "上次輸出未通過內容保護" not in calls[1]
    # 重試成功後 reasons 仍留有第一次失敗的紀錄，供上層 log；成功與否以回傳值為準
    assert any("模型呼叫失敗" in reason for reason in reasons)


def test_extraction_prompt_uses_long_rhythm_anchors():
    """對齊 my voice：錨點是 20-80 字的節奏原句，語氣零件直接抄原文用字。"""
    from app.services.ai.writing_style_prompts import STYLE_EXTRACTION_PROMPT

    assert "每段 20-80 字" in STYLE_EXTRACTION_PROMPT
    assert "直接抄原文用字" in STYLE_EXTRACTION_PROMPT
    assert "分散取自樣本的不同位置" in STYLE_EXTRACTION_PROMPT


def test_anti_ai_rules_prefer_full_skill_file_with_fallback(tmp_path, monkeypatch):
    from app.services.ai import writing_style_prompts as prompts

    # 指到存在的檔案 → 用完整版
    full = tmp_path / "anti.md"
    full.write_text("# 完整版守則\n測試內容", encoding="utf-8")
    monkeypatch.setenv("DISTIL_ANTI_AI_PATH", str(full))
    assert "完整版守則" in prompts.anti_ai_voice_rules()

    # 指到不存在的路徑 → 退回內建縮減版
    monkeypatch.setenv("DISTIL_ANTI_AI_PATH", str(tmp_path / "missing.md"))
    assert prompts.anti_ai_voice_rules() == prompts.ANTI_AI_VOICE_RULES


def test_strong_mode_prompt_allows_restructure_and_arbitrates_conflicts():
    from app.services.ai.writing_style_prompts import build_polish_prompt, build_voice_review_prompt

    strong = build_polish_prompt("畫像", "草稿", mode="strong")
    assert "重新切分或合併" in strong
    assert "調整句子先後" in strong
    assert "思考推進方式" in strong
    # 衝突裁決：作者舊文證明的破折號等習慣，優先於通用反 AI 規則
    assert "以作者舊文證據與本人親訂規則優先" in strong

    review = build_voice_review_prompt("畫像", "舊文", "草稿", "候選")
    assert "不要只添加招牌詞" in review
    assert "段落切分若已貼近作者節奏就保留" in review


@pytest.mark.asyncio
async def test_identical_output_never_salvaged(monkeypatch):
    """原樣吐回不在「永不丟棄」範圍：套用了等於沒改寫，仍算失敗。"""
    original = "這段內容夠長，用來確認模型三次都把原文一字不動吐回來時，salvage 也不會撿它。" * 2

    async def fake_run(prompt, **kwargs):
        return original

    monkeypatch.setattr(service, "run_once", fake_run)
    reasons: list[str] = []
    result = await service.polish_draft({"tone": "直接"}, original, failure_reasons=reasons)
    assert result is None
    assert any("完全相同" in reason for reason in reasons)
