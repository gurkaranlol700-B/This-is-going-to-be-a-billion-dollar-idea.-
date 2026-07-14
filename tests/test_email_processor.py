from datetime import datetime, timezone
from unittest.mock import MagicMock, call

from app.config.label_config import load_label_taxonomy
from app.config.settings import get_settings
from app.database import crud
from app.database.session import session_scope
from app.gemini.schemas import EmailAnalysis
from app.models.email import EmailMessage
from app.services.email_processor import EmailProcessor


def _make_email(message_id="msg-1", thread_id="thread-1", gmail_label_ids=None) -> EmailMessage:
    return EmailMessage(
        message_id=message_id,
        thread_id=thread_id,
        sender="friend@example.com",
        subject="Hey!",
        snippet="Are we still on for lunch?",
        body_text="Are we still on for lunch?",
        received_at=datetime.now(timezone.utc),
        thread_history=[],
        gmail_label_ids=gmail_label_ids or ["INBOX", "UNREAD"],
    )


def _make_processor(gmail: MagicMock, gemini: MagicMock) -> EmailProcessor:
    taxonomy = load_label_taxonomy()
    label_manager = MagicMock()
    label_manager.get_id.side_effect = lambda key: f"label-id-{key}"
    label_manager.get_processed_label_id.return_value = "label-id-processed"
    return EmailProcessor(gmail, gemini, label_manager, taxonomy, get_settings())


def test_personal_email_gets_labeled_and_replied():
    email = _make_email()
    gmail = MagicMock()
    gmail.list_candidate_message_ids.return_value = ["msg-1"]
    gmail.get_message.return_value = email

    gemini = MagicMock()
    gemini.analyze.return_value = EmailAnalysis(
        label="Personal", confidence=0.9, should_reply=True, reply="Yes, see you at noon!"
    )

    processor = _make_processor(gmail, gemini)
    processed_count = processor.run_once()

    assert processed_count == 1
    assert call("msg-1", "label-id-Personal") in gmail.add_label.call_args_list
    assert call("msg-1", "label-id-processed") in gmail.add_label.call_args_list
    gmail.mark_as_read.assert_not_called()
    gmail.reply_to_thread.assert_called_once_with("msg-1", "thread-1", "Yes, see you at noon!")

    with session_scope() as session:
        assert crud.is_processed(session, "msg-1")


def test_promotional_email_marks_as_read_no_reply():
    email = _make_email(message_id="msg-2", thread_id="thread-2")
    gmail = MagicMock()
    gmail.list_candidate_message_ids.return_value = ["msg-2"]
    gmail.get_message.return_value = email

    gemini = MagicMock()
    gemini.analyze.return_value = EmailAnalysis(label="Promotional", confidence=0.95, should_reply=False, reply=None)

    processor = _make_processor(gmail, gemini)
    processor.run_once()

    assert call("msg-2", "label-id-Promotional") in gmail.add_label.call_args_list
    gmail.mark_as_read.assert_called_once_with("msg-2")
    gmail.reply_to_thread.assert_not_called()


def test_personal_email_not_replied_when_already_answered_in_thread():
    """If a newer message exists in the thread (the user already replied), the
    agent labels but does NOT auto-reply."""
    email = _make_email(message_id="msg-1b", thread_id="thread-1b")
    email.is_last_in_thread = False
    gmail = MagicMock()
    gmail.list_candidate_message_ids.return_value = ["msg-1b"]
    gmail.get_message.return_value = email

    gemini = MagicMock()
    gemini.analyze.return_value = EmailAnalysis(
        label="Personal", confidence=0.9, should_reply=True, reply="Sure!"
    )

    processor = _make_processor(gmail, gemini)
    processor.run_once()

    assert call("msg-1b", "label-id-Personal") in gmail.add_label.call_args_list
    gmail.reply_to_thread.assert_not_called()


def test_client_email_never_auto_replies_even_if_model_says_so():
    """Guards the confirmed business rule: only Personal auto-replies, even if
    Gemini's should_reply flag comes back true for a non-eligible label."""
    email = _make_email(message_id="msg-3", thread_id="thread-3")
    gmail = MagicMock()
    gmail.list_candidate_message_ids.return_value = ["msg-3"]
    gmail.get_message.return_value = email

    gemini = MagicMock()
    gemini.analyze.return_value = EmailAnalysis(
        label="Client", confidence=0.8, should_reply=True, reply="I'll get back to you."
    )

    processor = _make_processor(gmail, gemini)
    processor.run_once()

    gmail.reply_to_thread.assert_not_called()


def test_already_processed_message_is_skipped_on_next_poll():
    email = _make_email(message_id="msg-4", thread_id="thread-4")
    gmail = MagicMock()
    gmail.list_candidate_message_ids.return_value = ["msg-4"]
    gmail.get_message.return_value = email

    gemini = MagicMock()
    gemini.analyze.return_value = EmailAnalysis(label="Junk", confidence=0.7, should_reply=False, reply=None)

    processor = _make_processor(gmail, gemini)
    processor.run_once()
    assert gemini.analyze.call_count == 1

    processed_count = processor.run_once()
    assert processed_count == 0
    assert gemini.analyze.call_count == 1


def test_gmail_category_promotions_uses_fast_path_no_gemini_call():
    """A Gmail-tagged promotion is labeled without spending a Gemini call."""
    email = _make_email(
        message_id="msg-5", thread_id="thread-5", gmail_label_ids=["INBOX", "UNREAD", "CATEGORY_PROMOTIONS"]
    )
    gmail = MagicMock()
    gmail.list_candidate_message_ids.return_value = ["msg-5"]
    gmail.get_message.return_value = email

    gemini = MagicMock()

    processor = _make_processor(gmail, gemini)
    processor.run_once()

    gemini.analyze.assert_not_called()
    assert call("msg-5", "label-id-Promotional") in gmail.add_label.call_args_list
    gmail.mark_as_read.assert_called_once_with("msg-5")
    gmail.reply_to_thread.assert_not_called()


def test_failed_email_is_retried_then_given_up():
    """A transient failure must NOT permanently mark the email processed: it is
    retried on subsequent polls, up to max_processing_attempts."""
    email = _make_email(message_id="msg-6", thread_id="thread-6")
    gmail = MagicMock()
    gmail.list_candidate_message_ids.return_value = ["msg-6"]
    gmail.get_message.return_value = email

    gemini = MagicMock()
    gemini.analyze.side_effect = RuntimeError("429 quota exhausted")

    processor = _make_processor(gmail, gemini)
    settings = processor._settings
    max_attempts = settings.max_processing_attempts

    # Each poll retries the still-failing message until the attempt cap is hit.
    for _ in range(max_attempts):
        assert processor.run_once() == 1

    with session_scope() as session:
        assert crud.get_attempts(session, "msg-6") == max_attempts
        assert not crud.is_processed(session, "msg-6")

    # Once the cap is reached, the poller stops retrying it.
    assert processor.run_once() == 0
