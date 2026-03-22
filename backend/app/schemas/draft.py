from pydantic import BaseModel


class DraftOut(BaseModel):
    id: str
    cluster_id: str | None
    title: str | None
    content: str | None
    status: str
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True


class DraftUpdate(BaseModel):
    title: str | None = None
    content: str | None = None
    status: str | None = None
