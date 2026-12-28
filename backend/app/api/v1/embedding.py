"""語意引擎：查狀態、下載本機模型、切換 OpenAI／本機。"""
import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import settings
from app.services.ai import embedding_switch, local_embedder

router = APIRouter()


class SwitchBody(BaseModel):
    target: Literal["openai", "local"]


async def _status() -> dict:
    reason = await asyncio.to_thread(local_embedder.unsupported_reason)
    return {
        "provider": settings.embedding_provider,
        "openai_key_set": bool(settings.openai_api_key),
        "library_vectors": await embedding_switch.library_vector_count(),
        "local": {
            "model": local_embedder.MODEL_LABEL,
            "supported": reason is None,
            "unsupported_reason": reason,
            "installed": local_embedder.is_installed(),
            "download": local_embedder.download_status(),
        },
        "switch": embedding_switch.status(),
    }


@router.get("")
async def get_embedding():
    return await _status()


@router.post("/download")
async def download_model():
    reason = await asyncio.to_thread(local_embedder.unsupported_reason)
    if reason:
        raise HTTPException(status_code=400, detail=reason)
    local_embedder.start_download()
    return await _status()


@router.post("/download/cancel")
async def cancel_download():
    await local_embedder.cancel_download()
    return await _status()


@router.post("/switch")
async def switch_engine(body: SwitchBody):
    try:
        await embedding_switch.start(body.target)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return await _status()


@router.post("/switch/cancel")
async def cancel_switch():
    try:
        await embedding_switch.cancel()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return await _status()
