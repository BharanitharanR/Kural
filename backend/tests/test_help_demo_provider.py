import asyncio

from app.help_rescue import PlacesResolver, ServiceProvider


class OsmFinds(PlacesResolver):
    def __init__(self, found):
        super().__init__()
        self.found = found

    async def _nearby_osm(self, category, lat, lng, radius_m=5000):
        if isinstance(self.found, Exception):
            raise self.found
        return [ServiceProvider(f"p{i}", f"Shop {i}", f"+9198000000{i:02d}", category) for i in range(self.found)]


def test_without_demo_phone_real_numbers_are_used(monkeypatch):
    monkeypatch.delenv("HELP_DEMO_PROVIDER_PHONE", raising=False)
    found = asyncio.run(OsmFinds(3).nearby("mechanic", 12.5, 78.2))
    assert [p.phone for p in found] == ["+919800000000", "+919800000001", "+919800000002"]


def test_demo_phone_replaces_every_number_and_calls_one(monkeypatch):
    from app.help_rescue import call_limit
    monkeypatch.setenv("HELP_DEMO_PROVIDER_PHONE", "98765 43210")
    found = asyncio.run(OsmFinds(3).nearby("mechanic", 12.5, 78.2))
    assert [p.name for p in found] == ["Shop 0", "Shop 1", "Shop 2"]  # real names for the shortlist
    assert {p.phone for p in found} == {"+919876543210"}
    assert call_limit() == 1


def test_demo_pads_shortlist_with_demo_shops(monkeypatch):
    monkeypatch.setenv("HELP_DEMO_PROVIDER_PHONE", "+919876543210")
    monkeypatch.delenv("HELP_DEMO_PROVIDER_NAME", raising=False)
    for osm in (0, RuntimeError("overpass down")):
        found = asyncio.run(OsmFinds(osm).nearby("mechanic", 12.5, 78.2))
        assert [p.name for p in found] == ["Selvam Tyres", "Sri Murugan Auto Works", "City Puncture Shop"]
        assert {p.phone for p in found} == {"+919876543210"}
    one_real = asyncio.run(OsmFinds(1).nearby("mechanic", 12.5, 78.2))
    assert [p.name for p in one_real] == ["Shop 0", "Selvam Tyres", "Sri Murugan Auto Works"]
    monkeypatch.setenv("HELP_DEMO_PROVIDER_NAME", "A Shop, B Shop")
    assert [p.name for p in asyncio.run(OsmFinds(0).nearby("plumber", 12.5, 78.2))] == ["A Shop", "B Shop"]


def test_place_candidates_from_what_the_caller_said():
    from app.help_rescue import place_candidates
    assert place_candidates("NH44 near Krishnagiri toll plaza")[0] == "Krishnagiri"
    assert "Hosur" in place_candidates("Naan Hosur bus stand kitta irukken")
    assert place_candidates("tyre punctured near the toll") == []


def test_rescue_geocode_falls_back_to_place_names():
    from app.help_rescue import HelpRescueRuntime

    class Places:
        async def geocode(self, address):
            if address != "Krishnagiri":
                raise ValueError("not found")
            return {"lat": 12.5, "lng": 78.2, "address": "Krishnagiri, Tamil Nadu"}

    rt = HelpRescueRuntime(places=Places())
    assert asyncio.run(rt.geocode_loose("NH44 near Krishnagiri toll plaza"))["address"] == "Krishnagiri, Tamil Nadu"
    assert asyncio.run(rt.geocode_loose("somewhere nobody knows")) is None


def test_help_address_not_on_map_still_runs_in_demo(monkeypatch):
    from app.help_rescue import HelpRescueRuntime, PlacesResolver

    class NoMap(PlacesResolver):
        async def geocode(self, address):
            raise ValueError("not found")

        async def _nearby_source(self, category, lat, lng, radius_m):
            return []

    class Exotel:
        def __init__(self):
            self.prompts = []

        async def start_call(self, mission_id, phone_number, custom_prompt=None):
            self.prompts.append((phone_number, custom_prompt))
            return {"call_sid": "s1", "status": "queued"}

        async def wait_for_terminal(self, call_sid, timeout_seconds=60):
            return "completed"

    monkeypatch.setenv("HELP_DEMO_PROVIDER_PHONE", "+919876543210")
    monkeypatch.setenv("HELP_CHOICE_TIMEOUT_S", "0.05")
    monkeypatch.delenv("HELP_DEMO_PROVIDER_NAME", raising=False)
    rt = HelpRescueRuntime(places=NoMap())
    m = rt.create_help("fan not working", "electrician", {"address": "Flat 4B, Some Unknown Lane"}, "ta-IN")
    ex = Exotel()
    asyncio.run(rt.run_help(m.mission_id, ex))
    assert m.status == "done"
    assert ex.prompts[0][0] == "+919876543210"
    assert "Flat 4B, Some Unknown Lane" in ex.prompts[0][1]

    monkeypatch.delenv("HELP_DEMO_PROVIDER_PHONE")
    m2 = rt.create_help("fan", "electrician", {"address": "Nowhere"}, "en-IN")
    asyncio.run(rt.run_help(m2.mission_id, Exotel()))
    assert m2.status == "failed"


def test_geocode_keeps_city_by_dropping_leading_parts_first():
    from app.help_rescue import HelpRescueRuntime
    tried = []

    class Places:
        async def geocode(self, address):
            tried.append(address)
            if address == "Madhapur, Hyderabad, Telangana":
                return {"lat": 17.47, "lng": 78.31, "address": "Madhapur, Hyderabad"}
            if address == "Madhapur":
                return {"lat": 15.7, "lng": 79.3, "address": "Madhapur, Somewhere Else"}
            raise ValueError("not found")

    rt = HelpRescueRuntime(places=Places())
    g = asyncio.run(rt.geocode_loose("Flat 2A, Green Park Towers, Madhapur, Hyderabad, Telangana"))
    assert g["address"] == "Madhapur, Hyderabad"
    assert "Madhapur" not in tried
