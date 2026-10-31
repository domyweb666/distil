"""
AI Chat endpoint — accepts a user question, retrieves relevant notes via RAG,
and streams a Claude response via Claude Agent SDK.
"""
import json
import logging

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings, ai_backend_available
from app.db.session import get_db
from app.services.ai.chat_rag import retrieve_context
from app.services.ai.claude_code_client import run_stream
from app.services.ai.llm_prompts import CHAT_SYSTEM_PROMPT, CHAT_NO_CONTEXT_PROMPT

logger = logging.getLogger(__name__)
router = APIRouter()


class ChatRequest(BaseModel):
    message: str
    history: list[dict] | None = None  # [{"role": "user"|"assistant", "content": "..."}]


@router.post("/ask")
async def chat_ask(body: ChatRequest, db: AsyncSession = Depends(get_db)):
    """
    Send a question to the AI assistant. Returns a streaming SSE response.
    The AI will search through notes and answer based on what it finds.
    """
    if not ai_backend_available():
        return StreamingResponse(
            _error_stream(
                "AI 引擎尚未就緒：自訂 API 模式請到設定頁填好模型與金鑰；"
                "CLI 模式請確認對應的 claude 或 codex 指令已安裝並登入。"
            ),
            media_type="text/event-stream",
        )

    # Retrieve relevant notes
    context_text, referenced_notes = await retrieve_context(db, body.message)

    # Build system prompt
    if context_text:
        system_prompt = CHAT_SYSTEM_PROMPT.replace("{context}", context_text)
    else:
        system_prompt = CHAT_NO_CONTEXT_PROMPT

    # Keep last 10 messages of history for context
    history = body.history[-10:] if body.history else None

    async def generate():
        try:
            async for chunk in run_stream(
                body.message,
                system=system_prompt,
                model=settings.chat_model,
                tier="mid",
                history=history,
            ):
                yield f"data: {json.dumps({'type': 'delta', 'content': chunk}, ensure_ascii=False)}\n\n"

            # Send completion event with referenced notes
            yield f"data: {json.dumps({'type': 'done', 'referenced_notes': referenced_notes}, ensure_ascii=False)}\n\n"

        except Exception as exc:
            logger.error("Chat streaming error: %s", exc)
            yield f"data: {json.dumps({'type': 'error', 'content': f'AI 回應時發生錯誤：{str(exc)}'}, ensure_ascii=False)}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


async def _error_stream(msg: str):
    yield f"data: {json.dumps({'type': 'error', 'content': msg}, ensure_ascii=False)}\n\n"


# ── 對話歷史（存 SQLite，取代 localStorage）────────────────────────────────────
#
# 前端整段讀寫：進頁 GET 全部、每次對話變動 PUT 該段、刪除 DELETE。
# 不做分頁：一人自用，上限 80 段（跟舊 localStorage 版一致）。

import re
from datetime import datetime

from fastapi import HTTPException, Response
from sqlalchemy import delete, select

from app.models.chat_conversation import ChatConversation

CONVERSATION_LIMIT = 80
MESSAGES_PER_CONVERSATION_LIMIT = 400
TITLE_MAX = 200
_CONV_ID_RE = re.compile(r"^[0-9a-fA-F-]{8,36}$")


class ConversationIn(BaseModel):
    title: str = "新對話"
    messages: list[dict] = []
    updated_at: str | None = None  # ISO 字串；前端給，跟它的 updatedAt 一致


class ConversationOut(BaseModel):
    id: str
    title: str
    messages: list[dict]
    updated_at: str


def clean_messages(raw: list) -> list[dict]:
    """只留對話需要的欄位，串流中的暫態（streaming）不落地；壞的丟掉、超長截尾。"""
    out: list[dict] = []
    for m in raw if isinstance(raw, list) else []:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        content = m.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str):
            continue
        item: dict = {"role": role, "content": content}
        refs = m.get("referencedNotes")
        if isinstance(refs, list) and refs:
            item["referencedNotes"] = [
                {"id": str(r.get("id", "")), "title": r.get("title")}
                for r in refs if isinstance(r, dict) and r.get("id")
            ]
        if m.get("error"):
            item["error"] = True
        out.append(item)
    return out[-MESSAGES_PER_CONVERSATION_LIMIT:]


def _check_conv_id(conv_id: str) -> str:
    if not _CONV_ID_RE.match(conv_id):
        raise HTTPException(status_code=400, detail="對話 id 格式不對")
    return conv_id


def _to_out(row: ChatConversation) -> ConversationOut:
    return ConversationOut(id=row.id, title=row.title, messages=row.messages, updated_at=row.updated_at)


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(ChatConversation).order_by(ChatConversation.updated_at.desc()).limit(CONVERSATION_LIMIT)
    )
    return [_to_out(r) for r in result.scalars().all()]


@router.put("/conversations/{conv_id}", response_model=ConversationOut)
async def upsert_conversation(conv_id: str, body: ConversationIn, db: AsyncSession = Depends(get_db)):
    conv_id = _check_conv_id(conv_id)
    messages = clean_messages(body.messages)
    if not messages:
        # 空殼對話（進頁自動建立但一句都沒問）不落地；已存在的視同刪除
        await db.execute(delete(ChatConversation).where(ChatConversation.id == conv_id))
        await db.commit()
        return Response(status_code=204)
    title = (body.title or "").strip()[:TITLE_MAX] or messages[0]["content"][:30] or "對話"
    updated_at = body.updated_at or datetime.utcnow().isoformat()

    row = await db.get(ChatConversation, conv_id)
    if row is None:
        row = ChatConversation(id=conv_id, title=title, updated_at=updated_at)
        row.messages = messages
        db.add(row)
    else:
        row.title = title
        row.messages = messages
        row.updated_at = updated_at
    await db.commit()

    # 超過上限就把最舊的清掉，跟舊版 localStorage 的 slice(0, 80) 一樣
    overflow = await db.execute(
        select(ChatConversation.id).order_by(ChatConversation.updated_at.desc()).offset(CONVERSATION_LIMIT)
    )
    stale_ids = [r[0] for r in overflow.all()]
    if stale_ids:
        await db.execute(delete(ChatConversation).where(ChatConversation.id.in_(stale_ids)))
        await db.commit()
    return _to_out(row)


@router.delete("/conversations/{conv_id}", status_code=204)
async def delete_conversation(conv_id: str, db: AsyncSession = Depends(get_db)):
    conv_id = _check_conv_id(conv_id)
    await db.execute(delete(ChatConversation).where(ChatConversation.id == conv_id))
    await db.commit()
