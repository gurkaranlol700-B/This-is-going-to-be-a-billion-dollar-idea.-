"""SQLAlchemy ORM models for processed-email tracking and action history."""

import enum
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class ProcessingStatus(str, enum.Enum):
    SUCCESS = "success"
    ERROR = "error"
    SKIPPED = "skipped"


class ActionType(str, enum.Enum):
    CLASSIFIED = "classified"
    LABELED = "labeled"
    MARKED_READ = "marked_read"
    REPLIED = "replied"
    ERROR = "error"


class ProcessedEmail(Base):
    """One row per Gmail message the agent has looked at. `message_id` is the
    dedup key: a message is only ever processed once, and a thread is only
    ever auto-replied to once (guarded by `replied`).
    """

    __tablename__ = "processed_emails"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    message_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    thread_id: Mapped[str] = mapped_column(String(64), index=True)
    sender: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(998), default="")
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    label: Mapped[str] = mapped_column(String(64))
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    should_reply: Mapped[bool] = mapped_column(Boolean, default=False)
    replied: Mapped[bool] = mapped_column(Boolean, default=False)
    reply_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[ProcessingStatus] = mapped_column(Enum(ProcessingStatus), default=ProcessingStatus.SUCCESS)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)

    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    action_logs: Mapped[list["ActionLog"]] = relationship(back_populates="email", cascade="all, delete-orphan")


class ActionLog(Base):
    """Fine-grained audit trail of every action taken for a message."""

    __tablename__ = "action_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email_id: Mapped[int] = mapped_column(ForeignKey("processed_emails.id"))
    action: Mapped[ActionType] = mapped_column(Enum(ActionType))
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    email: Mapped[ProcessedEmail] = relationship(back_populates="action_logs")
