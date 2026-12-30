import asyncio
import logging
import sys
import io

# Windows: claude_agent_sdk 需要 ProactorEventLoop 才能 spawn claude.exe 子進程，
# 但 uvicorn --reload 模式會強制 SelectorEventLoop（不支援 subprocess_exec）。
# 真正的修法在 backend/run_dev.py — 啟動 uvicorn 之前就 patch loop factory。
# 這裡只設 policy 作為 defense-in-depth（直接 import 此模組做測試時也能用）。
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    # Force UTF-8 on stdout/stderr so emoji in Claude responses don't crash the logging handler.
    # Equivalent to starting Python with -X utf8 but applies even without that flag.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import re
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from app.config import settings
from app.db.session import init_db
from app.api.v1 import notes, uploads, drafts, notifications, search, settings as settings_router, import_notes, export, tags, capture, chat, clusters, superclusters, integrations, writing_styles, system, leiden, topic_writing, backup, books, embedding, support, sync

# 讓 app 所有模組的 log 都能顯示在 uvicorn 的 console
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
    stream=sys.stdout,
    force=True,
)
# 降低第三方套件的噪音
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("openai").setLevel(logging.WARNING)
logging.getLogger("anthropic").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    # 語意引擎以筆記庫現有向量為準；要在 worker 起跑前定案，免得寫進不同維度的向量
    from app.services.ai import embedding_switch
    await embedding_switch.sync_provider_with_library()
    # 同步資料夾：worker 起跑前先看另一台有沒有新版
    from app.services import library_sync
    await library_sync.start()
    # 啟動背景佇列：重置卡住的筆記並開始處理 pending 佇列
    from app.workers.queue_manager import start as start_queue
    await start_queue()
    # trigram 側表對齊 notes：背景跑，不擋啟動；跑完前關鍵字查詢走舊的逐列計算
    from app.services.note_trigram_index import start_background_sync
    start_background_sync()
    await embedding_switch.resume_pending()
    yield


app = FastAPI(title="筍記 (Distil)", version="2.0.0", lifespan=lifespan)

# 本機前端（任意埠）與 Chrome 擴充功能的合法來源。CORS 與 drive-by 防護共用此規則。
_ALLOWED_ORIGIN_RE = re.compile(
    r"^(http://(localhost|127\.0\.0\.1):\d+|chrome-extension://[a-z]{32})$"
)


@app.middleware("http")
async def _block_cross_site_writes(request: Request, call_next):
    """擋跨站 drive-by：改狀態的請求（POST/PUT/PATCH/DELETE）若帶了非白名單的 Origin
    就 403。CORS 只擋「讀回應」不擋副作用，無 body 的 no-cors POST 會直接抵達 handler，
    使用者瀏覽到惡意頁時就能觸發生成/重建燒光額度、灌垃圾筆記、驅動 SSRF（2026-07-11）。
    無 Origin（curl / 伺服器對伺服器 / 直接輸入網址）不受影響——drive-by 一定帶 Origin。"""
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        origin = request.headers.get("origin")
        if origin and not _ALLOWED_ORIGIN_RE.match(origin):
            return JSONResponse(
                status_code=403,
                content={"detail": "跨站請求被拒（Origin 不在允許清單）"},
            )
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    # Next.js 在 3000 被占用時會改用 3001、3002…；開發階段允許本機任意埠
    # 同時允許 Chrome 擴充功能（extension ID = 32 個小寫字母）
    allow_origin_regex=_ALLOWED_ORIGIN_RE.pattern,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(notes.router,                  prefix="/api/v1/notes",         tags=["notes"])
app.include_router(uploads.router,                prefix="/api/v1/uploads",        tags=["uploads"])
app.include_router(drafts.router,                 prefix="/api/v1/drafts",         tags=["drafts"])
app.include_router(notifications.router,          prefix="/api/v1/notifications",  tags=["notifications"])
app.include_router(search.router,                 prefix="/api/v1/search",         tags=["search"])
app.include_router(settings_router.router,        prefix="/api/v1/settings",       tags=["settings"])
app.include_router(import_notes.router,           prefix="/api/v1/import",         tags=["import"])
app.include_router(export.router,                 prefix="/api/v1/drafts",         tags=["export"])
app.include_router(tags.router,                   prefix="/api/v1/tags",           tags=["tags"])
app.include_router(capture.router,                prefix="/api/v1/capture",        tags=["capture"])
app.include_router(chat.router,                   prefix="/api/v1/chat",           tags=["chat"])
app.include_router(clusters.router,               prefix="/api/v1/clusters",       tags=["clusters"])
app.include_router(superclusters.router,          prefix="/api/v1/superclusters",  tags=["superclusters"])
app.include_router(integrations.router,           prefix="/api/v1/integrations",   tags=["integrations"])
app.include_router(writing_styles.router,         prefix="/api/v1/writing-styles", tags=["writing-styles"])
app.include_router(system.router,                 prefix="/api/v1/system",         tags=["system"])
app.include_router(leiden.router,                 prefix="/api/v1/leiden",         tags=["leiden"])
app.include_router(topic_writing.router,          prefix="/api/v1/topic-writing",  tags=["topic-writing"])
app.include_router(backup.router,                 prefix="/api/v1/backup",         tags=["backup"])
app.include_router(embedding.router,              prefix="/api/v1/embedding",      tags=["embedding"])
app.include_router(books.router,                  prefix="/api/v1/books",          tags=["books"])
app.include_router(support.router,                prefix="/api/v1/support",        tags=["support"])
app.include_router(sync.router,                   prefix="/api/v1/sync",           tags=["sync"])


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "configured": settings.is_configured(),
    }


# 桌面版：把 Next.js 靜態匯出掛在根路徑（同源，前端零 CORS 問題）。
# mount 是 fallback，永遠排在上面的 /api、/health 之後才會被比對到。
import os as _os  # noqa: E402
_static_dir = _os.environ.get("AINOTE_STATIC_DIR")
if _static_dir and _os.path.isdir(_static_dir):
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=_static_dir, html=True), name="frontend")
