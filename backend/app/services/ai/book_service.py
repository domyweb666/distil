"""書籍策展層的純邏輯：骨架列表組裝、架構師目錄解析、章節素材組裝。

不碰 DB、不呼叫 LLM——LLM 呼叫與落庫在 api/v1/books.py 的背景 job。
"""

import logging
import re

logger = logging.getLogger(__name__)

# 單篇素材餵給章節寫手的字數上限與全章總預算（防 token 暴衝；
# 子題文章多在 2000-4000 字，正常情況不會觸頂）
CHAPTER_ARTICLE_CHAR_CAP = 6000
CHAPTER_TOTAL_CHAR_BUDGET = 30000

_FOOTNOTE_RE = re.compile(r"\[(?:\^)?\d+\]")


def articles_block(skeletons: list[dict]) -> str:
    """架構師輸入：PoC 驗證過的骨架格式。skeletons 依序即編號 1..n。"""
    parts = []
    for i, sk in enumerate(skeletons, 1):
        headings = " / ".join(h for h in sk.get("headings", []) if h) or "（無小標）"
        lead = (sk.get("lead") or "")[:160]
        parts.append(f"[{i}]《{sk.get('title') or '未命名'}》\n小標：{headings}\n開頭：{lead}")
    return "\n\n".join(parts)


def parse_outline(data: dict, id_by_index: dict[int, str]) -> dict | None:
    """驗證架構師回傳的目錄 JSON，把文章編號解回 draft id。

    回傳 {"titles","thesis","reader","chapters":[{title,goal,article_ids,gap}],"unused"}；
    結構壞掉回 None（呼叫端重試或報錯）。編號超出範圍的引用丟棄並記 log，
    不讓一個幻覺編號毀掉整份目錄。
    """
    if not isinstance(data, dict):
        return None
    chapters_in = data.get("chapters")
    if not isinstance(chapters_in, list) or not chapters_in:
        return None

    chapters: list[dict] = []
    for ch in chapters_in:
        if not isinstance(ch, dict):
            continue
        title = str(ch.get("title") or "").strip()
        if not title:
            continue
        article_ids: list[str] = []
        for n in (ch.get("articles") or []):
            try:
                idx = int(n)
            except (TypeError, ValueError):
                continue
            if idx in id_by_index:
                article_ids.append(id_by_index[idx])
            else:
                logger.warning("目錄引用了不存在的文章編號 %s（章「%s」），已略過", n, title)
        gap = ch.get("gap")
        chapters.append({
            "title": title,
            "goal": str(ch.get("goal") or "").strip(),
            "article_ids": article_ids,
            "gap": str(gap).strip() if gap else None,
        })
    if not chapters:
        return None

    unused: list[dict] = []
    for u in (data.get("unused") or []):
        if not isinstance(u, dict):
            continue
        try:
            idx = int(u.get("article"))
        except (TypeError, ValueError):
            continue
        if idx in id_by_index:
            unused.append({"draft_id": id_by_index[idx], "why": str(u.get("why") or "").strip()})

    titles = [str(t).strip() for t in (data.get("titles") or []) if str(t).strip()]
    return {
        "titles": titles[:3],
        "thesis": str(data.get("thesis") or "").strip(),
        "reader": str(data.get("reader") or "").strip(),
        "chapters": chapters,
        "unused": unused,
    }


def toc_text(chapter_rows: list) -> str:
    """全書目錄攤平成章節寫手 prompt 可讀文字。rows 需有 position/title/goal。"""
    lines = []
    for ch in chapter_rows:
        goal = f" — {ch.goal}" if getattr(ch, "goal", None) else ""
        lines.append(f"第 {ch.position} 章　{ch.title or '未命名'}{goal}")
    return "\n".join(lines)


def synthesis_chapters_block(chapters: list) -> str:
    """統整章輸入：其他章的骨架（標題＋開頭＋小標）。rows 需有 position/title/content。

    只餵骨架不餵全文——與領域綜述同一招：素材已是寫好的章，統整寫「串」不重貼血肉。"""
    from app.workers.tasks.domain_synthesis import extract_skeleton

    parts = []
    for ch in chapters:
        sk = extract_skeleton(ch.title, ch.content)
        headings = " / ".join(sk["headings"]) or "（無小標）"
        parts.append(
            f"第 {ch.position} 章《{sk['title']}》\n小標：{headings}\n開頭：{sk['lead'][:200]}"
        )
    return "\n\n".join(parts)


def write_all_order(chapters: list) -> list:
    """一鍵全生成的處理順序：只留沒內容的章；一般章按 position 先寫，
    統整章永遠排最後（它吃其他章的內容，先寫會空手）。"""
    pending = [c for c in chapters if not (c.content or "").strip()]
    normal = sorted((c for c in pending if getattr(c, "kind", "normal") != "synthesis"),
                    key=lambda c: c.position)
    synthesis = sorted((c for c in pending if getattr(c, "kind", "normal") == "synthesis"),
                       key=lambda c: c.position)
    return normal + synthesis


def chapter_articles_block(articles: list[tuple[str, str]]) -> str:
    """章節寫手輸入：[(title, body)] → 去註腳、截長、控總預算的素材區塊。"""
    parts = []
    spent = 0
    for title, body in articles:
        body = _FOOTNOTE_RE.sub("", body or "").strip()
        body = body[:CHAPTER_ARTICLE_CHAR_CAP]
        if spent + len(body) > CHAPTER_TOTAL_CHAR_BUDGET:
            body = body[: max(0, CHAPTER_TOTAL_CHAR_BUDGET - spent)]
        if not body:
            logger.warning("章節素材《%s》因總預算耗盡被截空", title)
            continue
        spent += len(body)
        parts.append(f"### 素材《{title or '未命名'}》\n{body}")
    return "\n\n---\n\n".join(parts)
