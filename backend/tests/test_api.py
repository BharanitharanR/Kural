import os
os.environ["PLANNER_PROVIDER"] = "mock"

from fastapi.testclient import TestClient
from app.main import app
import app.main as main_module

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


def test_live_token_requires_gemini_key(monkeypatch):
    monkeypatch.setattr(main_module.settings, "gemini_api_key", None)
    response = client.post("/v1/live-token")
    assert response.status_code == 503
    assert "GEMINI_API_KEY" in response.json()["detail"]


def test_live_token_contract(monkeypatch):
    async def fake_mint_live_token(api_key, model):
        return {
            "token": "auth_tokens/test-token",
            "model": model,
            "expires_at": "2026-11-29T00:30:00+00:00",
        }

    monkeypatch.setattr(main_module, "mint_live_token", fake_mint_live_token)
    monkeypatch.setattr(main_module.settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(main_module.settings, "gemini_live_model", "gemini-3.8-live")

    response = client.post("/v1/live-token")
    assert response.status_code == 200
    assert response.json()["token"] == "auth_tokens/test-token"
    assert response.json()["model"] == "gemini-3.8-live"


def test_live_token_keeps_client_tools(monkeypatch):
    """The token must lock only the listed fields so the tablet's tools and prompt still apply."""
    import app.live_token as live_token

    captured = {}

    class FakeTokens:
        def create(self, config):
            captured.update(config)
            class T:
                name = "auth_tokens/x"
            return T()

    class FakeClient:
        def __init__(self, **kwargs):
            self.auth_tokens = FakeTokens()

    monkeypatch.setattr(live_token.genai, "Client", FakeClient)
    result = live_token._create_token_sync("key", "gemini-3.8-live")
    assert result["token"] == "auth_tokens/x"
    assert captured["lock_additional_fields"] == []
    assert captured["live_connect_constraints"]["model"] == "gemini-3.8-live"


def test_tanglish_demo_phrase_in_mock():
    response = client.post("/v1/plan", json={"text": "Kural, photo eduthu en paiyanukku anuppu"})
    payload = response.json()
    assert [a["name"] for a in payload["actions"]] == ["capture_photo", "send_photo"]
    assert payload["actions"][1]["arguments"]["recipient_relationship"] == "son"


def test_tamil_script_daughter_in_mock():
    response = client.post("/v1/plan", json={"text": "போட்டோ எடுத்து என் மகளுக்கு அனுப்பு"})
    assert response.json()["actions"][1]["arguments"]["recipient_relationship"] == "daughter"


def test_output_schema_declares_argument_keys():
    from app.adk_agent import OUTPUT_SCHEMA
    args = OUTPUT_SCHEMA["properties"]["actions"]["items"]["properties"]["arguments"]
    assert {"recipient_relationship", "text", "time", "app_name", "destination"} <= set(args["properties"])


def test_transient_errors_are_detected():
    from app.adk_agent import _is_transient
    inner = RuntimeError("503 UNAVAILABLE. This model is currently experiencing high demand.")
    outer = RuntimeError("Dynamic node kural_planner failed")
    outer.__cause__ = inner
    assert _is_transient(outer)
    assert not _is_transient(ValueError("400 INVALID_ARGUMENT"))


def test_planner_falls_back_when_primary_is_busy(monkeypatch):
    import asyncio
    import app.adk_agent as adk

    monkeypatch.setenv("GEMINI_MODEL", "primary")
    monkeypatch.setenv("GEMINI_FALLBACK_MODELS", "backup")
    planner = adk.ADKPlanner(call_timeout_seconds=1)
    calls = []

    async def fake_once(text, rid, runner):
        model = runner.agent.model
        calls.append(model)
        if model == "primary":
            raise RuntimeError("503 UNAVAILABLE high demand")
        return '{"ok": true}'

    async def no_sleep(_):
        return None

    monkeypatch.setattr(planner, "_plan_once", fake_once)
    monkeypatch.setattr(adk.asyncio, "sleep", no_sleep)
    assert asyncio.run(planner.plan("x", "r")) == '{"ok": true}'
    assert calls == ["primary", "primary", "backup"]
