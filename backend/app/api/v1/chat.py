"""
AI Chat endpoint — accepts a user question, retrieves relevant notes via RAG,
and streams a Claude response.
"""
import json
import logging

import anthropic
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.session import get_db, AsyncSessionLocal
from app.services.ai.chat_rag import retrieve_context
from app.services.ai.llm_prompts import CHAT_SYSTEM_PROMPT, CHAT_NO_CONTEXT_PROMPT

logger = logging.getLogger(__name__)
router = APIRouter()


class ChatRequest(BaseModel):
    message: str
    history: list[dict] | None = None  # [{"role": "user"|"assistant", "content": "..."}]


@router.post("/ask")
async def chat_ask(body: ChatRequest, db: AsyncSession = Depends(get_db)):
    """
    Send a question to the AI assistant. Returns a streaming response.
    The AI will search through notes and answer based on what it finds.
    """
    if not settings.anthropic_api_key:
        return StreamingResponse(
            _error_stream("尚未設定 Anthropic API key，請在設定頁面填入。"),
            media_type="text/event-stream",
        )

    # Retrieve relevant notes
    context_text, referenced_notes = await retrieve_context(db, body.message)

    # Build system prompt
    if context_text:
        system_prompt = CHAT_SYSTEM_PROMPT.replace("{context}", context_text)
    else:
        system_prompt = CHAT_NO_CONTEXT_PROMPT

    # Build conversation messages (include recent history for context)
    messages = []
    if body.history:
        # Include last 10 messages for context
        for msg in body.history[-10:]:
            if msg.get("role") in ("user", "assistant") and msg.get("content"):
                messages.append({"role": msg["role"], "content": msg["content"]})
    messages.append({"role": "user", "content": body.message})

    async def generate():
        try:
            client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
            async with client.messages.stream(
                model=settings.chat_model,
                max_tokens=4096,
                system=system_prompt,
                messages=messages,
            ) as stream:
                async for text in stream.text_stream:
                    yield f"data: {json.dumps({'type': 'delta', 'content': text}, ensure_ascii=False)}\n\n"

            # Send completion event with referenced notes
            yield f"data: {json.dumps({'type': 'done', 'referenced_notes': referenced_notes}, ensure_ascii=False)}\n\n"

        except anthropic.AuthenticationError:
            yield f"data: {json.dumps({'type': 'error', 'content': 'Anthropic API key 無效，請在設定頁面更新。'}, ensure_ascii=False)}\n\n"
        except Exception as exc:
            logger.error("Chat streaming error: %s", exc)
            yield f"data: {json.dumps({'type': 'error', 'content': f'AI 回應時發生錯誤：{str(exc)}'}, ensure_ascii=False)}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


async def _error_stream(msg: str):
    yield f"data: {json.dumps({'type': 'error', 'content': msg}, ensure_ascii=False)}\n\n"
