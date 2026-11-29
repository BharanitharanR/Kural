import asyncio

from fastapi.testclient import TestClient

from app.help_rescue import HelpRescueRuntime, PlacesResolver
from app.simulated_calls import SimulatedCalls, simulate_calls


class Places(PlacesResolver):
    """The real resolver (with demo-shop padding), minus the network."""

    async def geocode(self, address):
        return {"lat": 17.45, "lng": 78.35, "address": address}

    async def _nearby_source(self, category, lat, lng, radius_m):
        return []  # nothing listed nearby: the demo shops fill the shortlist


async def no_gemini(prompt):
    raise RuntimeError("no key")  # judges may run without a backend Gemini key: fallbacks must still work


def test_simulated_help_flow_end_to_end(monkeypatch):
    monkeypatch.setenv("HELP_SIMULATE_CALLS", "1")
    monkeypatch.delenv("HELP_DEMO_PROVIDER_PHONE", raising=False)
    monkeypatch.setenv("HELP_CHOICE_TIMEOUT_S", "5")
    assert simulate_calls()
    rt = HelpRescueRuntime(places=Places(), summarize_text=no_gemini)
    m = rt.create_help("fan not working", "electrician", {"address": "Madhapur, Hyderabad"}, "ta-IN")

    async def main():
        task = asyncio.create_task(rt.run_help(m.mission_id, SimulatedCalls(rt, delay_s=0)))
        for _ in range(200):
            await asyncio.sleep(0.01)
            if m.status == "choosing":
                break
        assert [o["name"] for o in m.options] == ["Selvam Electricals", "Sri Murugan Electric Works", "City Power Services"]
        rt.choose(m.mission_id, "rendu")
        await task

    asyncio.run(main())
    assert m.status == "done"
    assert "Sri Murugan Electric Works" in m.result_summary and "முன்னூறு" in m.result_summary


def test_simulated_rescue_flow_finds_the_place_from_what_was_said(monkeypatch):
    monkeypatch.setenv("HELP_SIMULATE_CALLS", "1")
    monkeypatch.delenv("HELP_DEMO_PROVIDER_PHONE", raising=False)
    geocoded = []

    class P(Places):
        async def geocode(self, address):
            geocoded.append(address)
            return await super().geocode(address)

    rt = HelpRescueRuntime(places=P(), summarize_text=no_gemini)
    m = rt.create_call_person("son", "Bharani", "+919800000001", "tyre puncture", "ta-IN")
    asyncio.run(rt.run_call_person(m.mission_id, SimulatedCalls(rt, delay_s=0)))
    assert m.status == "done"
    assert any("Outer Ring Road" in g for g in geocoded)
    assert "இருபது" in m.result_summary or "Selvam" in m.result_summary


def test_web_app_is_served_and_api_still_wins():
    from app.main import app
    client = TestClient(app)
    page = client.get("/")
    assert page.status_code == 200 and "KURAL" in page.text
    assert client.get("/health").json()["status"] == "ok"
