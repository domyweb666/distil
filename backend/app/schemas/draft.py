from pydantic import BaseModel


class LinkedCluster(BaseModel):
    id: str
    name: str = ""


class DraftOut(BaseModel):
    id: str
    cluster_id: str | None
    # 跨領域 insight 用：含 seed 在內的所有參照叢集 id；其他類型為 None
    cluster_ids: list[str] | None = None
    # 對應的叢集名（前端顯示徽章用）；list_drafts 會填，其他端點可能為 None
    linked_clusters: list[LinkedCluster] | None = None
    title: str | None
    content: str | None
    draft_type: str = "article"
    status: str
    note_count: int = 0
    concept_score: float = 0.0
    threshold_progress: float = 0.0  # concept_score / article_threshold, clamped [0, 1]
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True


class DraftListItem(BaseModel):
    """清單用：content 全文換成 preview（前 200 字），全文只在 GET /drafts/{id} 回。"""
    id: str
    cluster_id: str | None
    cluster_ids: list[str] | None = None
    linked_clusters: list[LinkedCluster] | None = None
    title: str | None
    preview: str = ""
    draft_type: str = "article"
    status: str
    note_count: int = 0
    concept_score: float = 0.0
    threshold_progress: float = 0.0
    created_at: str
    updated_at: str


class DraftList(BaseModel):
    items: list[DraftListItem]
    total: int
    page: int
    size: int


class DraftUpdate(BaseModel):
    title: str | None = None
    content: str | None = None
    status: str | None = None
    draft_type: str | None = None
