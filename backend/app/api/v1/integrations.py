"""
Integrations API: connect/disconnect services, trigger manual sync.

Endpoints:
  GET  /integrations              — list all integrations + status
  POST /integrations/{service}    — upsert token / enable service
  DELETE /integrations/{service}  — remove token (disconnect)
  POST /integrations/{service}/sync — trigger manual sync
"""
import logging
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.session import get_db
from app.models.integration import Integration

logger = logging.getLogger(__name__)
router = APIRouter()

SUPPORTED = {"readwise", "notion"}


class IntegrationOut(BaseModel):
    service: str
    enabled: bool
    connected: bool
    last_synced_at: str | None
    error_message: str | None


class ConnectRequest(BaseModel):
    token: str


# ─── List ─────────────────────────────────────────────────────────────────────

@router.get("", response_model=list[IntegrationOut])
async def list_integrations(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Integration))).scalars().all()
    by_service = {r.service: r for r in rows}
    return [
        IntegrationOut(
            service=svc,
            enabled=by_service[svc].enabled if svc in by_service else False,
            connected=bool(by_service[svc].token) if svc in by_service else False,
            last_synced_at=by_service[svc].last_synced_at if svc in by_service else None,
            error_message=by_service[svc].error_message if svc in by_service else None,
        )
        for svc in SUPPORTED
    ]


# ─── Connect ──────────────────────────────────────────────────────────────────

@router.post("/{service}")
async def connect_integration(service: str, body: ConnectRequest, db: AsyncSession = Depends(get_db)):
    if service not in SUPPORTED:
        raise HTTPException(status_code=404, detail=f"不支援的整合服務：{service}")

    token = body.token.strip()
    if not token:
        raise HTTPException(status_code=400, detail="token 不能為空")

    # Validate token before saving
    if service == "readwise":
        from app.services.integrations.readwise_client import verify_token
        valid = await verify_token(token)
        if not valid:
            raise HTTPException(status_code=401, detail="Readwise token 驗證失敗，請確認 token 是否正確")
    elif service == "notion":
        from app.services.integrations.notion_client import verify_token as notion_verify
        valid = await notion_verify(token)
        if not valid:
            raise HTTPException(status_code=401, detail="Notion token 驗證失敗，請確認 Integration token 是否正確")

    existing = (await db.execute(select(Integration).where(Integration.service == service))).scalar_one_or_none()
    now = datetime.utcnow().isoformat()
    if existing:
        existing.token = token
        existing.enabled = True
        existing.error_message = None
        existing.updated_at = now
    else:
        db.add(Integration(service=service, token=token, enabled=True, created_at=now, updated_at=now))

    await db.commit()
    return {"ok": True, "message": f"{service} 連接成功"}


# ─── Disconnect ────────────────────────────────────────────────────────────────

@router.delete("/{service}")
async def disconnect_integration(service: str, db: AsyncSession = Depends(get_db)):
    if service not in SUPPORTED:
        raise HTTPException(status_code=404, detail=f"不支援的整合服務：{service}")

    row = (await db.execute(select(Integration).where(Integration.service == service))).scalar_one_or_none()
    if row:
        row.token = None
        row.enabled = False
        row.updated_at = datetime.utcnow().isoformat()
        await db.commit()
    return {"ok": True}


# ─── Manual Sync ──────────────────────────────────────────────────────────────

@router.post("/{service}/sync")
async def trigger_sync(service: str, db: AsyncSession = Depends(get_db)):
    if service not in SUPPORTED:
        raise HTTPException(status_code=404, detail=f"不支援的整合服務：{service}")

    row = (await db.execute(select(Integration).where(Integration.service == service))).scalar_one_or_none()
    if not row or not row.token:
        raise HTTPException(status_code=400, detail=f"{service} 尚未連接，請先設定 token")

    if service == "readwise":
        from app.workers.tasks.sync_readwise import run_readwise_sync
        result = await run_readwise_sync(row)
        await db.commit()
        return result

    if service == "notion":
        from app.workers.tasks.sync_notion import run_notion_sync
        result = await run_notion_sync(row)
        await db.commit()
        return result
