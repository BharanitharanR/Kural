import os
os.environ["PLANNER_PROVIDER"] = "mock"

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_capabilities_are_discoverable():
    response = client.get("/v1/capabilities")
    assert response.status_code == 200

    capabilities = response.json()["capabilities"]
    ids = {item["id"] for item in capabilities}

    assert "camera.capture_photo" in ids
    assert "communication.send_photo" in ids
    assert "human_api.service_provider" in ids


def test_human_api_capability_declares_approval():
    response = client.get("/v1/capabilities")
    human_api = next(
        item for item in response.json()["capabilities"]
        if item["id"] == "human_api.service_provider"
    )

    assert human_api["type"] == "human_api"
    assert human_api["requires_confirmation"] is True
    assert "phone" in human_api["permissions"]
