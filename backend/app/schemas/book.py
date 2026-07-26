from pydantic import BaseModel


class BookCreateIn(BaseModel):
    domain_idx: int


class BookUpdateIn(BaseModel):
    title: str | None = None
    thesis: str | None = None
    reader: str | None = None


class ChapterUpdateIn(BaseModel):
    title: str | None = None
    goal: str | None = None
    gap: str | None = None
    content: str | None = None
    article_ids: list[str] | None = None


class ChapterReorderIn(BaseModel):
    chapter_ids: list[str]


class ChapterAddIn(BaseModel):
    title: str
    goal: str | None = None
    # normal | synthesis（統整章：吃其他章骨架，不配文章）
    kind: str = "normal"


class ChapterOut(BaseModel):
    id: str
    position: int
    kind: str
    title: str | None
    goal: str | None
    article_ids: list[str]
    articles: list[dict]  # [{id, title}]，前端顯示配了哪些文章
    gap: str | None
    content: str | None
    status: str
    last_error: str | None
    updated_at: str


class BookOut(BaseModel):
    id: str
    title: str | None
    thesis: str | None
    reader: str | None
    domain_idx: int | None
    domain_name: str | None
    status: str
    last_error: str | None
    meta: dict | None
    created_at: str
    updated_at: str
    chapters: list[ChapterOut] = []


class BookListItem(BaseModel):
    id: str
    title: str | None
    domain_name: str | None
    status: str
    chapter_count: int
    ready_count: int
    updated_at: str


class DomainOption(BaseModel):
    domain_idx: int
    name: str
    article_count: int
    # 這個領域已編過幾本書＋最近一本的書名（前端標記「已編過」防誤按重複開書）
    book_count: int = 0
    book_title: str | None = None
