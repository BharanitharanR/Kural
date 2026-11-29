"""The dialogue engine: area, memory, research, call brief, negotiating across shops, offers saved to memory."""
import asyncio
import json

from app import negotiation
from app.help_rescue import HelpRescueRuntime, ServiceProvider


class Places:
    async def geocode(self, address):
        return {"lat": 12.98, "lng": 80.22, "address": address}

    async def nearby(self, category, lat, lng, radius_m=5000):
        return [ServiceProvider("a", "Selvam Medicals", "+919800000001", "pharmacy", 12.981, 80.22, rating=4.2, open_now=True),
                ServiceProvider("b", "City Health Chemists", "+919800000002", "pharmacy", 12.985, 80.22, rating=4.5, open_now=True)]


class Memory:
    def __init__(self):
        self.facts = []

    async def recall_context(self, query, limit=6):
        return ["Last order (2026-11-02): Selvam Medicals, same medicines, ₹870 delivered."]

    async def save_fact(self, kind, text, tags=None):
        self.facts.append((kind, text, tags))


async def search(prompt):
    assert "Velachery" in prompt and "Reddit" in prompt
    return json.dumps({"price_range": "₹800-950 for these medicines with delivery", "negotiable": ["discount on MRP"],
                       "not_negotiable": ["MRP"], "ask": ["generic substitutes?"], "red_flags": ["no bill"],
                       "shops": [{"name": "Selvam Medicals", "reviews": "4.2★, quick delivery"}]}), [{"title": "x", "url": "https://example.com"}]


class Phone:
    """Each shop says something; the text model below turns it into an offer."""
    def __init__(self, rt):
        self.rt, self.prompts, self.n = rt, [], 0

    async def start_call(self, mission_id, phone_number, custom_prompt=None):
        self.prompts.append(custom_prompt)
        self.n += 1
        return {"call_sid": f"s{self.n}", "status": "queued"}

    async def wait_for_terminal(self, call_sid, timeout_seconds=60):
        m = next(iter(self.rt._missions.values()))
        m.transcript.append({"speaker": "person", "text": "Total 1000 rupees" if call_sid == "s1" else "Total 860 with free delivery"})
        return "completed"


async def text(prompt):
    if "call brief" in prompt:
        return json.dumps({"need": "Amlodipine 5mg x30 delivered", "find_out": ["in stock?", "price"], "target_inr": 880,
                           "ceiling_inr": 2000, "can_offer": ["monthly repeat order"]})
    if "Using ONLY what" in prompt:
        total = 1000 if "Total 1000" in prompt else 860
        return json.dumps({"can_help": True, "total_inr": total, "summary": f"₹{total} delivered"})
    return "summary"


def test_negotiates_across_shops_and_remembers(monkeypatch):
    monkeypatch.setenv("HELP_CHOICE_TIMEOUT_S", "0")
    monkeypatch.setenv("HELP_TRANSCRIPT_SETTLE_S", "0")
    monkeypatch.setenv("HELP_CALL_LIMIT", "2")
    monkeypatch.delenv("HELP_DEMO_PROVIDER_PHONE", raising=False)

    async def area(location):
        return {"label": "Velachery, Chennai, Tamil Nadu", "source": "live location"}
    monkeypatch.setattr(negotiation, "resolve_area", area)

    mem = Memory()
    rt = HelpRescueRuntime(places=Places(), summarize_text=text, memory=mem, search_fn=search)
    m = rt.create_help("Amlodipine 5mg x30 for my mother", "pharmacy", {"lat": 12.98, "lng": 80.22}, "en-IN",
                       limits={"ceiling_inr": 950})
    phone = Phone(rt)

    async def main():
        task = asyncio.create_task(rt.run_help(m.mission_id, phone))
        for _ in range(50):
            await asyncio.sleep(0.05)
            if m.status == "choosing":
                rt.choose(m.mission_id, "auto")
            if m.status in ("done", "failed"):
                break
        await task
    asyncio.run(main())

    assert m.status == "done"
    assert m.brief["ceiling_inr"] == 950            # the family's limit wins over the model's 2000
    assert len(phone.prompts) == 2                   # ₹1000 was above the ₹880 target, so a second shop was called
    first, second = phone.prompts
    assert "NEGOTIATING" in first and "never agree above this" in first and "₹870 delivered" in first
    assert "1000" in second                          # the first quote is real leverage on the second call
    assert m.result_summary == "summary" and [o["total_inr"] for o in m.offers] == [1000, 860]
    assert m.offers[0]["within_ceiling"] is False and m.offers[1]["within_ceiling"] is True
    kinds = [k for k, _, _ in mem.facts]
    assert "research" in kinds and kinds.count("shop quote") == 2
    assert all("+91" not in t for _, t, _ in mem.facts)


def test_business_calls_think_and_search_family_calls_do_not():
    rt = HelpRescueRuntime(places=Places(), summarize_text=text)
    help_m = rt.create_help("puncture", "mechanic", {"lat": 1, "lng": 1}, "ta-IN")
    person = rt.create_call_person("mother", "Amma", "+919800000009", "check on her", "en-IN", check_in=True)
    assert rt.call_options(help_m.mission_id)["model"] == "gemini-3.8-live-extended-thinking"
    assert rt.call_options(help_m.mission_id)["tools"] == [{"googleSearch": {}}]
    assert rt.call_options(help_m.mission_id)["thinking_level"] == "high"   # the thinking model needs a level
    assert rt.call_options(person.mission_id) == {}


def test_best_offer_respects_ceiling():
    offers = [{"provider": "A", "can_help": True, "total_inr": 700, "within_ceiling": True},
              {"provider": "B", "can_help": True, "total_inr": 650, "within_ceiling": False},
              {"provider": "C", "can_help": False}]
    assert negotiation.best_offer(offers)["provider"] == "A"


def test_public_share_link_is_simulated_and_has_no_family_memory(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    seen = {}

    def adapter(simulate=False):
        seen["simulate"] = simulate
        raise main.HTTPException(status_code=503, detail="stop here")
    monkeypatch.setattr(main, "_help_call_adapter", adapter)
    client = TestClient(main.app)
    pub = {"X-Kural-Edge": "public"}
    body = {"problem": "medicines", "category": "pharmacy", "location": {"address": "Adyar, Chennai"}, "simulate": False}
    client.post("/v1/missions/help", json=body, headers=pub)
    assert seen["simulate"] is True                      # a stranger can never make Exotel dial
    assert client.post("/v1/memory/recall", json={"query": "mother"}, headers=pub).json() == {"items": []}
    assert client.post("/v1/memory/turn", json={"session_id": "x", "role": "user", "text": "hi"}, headers=pub).json() == {"saved": False}
    assert client.get("/v1/web-config", headers=pub).json()["public"] is True
    assert client.get("/v1/web-config").json()["public"] is False


def test_public_visitors_share_the_server_key_only_through_limited_tokens(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    monkeypatch.setattr(main.settings, "gemini_api_key", "server-key")
    minted = []

    async def mint(api_key=None, model=None):
        minted.append(api_key)
        return {"token": "auth_tokens/x", "model": model, "expires_at": "later"}
    monkeypatch.setattr(main, "mint_live_token", mint)
    monkeypatch.setenv("KURAL_PUBLIC_TOKENS_PER_HOUR", "2")
    main._hits.clear()
    client = TestClient(main.app)
    pub = {"X-Kural-Edge": "public", "X-Forwarded-For": "203.0.113.9"}
    cfg = client.get("/v1/web-config", headers=pub).json()
    assert cfg["server_key"] is True and "server-key" not in str(cfg)      # the key itself is never sent
    assert client.post("/v1/live-token", headers=pub).json()["token"] == "auth_tokens/x"
    assert client.post("/v1/live-token", headers=pub).status_code == 200
    assert client.post("/v1/live-token", headers=pub).status_code == 429    # per-visitor limit
    monkeypatch.setenv("KURAL_SHARE_KEY", "0")
    assert client.post("/v1/live-token", headers={**pub, "X-Forwarded-For": "198.51.100.1"}).status_code == 403
