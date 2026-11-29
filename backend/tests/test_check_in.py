import asyncio
import time

from fastapi.testclient import TestClient

from app.help_rescue import HelpRescueRuntime
from app.simulated_calls import SimulatedCalls


async def no_gemini(prompt):
    raise RuntimeError("no key")  # fall back to quoting what the person said


def test_check_in_reports_what_mom_said_and_dispatches_nobody():
    rt = HelpRescueRuntime(summarize_text=no_gemini)
    m = rt.create_call_person("mother", "Amma", "+919800000002", "son in Dubai wants to know how she is", "ta-IN",
                              check_in=True)
    prompt = rt.voice_prompt_for_person(m)
    assert "medicines" in prompt and "mechanic" not in prompt and "Start in Tamil" in prompt
    calls = SimulatedCalls(rt, delay_s=0)
    asyncio.run(rt.run_call_person(m.mission_id, calls))
    assert m.status == "done"
    assert "காய்கறி" in m.result_summary            # what she needs comes back to the son
    assert len(m.call_sids) == 1                     # only mom was called


def test_studio_request_is_simulated_even_on_a_real_call_server(monkeypatch):
    monkeypatch.setenv("HELP_SIMULATED_CALL_SECONDS", "0")
    monkeypatch.setenv("HELP_TRANSCRIPT_SETTLE_S", "0")
    import app.main as main
    from app.simulated_calls import simulate_calls
    assert not simulate_calls()                      # the test server is configured for real calls
    client = TestClient(main.app)
    r = client.post("/v1/missions/call-person", json={"relationship": "mother", "name": "Amma", "phone": "+919800000002",
        "goal": "check on her", "locale": "ta-IN", "check_in": True, "simulate": True})
    assert r.status_code == 200
    mid = r.json()["mission_id"]
    for _ in range(50):
        s = client.get(f"/v1/missions/{mid}").json()
        if s["status"] in ("done", "failed"):
            break
        time.sleep(0.1)
    assert s["status"] == "done" and s["result_summary"]
