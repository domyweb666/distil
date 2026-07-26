"""書籍策展層 API：領域 → 架構師目錄 → 使用者調整 → 逐章生成。

架構師與章節生成都是背景 job（入列即回 + SSE 通知 + 輪詢兜底），
比照風格潤飾的模式；註冊表純記憶體、重啟歸零，DB status 只當 UI 顯示。
"""

import asyncio
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.session import get_db
from app.models.book import Book, BookChapter
from app.models.draft import Draft
from app.schemas.book import (
    BookCreateIn, BookListItem, BookOut, BookUpdateIn,
    ChapterAddIn, ChapterOut, ChapterReorderIn, ChapterUpdateIn, DomainOption,
)
from app.config import settings

logger = logging.getLogger(__name__)
router = APIRouter()


def _now() -> str:
    return datetime.utcnow().isoformat()


# ── 背景 job 註冊表 ──────────────────────────────────────

_BOOK_JOBS: dict[str, dict] = {}
_MAX_BOOK_JOBS = 50


def _create_book_job(kind: str, book_id: str, chapter_id: str | None = None) -> str:
    import uuid

    job_id = uuid.uuid4().hex
    _BOOK_JOBS[job_id] = {
        "status": "running",
        "kind": kind,  # outline | chapter
        "book_id": book_id,
        "chapter_id": chapter_id,
        "error": None,
        "created_at": _now(),
    }
    while len(_BOOK_JOBS) > _MAX_BOOK_JOBS:
        _BOOK_JOBS.pop(next(iter(_BOOK_JOBS)))
    return job_id


def _book_job_running_for(book_id: str) -> bool:
    return any(
        j["book_id"] == book_id and j["status"] == "running"
        for j in _BOOK_JOBS.values()
    )


@router.get("/jobs/{job_id}")
async def book_job_status(job_id: str):
    job = _BOOK_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到這個任務（後端可能已重啟）")
    return dict(job)


# ── 領域候選 ─────────────────────────────────────────────

@router.get("/domains", response_model=list[DomainOption])
async def list_domains(db: AsyncSession = Depends(get_db)):
    """可編書的領域：已命名、且有足夠子題文章的 Leiden 領域。

    已編過書的領域照樣列出（筆記變多後想再編一本是合法需求），但帶上
    book_count / book_title 讓前端標記＋確認，防止誤按重複開書。"""
    from app.workers.tasks.domain_synthesis import _domain_names, _leiden_articles_by_domain

    names = await _domain_names(db)
    by_domain = await _leiden_articles_by_domain(db, with_content=False)

    booked: dict[int, dict] = {}
    rows = (await db.execute(
        select(Book.domain_idx, Book.title)
        .where(Book.domain_idx.isnot(None))
        .order_by(Book.created_at)
    )).all()
    for idx, title in rows:
        entry = booked.setdefault(int(idx), {"count": 0, "title": None})
        entry["count"] += 1
        entry["title"] = title  # 依 created_at 升冪走訪，最後留下的就是最新一本

    out = []
    for idx, arts in sorted(by_domain.items(), key=lambda kv: -len(kv[1])):
        name = names.get(idx) or ""
        if not name or len(arts) < settings.book_min_articles:
            continue
        b = booked.get(idx, {})
        out.append(DomainOption(
            domain_idx=idx, name=name, article_count=len(arts),
            book_count=b.get("count", 0), book_title=b.get("title"),
        ))
    # 沒編過的排前面（最常見的動作是編新領域），已編過的沉底
    out.sort(key=lambda d: (d.book_count > 0, -d.article_count))
    return out


# ── 目錄生成（架構師 pass）────────────────────────────────

async def _run_outline_job(job_id: str, book_id: str, domain_idx: int) -> None:
    from app.db.session import AsyncSessionLocal
    from app.services.ai.claude_code_client import ClaudeUsageLimitError, run_once
    from app.services.ai.json_extract import extract_json
    from app.services.ai.book_prompts import build_architect_prompt
    from app.services.ai.book_service import articles_block, parse_outline
    from app.services.notifications import notification_manager
    from app.workers.tasks.domain_synthesis import (
        _domain_names, _leiden_articles_by_domain, extract_skeleton,
    )

    error_message: str | None = None
    done_payload: dict | None = None
    try:
        async with AsyncSessionLocal() as db:
            names = await _domain_names(db)
            by_domain = await _leiden_articles_by_domain(db, with_content=True)
            articles = by_domain.get(domain_idx, [])
            domain_name = names.get(domain_idx) or f"領域 {domain_idx}"
        if len(articles) < settings.book_min_articles:
            raise RuntimeError(f"這個領域只有 {len(articles)} 篇文章，太少編不成書")

        articles_sorted = sorted(articles, key=lambda a: a.title or "")
        skeletons = [extract_skeleton(a.title, a.content) for a in articles_sorted]
        id_by_index = {i: str(a.id) for i, a in enumerate(articles_sorted, 1)}
        title_by_id = {str(a.id): (a.title or "未命名") for a in articles_sorted}

        prompt = build_architect_prompt(domain_name, articles_block(skeletons), len(skeletons))
        raw = await run_once(prompt, model=settings.book_architect_model, tier="high", max_tokens=8000)
        outline = parse_outline(extract_json(raw, "object"), id_by_index)
        if not outline:
            raise RuntimeError("架構師回應無法解析成目錄，請再試一次")

        async with AsyncSessionLocal() as db:
            book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
            if not book:
                raise RuntimeError("書在目錄生成期間被刪除")
            book.title = (outline["titles"] or [domain_name])[0]
            book.thesis = outline["thesis"] or None
            book.reader = outline["reader"] or None
            unused = [
                {**u, "title": title_by_id.get(u["draft_id"], "?")}
                for u in outline["unused"]
            ]
            book.meta = {"titles": outline["titles"], "unused": unused}
            book.status = "ready"
            book.last_error = None
            book.updated_at = _now()
            for i, ch in enumerate(outline["chapters"], 1):
                db.add(BookChapter(
                    book_id=book.id, position=i, title=ch["title"], goal=ch["goal"] or None,
                    article_ids=ch["article_ids"] or None, gap=ch["gap"],
                ))
            # 書尾自動附一章「全書統整」（SEO 主題群的 pillar 概念）：
            # 吃其他章的骨架把全書串成主題地圖；要等其他章寫好才能生成
            db.add(BookChapter(
                book_id=book.id, position=len(outline["chapters"]) + 1,
                kind="synthesis", title="全書統整：一張主題地圖",
                goal="把各章串成主線回顧＋貫穿全書的底層概念＋讀者接下來怎麼用",
            ))
            await db.commit()
            done_payload = {
                "type": "book_outline_done",
                "job_id": job_id, "book_id": book_id, "title": book.title,
            }
            logger.info("書籍目錄完成：%s（%d 章）", book.title, len(outline["chapters"]))
    except ClaudeUsageLimitError as exc:
        error_message = str(exc) or "AI 額度已達上限，請等額度重置後再試一次"
    except Exception as exc:  # noqa: BLE001 — 背景 task 例外沒人接，必須自己收斂
        logger.error("書籍目錄 job 失敗：book=%s: %s", book_id[:8], exc, exc_info=True)
        error_message = f"{exc}"

    job = _BOOK_JOBS.get(job_id)
    if done_payload:
        if job is not None:
            job.update(status="done")
        await _broadcast(done_payload)
    else:
        # 目錄失敗的書留著空殼沒意義：標 error 讓使用者看得到原因，可刪掉重來
        from app.db.session import AsyncSessionLocal
        async with AsyncSessionLocal() as db:
            book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
            if book:
                book.status = "error"
                book.last_error = error_message
                book.updated_at = _now()
                await db.commit()
        if job is not None:
            job.update(status="failed", error=error_message)
        await _broadcast({
            "type": "book_outline_failed",
            "job_id": job_id, "book_id": book_id,
            "message": error_message or "目錄生成失敗",
        })


async def _broadcast(payload: dict) -> None:
    from app.services.notifications import notification_manager
    await notification_manager.broadcast(payload)


@router.post("", status_code=202)
async def create_book(payload: BookCreateIn, db: AsyncSession = Depends(get_db)):
    """從一個 Leiden 領域開一本書：先建殼，架構師在背景編目錄。"""
    from app.workers.tasks.domain_synthesis import _domain_names

    names = await _domain_names(db)
    domain_name = names.get(payload.domain_idx)
    if not domain_name:
        raise HTTPException(status_code=404, detail="找不到這個領域（可能尚未命名）")

    book = Book(domain_idx=payload.domain_idx, domain_name=domain_name,
                title=domain_name, status="outline_generating")
    db.add(book)
    await db.commit()
    await db.refresh(book)

    job_id = _create_book_job("outline", book.id)
    asyncio.create_task(
        _run_outline_job(job_id, book.id, payload.domain_idx),
        name=f"book-outline-{job_id}",
    )
    return {"job_id": job_id, "book_id": book.id}


@router.post("/{book_id}/regenerate-outline", status_code=202)
async def regenerate_outline(book_id: str, db: AsyncSession = Depends(get_db)):
    """重跑架構師：清掉現有章節（含已生成內容）、重編一份目錄。

    架構師每次會重新規劃，章數與切法都可能不同——這是「再抽一次籤」，
    前端要在確認框講清楚已生成的章會被清掉。"""
    book = await _get_book_or_404(db, book_id)
    if book.domain_idx is None:
        raise HTTPException(status_code=400, detail="這本書沒有來源領域，無法重編目錄")
    if _book_job_running_for(book_id):
        raise HTTPException(status_code=409, detail="這本書已有生成任務在跑，等它完成再試")

    for ch in list(book.chapters):
        await db.delete(ch)
    book.status = "outline_generating"
    book.last_error = None
    book.updated_at = _now()
    await db.commit()

    job_id = _create_book_job("outline", book.id)
    asyncio.create_task(
        _run_outline_job(job_id, book.id, book.domain_idx),
        name=f"book-outline-{job_id}",
    )
    return {"job_id": job_id, "book_id": book.id}


# ── 章節生成 ─────────────────────────────────────────────

async def _generate_chapter_once(book_id: str, chapter_id: str) -> str | None:
    """生成一章（一般章或統整章）並落庫。回傳章名；失敗直接 raise。

    單章 job 與一鍵全生成共用這顆核心；ClaudeUsageLimitError 往上拋，
    由呼叫端決定要不要中止整批。"""
    from app.db.session import AsyncSessionLocal
    from app.services.ai.claude_code_client import run_once
    from app.services.ai.book_prompts import build_chapter_prompt, build_synthesis_prompt
    from app.services.ai.book_service import (
        chapter_articles_block, synthesis_chapters_block, toc_text,
    )
    from app.workers.tasks.domain_synthesis import _strip_sources

    async with AsyncSessionLocal() as db:
        book = (await db.execute(
            select(Book).options(selectinload(Book.chapters)).where(Book.id == book_id)
        )).scalar_one_or_none()
        if not book:
            raise RuntimeError("書已被刪除")
        chapter = next((c for c in book.chapters if c.id == chapter_id), None)
        if not chapter:
            raise RuntimeError("章節已被刪除")

        chapters_sorted = sorted(book.chapters, key=lambda c: c.position)
        if (chapter.kind or "normal") == "synthesis":
            # 統整章：吃其他已寫好的章的骨架
            sources = [c for c in chapters_sorted
                       if c.id != chapter.id and (c.content or "").strip()]
            if len(sources) < 2:
                raise RuntimeError("統整章要等至少 2 章寫好才能寫（它負責把各章串起來）")
            prompt = build_synthesis_prompt(
                book_title=book.title or "未命名",
                thesis=book.thesis or "",
                reader=book.reader or "",
                chapters_text=synthesis_chapters_block(sources),
                word_min=settings.draft_word_target_min,
                word_max=settings.draft_word_target_max,
            )
        else:
            if not chapter.article_ids:
                raise RuntimeError("這章還沒配任何文章（素材缺口章），先在目錄裡配文章")
            drafts = (await db.execute(
                select(Draft).where(Draft.id.in_(chapter.article_ids))
            )).scalars().all()
            if not drafts:
                raise RuntimeError("這章配的文章都已不存在，請重新配")
            by_id = {str(d.id): d for d in drafts}
            ordered = [by_id[i] for i in chapter.article_ids if i in by_id]
            articles = [(d.title or "未命名", _strip_sources(d.content or "")) for d in ordered]
            idx = chapters_sorted.index(chapter)
            prompt = build_chapter_prompt(
                book_title=book.title or "未命名",
                thesis=book.thesis or "",
                reader=book.reader or "",
                toc=toc_text(chapters_sorted),
                chapter_no=chapter.position,
                chapter_title=chapter.title or "",
                chapter_goal=chapter.goal or "",
                articles_text=chapter_articles_block(articles),
                prev_title=chapters_sorted[idx - 1].title if idx > 0 else None,
                next_title=chapters_sorted[idx + 1].title if idx + 1 < len(chapters_sorted) else None,
                word_min=settings.draft_word_target_min,
                word_max=settings.draft_word_target_max,
            )
        chapter_title = chapter.title
        chapter.status = "generating"
        chapter.last_error = None
        chapter.updated_at = _now()
        await db.commit()

    max_out = min(32000, int(settings.draft_word_target_max * 1.8) + 1200)
    content = await run_once(prompt, model=settings.draft_model, tier="high", max_tokens=max_out)
    content = (content or "").strip()
    if not content:
        raise RuntimeError("模型回傳空白內容，章未變更")

    async with AsyncSessionLocal() as db:
        chapter = (await db.execute(
            select(BookChapter).where(BookChapter.id == chapter_id)
        )).scalar_one_or_none()
        if not chapter:
            raise RuntimeError("章節在生成期間被刪除")
        chapter.content = content
        chapter.status = "ready"
        chapter.last_error = None
        chapter.updated_at = _now()
        await db.commit()
    logger.info("章節生成完成：%s", chapter_title)
    return chapter_title


async def _mark_chapter_error(chapter_id: str, message: str | None) -> None:
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        chapter = (await db.execute(
            select(BookChapter).where(BookChapter.id == chapter_id)
        )).scalar_one_or_none()
        if chapter:
            chapter.status = "error"
            chapter.last_error = message
            chapter.updated_at = _now()
            await db.commit()


async def _run_chapter_job(job_id: str, book_id: str, chapter_id: str) -> None:
    from app.services.ai.claude_code_client import ClaudeUsageLimitError

    error_message: str | None = None
    title: str | None = None
    try:
        title = await _generate_chapter_once(book_id, chapter_id)
    except ClaudeUsageLimitError as exc:
        error_message = str(exc) or "AI 額度已達上限，請等額度重置後再試一次"
    except Exception as exc:  # noqa: BLE001 — 背景 task 例外沒人接，必須自己收斂
        logger.error("章節生成 job 失敗：chapter=%s: %s", chapter_id[:8], exc, exc_info=True)
        error_message = f"{exc}"

    job = _BOOK_JOBS.get(job_id)
    if error_message is None:
        if job is not None:
            job.update(status="done")
        await _broadcast({
            "type": "book_chapter_done",
            "job_id": job_id, "book_id": book_id,
            "chapter_id": chapter_id, "title": title,
        })
    else:
        await _mark_chapter_error(chapter_id, error_message)
        if job is not None:
            job.update(status="failed", error=error_message)
        await _broadcast({
            "type": "book_chapter_failed",
            "job_id": job_id, "book_id": book_id, "chapter_id": chapter_id,
            "message": error_message or "章節生成失敗",
        })


async def _run_write_all_job(job_id: str, book_id: str) -> None:
    """一鍵全生成：沒內容的章依序生成（統整章壓最後）。

    單章失敗記在該章身上、繼續寫下一章；撞額度上限就整批停（後面只會
    一路撞牆白等）。每章完成照樣廣播 book_chapter_done，前端逐章刷新。"""
    from app.db.session import AsyncSessionLocal
    from app.services.ai.claude_code_client import ClaudeUsageLimitError
    from app.services.ai.book_service import write_all_order

    done = 0
    failed = 0
    stop_message: str | None = None
    try:
        async with AsyncSessionLocal() as db:
            book = (await db.execute(
                select(Book).options(selectinload(Book.chapters)).where(Book.id == book_id)
            )).scalar_one_or_none()
            if not book:
                raise RuntimeError("書已被刪除")
            queue = [(c.id, c.title) for c in write_all_order(book.chapters)]

        job = _BOOK_JOBS.get(job_id)
        if job is not None:
            job["total"] = len(queue)

        for i, (chapter_id, _title) in enumerate(queue, 1):
            job = _BOOK_JOBS.get(job_id)
            if job is not None:
                job["current"] = i
            try:
                title = await _generate_chapter_once(book_id, chapter_id)
                done += 1
                await _broadcast({
                    "type": "book_chapter_done",
                    "job_id": job_id, "book_id": book_id,
                    "chapter_id": chapter_id, "title": title,
                })
            except ClaudeUsageLimitError as exc:
                stop_message = str(exc) or "AI 額度已達上限，剩下的章等額度重置後再繼續"
                await _mark_chapter_error(chapter_id, stop_message)
                break
            except Exception as exc:  # noqa: BLE001 — 單章失敗不拖垮整批
                failed += 1
                logger.error("全書生成：章 %s 失敗：%s", chapter_id[:8], exc, exc_info=True)
                await _mark_chapter_error(chapter_id, f"{exc}")
    except Exception as exc:  # noqa: BLE001
        logger.error("全書生成 job 失敗：book=%s: %s", book_id[:8], exc, exc_info=True)
        stop_message = f"{exc}"

    job = _BOOK_JOBS.get(job_id)
    if stop_message is None:
        if job is not None:
            job.update(status="done")
        await _broadcast({
            "type": "book_write_all_done",
            "job_id": job_id, "book_id": book_id,
            "done": done, "failed": failed,
        })
    else:
        if job is not None:
            job.update(status="failed", error=stop_message)
        await _broadcast({
            "type": "book_write_all_failed",
            "job_id": job_id, "book_id": book_id,
            "done": done, "message": stop_message,
        })


@router.post("/{book_id}/write-all", status_code=202)
async def write_all_chapters(book_id: str, db: AsyncSession = Depends(get_db)):
    """把還沒生成的章一次全部生成（已生成的跳過；統整章壓最後寫）。"""
    from app.services.ai.book_service import write_all_order

    book = await _get_book_or_404(db, book_id)
    if _book_job_running_for(book_id):
        raise HTTPException(status_code=409, detail="這本書已有生成任務在跑，等它完成再試")
    queue = write_all_order(book.chapters)
    if not queue:
        raise HTTPException(status_code=400, detail="所有章節都已生成，沒有要寫的了")

    job_id = _create_book_job("write_all", book_id)
    _BOOK_JOBS[job_id]["total"] = len(queue)
    _BOOK_JOBS[job_id]["current"] = 0
    asyncio.create_task(
        _run_write_all_job(job_id, book_id),
        name=f"book-write-all-{job_id}",
    )
    return {"job_id": job_id, "book_id": book_id, "total": len(queue)}


@router.post("/{book_id}/chapters/{chapter_id}/generate", status_code=202)
async def generate_chapter(book_id: str, chapter_id: str, db: AsyncSession = Depends(get_db)):
    chapter = (await db.execute(
        select(BookChapter).where(BookChapter.id == chapter_id, BookChapter.book_id == book_id)
    )).scalar_one_or_none()
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found")
    if (chapter.kind or "normal") == "synthesis":
        ready = (await db.execute(
            select(BookChapter).where(
                BookChapter.book_id == book_id,
                BookChapter.id != chapter_id,
                BookChapter.content.isnot(None),
            )
        )).scalars().all()
        if len(ready) < 2:
            raise HTTPException(status_code=400, detail="統整章要等至少 2 章寫好才能寫（它負責把各章串起來）")
    elif not chapter.article_ids:
        raise HTTPException(status_code=400, detail="這章還沒配文章，先在目錄裡配素材")
    if _book_job_running_for(book_id):
        raise HTTPException(status_code=409, detail="這本書已有生成任務在跑，等它完成再試")

    job_id = _create_book_job("chapter", book_id, chapter_id)
    asyncio.create_task(
        _run_chapter_job(job_id, book_id, chapter_id),
        name=f"book-chapter-{job_id}",
    )
    return {"job_id": job_id, "book_id": book_id, "chapter_id": chapter_id}


# ── CRUD ────────────────────────────────────────────────

async def _chapter_out(ch: BookChapter, title_by_id: dict[str, str]) -> ChapterOut:
    ids = ch.article_ids or []
    return ChapterOut(
        id=ch.id, position=ch.position, kind=ch.kind or "normal", title=ch.title, goal=ch.goal,
        article_ids=ids,
        articles=[{"id": i, "title": title_by_id.get(i, "（文章已刪除）")} for i in ids],
        gap=ch.gap, content=ch.content, status=ch.status,
        last_error=ch.last_error, updated_at=ch.updated_at,
    )


async def _book_out(db: AsyncSession, book: Book) -> BookOut:
    ids: set[str] = set()
    for ch in book.chapters:
        ids.update(ch.article_ids or [])
    title_by_id: dict[str, str] = {}
    if ids:
        rows = (await db.execute(
            select(Draft.id, Draft.title).where(Draft.id.in_(ids))
        )).all()
        title_by_id = {str(i): (t or "未命名") for i, t in rows}
    chapters = [await _chapter_out(c, title_by_id) for c in sorted(book.chapters, key=lambda c: c.position)]
    return BookOut(
        id=book.id, title=book.title, thesis=book.thesis, reader=book.reader,
        domain_idx=book.domain_idx, domain_name=book.domain_name,
        status=book.status, last_error=book.last_error, meta=book.meta,
        created_at=book.created_at, updated_at=book.updated_at, chapters=chapters,
    )


@router.get("", response_model=list[BookListItem])
async def list_books(db: AsyncSession = Depends(get_db)):
    books = (await db.execute(
        select(Book).options(selectinload(Book.chapters)).order_by(Book.created_at.desc())
    )).scalars().all()
    return [
        BookListItem(
            id=b.id, title=b.title, domain_name=b.domain_name, status=b.status,
            chapter_count=len(b.chapters),
            ready_count=sum(1 for c in b.chapters if c.status == "ready"),
            updated_at=b.updated_at,
        )
        for b in books
    ]


async def _get_book_or_404(db: AsyncSession, book_id: str) -> Book:
    book = (await db.execute(
        select(Book).options(selectinload(Book.chapters)).where(Book.id == book_id)
    )).scalar_one_or_none()
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
    return book


@router.get("/{book_id}", response_model=BookOut)
async def get_book(book_id: str, db: AsyncSession = Depends(get_db)):
    return await _book_out(db, await _get_book_or_404(db, book_id))


@router.patch("/{book_id}", response_model=BookOut)
async def update_book(book_id: str, payload: BookUpdateIn, db: AsyncSession = Depends(get_db)):
    book = await _get_book_or_404(db, book_id)
    if payload.title is not None:
        book.title = payload.title.strip() or book.title
    if payload.thesis is not None:
        book.thesis = payload.thesis.strip() or None
    if payload.reader is not None:
        book.reader = payload.reader.strip() or None
    book.updated_at = _now()
    await db.commit()
    await db.refresh(book)
    return await _book_out(db, book)


@router.delete("/{book_id}", status_code=204)
async def delete_book(book_id: str, db: AsyncSession = Depends(get_db)):
    book = await _get_book_or_404(db, book_id)
    if _book_job_running_for(book_id):
        raise HTTPException(status_code=409, detail="這本書有生成任務在跑，等它完成再刪")
    await db.delete(book)
    await db.commit()


@router.post("/{book_id}/chapters", response_model=BookOut)
async def add_chapter(book_id: str, payload: ChapterAddIn, db: AsyncSession = Depends(get_db)):
    book = await _get_book_or_404(db, book_id)
    kind = payload.kind if payload.kind in ("normal", "synthesis") else "normal"
    if kind == "synthesis" and any((c.kind or "normal") == "synthesis" for c in book.chapters):
        raise HTTPException(status_code=400, detail="這本書已經有統整章了")
    position = max((c.position for c in book.chapters), default=0) + 1
    db.add(BookChapter(book_id=book.id, position=position, kind=kind,
                       title=payload.title.strip() or "未命名章", goal=payload.goal))
    book.updated_at = _now()
    await db.commit()
    return await _book_out(db, await _get_book_or_404(db, book_id))


@router.patch("/{book_id}/chapters/{chapter_id}", response_model=BookOut)
async def update_chapter(
    book_id: str, chapter_id: str, payload: ChapterUpdateIn, db: AsyncSession = Depends(get_db)
):
    book = await _get_book_or_404(db, book_id)
    chapter = next((c for c in book.chapters if c.id == chapter_id), None)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found")
    if payload.title is not None:
        chapter.title = payload.title.strip() or chapter.title
    if payload.goal is not None:
        chapter.goal = payload.goal.strip() or None
    if payload.gap is not None:
        chapter.gap = payload.gap.strip() or None
    if payload.content is not None:
        chapter.content = payload.content
        if chapter.content and chapter.status == "pending":
            chapter.status = "ready"
    if payload.article_ids is not None:
        # 只收仍存在的 draft id；配了文章的缺口章自動解除缺口標記
        rows = (await db.execute(
            select(Draft.id).where(Draft.id.in_(payload.article_ids))
        )).scalars().all()
        keep = {str(i) for i in rows}
        chapter.article_ids = [i for i in payload.article_ids if i in keep] or None
        if chapter.article_ids and chapter.gap:
            chapter.gap = None
    chapter.updated_at = _now()
    book.updated_at = _now()
    await db.commit()
    return await _book_out(db, await _get_book_or_404(db, book_id))


@router.delete("/{book_id}/chapters/{chapter_id}", response_model=BookOut)
async def delete_chapter(book_id: str, chapter_id: str, db: AsyncSession = Depends(get_db)):
    book = await _get_book_or_404(db, book_id)
    chapter = next((c for c in book.chapters if c.id == chapter_id), None)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found")
    await db.delete(chapter)
    # 重新編 1..n，位置不留洞（章號會餵給寫手 prompt）
    remaining = sorted((c for c in book.chapters if c.id != chapter_id), key=lambda c: c.position)
    for i, c in enumerate(remaining, 1):
        c.position = i
    book.updated_at = _now()
    await db.commit()
    return await _book_out(db, await _get_book_or_404(db, book_id))


@router.post("/{book_id}/chapters/reorder", response_model=BookOut)
async def reorder_chapters(book_id: str, payload: ChapterReorderIn, db: AsyncSession = Depends(get_db)):
    book = await _get_book_or_404(db, book_id)
    by_id = {c.id: c for c in book.chapters}
    if set(payload.chapter_ids) != set(by_id):
        raise HTTPException(status_code=400, detail="章節清單與現況不符，請重新整理後再試")
    for i, cid in enumerate(payload.chapter_ids, 1):
        by_id[cid].position = i
    book.updated_at = _now()
    await db.commit()
    return await _book_out(db, await _get_book_or_404(db, book_id))


@router.get("/{book_id}/export/md")
async def export_book_md(book_id: str, db: AsyncSession = Depends(get_db)):
    book = await _get_book_or_404(db, book_id)
    lines = [f"# {book.title or '未命名書'}", ""]
    if book.thesis:
        lines += [f"> {book.thesis}", ""]
    for ch in sorted(book.chapters, key=lambda c: c.position):
        lines += [f"# 第 {ch.position} 章　{ch.title or '未命名'}", ""]
        lines += [ch.content.strip(), ""] if ch.content else ["（本章尚未生成）", ""]
    filename = f"{(book.title or 'book').strip()}.md"
    from urllib.parse import quote
    return PlainTextResponse(
        "\n".join(lines),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
