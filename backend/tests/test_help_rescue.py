import asyncio

from app.help_rescue import HelpRescueRuntime, ServiceProvider


class FakePlaces:
    async def geocode(self, address):
        return {"lat": 17.4500, "lng": 78.3500, "address": address}

    async def nearby(self, category, lat, lng, radius_m=5000):
        return [
            ServiceProvider(
                provider_id="p1",
                name="Test Electrician",
                phone="+919999999999",
                category=category,
                lat=lat,
                lng=lng,
            )
        ]


class FakeExotel:
    def __init__(self, status="no-answer"):
        self.status = status
        self.calls = []

    async def start_call(self, mission_id, phone_number, custom_prompt=None):
        self.calls.append((mission_id, phone_number, custom_prompt))
        return {"call_sid": f"sid-{len(self.calls)}", "status": "queued"}

    async def wait_for_terminal(self, call_sid, timeout_seconds=60):
        return self.status


def test_help_mission_finds_and_calls_provider():
    runtime = HelpRescueRuntime(places=FakePlaces())
    mission = runtime.create_help(
        "Pipe is leaking",
        "plumber",
        {"address": "Nallagandla, Hyderabad"},
        "en-IN",
    )
    asyncio.run(runtime.run_help(mission.mission_id, FakeExotel(status="completed")))

    assert mission.status == "done"
    assert mission.providers[0].name == "Test Electrician"
    assert mission.call_sids == ["sid-1"]


def test_help_mission_continues_after_no_answer_without_adiyan():
    runtime = HelpRescueRuntime(places=FakePlaces())
    mission = runtime.create_help(
        "Power is out",
        "electrician",
        {"lat": 17.45, "lng": 78.35},
        "en-IN",
    )
    asyncio.run(runtime.run_help(mission.mission_id, FakeExotel(status="no-answer")))

    assert mission.status == "failed"
    assert "did not answer" in " ".join(step["text"] for step in mission.steps)


def test_call_person_collects_location_description():
    runtime = HelpRescueRuntime()
    mission = runtime.create_call_person(
        "son",
        "Krishna",
        "+919999999999",
        "Help him find a mechanic after a tyre puncture",
        "en-IN",
    )
    runtime.attach_transcript(
        mission.mission_id,
        "person",
        "en-IN",
        "I am on NH44 near a petrol pump at Jadcherla",
    )

    location = runtime.get_call_person_location(mission.mission_id)

    assert location["description"]
    assert "NH44" in location["description"] or "Jadcherla" in location["description"]
