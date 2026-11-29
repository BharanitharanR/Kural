import asyncio

from app.human_api import HumanAPIMissionRuntime
from app.mission_store import MissionStore


def test_human_api_mission_survives_runtime_restart(tmp_path):
    db = tmp_path / "kural.db"
    store = MissionStore(str(db))

    runtime = HumanAPIMissionRuntime(store=store)
    mission = runtime.create("Find a mechanic", session_id="session-1")
    result = asyncio.run(runtime.run_mock_call(mission.mission_id))

    restarted = HumanAPIMissionRuntime(store=MissionStore(str(db)))
    recovered = restarted.find_active("session-1")

    assert recovered is not None
    assert recovered.mission_id == result.mission_id
    assert recovered.result["availability"] == "18:00"
    assert recovered.result["visit_charge_inr"] == 200


def test_mission_context_resolves_follow_up(tmp_path):
    store = MissionStore(str(tmp_path / "context.db"))
    runtime = HumanAPIMissionRuntime(store=store)
    mission = runtime.create("Find a mechanic", session_id="session-2")
    result = asyncio.run(runtime.run_mock_call(mission.mission_id))

    recovered = runtime.find_active("session-2")
    assert recovered is not None
    assert recovered.result["availability"] == result.result["availability"]
