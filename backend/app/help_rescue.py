from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from .mission_store import MissionStore
from . import negotiation

import httpx

logger = logging.getLogger(__name__)

TERMINAL_CALL_STATUSES = {"completed", "failed", "busy", "no-answer"}
# How long a job waits for a call to end: longer than Exotel's 300 s TimeLimit, since Kural never hangs up itself.
CALL_WAIT_S = int(os.getenv("CALL_WAIT_SECONDS", "330"))
SERVICE_QUERIES = {
    "electrician": '["craft"="electrician"]',
    "plumber": '["craft"="plumber"]',
    "mechanic": '["shop"="car_repair"]',
    "pharmacy": '["amenity"="pharmacy"]',
    "other": '["shop"]',
}


@dataclass
class ServiceProvider:
    provider_id: str
    name: str
    phone: str
    category: str
    lat: float | None = None
    lng: float | None = None
    address: str | None = None
    source: str = "osm"
    rating: float | None = None
    open_now: bool | None = None
    distance_m: int | None = None


@dataclass
class HelpMission:
    mission_id: str
    status: str
    problem: str
    category: str
    locale: str
    location: dict[str, Any]
    providers: list[ServiceProvider] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)
    result_summary: str | None = None
    spoken_update: str | None = None
    current_provider_index: int = 0
    call_sids: list[str] = field(default_factory=list)
    transcript: list[dict[str, str]] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    session_id: str | None = None
    persist_callback: Callable[[Any], None] | None = field(default=None, init=False, repr=False, compare=False)
    # Shortlist read out to the user while status == "choosing"; no phone numbers (the tablet doesn't need them).
    options: list[dict[str, Any]] = field(default_factory=list)
    choice: str | None = None
    choice_event: asyncio.Event | None = field(default=None, repr=False, compare=False)
    # Dialogue engine (negotiation.py): the family's limits, the area from the live location, what memory and web
    # research said, the call brief, and the structured offer from each call.
    limits: dict[str, Any] = field(default_factory=dict)
    area: dict[str, Any] = field(default_factory=dict)
    known: list[str] = field(default_factory=list)
    research: dict[str, Any] = field(default_factory=dict)
    brief: dict[str, Any] = field(default_factory=dict)
    offers: list[dict[str, Any]] = field(default_factory=list)

    def add_step(self, text: str, spoken: str | None = None) -> None:
        self.steps.append({"at": datetime.now(timezone.utc).isoformat(), "text": text})
        self.spoken_update = spoken or text
        if self.persist_callback:
            self.persist_callback(self)


@dataclass
class CallPersonMission:
    mission_id: str
    status: str
    relationship: str
    name: str
    phone: str
    goal: str
    locale: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    transcript: list[dict[str, str]] = field(default_factory=list)
    call_sids: list[str] = field(default_factory=list)
    location: dict[str, Any] = field(default_factory=dict)
    # Instructions for the call being placed right now (the person first, then the mechanic). The telephony
    # bridge looks prompts up by mission, so each call must set this before it starts.
    active_prompt: str | None = None
    result_summary: str | None = None
    spoken_update: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    session_id: str | None = None
    # True: a wellbeing check-in (talk, then report). False: the rescue flow (location -> mechanic).
    check_in: bool = False
    # Language spoken ON the call; None = same as locale (the language of the report to the user).
    call_locale: str | None = None
    persist_callback: Callable[[Any], None] | None = field(default=None, init=False, repr=False, compare=False)

    def add_step(self, text: str, spoken: str | None = None) -> None:
        self.steps.append({"at": datetime.now(timezone.utc).isoformat(), "text": text})
        self.spoken_update = spoken or text
        if self.persist_callback:
            self.persist_callback(self)


class PlacesResolver:
    """Keyless POC resolver using OpenStreetMap Nominatim + Overpass.

    For production, swap this adapter for Google Places/another provider without
    changing the mission runtime.
    """

    def __init__(self) -> None:
        self.nominatim_url = os.getenv("KURAL_NOMINATIM_URL", "https://nominatim.openstreetmap.org")
        self.overpass_url = os.getenv("KURAL_OVERPASS_URL", "https://overpass-api.de/api/interpreter")

    async def geocode(self, address: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=15.0, headers={"User-Agent": "Kural/0.1 help-rescue POC"}) as client:
            response = await client.get(
                f"{self.nominatim_url}/search",
                params={"q": address, "format": "jsonv2", "limit": 1},
            )
            response.raise_for_status()
            rows = response.json()
        if not rows:
            raise ValueError(f"Could not locate address: {address}")
        row = rows[0]
        return {
            "lat": float(row["lat"]),
            "lng": float(row["lon"]),
            "address": row.get("display_name", address),
        }

    async def nearby(self, category: str, lat: float, lng: float, radius_m: int = 5000) -> list[ServiceProvider]:
        demo_phone = demo_provider_phone()
        if not demo_phone:
            return await self._nearby_source(category, lat, lng, radius_m)
        # Demo mode: never phone or message a real business. Keep a real nearby name for the story if one exists,
        # but every call/WhatsApp goes to HELP_DEMO_PROVIDER_PHONE, and only the first provider is tried.
        try:
            found = await self._nearby_source(category, lat, lng, radius_m)
        except Exception:  # search down or slow: the demo still works
            found = []
        if len(found) < 3:
            found = found + demo_shops(category, lat, lng, demo_phone)[: 3 - len(found)]
        for provider in found:
            provider.phone = demo_phone
            provider.source = f"{provider.source}+demo-phone"
        return found  # names stay real; how many get called is capped by call_limit()

    async def _nearby_source(self, category: str, lat: float, lng: float, radius_m: int) -> list[ServiceProvider]:
        if os.getenv("GOOGLE_PLACES_API_KEY"):
            return await self._nearby_google(category, lat, lng, radius_m)
        return await self._nearby_osm(category, lat, lng, radius_m)

    async def _nearby_google(self, category: str, lat: float, lng: float, radius_m: int) -> list[ServiceProvider]:
        """Google Places API (New) Text Search, biased to the user's location. Needs GOOGLE_PLACES_API_KEY."""
        body = {
            "textQuery": GOOGLE_QUERIES.get(category, GOOGLE_QUERIES["other"]),
            "locationBias": {"circle": {"center": {"latitude": lat, "longitude": lng}, "radius": float(min(radius_m, 50000))}},
            "maxResultCount": 10,
        }
        headers = {
            "X-Goog-Api-Key": os.environ["GOOGLE_PLACES_API_KEY"],
            "X-Goog-FieldMask": "places.id,places.displayName,places.internationalPhoneNumber,places.nationalPhoneNumber,"
                                "places.location,places.rating,places.currentOpeningHours.openNow,places.formattedAddress",
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post("https://places.googleapis.com/v1/places:searchText", json=body, headers=headers)
            response.raise_for_status()
            payload = response.json()
        providers: list[ServiceProvider] = []
        for place in payload.get("places", []):
            phone = place.get("internationalPhoneNumber") or place.get("nationalPhoneNumber")
            if not phone:
                continue
            loc = place.get("location", {})
            providers.append(ServiceProvider(
                provider_id=f"gplace-{place.get('id')}",
                name=(place.get("displayName") or {}).get("text") or f"{category.title()} service",
                phone=_normalize_phone(phone),
                category=category,
                lat=loc.get("latitude"),
                lng=loc.get("longitude"),
                address=place.get("formattedAddress"),
                source="google",
                rating=place.get("rating"),
                open_now=(place.get("currentOpeningHours") or {}).get("openNow"),
            ))
        return providers

    async def _nearby_osm(self, category: str, lat: float, lng: float, radius_m: int = 5000) -> list[ServiceProvider]:
        selector = SERVICE_QUERIES.get(category, SERVICE_QUERIES["other"])
        query = f"""
[out:json][timeout:20];
(
  nwr(around:{radius_m},{lat},{lng}){selector};
);
out center tags;
"""
        async with httpx.AsyncClient(timeout=30.0, headers={"User-Agent": "Kural/0.1 help-rescue POC"}) as client:
            response = await client.post(self.overpass_url, data={"data": query})
            response.raise_for_status()
            payload = response.json()

        providers: list[ServiceProvider] = []
        for item in payload.get("elements", []):
            tags = item.get("tags", {})
            phone = tags.get("contact:phone") or tags.get("phone")
            if not phone:
                continue
            center = item.get("center", {})
            p_lat = item.get("lat", center.get("lat"))
            p_lng = item.get("lon", center.get("lon"))
            name = tags.get("name") or f"{category.title()} service"
            address = " ".join(
                part for part in [
                    tags.get("addr:housenumber"),
                    tags.get("addr:street"),
                    tags.get("addr:city"),
                ] if part
            ) or None
            providers.append(
                ServiceProvider(
                    provider_id=f"osm-{item.get('type')}-{item.get('id')}",
                    name=name,
                    phone=_normalize_phone(phone),
                    category=category,
                    lat=float(p_lat) if p_lat is not None else None,
                    lng=float(p_lng) if p_lng is not None else None,
                    address=address,
                )
            )
        return providers


class AdiyanWhatsAppAdapter:
    """Generic adapter for the user's Adiyan WhatsApp agent.

    The exact Adiyan API is deliberately configurable because the current
    Adiyan interface is not yet recorded in Kural's shared contract.
    """

    def __init__(self) -> None:
        self.base_url = os.getenv("ADIYAN_BASE_URL")
        self.send_path = os.getenv("ADIYAN_SEND_PATH", "/v1/messages")
        self.token = os.getenv("ADIYAN_API_TOKEN")

    @property
    def configured(self) -> bool:
        return bool(self.base_url)

    async def send(self, phone: str, message: str, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.base_url:
            raise RuntimeError("ADIYAN_BASE_URL is not configured")
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        payload = {
            "channel": "whatsapp",
            "to": phone,
            "message": message,
            "metadata": metadata or {},
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                self.base_url.rstrip("/") + self.send_path,
                json=payload,
                headers=headers,
            )
            response.raise_for_status()
            return response.json() if response.content else {"status": "sent"}


class HelpRescueRuntime:
    def __init__(self, places: PlacesResolver | None = None, adiyan: AdiyanWhatsAppAdapter | None = None,
                 store: MissionStore | None = None, summarize_text=None, memory=None, search_fn=None) -> None:
        self._missions: dict[str, HelpMission] = {}
        self._person_missions: dict[str, CallPersonMission] = {}
        self.store = store or MissionStore()
        self.places = places or PlacesResolver()
        self.adiyan = adiyan or AdiyanWhatsAppAdapter()
        # async (prompt) -> str; Gemini by default. Tests pass a fake.
        self.summarize_text = summarize_text or gemini_text
        # Longer jobs (call brief, offer, a simulated shop): more time than a one-line summary.
        self.long_text = (lambda prompt: gemini_text(prompt, timeout=25.0)) if summarize_text is None else summarize_text
        # MemBannk (app.memory.memory) and web research (negotiation.gemini_search); None turns each off.
        self.memory = memory
        self.search_fn = search_fn

    async def understand_person_call(self, mission) -> dict[str, Any] | None:
        """Ask Gemini what the stranded person actually said: do they still need help, and where are they (as a
        place a map search can find). None if Gemini is unavailable; the caller then falls back to the old rules."""
        said = " ".join(t.get("text", "").strip() for t in mission.transcript if t.get("speaker") != "kural").strip()
        if not said:
            return None
        lang = _LANGUAGE_NAMES.get((mission.locale or "").lower()[:2], "Hindi")
        prompt = (
            f"Kural phoned {mission.name} (the user's {mission.relationship}) because: {mission.goal}.\n"
            f"What {mission.name} said on the call (speech-to-text, may mix Tamil/Hindi/English): {said}\n\n"
            "Reply with ONLY a JSON object, no code fences:\n"
            '{"needs_help": true or false (false if they said the problem is solved, they don\'t need a mechanic, or '
            'they are fine), "location": "where they are, as a short place a map search can find, in English, e.g. '
            '\'Outer Ring Road toll plaza, near Rajiv Gandhi International Airport, Hyderabad\' (empty if unknown)", '
            f'"summary": "one short sentence in {lang} telling the family what {mission.name} said"}}'
        )
        try:
            raw = (await self.summarize_text(prompt) or "").strip()
            raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            data = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
            return data if isinstance(data, dict) else None
        except Exception as exc:
            logger.warning("Could not understand the person call (%s); using location rules", type(exc).__name__)
            return None

    async def summarize_provider_call(self, mission, provider_name: str, start: int, what: str, check_in: bool = False) -> str:
        """One short sentence, in the user's language, of what the provider actually said on the call
        (can they come, when, how much). Falls back to quoting them if Gemini is unavailable."""
        await asyncio.sleep(float(os.getenv("HELP_TRANSCRIPT_SETTLE_S", "1.5")))  # last words arrive after hang-up
        turns: list[list[str]] = []
        for t in mission.transcript[start:]:
            who = "kural" if t.get("speaker") == "kural" else "provider"
            if turns and turns[-1][0] == who:
                turns[-1][1] += t.get("text", "")
            else:
                turns.append([who, t.get("text", "")])
        said = " ".join(text.strip() for who, text in turns if who == "provider").strip()
        lang = _LANGUAGE_NAMES.get((mission.locale or "").lower()[:2], "Hindi")
        if not said:
            return {"Tamil": f"{provider_name} எடுத்தாங்க, ஆனா எதுவும் சொல்லல.",
                    "Hindi": f"{provider_name} ने फ़ोन उठाया, पर कुछ नहीं कहा."}.get(lang, f"{provider_name} answered but said nothing.")
        convo = "\n".join(f"{'Kural' if who == 'kural' else provider_name}: {text.strip()}" for who, text in turns if text.strip())
        prompt = (
            f"A phone call between Kural (an AI voice operating system calling for an elderly user) and {provider_name} about {what}.\n"
            f"Transcript:\n{convo}\n\n"
            + (f"Write ONE or TWO short sentences in {lang} for the user: how {provider_name} is and anything they "
               f"need or asked for, using only what {provider_name} actually said. Plain text only."
               if check_in else
               f"Write ONE short sentence in {lang} for the user saying whether {provider_name} can come, when, and the "
               f"charge, using only what {provider_name} actually said. Leave out anything not said. Plain text only.")
        )
        try:
            summary = (await self.summarize_text(prompt) or "").strip().strip('"')
            if summary:
                return summary[:300]
        except Exception as exc:
            logger.warning("Call summary failed (%s); quoting the provider instead", type(exc).__name__)
        quote = said[:160]
        return {"Tamil": f"{provider_name} சொன்னது: “{quote}”", "Hindi": f"{provider_name} ने कहा: “{quote}”"}.get(
            lang, f"{provider_name} said: “{quote}”")

    def create_help(self, problem: str, category: str, location: dict[str, Any], locale: str, session_id: str | None = None,
                    limits: dict[str, Any] | None = None) -> HelpMission:
        from uuid import uuid4
        mission = HelpMission(str(uuid4()), "searching", problem, category, locale, location, session_id=session_id,
                              limits={k: v for k, v in (limits or {}).items() if v not in (None, "")})
        mission.persist_callback = self._persist
        self._missions[mission.mission_id] = mission
        self._persist(mission)
        return mission

    def create_call_person(self, relationship: str, name: str, phone: str, goal: str, locale: str,
                           session_id: str | None = None, check_in: bool = False,
                           call_locale: str | None = None) -> CallPersonMission:
        from uuid import uuid4
        mission = CallPersonMission(str(uuid4()), "calling", relationship, name, phone, goal, locale,
                                    session_id=session_id, check_in=check_in, call_locale=call_locale)
        mission.persist_callback = self._persist
        self._person_missions[mission.mission_id] = mission
        self._persist(mission)
        return mission

    def _persist(self, mission: HelpMission | CallPersonMission) -> None:
        # asdict() deep-copies every field: take out the callback (it points back at this runtime) and the
        # asyncio.Event used while choosing, which can't be copied or stored.
        saved = {name: getattr(mission, name) for name in ("persist_callback", "choice_event") if hasattr(mission, name)}
        for name in saved:
            setattr(mission, name, None)
        try:
            snapshot = asdict(mission)
        finally:
            for name, value in saved.items():
                setattr(mission, name, value)
        snapshot.pop("persist_callback", None)
        snapshot.pop("choice_event", None)
        mission_type = "help" if isinstance(mission, HelpMission) else "call_person"
        try:
            self.store.save(mission.mission_id, mission_type, mission.status, snapshot, mission.session_id)
        except Exception:  # a storage hiccup must never stop a live call
            logger.exception("Could not persist mission %s", mission.mission_id)

    def find_active(self, session_id: str) -> HelpMission | CallPersonMission | None:
        row = self.store.active_for_session(session_id)
        if not row:
            return None
        try:
            return self.get(row["mission_id"])
        except ValueError:
            return None

    def _from_snapshot(self, row: dict[str, Any]) -> HelpMission | CallPersonMission:
        data = row["snapshot"]
        if row["mission_type"] == "help":
            mission = HelpMission(
                mission_id=data["mission_id"], status=data["status"],
                problem=data["problem"], category=data["category"], locale=data["locale"],
                location=data.get("location", {}),
                providers=[ServiceProvider(**p) for p in data.get("providers", [])],
                steps=data.get("steps", []), result_summary=data.get("result_summary"),
                spoken_update=data.get("spoken_update"),
                current_provider_index=data.get("current_provider_index", 0),
                call_sids=data.get("call_sids", []), transcript=data.get("transcript", []),
                created_at=data.get("created_at", datetime.now(timezone.utc).isoformat()),
                session_id=data.get("session_id"),
                limits=data.get("limits", {}), area=data.get("area", {}), known=data.get("known", []),
                research=data.get("research", {}), brief=data.get("brief", {}), offers=data.get("offers", []),
            )
        else:
            mission = CallPersonMission(
                mission_id=data["mission_id"], status=data["status"],
                relationship=data["relationship"], name=data["name"], phone=data["phone"],
                goal=data["goal"], locale=data["locale"], steps=data.get("steps", []),
                transcript=data.get("transcript", []), call_sids=data.get("call_sids", []),
                location=data.get("location", {}), result_summary=data.get("result_summary"),
                spoken_update=data.get("spoken_update"),
                created_at=data.get("created_at", datetime.now(timezone.utc).isoformat()),
                session_id=data.get("session_id"),
            )
        mission.persist_callback = self._persist
        return mission

    def get(self, mission_id: str) -> HelpMission | CallPersonMission:
        if mission_id not in self._missions and mission_id not in self._person_missions:
            row = self.store.get(mission_id)
            if row:
                mission = self._from_snapshot(row)
                if isinstance(mission, HelpMission):
                    self._missions[mission_id] = mission
                else:
                    self._person_missions[mission_id] = mission
        if mission_id in self._missions:
            return self._missions[mission_id]
        if mission_id in self._person_missions:
            return self._person_missions[mission_id]
        raise ValueError(f"Mission not found: {mission_id}")

    def find_by_call_sid(self, call_sid: str | None) -> str | None:
        if not call_sid:
            return None
        for mission in self._missions.values():
            if call_sid in mission.call_sids:
                return mission.mission_id
        for mission in self._person_missions.values():
            if call_sid in mission.call_sids:
                return mission.mission_id
        row = self.store.find_by_call_sid(call_sid)
        if row and row["mission_type"] in {"help", "call_person"}:
            mission = self._from_snapshot(row)
            if isinstance(mission, HelpMission):
                self._missions[mission.mission_id] = mission
            else:
                self._person_missions[mission.mission_id] = mission
            return mission.mission_id
        return None

    def attach_transcript(self, mission_id: str, speaker: str, language: str, text: str) -> None:
        mission = self.get(mission_id)
        mission.transcript.append({"speaker": speaker, "language": language, "text": text})
        self._persist(mission)

    async def prepare_location(self, mission: HelpMission) -> None:
        if mission.location.get("lat") is not None and mission.location.get("lng") is not None:
            return
        address = mission.location.get("address")
        if not address:
            raise ValueError("Help mission requires lat/lng or an address")
        mission.add_step("Locating the reported address.")
        geo = await self.geocode_loose(address)
        if geo is None:
            if not demo_provider_phone():
                raise ValueError(f"Could not locate address: {address}")
            # Demo: carry on with demo shops; the provider still hears the address as the user said it.
            mission.add_step("Could not pin the address on the map; using it as said.")
            mission.location = {"lat": 0.0, "lng": 0.0, "address": address}
            return
        # Keep the user's own wording for the call; the map's long display name is kept separately.
        mission.location = {**geo, "resolved_address": geo.get("address"), "address": address}

    async def find_providers(self, mission: HelpMission) -> list[ServiceProvider]:
        await self.prepare_location(mission)
        mission.add_step(f"Finding nearby {mission.category}s.")
        providers = await self.places.nearby(
            mission.category,
            float(mission.location["lat"]),
            float(mission.location["lng"]),
            int(mission.location.get("radius_m", 5000)),
        )
        providers = rank_providers(providers, float(mission.location["lat"]), float(mission.location["lng"]))
        mission.providers = providers
        return providers

    async def geocode_loose(self, description: str) -> dict[str, Any] | None:
        """The caller's words often aren't a findable address ("NH44 near Krishnagiri toll plaza").
        Try the whole phrase, then the place names in it (longest first)."""
        parts = [p.strip() for p in description.split(",") if p.strip()]
        # "Flat 2A, Green Park Towers, Madhapur, Hyderabad" -> drop leading parts first, so the city stays
        # attached (a lone area name can match a village of the same name in another state).
        suffixes = [", ".join(parts[i:]) for i in range(1, len(parts) - 1)]
        for candidate in [description] + suffixes + place_candidates(description):
            try:
                return await self.places.geocode(candidate)
            except Exception:
                continue
        return None

    def choose(self, mission_id: str, choice: str) -> HelpMission:
        """The user's pick from the shortlist: "1".."n", "auto" (Kural decides), or part of a name."""
        mission = self._missions.get(mission_id)
        if mission is None:
            raise ValueError(f"Mission not found: {mission_id}")
        if mission.status != "choosing" or mission.choice_event is None:
            raise ValueError("This mission is not waiting for a choice")
        picked = resolve_choice(choice, mission.options)
        if picked is None:
            raise ValueError(f"Not one of the options: {choice}")
        mission.choice = picked
        mission.choice_event.set()
        return mission

    async def wait_for_choice(self, mission: HelpMission) -> list[ServiceProvider]:
        """Pause with a spoken shortlist; reorder providers by the user's pick (or Kural's after a timeout)."""
        shortlist = mission.providers[:3]
        if len(shortlist) < 2:
            return mission.providers
        mission.options = [
            {"index": i + 1, "name": p.name, "distance_m": p.distance_m, "rating": p.rating, "open_now": p.open_now,
             "address": p.address}
            for i, p in enumerate(shortlist)
        ]
        mission.choice_event = asyncio.Event()
        mission.status = "choosing"
        mission.add_step(
            f"Found {len(shortlist)} {mission.category}s; asking the user to pick.",
            spoken=choice_prompt(mission.options, mission.locale),
        )
        try:
            await asyncio.wait_for(mission.choice_event.wait(), timeout=float(os.getenv("HELP_CHOICE_TIMEOUT_S", "90")))
        except asyncio.TimeoutError:
            mission.choice = "auto"
        picked = mission.choice or "auto"
        index = 0 if picked == "auto" else int(picked) - 1
        chosen = mission.providers[index]
        reason = "nearest" + (" open" if chosen.open_now else "") + (f", rated {chosen.rating}" if chosen.rating else "")
        who = "Kural picked" if picked == "auto" else "User picked"
        mission.add_step(f"{who} {chosen.name} ({reason}).", spoken=picked_sentence(chosen.name, picked == "auto", mission.locale))
        mission.options = []
        mission.choice_event = None
        return [chosen] + [p for i, p in enumerate(mission.providers) if i != index]

    async def prepare_negotiation(self, mission: HelpMission) -> None:
        """Area from the live location, what MemBannk knows, web research, then the call brief. Best effort."""
        try:
            mission.area = await negotiation.resolve_area(mission.location)
            mission.add_step(f"Area: {mission.area['label']} (from the {mission.area.get('source', 'location')}).")
        except Exception as exc:
            logger.warning("Area lookup failed (%s)", type(exc).__name__)
        area = mission.area.get("label") or mission.location.get("address") or "India"
        if self.memory is not None:
            mission.known = await self.memory.recall_context(
                f"{mission.category} {mission.problem} {area} price quote shop limit", limit=6)
            if mission.known:
                mission.add_step(f"Remembered {len(mission.known)} things from earlier jobs (MemBannk).")
        if self.search_fn is not None:
            try:
                shops = [{"name": p.name, "rating": p.rating} for p in mission.providers[:4]]
                mission.research = await negotiation.research(mission.category, mission.problem, area, shops,
                                                               mission.known, search_fn=self.search_fn)
                mission.add_step(f"Checked prices and reviews online for {area} ({len(mission.research.get('sources', []))} sources).")
                if self.memory is not None:
                    await self.memory.save_fact("research", json.dumps(
                        {k: mission.research.get(k) for k in ("price_range", "cost_of_living", "shops", "negotiable",
                                                             "not_negotiable", "ask", "red_flags")}, ensure_ascii=False),
                        [mission.category, area.split(",")[0], "research"])
            except Exception as exc:
                logger.warning("Research failed (%s); using memory and general questions", type(exc).__name__)
        mission.brief = await negotiation.build_brief(self.long_text, mission.category, mission.problem, area,
                                                      mission.research or None, mission.known, mission.limits)
        target, ceiling = mission.brief.get("target_inr"), mission.brief.get("ceiling_inr")
        mission.add_step("Call brief ready" + (f": aim for ₹{target}" if target else "") + (f", never above ₹{ceiling}" if ceiling else "") + ".")

    def call_options(self, mission_id: str) -> dict[str, Any]:
        """Live model settings per call: calls to businesses think harder and may search the web mid-call."""
        try:
            mission = self.get(mission_id)
        except ValueError:
            return {}
        if isinstance(mission, HelpMission):
            opts: dict[str, Any] = {"model": os.getenv("GEMINI_BUSINESS_CALL_MODEL", "gemini-3.8-live-extended-thinking"),
                                    # The extended-thinking Live model refuses a session without a thinking level.
                                    "thinking_level": os.getenv("GEMINI_BUSINESS_CALL_THINKING", "high")}
            if os.getenv("KURAL_CALL_SEARCH", "1") != "0":
                opts["tools"] = [{"googleSearch": {}}]
            return opts
        return {}

    def voice_prompt_for_provider(self, mission: HelpMission, provider: ServiceProvider) -> str:
        location = mission.location.get("address") or (
            f"latitude {mission.location.get('lat')}, longitude {mission.location.get('lng')}"
        )
        if mission.brief:
            near = mission.area.get("label") or location
            return negotiation.dialogue_prompt(provider.name, mission.category, mission.brief, mission.research or None,
                                               mission.known, mission.offers, f"{location} (area: {near})",
                                               language_rule(mission.locale))
        return (
            f"You are Kural, an AI voice operating system, calling {provider.name} on behalf of a user who needs help. "
            f"Problem: {mission.problem}. Service category: {mission.category}. "
            f"Location: {location}. "
            "Tell the provider you are Kural, an AI voice operating system calling on behalf of the user. "
            "Ask whether they can come to the location, their earliest ETA, and the visit/service charge. "
            "Do not book, promise payment, or claim confirmation. "
            "Keep the conversation short. "
            "If they cannot help, politely end the call. "
            + language_rule(mission.locale)
        )

    def voice_prompt_for_person(self, mission: CallPersonMission) -> str:
        if mission.check_in:
            return (
                f"You are Kural, a warm AI voice operating system, calling {mission.name}, the user's {mission.relationship}, on behalf "
                f"of the family. Why: {mission.goal}. Greet them respectfully, say who asked you to call, and check on them: "
                "how they are feeling, whether they have eaten and taken their medicines, and whether they need anything "
                "(groceries, a doctor, a repair, someone to visit). Listen patiently and repeat back anything they need. "
                "Do not promise that something has been arranged. Keep it short, kind and unhurried, then say goodbye. "
                + language_rule(mission.call_locale or mission.locale)
            )
        return (
            f"You are Kural, an AI voice operating system, calling {mission.name}, the user's {mission.relationship}. "
            f"Goal: {mission.goal}. The person may be stranded and may have no internet. "
            "Explain that you are Kural, an AI voice operating system calling on behalf of the family. "
            "First understand the problem. Then ask for their location using landmarks, "
            "road/highway name, nearby town, direction of travel, and any other useful clues. "
            "Repeat the location back for confirmation. Do not invent a location. "
            "Once you have the location, tell them Kural will now look for a mechanic near them and call one, "
            "then end the call. Never say you have already told anyone, arranged help, or that someone is coming: "
            "none of that has happened yet. "
            "Keep the conversation calm, short, and natural. "
            + language_rule(mission.call_locale or mission.locale)
        )

    def get_voice_prompt(self, mission_id: str) -> str:
        mission = self.get(mission_id)
        if getattr(mission, "active_prompt", None):
            return mission.active_prompt
        if isinstance(mission, HelpMission):
            provider = mission.providers[mission.current_provider_index]
            return self.voice_prompt_for_provider(mission, provider)
        return self.voice_prompt_for_person(mission)

    def get_transcript(self, mission_id: str) -> list[dict[str, str]]:
        return list(self.get(mission_id).transcript)

    def get_call_person_location(self, mission_id: str) -> dict[str, Any]:
        mission = self.get(mission_id)
        if not isinstance(mission, CallPersonMission):
            raise ValueError("Not a call-person mission")
        text = " ".join(x["text"] for x in mission.transcript if x["speaker"] in {"person", "user"})
        return self._extract_location_hints(text)

    @staticmethod
    def _extract_location_hints(text: str) -> dict[str, Any]:
        # POC heuristic. The next iteration should replace this with a Gemini
        # structured extraction call so landmarks and road names are normalized.
        hints: dict[str, Any] = {"raw_description": text}
        patterns = [
            r"\b(?:on|near|at|in)\s+([^,.]{3,80}(?:highway|road|junction|toll|village|town|petrol pump|temple|bridge)[^,.]*)",
        ]
        for pattern in patterns:
            match = re.search(pattern, text, flags=re.I)
            if match:
                hints["description"] = match.group(1).strip()
                break
        return hints

    async def run_help(self, mission_id: str, exotel_adapter) -> None:
        mission = self._missions[mission_id]
        try:
            providers = await self.find_providers(mission)
            if not providers:
                mission.status = "failed"
                mission.result_summary = f"No {mission.category} with a published phone number was found nearby."
                mission.add_step(mission.result_summary)
                return

            providers = await self.wait_for_choice(mission)
            mission.providers = providers
            if os.getenv("KURAL_NEGOTIATE", "1") != "0" and (self.memory is not None or self.search_fn is not None):
                mission.status = "preparing"
                await self.prepare_negotiation(mission)
            to_call = providers[:min(call_limit(), getattr(exotel_adapter, "max_calls", None) or call_limit())]
            for index, provider in enumerate(to_call):
                mission.current_provider_index = index
                mission.status = "calling"
                mission.add_step(f"Calling {provider.name}.")
                transcript_start = len(mission.transcript)
                try:
                    call = await exotel_adapter.start_call(
                        mission.mission_id,
                        provider.phone,
                        custom_prompt=self.voice_prompt_for_provider(mission, provider),
                    )
                    mission.call_sids.append(call["call_sid"])
                    self._persist(mission)
                    status = await exotel_adapter.wait_for_terminal(call["call_sid"], timeout_seconds=CALL_WAIT_S)
                except Exception as exc:
                    logger.exception("Provider call failed provider=%s", provider.name)
                    status = "failed"
                    mission.add_step(f"Call to {provider.name} failed: {type(exc).__name__}")

                if status == "completed":
                    summary = await self.summarize_provider_call(mission, provider.name, transcript_start, mission.problem)
                    offer = None
                    if mission.brief:
                        convo = "\n".join(f"{'Kural' if t.get('speaker') == 'kural' else provider.name}: {t.get('text', '')}"
                                           for t in mission.transcript[transcript_start:])
                        offer = await negotiation.extract_offer(self.long_text, provider.name, mission.brief, convo)
                        if offer:
                            offer["spoken"] = summary
                            mission.offers.append(offer)
                            await self._remember_quote(mission, offer)
                    mission.add_step(f"{provider.name} answered: {summary}", spoken=summary)
                    if negotiation.good_enough(offer, mission.brief) or index == len(to_call) - 1:
                        self._finish_with_best(mission, offer, summary)
                        return
                    mission.add_step(f"{provider.name}'s offer is above the target; calling the next shop with this quote.")
                    continue

                mission.add_step(f"{provider.name} did not answer.")
                if self.adiyan.configured:
                    mission.status = "messaging"
                    try:
                        await self.adiyan.send(
                            provider.phone,
                            (
                                f"Hi, this is Kural, an AI voice operating system, helping someone with {mission.problem}. "
                                f"Can you help today? Please reply with your availability and visit charge."
                            ),
                            {"mission_id": mission.mission_id, "category": mission.category},
                        )
                        mission.add_step(f"WhatsApp follow-up sent to {provider.name} via Adiyan.")
                        mission.status = "waiting"
                        mission.result_summary = f"Called {provider.name}; no answer, so Kural sent a WhatsApp follow-up."
                        return
                    except Exception as exc:
                        logger.exception("Adiyan fallback failed provider=%s", provider.name)
                        mission.add_step(f"WhatsApp fallback failed for {provider.name}: {type(exc).__name__}")

            if mission.offers:
                self._finish_with_best(mission, None, None)
                return
            mission.status = "failed"
            mission.result_summary = "No nearby provider answered and no WhatsApp fallback succeeded."
            mission.add_step(mission.result_summary)
        except Exception as exc:
            logger.exception("Help mission failed")
            mission.status = "failed"
            mission.result_summary = "Kural could not complete the help search."
            mission.add_step(f"Mission failed: {type(exc).__name__}")

    async def _remember_quote(self, mission: HelpMission, offer: dict[str, Any]) -> None:
        if self.memory is None:
            return
        area = mission.area.get("label", "")
        text = (f"{offer['provider']} ({mission.category}, {area}) for \"{mission.problem}\": {offer.get('summary')}"
                + (f" Total ₹{offer['total_inr']}." if offer.get("total_inr") else "")
                + (f" Parts/brands: {offer['parts_or_brands']}." if offer.get("parts_or_brands") else "")
                + (f" Warranty: {offer['warranty']}." if offer.get("warranty") else ""))
        await self.memory.save_fact("shop quote", text, [mission.category, offer["provider"], area.split(",")[0], "price"])

    def _finish_with_best(self, mission: HelpMission, last_offer: dict[str, Any] | None, last_summary: str | None) -> None:
        best = negotiation.best_offer(mission.offers) if mission.offers else None
        mission.status = "done"
        if best is None:
            mission.result_summary = last_summary or (last_offer or {}).get("spoken") or "No shop could help."
        else:
            mission.result_summary = best.get("spoken") or best.get("summary")
            if len(mission.offers) > 1:
                mission.add_step("Compared offers: " + "; ".join(
                    f"{o['provider']} {('₹' + str(o['total_inr'])) if o.get('total_inr') else ''}".strip() for o in mission.offers)
                    + f". Best: {best['provider']}.")
        mission.add_step("Nothing is booked or paid: the user decides.", spoken=mission.result_summary)
        if self.memory is not None:
            asyncio.create_task(self.memory.save_fact("job outcome", f"{mission.category} job \"{mission.problem}\" in "
                                                      f"{mission.area.get('label', '')}: {mission.result_summary}",
                                                      [mission.category, "outcome"]))

    async def run_call_person(self, mission_id: str, exotel_adapter) -> None:
        mission = self._person_missions[mission_id]
        try:
            mission.add_step(f"Calling {mission.name}.")
            mission.active_prompt = self.voice_prompt_for_person(mission)
            call = await exotel_adapter.start_call(
                mission.mission_id,
                mission.phone,
                custom_prompt=mission.active_prompt,
            )
            mission.call_sids.append(call["call_sid"])
            mission.add_step(f"Call started with {mission.name}.")
            status = await exotel_adapter.wait_for_terminal(call["call_sid"], timeout_seconds=CALL_WAIT_S)
            if status != "completed":
                mission.status = "failed"
                mission.result_summary = f"Could not complete the call to {mission.name}."
                mission.add_step(mission.result_summary)
                return

            if mission.check_in:
                # A wellbeing call: report what they said; nothing is dispatched.
                summary = await self.summarize_provider_call(
                    mission, mission.name, 0, f"a wellbeing check-in ({mission.goal})", check_in=True)
                mission.status = "done"
                mission.result_summary = summary
                mission.add_step(f"{mission.name} said: {summary}", spoken=summary)
                return

            mission.status = "searching"
            mission.add_step("Call completed. Extracting the location described by the caller.")
            location = self.get_call_person_location(mission.mission_id)
            mission.location = location

            # Understand the call before acting: they may no longer need help, and their words are rarely a
            # searchable address ("I already told you, near the toll on the ORR…").
            understood = await self.understand_person_call(mission)
            if understood and understood.get("needs_help") is False:
                summary = understood.get("summary") or f"{mission.name} said no help is needed."
                mission.status = "done"
                mission.result_summary = summary
                mission.add_step(f"{mission.name} does not need help: {summary}", spoken=summary)
                return
            if understood and understood.get("location"):
                location["description"] = understood["location"]

            description = location.get("description") or location.get("raw_description")
            if not description:
                mission.status = "failed"
                mission.result_summary = "The caller did not provide enough location information."
                mission.add_step(mission.result_summary)
                return

            geo = await self.geocode_loose(description)
            if geo is None and not demo_provider_phone():
                mission.status = "failed"
                mission.result_summary = f"Could not find '{description}' on the map."
                mission.add_step(mission.result_summary)
                return
            if geo is None:
                # Demo: still dispatch the demo mechanic, passing on the caller's own words.
                geo = {"lat": 0.0, "lng": 0.0, "address": description}
                mission.add_step(f"Could not pin '{description}' on the map; passing the caller's description on.")
                providers = demo_shops("mechanic", None, None, demo_provider_phone())
            else:
                mission.location.update(geo)
                mission.add_step(f"Location resolved near {geo.get('address', description)}.")
                providers = await self.places.nearby("mechanic", float(geo["lat"]), float(geo["lng"]), 10000)
            if not providers:
                mission.status = "failed"
                mission.result_summary = "No nearby mechanic with a published phone number was found."
                mission.add_step(mission.result_summary)
                return

            providers = rank_providers(providers, float(geo["lat"]), float(geo["lng"]))
            for provider in providers[:call_limit()]:
                mission.status = "calling"
                mission.add_step(f"Calling {provider.name} near the caller.")
                transcript_start = len(mission.transcript)
                # This call is to the mechanic, not to the family member: give it its own instructions.
                mission.active_prompt = (
                    f"You are Kural, an AI voice operating system, calling {provider.name}, a mechanic / tyre shop. You are NOT "
                    f"talking to {mission.name}; you are calling on behalf of {mission.name}'s family. "
                    f"{mission.name} is stranded near {geo.get('address', description)} ({mission.goal}). "
                    f"In {mission.name}'s own words: \"{description}\". "
                    "Explain this, then ask whether they can reach that spot, how soon, and the charge. "
                    "Do not confirm payment or booking. Keep it short and end politely. "
                    + language_rule(mission.locale)
                )
                try:
                    call = await exotel_adapter.start_call(
                        mission.mission_id,
                        provider.phone,
                        custom_prompt=mission.active_prompt,
                    )
                    status = await exotel_adapter.wait_for_terminal(call["call_sid"], timeout_seconds=CALL_WAIT_S)
                except Exception:
                    status = "failed"

                if status == "completed":
                    summary = await self.summarize_provider_call(
                        mission, provider.name, transcript_start, f"helping {mission.name} with: {mission.goal}")
                    mission.status = "done"
                    mission.result_summary = summary
                    mission.add_step(f"{provider.name} answered: {summary}", spoken=summary)
                    return

                if self.adiyan.configured:
                    mission.status = "messaging"
                    try:
                        await self.adiyan.send(
                            provider.phone,
                            (
                                f"Hi, Kural here. A person with a tyre puncture is stranded near "
                                f"{geo.get('address', description)}. Can you help? Please reply with ETA and charge."
                            ),
                            {"mission_id": mission.mission_id, "category": "mechanic", "location": geo},
                        )
                        mission.status = "done"
                        mission.result_summary = f"{provider.name} did not answer, so Kural sent a WhatsApp request."
                        mission.add_step(mission.result_summary)
                        return
                    except Exception:
                        pass

            mission.status = "failed"
            mission.result_summary = "No mechanic answered and WhatsApp fallback did not succeed."
            mission.add_step(mission.result_summary)
        except Exception as exc:
            logger.exception("Call-person mission failed")
            mission.status = "failed"
            mission.result_summary = "Kural could not complete the rescue mission."
            mission.add_step(f"Mission failed: {type(exc).__name__}")


GOOGLE_QUERIES = {
    "electrician": "electrician",
    "plumber": "plumber",
    "mechanic": "mechanic tyre puncture repair",
    "pharmacy": "pharmacy medical store home delivery",
    "other": "home repair service",
}


_NOT_PLACES = {
    "i", "im", "am", "near", "on", "the", "at", "in", "and", "my", "a", "an", "is", "naan", "irukken", "kitta",
    "pakkathula", "tyre", "tire", "puncture", "punctured", "bike", "car", "road", "highway", "nh", "toll", "plaza",
    "bus", "stand", "stop", "petrol", "pump", "bunk", "kural", "yes", "no", "ok", "okay", "hello", "help",
}


def place_candidates(text: str) -> list[str]:
    """Likely place names in what the caller said: multi-word runs first, then single words, longest first."""
    words = [w.strip(".,!?;:'\"()") for w in (text or "").split()]
    good = [w for w in words if len(w) > 3 and w.lower() not in _NOT_PLACES and not any(c.isdigit() for c in w)]
    runs, current = [], []
    for w in words:
        if w in good:
            current.append(w)
        else:
            if len(current) > 1:
                runs.append(" ".join(current))
            current = []
    if len(current) > 1:
        runs.append(" ".join(current))
    singles = sorted(set(good), key=len, reverse=True)
    seen, out = set(), []
    for c in runs + singles:
        if c.lower() not in seen:
            seen.add(c.lower())
            out.append(c)
    return out[:6]


DEMO_SHOP_NAMES = {
    "electrician": ["Selvam Electricals", "Sri Murugan Electric Works", "City Power Services"],
    "plumber": ["Selvam Plumbing", "Sri Murugan Pipe Works", "City Water Services"],
    "mechanic": ["Selvam Tyres", "Sri Murugan Auto Works", "City Puncture Shop"],
    "pharmacy": ["Selvam Medicals", "Sri Murugan Pharmacy", "City Health Chemists"],
    "other": ["Selvam Services", "Sri Murugan Repairs", "City Home Services"],
}


def demo_shops(category: str, lat: float | None, lng: float | None, phone: str | None) -> list[ServiceProvider]:
    """Made-up shops for demos (HELP_DEMO_PROVIDER_NAME="A, B, C" overrides the names). All share the demo phone."""
    names = [n.strip() for n in (os.getenv("HELP_DEMO_PROVIDER_NAME") or "").split(",") if n.strip()]
    names = names or DEMO_SHOP_NAMES.get(category, DEMO_SHOP_NAMES["other"])
    offsets = [0.007, 0.013, 0.024]  # ~0.8, 1.4, 2.7 km north, so the read-out has distances
    return [
        ServiceProvider(
            provider_id=f"demo-{category}-{i + 1}", name=name, phone=phone or "", category=category,
            lat=(lat + offsets[i % 3]) if lat is not None else None, lng=lng, source="demo",
        )
        for i, name in enumerate(names[:3])
    ]


_LANGUAGE_NAMES = {"ta": "Tamil", "hi": "Hindi", "en": "Indian English", "te": "Telugu", "kn": "Kannada",
                   "ml": "Malayalam", "mr": "Marathi", "bn": "Bengali", "gu": "Gujarati"}


def language_rule(locale: str | None) -> str:
    """Phone lines are noisy and short replies get mis-heard as foreign languages (a test call drifted into
    Portuguese). Start in the user's language and only ever switch between Indian languages and English."""
    start = _LANGUAGE_NAMES.get((locale or "").lower()[:2], "Hindi")
    return (
        f"LANGUAGE: this call is in India. Start in {start}. If the other person clearly speaks another Indian language "
        "(Tamil, Hindi, Telugu, Kannada, Malayalam, Marathi, Bengali, Gujarati) or English, or a mix like Tanglish, "
        "switch to it. Never speak any non-Indian language other than English, even if a short or noisy reply sounds "
        "like one; if unsure, stay in the language you are using. If the caller starts talking while you speak, stop "
        "and listen."
    )


# A model that just answered 429 (quota), 503 (overloaded) or timed out is skipped for a while instead of being
# retried at every step: on a free-tier key that is what made a simulated shop call take minutes.
_MODEL_COOLDOWN: dict[str, float] = {}


def text_models() -> list[str]:
    import time
    models = [os.getenv("GEMINI_MODEL", "gemini-3.8-flash")] + [m.strip() for m in os.getenv(
        "GEMINI_FALLBACK_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-flash-lite-latest,gemini-3.7-flash").split(",") if m.strip()]
    models = list(dict.fromkeys(models))
    now = time.monotonic()
    ready = [m for m in models if _MODEL_COOLDOWN.get(m, 0) <= now]
    return ready or models  # all cooling down: try them anyway


def cool_down(model: str, exc: Exception) -> None:
    import time
    text = str(exc)
    if isinstance(exc, asyncio.TimeoutError) or any(code in text for code in ("429", "503", "RESOURCE_EXHAUSTED", "UNAVAILABLE")):
        _MODEL_COOLDOWN[model] = time.monotonic() + float(os.getenv("GEMINI_MODEL_COOLDOWN_S", "300"))


async def gemini_text(prompt: str, timeout: float = 12.0) -> str:
    """Short text answer from Gemini: GEMINI_MODEL, then GEMINI_FALLBACK_MODELS, skipping models that are cooling down."""
    from google import genai
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    last: Exception | None = None
    for model in text_models():
        try:
            response = await asyncio.wait_for(client.aio.models.generate_content(model=model, contents=prompt), timeout=timeout)
            if response.text:
                return response.text
        except Exception as exc:  # overloaded, quota, timeout: try the next model
            last = exc
            cool_down(model, exc)
    raise RuntimeError(f"no summary: {type(last).__name__ if last else 'empty'}")


def call_limit() -> int:
    """How many providers a mission may phone. In demo mode only HELP_DEMO_MAX_PROVIDERS (default 1)."""
    if demo_provider_phone():
        return max(1, int(os.getenv("HELP_DEMO_MAX_PROVIDERS", "1")))
    return 5


def _distance_m(lat1: float, lng1: float, lat2: float | None, lng2: float | None) -> int | None:
    if lat2 is None or lng2 is None:
        return None
    import math
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(2 * r * math.asin(math.sqrt(a)))


def rank_providers(providers: list[ServiceProvider], lat: float, lng: float) -> list[ServiceProvider]:
    """Open-now first, then nearest, then best rated. Unknown opening hours count as possibly open."""
    for p in providers:
        p.distance_m = _distance_m(lat, lng, p.lat, p.lng)
    return sorted(providers, key=lambda p: (
        p.open_now is False,
        p.distance_m if p.distance_m is not None else 10**9,
        -(p.rating or 0.0),
    ))


_ORDINALS = {
    "1": ["1", "one", "first", "onnu", "ondru", "mudhal", "ஒன்னு", "ஒன்று", "முதல்", "ek", "pehla", "पहला", "एक"],
    "2": ["2", "two", "second", "rendu", "irandu", "ரெண்டு", "இரண்டு", "do", "doosra", "दूसरा", "दो"],
    "3": ["3", "three", "third", "moonu", "moondru", "மூணு", "மூன்று", "teen", "teesra", "तीसरा", "तीन"],
    "auto": ["auto", "you", "any", "nee", "neenga", "நீங்களே", "நீயே", "aap", "आप", "kural", "best"],
}


def resolve_choice(choice: str, options: list[dict[str, Any]]) -> str | None:
    text = (choice or "").strip().lower()
    if not text:
        return None
    for key, words in _ORDINALS.items():
        if text == key or any(w == text or text.startswith(w + " ") for w in words):
            return key if key == "auto" or int(key) <= len(options) else None
    for opt in options:  # "Ramesh" -> the option whose name contains it
        if text in str(opt.get("name", "")).lower():
            return str(opt["index"])
    return None


def _km(distance_m: int | None) -> str:
    if distance_m is None:
        return ""
    return f"{distance_m} m" if distance_m < 1000 else f"{distance_m / 1000:.1f} km"


def choice_prompt(options: list[dict[str, Any]], locale: str) -> str:
    lang = (locale or "en").lower()[:2]
    parts = []
    for o in options:
        bits = [o["name"], _km(o.get("distance_m"))]
        if o.get("rating"):
            bits.append(f"{o['rating']}★")
        if o.get("open_now") is True:
            bits.append({"ta": "இப்போ திறந்திருக்கு", "hi": "अभी खुला है"}.get(lang, "open now"))
        parts.append(f"{o['index']}. " + ", ".join(b for b in bits if b))
    listing = "  ".join(parts)
    if lang == "ta":
        return f"{len(options)} பேர் கிடைச்சாங்க. {listing}. எதை கூப்பிடட்டும்? இல்லன்னா நானே தேர்ந்தெடுக்கட்டுமா?"
    if lang == "hi":
        return f"{len(options)} मिले. {listing}. किसे बुलाऊँ? या मैं खुद चुनूँ?"
    return f"I found {len(options)}. {listing}. Which one should I call, or shall I choose?"


def picked_sentence(name: str, auto: bool, locale: str) -> str:
    lang = (locale or "en").lower()[:2]
    if lang == "ta":
        return f"{name}-ஐ {'நானே தேர்ந்தெடுத்தேன். ' if auto else ''}கூப்பிடறேன்."
    if lang == "hi":
        return f"{name} को {'मैंने चुना. ' if auto else ''}फ़ोन कर रहा हूँ."
    return f"{'I picked' if auto else 'Calling'} {name}{'; calling now' if auto else ''}."


def demo_provider_phone() -> str | None:
    """HELP_DEMO_PROVIDER_PHONE (E.164): when set, every provider is phoned/messaged at this number instead."""
    raw = (os.getenv("HELP_DEMO_PROVIDER_PHONE") or "").strip()
    if not raw:
        from .simulated_calls import simulate_calls
        # Simulated calls ring nobody, but use the same safe path: demo shops fill the shortlist, one call each.
        return "+910000000000" if simulate_calls() else None
    phone = _normalize_phone(raw)
    return "+91" + phone if len(phone) == 10 and phone[0] in "6789" else phone


def _normalize_phone(value: str) -> str:
    cleaned = re.sub(r"[^0-9+]", "", value)
    if cleaned.startswith("0"):
        return "+91" + cleaned[1:]
    if cleaned.startswith("91") and not cleaned.startswith("+"):
        return "+" + cleaned
    return cleaned
