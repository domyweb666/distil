"""
Dev launcher — equivalent to `uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload`,
but patches uvicorn's loop factory before the loop is created.

Why this script exists
----------------------
On Windows, `claude_agent_sdk` spawns `claude.exe` via `anyio.open_process` →
`asyncio.create_subprocess_exec`, which only works on `ProactorEventLoop`.

uvicorn's `--reload` (or `--workers > 1`) flips `Config.use_subprocess` to True,
and `uvicorn/loops/asyncio.py:asyncio_loop_factory` then returns `SelectorEventLoop`,
breaking subprocess spawn with `NotImplementedError`.

Patching in `app/main.py` is too late — `Server.run()` calls `config.get_loop_factory()`
*before* importing the ASGI app. So the patch must happen in the launcher process,
before `uvicorn.run(...)` is called.

Usage:
    .venv\\Scripts\\python.exe -X utf8 run_dev.py
"""
from __future__ import annotations

import asyncio
import sys


def _force_proactor_loop_factory() -> None:
    """Force uvicorn to use ProactorEventLoop on Windows even when use_subprocess=True."""
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    import uvicorn.loops.asyncio as _u_asyncio
    _u_asyncio.asyncio_loop_factory = (
        lambda use_subprocess=False: asyncio.ProactorEventLoop
    )


if sys.platform == "win32":
    _force_proactor_loop_factory()


import uvicorn  # noqa: E402 — must come after the patch


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=8000,
        reload=True,
    )
