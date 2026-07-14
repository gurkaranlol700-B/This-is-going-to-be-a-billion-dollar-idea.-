"""Ensures configured Gmail labels exist, creating any that are missing.

Replaces the n8n workflow's hardcoded, opaque `Label_<id>` constants with a
name-based lookup that is portable across Gmail accounts and self-heals if a
label is ever deleted.

Gmail treats label names as case-insensitive for uniqueness, so matching is
done case-insensitively: an existing label like `promotional` (e.g. left over
from a prior workflow) is reused for the configured `Promotional` rather than
triggering a duplicate-name conflict, and is renamed in place to the tidy
configured casing.
"""

import logging

from googleapiclient.discovery import Resource
from googleapiclient.errors import HttpError

from app.config.label_config import LabelTaxonomy
from app.utils.retry import with_retry

logger = logging.getLogger(__name__)


class LabelManager:
    """Resolves label keys (e.g. "Personal") to live Gmail label IDs."""

    def __init__(self, service: Resource, taxonomy: LabelTaxonomy, processed_label_name: str | None = None):
        self._service = service
        self._taxonomy = taxonomy
        self._processed_label_name = processed_label_name
        self._name_to_id: dict[str, str] = {}
        self._processed_label_id: str | None = None

    @with_retry(exceptions=(HttpError,))
    def _fetch_existing_labels(self) -> list[dict]:
        response = self._service.users().labels().list(userId="me").execute()
        return response.get("labels", [])

    @staticmethod
    def _index_by_lower_name(labels: list[dict]) -> dict[str, dict]:
        return {label["name"].lower(): label for label in labels}

    @with_retry(exceptions=(HttpError,))
    def _create_label(self, name: str, hidden: bool = False) -> str:
        body = {
            "name": name,
            "labelListVisibility": "labelHide" if hidden else "labelShow",
            "messageListVisibility": "hide" if hidden else "show",
        }
        created = self._service.users().labels().create(userId="me", body=body).execute()
        return created["id"]

    @with_retry(exceptions=(HttpError,))
    def _rename_label(self, label_id: str, new_name: str) -> None:
        self._service.users().labels().patch(userId="me", id=label_id, body={"name": new_name}).execute()

    def ensure_labels(self) -> dict[str, str]:
        """Make sure every configured label exists in Gmail; return key -> label_id."""
        existing = self._index_by_lower_name(self._fetch_existing_labels())
        resolved: dict[str, str] = {}

        for label in self._taxonomy.labels:
            desired_name = label.gmail_label_name
            match = existing.get(desired_name.lower())

            if match is None:
                logger.info("Gmail label '%s' not found, creating it", desired_name)
                label_id = self._create_or_get_label(desired_name)
            else:
                label_id = match["id"]
                # Reuse the existing label, tidying its casing if it differs
                # (e.g. a leftover lowercase `promotional` -> `Promotional`).
                if match["type"] == "user" and match["name"] != desired_name:
                    logger.info("Renaming Gmail label '%s' -> '%s'", match["name"], desired_name)
                    self._rename_label(label_id, desired_name)

            resolved[label.key] = label_id

        self._name_to_id = resolved

        if self._processed_label_name:
            match = existing.get(self._processed_label_name.lower())
            if match is None:
                logger.info("Creating hidden dedup label '%s'", self._processed_label_name)
                self._processed_label_id = self._create_or_get_label(self._processed_label_name, hidden=True)
            else:
                self._processed_label_id = match["id"]

        return resolved

    def _create_or_get_label(self, name: str, hidden: bool = False) -> str:
        """Creates a label, tolerating the 409 Gmail returns when the name was
        created concurrently. On conflict we re-list (case-insensitively) and
        reuse the existing label; a genuinely unresolvable conflict raises a
        clear, actionable error.
        """
        try:
            return self._create_label(name, hidden=hidden)
        except HttpError as exc:
            if exc.resp.status != 409:
                raise
            refreshed = self._index_by_lower_name(self._fetch_existing_labels())
            match = refreshed.get(name.lower())
            if match is not None:
                logger.info("Gmail label '%s' already existed, reusing it", name)
                return match["id"]
            raise RuntimeError(
                f"Gmail rejected label '{name}' as conflicting with a reserved system label. "
                f"Rename its `gmail_label_name` in app/config/labels.json."
            ) from exc

    def get_id(self, key: str) -> str:
        if key not in self._name_to_id:
            raise KeyError(f"Label '{key}' has not been resolved yet — call ensure_labels() first")
        return self._name_to_id[key]

    def get_processed_label_id(self) -> str | None:
        return self._processed_label_id
