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


def test_demo_phone_replaces_every_number_and_tries_one(monkeypatch):
    monkeypatch.setenv("HELP_DEMO_PROVIDER_PHONE", "98765 43210")
    found = asyncio.run(OsmFinds(3).nearby("mechanic", 12.5, 78.2))
    assert len(found) == 1
    assert found[0].name == "Shop 0"
    assert found[0].phone == "+919876543210"


def test_demo_phone_falls_back_to_hardcoded_provider(monkeypatch):
    monkeypatch.setenv("HELP_DEMO_PROVIDER_PHONE", "+919876543210")
    monkeypatch.setenv("HELP_DEMO_PROVIDER_NAME", "Selvam Tyres")
    for osm in (0, RuntimeError("overpass down")):
        found = asyncio.run(OsmFinds(osm).nearby("mechanic", 12.5, 78.2))
        assert [(p.name, p.phone, p.source) for p in found] == [("Selvam Tyres", "+919876543210", "demo+demo-phone")]
