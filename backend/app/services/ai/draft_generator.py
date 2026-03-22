"""
Claude-powered article draft generation from a topic cluster.
"""
import json
import logging
import anthropic

from app.config import settings

logger = logging.getLogger(__name__)

DRAFT_GENERATION_PROMPT = """\
你是一位專業的繁體中文文章編輯。以下是多篇同主題的筆記原文，請幫我整理成一篇結構清晰、好讀的文章草稿（Markdown 格式）。

筆記素材：
{notes_text}

要求：
- 用繁體中文撰寫
- 寫一個精準概括主題的標題（# 標題）
- 按邏輯分成 3-6 個段落，每段用小標題（## 小標題）區隔
- 盡量保留筆記的原文內容和觀點，不要大幅改寫
- 在不同筆記段落之間，加上 1-2 句過渡句，讓讀者理解前後邏輯關係（例如「延伸這個觀點…」「從另一個角度來看…」「這與前面提到的…相呼應」）
- 做基礎潤飾：修正錯字、統一用詞、讓句子更通順，但保留原文風格
- 去除明顯重複的內容，保留最完整的版本
- 不要捏造筆記中沒有的事實或觀點

請直接輸出完整草稿："""


async def generate_draft(notes: list[dict]) -> dict | None:
    if not settings.anthropic_api_key:
        return None

    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    notes_text = "\n\n---\n\n".join(
        f"筆記 {i+1}:\n{n.get('raw_content') or n.get('processed_text') or n.get('summary', '')}"
        for i, n in enumerate(notes[:20])
    )

    # 生成完整草稿
    try:
        prompt = DRAFT_GENERATION_PROMPT.replace("{notes_text}", notes_text)
        draft_msg = await client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=8192,
            messages=[{"role": "user", "content": prompt}],
        )
        content = draft_msg.content[0].text.strip()

        # 從 Markdown 中提取標題
        lines = content.split("\n")
        title = None
        for line in lines:
            if line.startswith("# "):
                title = line.lstrip("# ").strip()
                break

        if not title:
            title = content[:30].replace("\n", " ").strip() + "…"

        logger.info(f"Draft generated: {title}")
        return {"title": title, "content": content}
    except Exception as exc:
        logger.error(f"Draft generation failed: {exc}")
        return None
