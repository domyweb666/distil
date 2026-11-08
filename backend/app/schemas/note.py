import uuid
from datetime import datetime
from pydantic import BaseModel, Field
from app.models.note import SourceType, NoteStatus

# 批量操作的 note_ids 上限：擋住惡意/誤傳的超大陣列（一次幾萬個 id 會撐爆單句 IN）。
_BULK_MAX = 10_000


class NoteCreate(BaseModel):
    raw_content: str
    source_type: SourceType = SourceType.text
    source_url: str | None = None
    external_title: str | None = None  # 來源頁標題（如 Chrome 擴充功能傳入），analyzer 抽不到時用作 fallback


class NoteBulkCreate(BaseModel):
    """外掛離線佇列一次沖出多則速記。每則獨立走 ingest_note（清洗＋content_hash 去重）。"""
    items: list[NoteCreate]


class NoteBulkCreateResponse(BaseModel):
    total: int       # 收到的筆數
    created: int     # 實際新建
    duplicate: int   # 內容已存在（去重跳過）
    skipped: int     # 清理後為空／無效而跳過


class NoteUpdate(BaseModel):
    raw_content: str | None = None


class NoteOut(BaseModel):
    id: uuid.UUID
    raw_content: str
    processed_text: str | None
    title: str | None
    summary: str | None
    source_type: SourceType
    source_url: str | None
    concept_count: int
    word_count: int
    status: NoteStatus
    has_embedding: bool = False       # 是否已完成語意向量（Stage 2）
    connection_count: int = 0         # 與其他筆記的連結數
    error_message: str | None = None   # 錯誤摘要；status=error 或 pending（擱置／額度）時可能出現
    duplicate_of: str | None = None    # status=duplicate 時指向留下的那篇（近重複合併）
    text_cleaned: bool = False  # 建立時已先 clean 入庫、或事後「清理文字」／Capture／匯入等；Stage 1 僅處理 True
    created_at: datetime
    updated_at: datetime
    tag_names: list[str] | None = None  # 僅在 list_notes(include_tags=True) 等情境填入

    class Config:
        from_attributes = True


class ReanalyzeNoteResponse(NoteOut):
    """POST /notes/{id}/reanalyze：是否已排入 Stage 1（未設定金鑰時為 False，筆記維持 pending）。"""
    analysis_queued: bool = True


class NoteList(BaseModel):
    items: list[NoteOut]
    total: int
    page: int
    size: int


class ReanalyzeBulkBody(BaseModel):
    """scope: retry_eligible = 僅未處理／分析失敗／處理中（預設）；all = 全部狀態；non_pending = 舊版相容（非 pending 者）。"""
    note_ids: list[str] | None = Field(default=None, max_length=_BULK_MAX)
    scope: str = "retry_eligible"


class ReanalyzeBulkResponse(BaseModel):
    """reset = 已重設為 pending 並清除欄位的筆數；queued = 實際排入 Stage 1 的筆數（無金鑰時為 0）。"""
    reset: int
    queued: int
    analysis_queued: bool


class NormalizeTextBulkBody(BaseModel):
    """僅本地 clean_text（簡轉繁、去 HTML/CSS），不呼叫 LLM。"""
    note_ids: list[str] | None = Field(default=None, max_length=_BULK_MAX)
    only_status: str | None = "pending"
    limit: int = 5000
