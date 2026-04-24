from pydantic import BaseModel


class DraftOut(BaseModel):
    id: str
    cluster_id: str | None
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


class DraftUpdate(BaseModel):
    title: str | None = None
    content: str | None = None
    status: str | None = None
    draft_type: str | None = None
