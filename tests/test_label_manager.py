from unittest.mock import MagicMock

from app.config.label_config import LabelDefinition, LabelTaxonomy
from app.gmail.labels import LabelManager


def _taxonomy() -> LabelTaxonomy:
    return LabelTaxonomy(
        labels=[
            LabelDefinition(
                key="Personal", gmail_label_name="Personal", description="d",
                auto_reply_eligible=True, mark_as_read=False,
            ),
            LabelDefinition(
                key="Junk", gmail_label_name="Junk", description="d",
                auto_reply_eligible=False, mark_as_read=False,
            ),
        ]
    )


def test_ensure_labels_creates_missing_and_reuses_existing():
    service = MagicMock()
    service.users.return_value.labels.return_value.list.return_value.execute.return_value = {
        "labels": [{"name": "Personal", "id": "existing-id-1", "type": "user"}]
    }
    service.users.return_value.labels.return_value.create.return_value.execute.return_value = {"id": "new-id-2"}

    manager = LabelManager(service, _taxonomy())
    resolved = manager.ensure_labels()

    assert resolved["Personal"] == "existing-id-1"
    assert resolved["Junk"] == "new-id-2"
    service.users.return_value.labels.return_value.create.assert_called_once()
    # Exact name match => no rename needed.
    service.users.return_value.labels.return_value.patch.assert_not_called()
    assert manager.get_id("Personal") == "existing-id-1"
    assert manager.get_id("Junk") == "new-id-2"


def test_ensure_labels_creates_hidden_processed_marker():
    service = MagicMock()
    service.users.return_value.labels.return_value.list.return_value.execute.return_value = {
        "labels": [
            {"name": "Personal", "id": "id-personal", "type": "user"},
            {"name": "Junk", "id": "id-junk", "type": "user"},
        ]
    }
    service.users.return_value.labels.return_value.create.return_value.execute.return_value = {"id": "id-processed"}

    manager = LabelManager(service, _taxonomy(), processed_label_name="AI-Processed")
    manager.ensure_labels()

    # The hidden dedup label didn't exist, so it was created (hidden visibility).
    assert manager.get_processed_label_id() == "id-processed"
    create_body = service.users.return_value.labels.return_value.create.call_args.kwargs["body"]
    assert create_body["name"] == "AI-Processed"
    assert create_body["labelListVisibility"] == "labelHide"


def test_ensure_labels_reuses_and_renames_case_variant():
    """A leftover lowercase label (e.g. from a prior n8n workflow) is reused
    case-insensitively and renamed in place to the configured casing."""
    service = MagicMock()
    service.users.return_value.labels.return_value.list.return_value.execute.return_value = {
        "labels": [
            {"name": "personal", "id": "old-id-1", "type": "user"},
            {"name": "junk", "id": "old-id-2", "type": "user"},
        ]
    }

    manager = LabelManager(service, _taxonomy())
    resolved = manager.ensure_labels()

    assert resolved["Personal"] == "old-id-1"
    assert resolved["Junk"] == "old-id-2"
    service.users.return_value.labels.return_value.create.assert_not_called()
    # Both existing labels differ only in casing => both renamed, none created.
    assert service.users.return_value.labels.return_value.patch.call_count == 2
