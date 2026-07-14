"""Thin, typed wrapper around the Gmail API surface the agent needs:
listing unread mail, fetching message/thread content, labeling, marking as
read, and sending a properly-threaded reply.
"""

import base64
import logging
from datetime import datetime, timezone
from email.mime.text import MIMEText
from email.utils import parseaddr

from googleapiclient.discovery import Resource
from googleapiclient.errors import HttpError

from app.models.email import EmailMessage, ThreadMessage
from app.utils.retry import with_retry

logger = logging.getLogger(__name__)


def _get_header(headers: list[dict], name: str) -> str:
    for header in headers:
        if header.get("name", "").lower() == name.lower():
            return header.get("value", "")
    return ""


def _extract_body_text(payload: dict) -> str:
    """Walks a Gmail message payload to find the first text/plain part."""
    if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", errors="replace")

    for part in payload.get("parts", []) or []:
        text = _extract_body_text(part)
        if text:
            return text

    return ""


class GmailClient:
    """Stateful wrapper around a Gmail API `Resource`, scoped to the authenticated user."""

    def __init__(self, service: Resource):
        self._service = service
        self._my_email: str | None = None

    @with_retry(exceptions=(HttpError,))
    def get_my_email(self) -> str:
        if self._my_email is None:
            profile = self._service.users().getProfile(userId="me").execute()
            self._my_email = profile["emailAddress"]
        return self._my_email

    @with_retry(exceptions=(HttpError,))
    def list_candidate_message_ids(
        self, max_results: int = 25, exclude_label: str | None = None, newer_than_days: int | None = None
    ) -> list[str]:
        """Lists recent inbox message ids the agent hasn't handled yet.

        Deliberately does NOT filter on `is:unread`: an email that was opened
        (marked read) before the agent's next poll must still be processed.
        Dedup is instead driven by `exclude_label` (the AI-Processed marker),
        and `newer_than_days` bounds how far back to look so a fresh database
        never triggers a scan of the entire inbox history.
        """
        query = "in:inbox"
        if newer_than_days:
            query += f" newer_than:{newer_than_days}d"
        if exclude_label:
            query += f' -label:"{exclude_label}"'
        response = (
            self._service.users()
            .messages()
            .list(userId="me", q=query, maxResults=max_results)
            .execute()
        )
        return [m["id"] for m in response.get("messages", [])]

    @with_retry(exceptions=(HttpError,))
    def _get_raw_message(self, message_id: str) -> dict:
        return self._service.users().messages().get(userId="me", id=message_id, format="full").execute()

    def get_message(self, message_id: str, thread_history_limit: int = 5) -> EmailMessage:
        raw = self._get_raw_message(message_id)
        headers = raw.get("payload", {}).get("headers", [])

        subject = _get_header(headers, "Subject")
        sender = _get_header(headers, "From")
        body_text = _extract_body_text(raw.get("payload", {})) or raw.get("snippet", "")
        received_at = datetime.fromtimestamp(int(raw["internalDate"]) / 1000, tz=timezone.utc) if raw.get(
            "internalDate"
        ) else None

        thread_id = raw["threadId"]
        thread = self._get_raw_thread(thread_id)
        history = self._build_thread_history(thread, exclude_message_id=message_id, limit=thread_history_limit)

        # Whether this message is the newest in its thread. Gmail returns thread
        # messages in ascending date order, so if it isn't last, someone (the
        # user or the other party) already sent a later message — and the agent
        # must not barge in with an auto-reply.
        thread_messages = thread.get("messages", [])
        is_last_in_thread = bool(thread_messages) and thread_messages[-1]["id"] == message_id

        return EmailMessage(
            message_id=message_id,
            thread_id=thread_id,
            sender=sender,
            subject=subject,
            snippet=raw.get("snippet", ""),
            body_text=body_text,
            received_at=received_at,
            thread_history=history,
            gmail_label_ids=raw.get("labelIds", []),
            is_last_in_thread=is_last_in_thread,
        )

    @with_retry(exceptions=(HttpError,))
    def _get_raw_thread(self, thread_id: str) -> dict:
        return self._service.users().threads().get(userId="me", id=thread_id, format="full").execute()

    def _build_thread_history(self, thread: dict, exclude_message_id: str, limit: int) -> list[ThreadMessage]:
        messages = [m for m in thread.get("messages", []) if m["id"] != exclude_message_id]
        my_email = self.get_my_email()

        history = []
        for message in messages[-limit:]:
            headers = message.get("payload", {}).get("headers", [])
            sender = _get_header(headers, "From")
            history.append(
                ThreadMessage(
                    sender=sender,
                    snippet=message.get("snippet", ""),
                    is_from_me=my_email.lower() in sender.lower(),
                )
            )
        return history

    @with_retry(exceptions=(HttpError,))
    def add_label(self, message_id: str, label_id: str) -> None:
        self._service.users().messages().modify(
            userId="me", id=message_id, body={"addLabelIds": [label_id]}
        ).execute()

    @with_retry(exceptions=(HttpError,))
    def mark_as_read(self, message_id: str) -> None:
        self._service.users().messages().modify(
            userId="me", id=message_id, body={"removeLabelIds": ["UNREAD"]}
        ).execute()

    @with_retry(exceptions=(HttpError,))
    def reply_to_thread(self, original_message_id: str, thread_id: str, reply_text: str) -> str:
        """Sends `reply_text` as a properly-threaded reply to `original_message_id`.

        Unlike the n8n workflow (which referenced a hardcoded, stale message
        ID for every reply), the message being replied to is always the one
        that was actually just classified.
        """
        original = self._get_raw_message(original_message_id)
        headers = original.get("payload", {}).get("headers", [])

        to_address = parseaddr(_get_header(headers, "From"))[1]
        original_message_rfc_id = _get_header(headers, "Message-ID")
        subject = _get_header(headers, "Subject")
        if not subject.lower().startswith("re:"):
            subject = f"Re: {subject}"

        mime_message = MIMEText(reply_text)
        mime_message["To"] = to_address
        mime_message["From"] = self.get_my_email()
        mime_message["Subject"] = subject
        if original_message_rfc_id:
            mime_message["In-Reply-To"] = original_message_rfc_id
            mime_message["References"] = original_message_rfc_id

        raw = base64.urlsafe_b64encode(mime_message.as_bytes()).decode("utf-8")
        sent = (
            self._service.users()
            .messages()
            .send(userId="me", body={"raw": raw, "threadId": thread_id})
            .execute()
        )
        logger.info("Sent reply on thread %s (new message id %s)", thread_id, sent["id"])
        return sent["id"]


def build_client(service: Resource) -> GmailClient:
    return GmailClient(service)
