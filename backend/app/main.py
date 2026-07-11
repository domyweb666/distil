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

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from app.config import settings
from app.db.session import init_db
from app.api.v1 import notes, uploads, drafts, notifications, search, settings as settings_router, import_notes, export, tags, capture, chat, clusters, superclusters, integrations, writing_styles, system, leiden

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
    # 啟動背景佇列：重置卡住的筆記並開始處理 pending 佇列
    from app.workers.queue_manager import start as start_queue
    await start_queue()
    yield


app = FastAPI(title="Distil", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    # Next.js 在 3000 被占用時會改用 3001、3002…；開發階段允許本機任意埠
    # 同時允許 Chrome 擴充功能（extension ID = 32 個小寫字母）
    allow_origin_regex=r"^(http://(localhost|127\.0\.0\.1):\d+|chrome-extension://[a-z]{32})$",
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


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "configured": settings.is_configured(),
    }
