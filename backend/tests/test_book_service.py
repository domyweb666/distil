"""
Smoke test：書籍策展層的純邏輯（不碰 DB、不打真 LLM）。

守的重點：
  - parse_outline：正常目錄解析、幻覺編號丟棄不毀整份、結構壞掉回 None
  - articles_block / chapter_articles_block：骨架格式、去註腳、單篇截長、總預算
  - 章節 prompt 組裝：目錄/前後章/字數目標有帶到、反AI守則有嵌入
  - job 註冊表：同書擋並發、擠掉最舊

執行：backend 目錄下 `./.venv/Scripts/python.exe -X utf8 -m pytest tests/test_book_service.py -q`
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.v1 import books as books_api
from app.services.ai import book_service as svc
from app.services.ai.book_prompts import build_chapter_prompt


ID_MAP = {1: "d-aaa", 2: "d-bbb", 3: "d-ccc"}


def test_parse_outline_happy_path():
    data = {
        "titles": ["書名A", "書名B", "書名C", "多的丟掉"],
        "thesis": "主線",
        "reader": "行銷人",
        "chapters": [
            {"no": 1, "title": "第一章", "goal": "搞懂X", "articles": [1, 3], "gap": None},
            {"no": 2, "title": "第二章", "goal": "搞懂Y", "articles": [], "gap": "缺案例"},
        ],
        "unused": [{"article": 2, "why": "離題"}],
    }
    out = svc.parse_outline(data, ID_MAP)
    assert out is not None
    assert out["titles"] == ["書名A", "書名B", "書名C"]
    assert out["chapters"][0]["article_ids"] == ["d-aaa", "d-ccc"]
    assert out["chapters"][1]["article_ids"] == []
    assert out["chapters"][1]["gap"] == "缺案例"
    assert out["unused"] == [{"draft_id": "d-bbb", "why": "離題"}]


def test_parse_outline_drops_hallucinated_indexes():
    data = {
        "titles": ["書"],
        "thesis": "t", "reader": "r",
        "chapters": [{"no": 1, "title": "章", "goal": "g", "articles": [1, 99, "壞"], "gap": None}],
        "unused": [{"article": 88, "why": "不存在"}],
    }
    out = svc.parse_outline(data, ID_MAP)
    assert out["chapters"][0]["article_ids"] == ["d-aaa"]  # 99 與非數字被丟棄
    assert out["unused"] == []                              # 幻覺 unused 也丟棄


def test_parse_outline_rejects_broken_structures():
    assert svc.parse_outline(None, ID_MAP) is None
    assert svc.parse_outline({"chapters": []}, ID_MAP) is None
    assert svc.parse_outline({"chapters": [{"goal": "沒有章名"}]}, ID_MAP) is None


def test_articles_block_format():
    block = svc.articles_block([
        {"title": "文A", "lead": "開頭句", "headings": ["小標1", "小標2"]},
        {"title": "", "lead": "", "headings": []},
    ])
    assert "[1]《文A》" in block
    assert "小標1 / 小標2" in block
    assert "[2]《未命名》" in block
    assert "（無小標）" in block


def test_chapter_articles_block_strips_footnotes_and_caps():
    long_body = "字" * (svc.CHAPTER_ARTICLE_CHAR_CAP + 500)
    block = svc.chapter_articles_block([
        ("文A", "論點有註腳[1]，還有[^2]這種。"),
        ("文B", long_body),
    ])
    assert "[1]" not in block and "[^2]" not in block
    assert "論點有註腳，還有這種。" in block
    # 第二篇被截在單篇上限
    assert block.count("字") == svc.CHAPTER_ARTICLE_CHAR_CAP


def test_chapter_articles_block_total_budget():
    piece = "字" * svc.CHAPTER_ARTICLE_CHAR_CAP
    many = [(f"文{i}", piece) for i in range(10)]  # 10 × 6000 > 30000 總預算
    block = svc.chapter_articles_block(many)
    assert block.count("字") <= svc.CHAPTER_TOTAL_CHAR_BUDGET


class _Ch:
    def __init__(self, position, title, goal=None):
        self.position, self.title, self.goal = position, title, goal


def test_chapter_prompt_embeds_context():
    prompt = build_chapter_prompt(
        book_title="測試書", thesis="主線句", reader="讀者群",
        toc=svc.toc_text([_Ch(1, "開場"), _Ch(2, "本章"), _Ch(3, "收尾")]),
        chapter_no=2, chapter_title="本章", chapter_goal="搞懂Z",
        articles_text="### 素材《文A》\n內文",
        prev_title="開場", next_title="收尾",
        word_min=3000, word_max=5000,
    )
    assert "《測試書》" in prompt and "主線句" in prompt
    assert "第 1 章　開場" in prompt and "第 3 章　收尾" in prompt
    assert "上一章是「開場」" in prompt and "下一章是「收尾」" in prompt
    assert "3000-5000 字" in prompt
    assert "對仗" in prompt  # 反AI守則有嵌入（完整版或內建版都含這條）


def test_chapter_prompt_first_chapter_has_no_prev():
    prompt = build_chapter_prompt(
        book_title="b", thesis="", reader="", toc="第 1 章　唯一",
        chapter_no=1, chapter_title="唯一", chapter_goal="",
        articles_text="x", prev_title=None, next_title=None,
        word_min=1000, word_max=2000,
    )
    assert "上一章是" not in prompt and "下一章是" not in prompt


class _FullCh:
    def __init__(self, position, title, content="", kind="normal"):
        self.position, self.title, self.content, self.kind = position, title, content, kind


def test_write_all_order_skips_done_and_puts_synthesis_last():
    chapters = [
        _FullCh(1, "一", content="已寫好"),
        _FullCh(2, "統整", kind="synthesis"),
        _FullCh(3, "三"),
        _FullCh(4, "四"),
    ]
    order = svc.write_all_order(chapters)
    assert [c.title for c in order] == ["三", "四", "統整"]  # 已寫好的跳過、統整壓最後


def test_write_all_order_empty_when_all_done():
    chapters = [_FullCh(1, "一", content="x"), _FullCh(2, "統整", content="y", kind="synthesis")]
    assert svc.write_all_order(chapters) == []


def test_synthesis_chapters_block_uses_skeletons():
    chapters = [
        _FullCh(1, "第一章", content="開頭段落在這。\n\n## 小標A\n內文\n\n## 小標B\n內文"),
        _FullCh(2, "第二章", content="另一章開頭。\n\n## 小標C\n內文"),
    ]
    block = svc.synthesis_chapters_block(chapters)
    assert "第 1 章《第一章》" in block and "小標A / 小標B" in block
    assert "第 2 章《第二章》" in block
    assert "內文" not in block  # 只餵骨架，不貼血肉


def test_synthesis_prompt_embeds_context():
    from app.services.ai.book_prompts import build_synthesis_prompt

    prompt = build_synthesis_prompt(
        book_title="測試書", thesis="主線句", reader="讀者群",
        chapters_text="第 1 章《開場》…", word_min=3000, word_max=5000,
    )
    assert "《測試書》" in prompt and "主線句" in prompt
    assert "3000-5000 字" in prompt
    assert "對仗" in prompt  # 反AI守則有嵌入


def test_book_architect_model_follows_draft_model_when_unset(monkeypatch):
    """沒設 book_architect_model 時要跟隨 draft_model，不能默默變成別顆。"""
    import app.config as config_mod

    def fake_get_setting(key, default=""):
        if key == "book_architect_model":
            return ""
        if key == "draft_model":
            return "sonnet"
        return default

    monkeypatch.setattr(config_mod, "get_setting", fake_get_setting)
    assert config_mod.settings.book_architect_model == config_mod.settings.draft_model


def test_book_architect_model_override(monkeypatch):
    """設了 opus 就只有架構師用 opus；legacy ID 要回退到 draft_model。"""
    import app.config as config_mod

    values = {"book_architect_model": "opus", "draft_model": "sonnet"}

    def fake_get_setting(key, default=""):
        return values.get(key, default)

    monkeypatch.setattr(config_mod, "get_setting", fake_get_setting)
    assert config_mod.settings.book_architect_model == "opus"

    values["book_architect_model"] = "claude-3-5-haiku-20241022"  # 已下架的 legacy ID
    assert config_mod.settings.book_architect_model == config_mod.settings.draft_model


def test_book_job_registry_blocks_concurrent_same_book():
    books_api._BOOK_JOBS.clear()
    job_id = books_api._create_book_job("chapter", "book-a", "ch-1")
    assert books_api._book_job_running_for("book-a")
    assert not books_api._book_job_running_for("book-b")
    books_api._BOOK_JOBS[job_id]["status"] = "done"
    assert not books_api._book_job_running_for("book-a")
    books_api._BOOK_JOBS.clear()


def test_book_job_registry_evicts_oldest():
    books_api._BOOK_JOBS.clear()
    ids = [books_api._create_book_job("outline", f"b-{i}") for i in range(books_api._MAX_BOOK_JOBS + 5)]
    assert len(books_api._BOOK_JOBS) == books_api._MAX_BOOK_JOBS
    assert ids[0] not in books_api._BOOK_JOBS
    assert ids[-1] in books_api._BOOK_JOBS
    books_api._BOOK_JOBS.clear()
