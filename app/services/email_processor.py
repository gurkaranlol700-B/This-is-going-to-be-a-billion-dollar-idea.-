"""Orchestrates the end-to-end pipeline for one email: fetch -> classify ->
label -> (maybe) reply -> persist -> log. Each message is processed in its
own try/except so one failure can never take down a whole poll cycle.
"""

import logging

from app.config.label_config import LabelTaxonomy
from app.config.settings import Settings
from app.database.crud import (
    log_action,
    record_email,
    record_failure,
    should_skip,
    thread_already_replied,
)
from app.database.models import ActionType, ProcessingStatus
from app.database.session import session_scope
from app.gemini.client import GeminiClient
from app.gemini.schemas import EmailAnalysis
from app.gmail.client import GmailClient
from app.gmail.labels import LabelManager
from app.models.email import EmailMessage

logger = logging.getLogger(__name__)


class EmailProcessor:
    def __init__(
        self,
        gmail_client: GmailClient,
        gemini_client: GeminiClient,
        label_manager: LabelManager,
        taxonomy: LabelTaxonomy,
        settings: Settings,
    ):
        self._gmail = gmail_client
        self._gemini = gemini_client
        self._labels = label_manager
        self._taxonomy = taxonomy
        self._settings = settings

    def run_once(self) -> int:
        """Processes every currently-unread inbox message not already handled.

        Returns the number of messages actually processed this cycle.
        """
        try:
            message_ids = self._gmail.list_candidate_message_ids(
                exclude_label=self._settings.processed_label_name,
                newer_than_days=self._settings.process_window_days,
            )
        except Exception:
            logger.exception("Failed to list candidate messages from Gmail")
            return 0

        processed_count = 0
        for message_id in message_ids:
            with session_scope() as session:
                skip = should_skip(session, message_id, self._settings.max_processing_attempts)
            if skip:
                continue

            self._process_message(message_id)
            processed_count += 1

        return processed_count

    def reprocess(self, message_id: str) -> None:
        """Force-processes a single message regardless of dedup state.

        Used by the admin API for manual reprocessing/debugging.
        """
        self._process_message(message_id)

    def _classify(self, email: EmailMessage) -> EmailAnalysis:
        """Classifies an email, using Gmail's own category labels as a
        Gemini-free fast-path where possible.

        Gmail already sorts a large share of inbox mail into `CATEGORY_*`
        buckets. For the high-confidence, never-reply ones (promotions, social)
        we map directly to our taxonomy and skip the LLM entirely — cutting
        Gemini usage (and free-tier quota pressure) substantially.
        """
        for category_id, label_key in self._taxonomy.gmail_category_shortcuts.items():
            if category_id in email.gmail_label_ids:
                logger.debug("Fast-path %s -> %s (no Gemini call)", category_id, label_key)
                return EmailAnalysis(label=label_key, confidence=1.0, should_reply=False, reply=None)

        return self._gemini.analyze(email)

    def _process_message(self, message_id: str) -> None:
        email: EmailMessage | None = None
        try:
            email = self._gmail.get_message(message_id, thread_history_limit=self._settings.thread_history_messages)
            analysis = self._classify(email)
            label_def = self._taxonomy.get(analysis.label)
            label_id = self._labels.get_id(analysis.label)

            self._gmail.add_label(message_id, label_id)
            if label_def.mark_as_read:
                self._gmail.mark_as_read(message_id)

            with session_scope() as session:
                already_replied = thread_already_replied(session, email.thread_id)

            should_reply = bool(
                analysis.should_reply
                and label_def.auto_reply_eligible
                and analysis.reply
                and not already_replied
                # Don't barge in if the user (or the sender) already sent a
                # newer message in this thread.
                and email.is_last_in_thread
            )
            if should_reply:
                self._gmail.reply_to_thread(message_id, email.thread_id, analysis.reply)

            # Stamp the restart-proof dedup marker as the final Gmail action, so
            # a message is only ever excluded from future polls once every other
            # action (label, reply) has already succeeded.
            processed_label_id = self._labels.get_processed_label_id()
            if processed_label_id:
                self._gmail.add_label(message_id, processed_label_id)

            with session_scope() as session:
                record = record_email(
                    session,
                    message_id=message_id,
                    thread_id=email.thread_id,
                    sender=email.sender,
                    subject=email.subject,
                    received_at=email.received_at,
                    label=analysis.label,
                    confidence=analysis.confidence,
                    should_reply=should_reply,
                    replied=should_reply,
                    reply_text=analysis.reply if should_reply else None,
                    status=ProcessingStatus.SUCCESS,
                )
                log_action(
                    session, record, ActionType.CLASSIFIED, f"label={analysis.label} confidence={analysis.confidence:.2f}"
                )
                log_action(session, record, ActionType.LABELED, label_def.gmail_label_name)
                if label_def.mark_as_read:
                    log_action(session, record, ActionType.MARKED_READ)
                if should_reply:
                    log_action(session, record, ActionType.REPLIED, analysis.reply)

            logger.info("Processed %s -> label=%s replied=%s", message_id, analysis.label, should_reply)

        except Exception as exc:
            logger.exception("Failed to process message %s", message_id)
            with session_scope() as session:
                record_failure(
                    session,
                    message_id=message_id,
                    thread_id=email.thread_id if email else "",
                    sender=email.sender if email else "",
                    subject=email.subject if email else "",
                    received_at=email.received_at if email else None,
                    error_message=str(exc),
                )
