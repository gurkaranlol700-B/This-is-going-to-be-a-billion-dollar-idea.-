"""Loads the configurable email-label taxonomy from labels.json."""

import json
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel

from app.config.settings import get_settings


class LabelDefinition(BaseModel):
    key: str
    gmail_label_name: str
    description: str
    auto_reply_eligible: bool
    mark_as_read: bool


class LabelTaxonomy(BaseModel):
    labels: list[LabelDefinition]
    # Maps a Gmail system category label id (e.g. "CATEGORY_PROMOTIONS") to one
    # of our label keys, letting the agent classify high-confidence, never-reply
    # mail without spending a Gemini call.
    gmail_category_shortcuts: dict[str, str] = {}

    def get(self, key: str) -> LabelDefinition:
        for label in self.labels:
            if label.key == key:
                return label
        raise KeyError(f"Unknown label key: {key}")

    @property
    def keys(self) -> list[str]:
        return [label.key for label in self.labels]


@lru_cache
def load_label_taxonomy() -> LabelTaxonomy:
    settings = get_settings()
    path = Path(settings.labels_config_path)
    if not path.is_absolute():
        path = settings.project_root / path
    data = json.loads(path.read_text(encoding="utf-8"))
    return LabelTaxonomy.model_validate(data)
