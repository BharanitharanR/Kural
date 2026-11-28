import os
os.environ["PLANNER_PROVIDER"] = "mock"

from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_photo_to_son_plan():
    response = client.post("/v1/plan", json={"text": "Take a photo and send it to my son"})
    assert response.status_code == 200
    payload = response.json()
    assert [action["name"] for action in payload["actions"]] == ["capture_photo", "send_photo"]
    assert payload["actions"][1]["arguments"]["recipient_relationship"] == "son"
    assert payload["actions"][1]["requires_confirmation"] is True


def test_missing_recipient_asks_clarification():
    response = client.post("/v1/plan", json={"text": "Take a photo and send it"})
    assert response.status_code == 200
    assert response.json()["needs_clarification"] is True
    assert response.json()["actions"] == []
