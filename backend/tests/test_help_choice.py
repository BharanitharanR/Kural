import asyncio

from fastapi.testclient import TestClient

from app.help_rescue import HelpRescueRuntime, ServiceProvider, rank_providers, resolve_choice
from app.main import app


def shops():
    # (name, lat offset, rating, open_now) around 17.45, 78.35
    return [
        ServiceProvider("far", "Far Fixers", "+919800000001", "electrician", 17.48, 78.35, rating=4.9, open_now=True),
        ServiceProvider("near", "Near Electricals", "+919800000002", "electrician", 17.451, 78.35, rating=4.1, open_now=True),
        ServiceProvider("closed", "Closed Co", "+919800000003", "electrician", 17.4505, 78.35, rating=5.0, open_now=False),
    ]


class Places:
    async def geocode(self, address):
        return {"lat": 17.45, "lng": 78.35, "address": address}

    async def nearby(self, category, lat, lng, radius_m=5000):
        return shops()


class Exotel:
    def __init__(self):
        self.called = []

    async def start_call(self, mission_id, phone_number, custom_prompt=None):
        self.called.append(phone_number)
        return {"call_sid": f"sid-{len(self.called)}", "status": "queued"}

    async def wait_for_terminal(self, call_sid, timeout_seconds=60):
        return "completed"


def test_rank_open_then_nearest_then_rating():
    ranked = rank_providers(shops(), 17.45, 78.35)
    assert [p.provider_id for p in ranked] == ["near", "far", "closed"]
    assert ranked[0].distance_m < 200


def test_resolve_choice_words():
    opts = [{"index": 1, "name": "Near Electricals"}, {"index": 2, "name": "Far Fixers"}, {"index": 3, "name": "Closed Co"}]
    assert resolve_choice("2", opts) == "2"
    assert resolve_choice("second one", opts) == "2"
    assert resolve_choice("rendu", opts) == "2"
    assert resolve_choice("மூணு", opts) == "3"
    assert resolve_choice("nee paathuko", opts) == "auto"
    assert resolve_choice("far", opts) == "2"
    assert resolve_choice("4", opts) is None
    assert resolve_choice("banana", opts) is None


def _run_with_choice(choice, monkeypatch, timeout="5"):
    monkeypatch.setenv("HELP_CHOICE_TIMEOUT_S", timeout)
    monkeypatch.delenv("HELP_DEMO_PROVIDER_PHONE", raising=False)
    runtime = HelpRescueRuntime(places=Places())
    mission = runtime.create_help("Power is out", "electrician", {"lat": 17.45, "lng": 78.35}, "ta-IN")
    exotel = Exotel()
    seen = {}

    async def main():
        task = asyncio.create_task(runtime.run_help(mission.mission_id, exotel))
        for _ in range(100):
            await asyncio.sleep(0.01)
            if mission.status == "choosing":
                break
        seen["status"] = mission.status
        seen["options"] = [o["name"] for o in mission.options]
        seen["spoken"] = mission.spoken_update
        if choice is not None:
            runtime.choose(mission.mission_id, choice)
        await task

    asyncio.run(main())
    return mission, exotel, seen


def test_user_picks_second(monkeypatch):
    mission, exotel, seen = _run_with_choice("2", monkeypatch)
    assert seen["status"] == "choosing"
    assert seen["options"] == ["Near Electricals", "Far Fixers", "Closed Co"]
    assert "எதை கூப்பிடட்டும்" in seen["spoken"]
    assert exotel.called == ["+919800000001"]  # Far Fixers
    assert mission.status == "done"
    assert mission.options == []


def test_timeout_lets_kural_pick_best(monkeypatch):
    mission, exotel, _ = _run_with_choice(None, monkeypatch, timeout="0.05")
    assert exotel.called == ["+919800000002"]  # Near Electricals
    assert any("Kural picked Near Electricals" in s["text"] for s in mission.steps)


def test_demo_mode_lists_three_but_calls_once(monkeypatch):
    monkeypatch.setenv("HELP_DEMO_PROVIDER_PHONE", "+919876543210")
    monkeypatch.setenv("HELP_CHOICE_TIMEOUT_S", "0.05")
    from app.help_rescue import PlacesResolver

    class OsmShops(PlacesResolver):
        async def _nearby_source(self, category, lat, lng, radius_m):
            return shops()

    runtime = HelpRescueRuntime(places=OsmShops())
    mission = runtime.create_help("Power is out", "electrician", {"lat": 17.45, "lng": 78.35}, "en-IN")
    exotel = Exotel()
    asyncio.run(runtime.run_help(mission.mission_id, exotel))
    assert exotel.called == ["+919876543210"]
    assert len(mission.providers) == 3


def test_choice_endpoint_rejects_unknown_mission():
    client = TestClient(app)
    r = client.post("/v1/missions/nope/choice", json={"choice": "1"})
    assert r.status_code == 409


def test_call_prompts_anchor_language():
    from app.help_rescue import language_rule
    rule = language_rule("ta-IN")
    assert "Start in Tamil" in rule and "Never speak any non-Indian language" in rule
    assert "Start in Hindi" in language_rule(None)
    rt = HelpRescueRuntime(places=Places())
    m = rt.create_help("fan", "electrician", {"lat": 1.0, "lng": 2.0}, "ta-IN")
    assert "Start in Tamil" in rt.voice_prompt_for_provider(m, shops()[0])
    p = rt.create_call_person("son", "B", "+919800000000", "puncture", "hi-IN")
    assert "Start in Hindi" in rt.voice_prompt_for_person(p)


class TalkingExotel(Exotel):
    """Completes the call after the 'provider' has spoken, like the real bridge filling the transcript."""

    def __init__(self, runtime, lines):
        super().__init__()
        self.runtime, self.lines = runtime, lines

    async def wait_for_terminal(self, call_sid, timeout_seconds=60):
        mission_id = next(iter(self.runtime._missions))
        for speaker, text in self.lines:
            self.runtime.attach_transcript(mission_id, speaker, "", text)
        return "completed"


LINES = [("kural", "வணக்கம், "), ("kural", "வர முடியுமா?"), ("person", "visiting charge ₹500"),
         ("kural", "எவ்வளவு நேரம்?"), ("person", "ஒரு மணி நேரம் கழிச்சு வா.")]


def _one_shop_runtime(summarize):
    class OneShop(Places):
        async def nearby(self, category, lat, lng, radius_m=5000):
            return shops()[:1]
    return HelpRescueRuntime(places=OneShop(), summarize_text=summarize)


def test_done_message_says_what_the_shop_said(monkeypatch):
    monkeypatch.delenv("HELP_DEMO_PROVIDER_PHONE", raising=False)
    prompts = []

    async def fake_gemini(prompt):
        prompts.append(prompt)
        return "Far Fixers ஒரு மணி நேரத்துல வர்றாங்க, visiting charge ₹500."

    rt = _one_shop_runtime(fake_gemini)
    m = rt.create_help("fan not working", "electrician", {"lat": 17.45, "lng": 78.35}, "ta-IN")
    asyncio.run(rt.run_help(m.mission_id, TalkingExotel(rt, LINES)))
    assert m.status == "done"
    assert m.result_summary == "Far Fixers ஒரு மணி நேரத்துல வர்றாங்க, visiting charge ₹500."
    assert m.spoken_update == m.result_summary
    assert "in Tamil" in prompts[0] and "₹500" in prompts[0]


def test_done_message_quotes_the_shop_if_gemini_fails(monkeypatch):
    monkeypatch.delenv("HELP_DEMO_PROVIDER_PHONE", raising=False)

    async def broken(prompt):
        raise RuntimeError("quota")

    rt = _one_shop_runtime(broken)
    m = rt.create_help("fan", "electrician", {"lat": 17.45, "lng": 78.35}, "ta-IN")
    asyncio.run(rt.run_help(m.mission_id, TalkingExotel(rt, LINES)))
    assert m.result_summary.startswith("Far Fixers சொன்னது:")
    assert "₹500" in m.result_summary and "மணி நேரம்" in m.result_summary
