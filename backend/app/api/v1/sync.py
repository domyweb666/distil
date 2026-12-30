"""同步資料夾的設定與操作。邏輯在 services/library_sync.py。"""
import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.services import cloud_folders, library_sync

router = APIRouter()


class EnableIn(BaseModel):
    folder: str


class ResolveIn(BaseModel):
    action: Literal["load", "keep_local"]
    remote_id: str


@router.get("")
async def get_status():
    return library_sync.status()


@router.get("/providers")
async def providers():
    return await asyncio.to_thread(cloud_folders.detect)


@router.post("/pick-folder")
async def pick_folder():
    try:
        return {"path": await asyncio.to_thread(cloud_folders.pick_folder)}
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"開不了選資料夾的視窗：{exc}")


@router.post("/enable")
async def enable(body: EnableIn):
    try:
        return await library_sync.enable(body.folder)
    except library_sync.SyncError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/disable")
async def disable():
    return await library_sync.disable()


@router.post("/now")
async def now():
    """立即同步。桌面版關閉視窗時也打這支，等它回來才結束後端。"""
    return await library_sync.sync_now()


@router.post("/resolve")
async def resolve(body: ResolveIn):
    try:
        return await library_sync.resolve(body.action, body.remote_id)
    except library_sync.SyncError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/dismiss")
async def dismiss():
    return await library_sync.dismiss()
