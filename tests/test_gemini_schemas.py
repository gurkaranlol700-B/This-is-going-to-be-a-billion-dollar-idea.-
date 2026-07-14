import pytest
from pydantic import ValidationError

from app.gemini.schemas import EmailAnalysis


def test_valid_personal_analysis():
    analysis = EmailAnalysis(label="Personal", confidence=0.92, should_reply=True, reply="Sounds good, see you then!")
    assert analysis.label == "Personal"
    assert analysis.reply == "Sounds good, see you then!"


def test_unknown_label_rejected():
    with pytest.raises(ValidationError):
        EmailAnalysis(label="NotARealLabel", confidence=0.5, should_reply=False, reply=None)


def test_confidence_out_of_range_rejected():
    with pytest.raises(ValidationError):
        EmailAnalysis(label="Junk", confidence=1.5, should_reply=False, reply=None)


def test_blank_reply_normalized_to_none():
    analysis = EmailAnalysis(label="Junk", confidence=0.8, should_reply=False, reply="   ")
    assert analysis.reply is None
