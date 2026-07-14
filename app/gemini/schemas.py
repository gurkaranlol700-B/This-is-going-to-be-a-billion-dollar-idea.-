"""Structured output contract for the Gemini classify+reply call."""

from pydantic import BaseModel, Field, field_validator

from app.config.label_config import load_label_taxonomy


class EmailAnalysis(BaseModel):
    """The single structured response Gemini must return for every email."""

    label: str
    confidence: float = Field(ge=0.0, le=1.0)
    should_reply: bool
    reply: str | None = None

    @field_validator("label")
    @classmethod
    def label_must_be_known(cls, value: str) -> str:
        valid_keys = load_label_taxonomy().keys
        if value not in valid_keys:
            raise ValueError(f"Unknown label '{value}', expected one of {valid_keys}")
        return value

    @field_validator("reply")
    @classmethod
    def blank_reply_is_none(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            return None
        return value
