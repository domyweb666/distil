"""
統一匯入核心（single ingest path）。

在此之前，五個匯入入口（批量檔案匯入、單筆速記 capture、檔案/URL 上傳、
Notion 同步、Readwise 同步）各自用不同的最小長度、去重規則與 word_count 語意，
導致同一份內容經不同管道會有不同結果，而且大量丟棄是靜默的。

本模組把「一則內容變成一筆 Note」的判斷收斂成單一函式 ingest_note()，並定義
統一的丟棄理由（DropReason）與結果型別（IngestOutcome / DropRecord），讓每個入口
共用同一套清洗 → 垃圾判定 → 去重 → 入庫邏輯，且每個丟棄都有具名理由可回報。
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from sqlalchemy import select

from app.services.ingestion.text_cleaner import (
    clean_text_report,
    content_hash as _content_hash,
    count_words,
    is_garbage,
)

logger = logging.getLogger(__name__)


class DropReason:
    """機器可讀的丟棄/略過理由代碼。對應中文標籤見 REASON_LABELS。"""
    UNSUPPORTED_EXT = "unsupported_ext"      # 不支援的副檔名
    PARSE_ERROR = "parse_error"             # 解析當掉（例外）
    EMPTY_CONTENT = "empty_content"         # 解析後無內容
    JUNK = "junk"                           # is_garbage 判定為垃圾/亂碼
    DUPLICATE = "duplicate"                 # 內容或來源網址重複
    ENCODING_LOSSY = "encoding_lossy"       # 編碼無法辨識、內容可能損壞（仍匯入）
    HEAVILY_CLEANED = "heavily_cleaned"     # 清洗刪掉大半內容（仍匯入，但示警）
    ATTACHMENT_FAILED = "attachment_failed" # 附件存檔失敗（筆記仍匯入）
    OCR_FAILED = "ocr_failed"               # 掃描頁/圖片 OCR 取不到文字
    NESTED_TRUNCATED = "nested_truncated"   # 巢狀壓縮檔超過深度上限


REASON_LABELS: dict[str, str] = {
    DropReason.UNSUPPORTED_EXT: "不支援的檔案類型",
    DropReason.PARSE_ERROR: "解析失敗",
    DropReason.EMPTY_CONTENT: "內容為空",
    DropReason.JUNK: "垃圾/亂碼內容",
    DropReason.DUPLICATE: "重複（已存在）",
    DropReason.ENCODING_LOSSY: "編碼無法辨識，內容可能損壞",
    DropReason.HEAVILY_CLEANED: "清洗後大幅刪減，內容可能被誤刪",
    DropReason.ATTACHMENT_FAILED: "附件存檔失敗",
    DropReason.OCR_FAILED: "OCR 無法辨識文字",
    DropReason.NESTED_TRUNCATED: "巢狀壓縮檔超過深度上限",
}


@dataclass
class DropRecord:
    """一筆被丟棄/示警的紀錄。name 是來源（檔名/標題），reason 是代碼，detail 是補充。"""
    name: str
    reason: str
    detail: str = ""

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "reason": self.reason,
            "label": REASON_LABELS.get(self.reason, self.reason),
            "detail": self.detail,
        }


@dataclass
class ParseResult:
    """parser 的統一回傳：存活的 note dict 清單 + 被丟棄的紀錄清單。
    submitted 是「來源實際提交的項目數」（存活 + 丟棄），用來還原真實 total_found。"""
    notes: list[dict] = field(default_factory=list)
    dropped: list[DropRecord] = field(default_factory=list)

    @property
    def submitted(self) -> int:
        return len(self.notes) + len(self.dropped)

    def extend(self, other: "ParseResult") -> None:
        self.notes.extend(other.notes)
        self.dropped.extend(other.dropped)


_HEAVY_CLEAN_RATIO = 0.6  # 清洗刪掉 >60% 內容 → 標 heavily_cleaned 示警


@dataclass
class IngestOutcome:
    status: str                       # created | skipped | duplicate
    note_id: Optional[str] = None
    reason: str = ""
    detail: str = ""
    attachments_saved: int = 0
    attachments_failed: int = 0
    content_hash: str = ""            # created 時帶回，供呼叫端在 savepoint 提交後才加進 seen_hashes
    heavily_cleaned: bool = False     # 清洗大幅刪減 → 呼叫端轉成 warning


async def ingest_note(
    db,
    *,
    raw_content: str,
    source_type: str = "text",
    title: Optional[str] = None,
    source_url: Optional[str] = None,
    tags: Optional[list] = None,
    attachments: Optional[list[dict]] = None,
    uploads_dir: Optional[Path] = None,
    already_clean: bool = False,
    run_garbage_check: bool = True,
    dedup: bool = True,
    dedup_by_url: bool = True,
    seen_hashes: Optional[set] = None,
    tag_cache: Optional[dict] = None,
) -> IngestOutcome:
    """把一則內容變成一筆 Note（不 commit，由呼叫端負責）。

    - already_clean=True 代表 raw_content 已是清洗後正文（避免重複清洗）。
    - run_garbage_check：批量/同步匯入設 True（用 is_garbage 濾掉匯出殘渣、亂碼、
      裸網址、<5 字）；單筆速記/手動建立設 False（只擋全空，保留短句原意）。
    - dedup：以 content_hash 為主鍵去重；dedup_by_url 另比對 source_url。
    - seen_hashes / tag_cache：批量匯入時由呼叫端傳入，做「同一批內去重」與「標籤快取」。
    """
    from app.models.note import Note

    text = raw_content or ""
    if already_clean:
        cleaned = text.strip()
        removed_ratio = 0.0
    else:
        cleaned, removed_ratio = clean_text_report(text)
        cleaned = (cleaned or "").strip()

    if not cleaned:
        return IngestOutcome(status="skipped", reason=DropReason.EMPTY_CONTENT)

    if run_garbage_check:
        is_g, why = is_garbage(cleaned)
        if is_g:
            return IngestOutcome(status="skipped", reason=DropReason.JUNK, detail=why)

    # ─ 去重 ─
    h = _content_hash(cleaned) if dedup else ""
    if dedup and h:
        if seen_hashes is not None and h in seen_hashes:
            return IngestOutcome(status="duplicate", reason=DropReason.DUPLICATE, detail="同一批內重複")
        exists = (await db.execute(
            select(Note.id).where(Note.content_hash == h).limit(1)
        )).scalar_one_or_none()
        if exists:
            return IngestOutcome(status="duplicate", reason=DropReason.DUPLICATE, detail="資料庫已存在相同內容")

    if dedup and dedup_by_url and source_url:
        exists_url = (await db.execute(
            select(Note.id).where(Note.source_url == source_url).limit(1)
        )).scalar_one_or_none()
        if exists_url:
            return IngestOutcome(status="duplicate", reason=DropReason.DUPLICATE, detail="相同來源網址已存在")

    note = Note(
        raw_content=cleaned,
        source_type=source_type,
        title=((title or "").strip()[:200] or None),
        source_url=((source_url or "").strip()[:2048] or None),
        status="pending",
        text_cleaned=True,
        word_count=count_words(cleaned),
        content_hash=(h or None),
    )
    db.add(note)
    await db.flush()

    # 注意：不在此處把 h 加進 seen_hashes。若接下來標籤/附件寫入拋錯，
    # 呼叫端的 savepoint 會回滾這筆 INSERT，但 in-memory set 不會回滾 —— 那會讓
    # 同批稍後的相同內容被誤判重複而遺失。改由呼叫端在 savepoint 成功提交後才加。

    # ─ 標籤 ─
    if tags:
        await _attach_tags(db, note.id, tags, tag_cache if tag_cache is not None else {})

    # ─ 附件 ─
    saved, failed = 0, 0
    if attachments and uploads_dir is not None:
        saved, failed = await _save_attachments(db, note.id, attachments, uploads_dir)

    return IngestOutcome(
        status="created",
        note_id=note.id,
        attachments_saved=saved,
        attachments_failed=failed,
        content_hash=h,
        heavily_cleaned=(removed_ratio >= _HEAVY_CLEAN_RATIO),
    )


async def _attach_tags(db, note_id: str, tags: list, tag_cache: dict) -> None:
    from app.models.tag import Tag, NoteTag
    for raw in tags:
        name = str(raw).strip()[:100]
        if not name:
            continue
        if name not in tag_cache:
            existing = (await db.execute(select(Tag).where(Tag.name == name))).scalar_one_or_none()
            if existing:
                tag_cache[name] = existing.id
            else:
                new_tag = Tag(name=name)
                db.add(new_tag)
                await db.flush()
                tag_cache[name] = new_tag.id
        db.add(NoteTag(note_id=note_id, tag_id=tag_cache[name]))


async def _save_attachments(db, note_id: str, attachments: list[dict], uploads_dir: Path) -> tuple[int, int]:
    from datetime import datetime
    from app.models.attachment import Attachment
    saved, failed = 0, 0
    for att in attachments:
        try:
            raw_bytes: bytes = att["data"]
            filename: str = att["filename"]
            dest = uploads_dir / f"{uuid.uuid4().hex}_{filename}"
            dest.write_bytes(raw_bytes)
            db.add(Attachment(
                note_id=note_id,
                filename=filename,
                file_path=str(dest),
                mime_type=att.get("mime_type"),
                size=len(raw_bytes),
                created_at=datetime.utcnow().isoformat(),
            ))
            saved += 1
        except Exception as exc:
            logger.warning("附件存檔失敗 note=%s file=%s: %s", note_id, att.get("filename"), exc)
            failed += 1
    return saved, failed
