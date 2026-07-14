from datetime import datetime, timezone

from app.database import crud
from app.database.models import ProcessingStatus
from app.database.session import session_scope


def test_is_processed_true_after_record():
    with session_scope() as session:
        assert not crud.is_processed(session, "abc")
        crud.record_email(
            session,
            message_id="abc",
            thread_id="t1",
            sender="a@example.com",
            subject="hi",
            received_at=datetime.now(timezone.utc),
            label="Personal",
            confidence=0.9,
            should_reply=True,
            replied=True,
            reply_text="hey",
            status=ProcessingStatus.SUCCESS,
        )

    with session_scope() as session:
        assert crud.is_processed(session, "abc")


def test_thread_already_replied_guard():
    with session_scope() as session:
        assert not crud.thread_already_replied(session, "thread-x")
        crud.record_email(
            session,
            message_id="m1",
            thread_id="thread-x",
            sender="a@example.com",
            subject="hi",
            received_at=None,
            label="Personal",
            confidence=0.9,
            should_reply=True,
            replied=True,
            reply_text="hey",
            status=ProcessingStatus.SUCCESS,
        )

    with session_scope() as session:
        assert crud.thread_already_replied(session, "thread-x")


def test_should_skip_true_only_after_success_or_attempt_cap():
    # A failed row is NOT skipped (it should be retried)...
    with session_scope() as session:
        crud.record_failure(
            session, message_id="m-fail", thread_id="t", sender="a@example.com",
            subject="s", received_at=None, error_message="boom",
        )
    with session_scope() as session:
        assert not crud.should_skip(session, "m-fail", max_attempts=5)

    # ...until it has failed max_attempts times.
    with session_scope() as session:
        for _ in range(4):
            crud.record_failure(
                session, message_id="m-fail", thread_id="t", sender="a@example.com",
                subject="s", received_at=None, error_message="boom",
            )
    with session_scope() as session:
        assert crud.get_attempts(session, "m-fail") == 5
        assert crud.should_skip(session, "m-fail", max_attempts=5)


def test_record_email_upserts_instead_of_duplicating():
    with session_scope() as session:
        crud.record_email(
            session, message_id="dup-1", thread_id="t", sender="a@example.com", subject="s",
            received_at=None, label="Junk", confidence=0.5, should_reply=False, replied=False,
            reply_text=None, status=ProcessingStatus.SUCCESS,
        )
        crud.record_email(
            session, message_id="dup-1", thread_id="t", sender="a@example.com", subject="s",
            received_at=None, label="Personal", confidence=0.99, should_reply=True, replied=True,
            reply_text="hi", status=ProcessingStatus.SUCCESS,
        )

    with session_scope() as session:
        matching = [e for e in crud.get_recent_emails(session, limit=10) if e.message_id == "dup-1"]
        assert len(matching) == 1
        assert matching[0].label == "Personal"
