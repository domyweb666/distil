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
                "Claude Code 模式請確認本機 claude CLI 已安裝並登入。"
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
