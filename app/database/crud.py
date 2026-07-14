"""Query helpers for dedup checks, persistence, and admin/stats reporting."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models import ActionLog, ActionType, ProcessedEmail, ProcessingStatus


def is_processed(session: Session, message_id: str) -> bool:
    """True only if the message was processed *successfully*. A prior failed
    attempt does not count, so transient errors get another chance."""
    stmt = select(ProcessedEmail.id).where(
        ProcessedEmail.message_id == message_id,
        ProcessedEmail.status == ProcessingStatus.SUCCESS,
    )
    return session.execute(stmt).first() is not None


def should_skip(session: Session, message_id: str, max_attempts: int) -> bool:
    """Whether the poller should skip this message: either it already succeeded,
    or it has failed too many times and we're giving up to avoid burning quota
    on a permanently-problematic email."""
    stmt = select(ProcessedEmail.status, ProcessedEmail.attempts).where(
        ProcessedEmail.message_id == message_id
    )
    row = session.execute(stmt).first()
    if row is None:
        return False
    status, attempts = row
    return status == ProcessingStatus.SUCCESS or attempts >= max_attempts


def get_attempts(session: Session, message_id: str) -> int:
    stmt = select(ProcessedEmail.attempts).where(ProcessedEmail.message_id == message_id)
    row = session.execute(stmt).first()
    return row[0] if row else 0


def thread_already_replied(session: Session, thread_id: str) -> bool:
    stmt = select(ProcessedEmail.id).where(
        ProcessedEmail.thread_id == thread_id,
        ProcessedEmail.replied.is_(True),
    )
    return session.execute(stmt).first() is not None


def record_email(
    session: Session,
    *,
    message_id: str,
    thread_id: str,
    sender: str,
    subject: str,
    received_at,
    label: str,
    confidence: float,
    should_reply: bool,
    replied: bool,
    reply_text: str | None,
    status: ProcessingStatus,
    error_message: str | None = None,
) -> ProcessedEmail:
    """Insert a new processed-email row, or update it in place if one already
    exists for this message_id (e.g. an admin-triggered reprocess)."""
    fields = dict(
        thread_id=thread_id,
        sender=sender,
        subject=subject,
        received_at=received_at,
        label=label,
        confidence=confidence,
        should_reply=should_reply,
        replied=replied,
        reply_text=reply_text,
        status=status,
        error_message=error_message,
    )

    existing = session.execute(
        select(ProcessedEmail).where(ProcessedEmail.message_id == message_id)
    ).scalar_one_or_none()

    if existing is not None:
        for key, value in fields.items():
            setattr(existing, key, value)
        session.flush()
        return existing

    email = ProcessedEmail(message_id=message_id, **fields)
    session.add(email)
    session.flush()
    return email


def record_failure(
    session: Session,
    *,
    message_id: str,
    thread_id: str,
    sender: str,
    subject: str,
    received_at,
    error_message: str,
) -> ProcessedEmail:
    """Records (or updates) a failed processing attempt, incrementing the
    attempt counter. The row is left in ERROR status so the poller retries it
    on the next cycle until `max_processing_attempts` is reached."""
    existing = session.execute(
        select(ProcessedEmail).where(ProcessedEmail.message_id == message_id)
    ).scalar_one_or_none()

    if existing is not None:
        existing.attempts += 1
        existing.status = ProcessingStatus.ERROR
        existing.error_message = error_message
        session.flush()
        return existing

    email = ProcessedEmail(
        message_id=message_id,
        thread_id=thread_id,
        sender=sender,
        subject=subject,
        received_at=received_at,
        label="Unknown",
        confidence=0.0,
        should_reply=False,
        replied=False,
        reply_text=None,
        status=ProcessingStatus.ERROR,
        error_message=error_message,
        attempts=1,
    )
    session.add(email)
    session.flush()
    return email


def log_action(session: Session, email: ProcessedEmail, action: ActionType, detail: str | None = None) -> None:
    session.add(ActionLog(email_id=email.id, action=action, detail=detail))


def get_recent_emails(session: Session, limit: int = 50) -> list[ProcessedEmail]:
    stmt = select(ProcessedEmail).order_by(ProcessedEmail.processed_at.desc()).limit(limit)
    return list(session.execute(stmt).scalars())


def get_label_counts(session: Session) -> dict[str, int]:
    stmt = select(ProcessedEmail.label, func.count()).group_by(ProcessedEmail.label)
    return dict(session.execute(stmt).all())


def get_stats(session: Session) -> dict:
    total = session.execute(select(func.count()).select_from(ProcessedEmail)).scalar_one()
    replied = session.execute(
        select(func.count()).select_from(ProcessedEmail).where(ProcessedEmail.replied.is_(True))
    ).scalar_one()
    errors = session.execute(
        select(func.count()).select_from(ProcessedEmail).where(ProcessedEmail.status == ProcessingStatus.ERROR)
    ).scalar_one()
    last_processed = session.execute(select(func.max(ProcessedEmail.processed_at))).scalar_one()
    return {
        "total_processed": total,
        "total_replied": replied,
        "total_errors": errors,
        "last_processed_at": last_processed,
        "by_label": get_label_counts(session),
    }
