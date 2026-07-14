"""Pydantic domain models for a fetched Gmail message and its thread context."""

from datetime import datetime

from pydantic import BaseModel


class ThreadMessage(BaseModel):
    """A prior message in the same thread, used to give the LLM thread memory."""

    sender: str
    snippet: str
    is_from_me: bool


class EmailMessage(BaseModel):
    """A single Gmail message the agent needs to classify and act on."""

    message_id: str
    thread_id: str
    sender: str
    subject: str
    snippet: str
    body_text: str
    received_at: datetime | None = None
    thread_history: list[ThreadMessage] = []
    # Gmail label ids already on the message (e.g. INBOX, UNREAD, CATEGORY_*),
    # used for the Gemini-free category fast-path.
    gmail_label_ids: list[str] = []
    # True if this is the newest message in its thread. When False, someone has
    # already replied after it, so the agent suppresses its own auto-reply.
    is_last_in_thread: bool = True
