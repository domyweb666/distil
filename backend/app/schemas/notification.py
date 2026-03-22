from pydantic import BaseModel


class NotificationOut(BaseModel):
    id: str
    type: str
    payload: dict
    read: bool
    created_at: str

    class Config:
        from_attributes = True
