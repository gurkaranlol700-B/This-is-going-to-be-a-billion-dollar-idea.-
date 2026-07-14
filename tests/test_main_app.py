"""Smoke test: the FastAPI app boots end-to-end (lifespan wiring, label
bootstrap, poller startup) with Gmail/Gemini mocked out, and /health responds.
"""

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


def test_health_endpoint_with_mocked_gmail_and_gemini():
    fake_service = MagicMock()
    fake_service.users.return_value.labels.return_value.list.return_value.execute.return_value = {"labels": []}
    fake_service.users.return_value.labels.return_value.create.return_value.execute.return_value = {
        "id": "label-id"
    }
    fake_service.users.return_value.messages.return_value.list.return_value.execute.return_value = {"messages": []}

    with (
        patch("app.main.get_gmail_service", return_value=fake_service),
        patch("app.main.GeminiClient", return_value=MagicMock()),
    ):
        from app.main import app

        with TestClient(app) as client:
            response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
