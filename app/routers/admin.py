"""Observability + manual-control endpoints the n8n workflow had no equivalent
of: aggregate stats, recent processing history, and a manual reprocess hook.
"""

from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from app.database import crud
from app.database.session import session_scope

router = APIRouter(prefix="/admin", tags=["admin"])


class EmailSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    message_id: str
    thread_id: str
    sender: str
    subject: str
    label: str
    confidence: float
    replied: bool
    status: str
    processed_at: datetime


@router.get("/stats")
def stats() -> dict:
    with session_scope() as session:
        return crud.get_stats(session)


@router.get("/logs/recent", response_model=list[EmailSummary])
def recent_logs(limit: int = 50) -> list[EmailSummary]:
    with session_scope() as session:
        emails = crud.get_recent_emails(session, limit=limit)
        return [EmailSummary.model_validate(email) for email in emails]


@router.post("/reprocess/{message_id}")
def reprocess(message_id: str, request: Request) -> dict:
    processor = getattr(request.app.state, "email_processor", None)
    if processor is None:
        raise HTTPException(status_code=503, detail="Email processor not ready")
    processor.reprocess(message_id)
    return {"status": "reprocessed", "message_id": message_id}
