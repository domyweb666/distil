import uuid
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel

from app.db.session import get_db
from app.models.note import Note
from app.models.connection import Connection

router = APIRouter()


class GraphNode(BaseModel):
    id: str
    label: str
    summary: str | None
    tags: list[str] = []
    status: str


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    connection_type: str
    strength: float
    explanation: str


class GraphData(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


@router.get("", response_model=GraphData)
async def get_graph(db: AsyncSession = Depends(get_db)):
    # 只撈已分析完成的筆記，最多 500 筆避免瀏覽器卡住
    notes_result = await db.execute(
        select(Note).where(Note.status == "ready").limit(500)
    )
    notes = notes_result.scalars().all()

    if not notes:
        return GraphData(nodes=[], edges=[])

    note_ids = {str(n.id) for n in notes}

    # 只撈這些筆記之間的連結
    connections_result = await db.execute(select(Connection))
    connections = [
        c for c in connections_result.scalars().all()
        if str(c.source_note_id) in note_ids and str(c.target_note_id) in note_ids
    ]

    nodes = [
        GraphNode(
            id=str(n.id),
            label=n.summary or n.raw_content[:60],
            summary=n.summary,
            tags=[],
            status=n.status,  # status 已是字串，不需要 .value
        )
        for n in notes
    ]

    edges = [
        GraphEdge(
            id=str(c.id),
            source=str(c.source_note_id),
            target=str(c.target_note_id),
            connection_type=c.connection_type,
            strength=c.strength,
            explanation=c.explanation,
        )
        for c in connections
    ]

    return GraphData(nodes=nodes, edges=edges)
