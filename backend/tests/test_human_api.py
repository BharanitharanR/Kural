import asyncio

from backend.app.human_api import HumanAPIMissionRuntime


def test_mock_human_api_call_reaches_approval():
    runtime = HumanAPIMissionRuntime()
    mission = runtime.create("Find a mechanic who can come today and ask the price")

    result = asyncio.run(runtime.run_mock_call(mission.mission_id))

    assert result.status == "AWAITING_APPROVAL"
    assert result.result["availability"] == "18:00"
    assert result.result["visit_charge_inr"] == 200
    assert result.result["home_visit"] is True
    assert result.result["language"] == "hi-IN"
    assert len(result.transcript) == 4


def test_mock_human_api_requires_approval_before_commit():
    runtime = HumanAPIMissionRuntime()
    mission = runtime.create("Find a mechanic")

    result = asyncio.run(runtime.run_mock_call(mission.mission_id))
    assert result.status == "AWAITING_APPROVAL"

    approved = asyncio.run(runtime.approve(mission.mission_id))
    assert approved.status == "COMMITTED"
    assert approved.approved is True
    assert len(approved.transcript) == 6
