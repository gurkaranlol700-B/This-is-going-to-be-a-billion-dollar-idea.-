"""Gemini client.

A single structured-output call classifies the email AND decides/drafts a
reply in one shot — replacing the n8n workflow's two separate LLM calls (a
LangChain text classifier, then a second free-text "Message a model" call)
with one cheaper, schema-validated call.
"""

import json
import logging

from google import genai
from google.genai import types

from app.config.label_config import load_label_taxonomy
from app.config.settings import get_settings
from app.gemini.schemas import EmailAnalysis
from app.models.email import EmailMessage
from app.utils.retry import with_retry

logger = logging.getLogger(__name__)

_PROMPT_RELATIVE_PATH = "app/prompts/classify_and_reply.txt"


def _load_prompt_template() -> str:
    settings = get_settings()
    return (settings.project_root / _PROMPT_RELATIVE_PATH).read_text(encoding="utf-8")


def _format_thread_history(email: EmailMessage) -> str:
    if not email.thread_history:
        return "(no prior messages in this thread)"
    lines = [f"- {'You' if m.is_from_me else m.sender}: {m.snippet}" for m in email.thread_history]
    return "\n".join(lines)


def _format_label_descriptions() -> str:
    return "\n".join(f"- {label.key}: {label.description}" for label in load_label_taxonomy().labels)


def build_prompt(email: EmailMessage) -> str:
    taxonomy = load_label_taxonomy()
    auto_reply_labels = ", ".join(label.key for label in taxonomy.labels if label.auto_reply_eligible) or "(none)"

    return _load_prompt_template().format(
        label_descriptions=_format_label_descriptions(),
        auto_reply_labels=auto_reply_labels,
        subject=email.subject or "(no subject)",
        sender=email.sender,
        body=(email.body_text or email.snippet or "(empty)").strip(),
        thread_history=_format_thread_history(email),
    )


class GeminiClient:
    def __init__(self) -> None:
        self._settings = get_settings()
        self._client = genai.Client(api_key=self._settings.gemini_api_key)

    @with_retry(exceptions=(Exception,))
    def _generate_and_validate(self, prompt: str) -> EmailAnalysis:
        response = self._client.models.generate_content(
            model=self._settings.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=self._settings.gemini_temperature,
                max_output_tokens=self._settings.gemini_max_output_tokens,
                response_mime_type="application/json",
                response_schema=EmailAnalysis,
            ),
        )
        data = json.loads(response.text)
        return EmailAnalysis.model_validate(data)

    def analyze(self, email: EmailMessage) -> EmailAnalysis:
        prompt = build_prompt(email)
        analysis = self._generate_and_validate(prompt)
        logger.debug("Gemini analysis for %s: %s", email.message_id, analysis.model_dump())
        return analysis
