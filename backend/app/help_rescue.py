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

import httpx

logger = logging.getLogger(__name__)

TERMINAL_CALL_STATUSES = {"completed", "failed", "busy", "no-answer"}
SERVICE_QUERIES = {
    "electrician": '["craft"="electrician"]',
    "plumber": '["craft"="plumber"]',
    "mechanic": '["shop"="car_repair"]',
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

    def add_step(self, text: str) -> None:
        self.steps.append({"at": datetime.now(timezone.utc).isoformat(), "text": text})
        self.spoken_update = text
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
    result_summary: str | None = None
    spoken_update: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    session_id: str | None = None
    persist_callback: Callable[[Any], None] | None = field(default=None, init=False, repr=False, compare=False)

    def add_step(self, text: str) -> None:
        self.steps.append({"at": datetime.now(timezone.utc).isoformat(), "text": text})
        self.spoken_update = text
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
            return await self._nearby_osm(category, lat, lng, radius_m)
        # Demo mode: never phone or message a real business. Keep a real nearby name for the story if one exists,
        # but every call/WhatsApp goes to HELP_DEMO_PROVIDER_PHONE, and only the first provider is tried.
        try:
            found = await self._nearby_osm(category, lat, lng, radius_m)
        except Exception:  # Overpass down or slow: the demo still works
            found = []
        if not found:
            found = [ServiceProvider(
                provider_id=f"demo-{category}",
                name=os.getenv("HELP_DEMO_PROVIDER_NAME") or f"Demo {category.title()} Service",
                phone=demo_phone, category=category, lat=lat, lng=lng, source="demo",
            )]
        limit = max(1, int(os.getenv("HELP_DEMO_MAX_PROVIDERS", "1")))
        for provider in found:
            provider.phone = demo_phone
            provider.source = f"{provider.source}+demo-phone"
        return found[:limit]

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
    def __init__(self, places: PlacesResolver | None = None, adiyan: AdiyanWhatsAppAdapter | None = None, store: MissionStore | None = None) -> None:
        self._missions: dict[str, HelpMission] = {}
        self._person_missions: dict[str, CallPersonMission] = {}
        self.store = store or MissionStore()
        self.places = places or PlacesResolver()
        self.adiyan = adiyan or AdiyanWhatsAppAdapter()

    def create_help(self, problem: str, category: str, location: dict[str, Any], locale: str, session_id: str | None = None) -> HelpMission:
        from uuid import uuid4
        mission = HelpMission(str(uuid4()), "searching", problem, category, locale, location, session_id=session_id)
        mission.persist_callback = self._persist
        self._missions[mission.mission_id] = mission
        self._persist(mission)
        return mission

    def create_call_person(self, relationship: str, name: str, phone: str, goal: str, locale: str, session_id: str | None = None) -> CallPersonMission:
        from uuid import uuid4
        mission = CallPersonMission(str(uuid4()), "calling", relationship, name, phone, goal, locale, session_id=session_id)
        mission.persist_callback = self._persist
        self._person_missions[mission.mission_id] = mission
        self._persist(mission)
        return mission

    def _persist(self, mission: HelpMission | CallPersonMission) -> None:
        snapshot = asdict(mission)
        snapshot.pop("persist_callback", None)
        mission_type = "help" if isinstance(mission, HelpMission) else "call_person"
        self.store.save(mission.mission_id, mission_type, mission.status, snapshot, mission.session_id)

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
        mission.location = await self.places.geocode(address)

    async def find_providers(self, mission: HelpMission) -> list[ServiceProvider]:
        await self.prepare_location(mission)
        mission.add_step(f"Finding nearby {mission.category}s.")
        providers = await self.places.nearby(
            mission.category,
            float(mission.location["lat"]),
            float(mission.location["lng"]),
            int(mission.location.get("radius_m", 5000)),
        )
        mission.providers = providers
        return providers

    def voice_prompt_for_provider(self, mission: HelpMission, provider: ServiceProvider) -> str:
        location = mission.location.get("address") or (
            f"latitude {mission.location.get('lat')}, longitude {mission.location.get('lng')}"
        )
        return (
            f"You are Kural calling {provider.name} on behalf of a user who needs help. "
            f"Problem: {mission.problem}. Service category: {mission.category}. "
            f"Location: {location}. "
            "Tell the provider you are an AI assistant calling on behalf of the user. "
            "Ask whether they can come to the location, their earliest ETA, and the visit/service charge. "
            "Do not book, promise payment, or claim confirmation. "
            "Speak in the provider's language and keep the conversation short. "
            "If they cannot help, politely end the call."
        )

    def voice_prompt_for_person(self, mission: CallPersonMission) -> str:
        return (
            f"You are Kural calling {mission.name}, the user's {mission.relationship}. "
            f"Goal: {mission.goal}. The person may be stranded and may have no internet. "
            "Explain that you are an AI assistant calling on behalf of the family. "
            "First understand the problem. Then ask for their location using landmarks, "
            "road/highway name, nearby town, direction of travel, and any other useful clues. "
            "Repeat the location back for confirmation. Do not invent a location. "
            "Keep the conversation calm, short, and natural."
        )

    def get_voice_prompt(self, mission_id: str) -> str:
        mission = self.get(mission_id)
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

            for index, provider in enumerate(providers[:5]):
                mission.current_provider_index = index
                mission.status = "calling"
                mission.add_step(f"Calling {provider.name}.")
                try:
                    call = await exotel_adapter.start_call(
                        mission.mission_id,
                        provider.phone,
                        custom_prompt=self.voice_prompt_for_provider(mission, provider),
                    )
                    mission.call_sids.append(call["call_sid"])
            self._persist(mission)
                    self._persist(mission)
                    status = await exotel_adapter.wait_for_terminal(call["call_sid"], timeout_seconds=180)
                except Exception as exc:
                    logger.exception("Provider call failed provider=%s", provider.name)
                    status = "failed"
                    mission.add_step(f"Call to {provider.name} failed: {type(exc).__name__}")

                if status == "completed":
                    mission.status = "done"
                    mission.result_summary = f"{provider.name} answered the call. Kural completed the provider conversation."
                    mission.add_step(mission.result_summary)
                    return

                mission.add_step(f"{provider.name} did not answer.")
                if self.adiyan.configured:
                    mission.status = "messaging"
                    try:
                        await self.adiyan.send(
                            provider.phone,
                            (
                                f"Hi, this is Kural, an AI assistant helping someone with {mission.problem}. "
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

            mission.status = "failed"
            mission.result_summary = "No nearby provider answered and no WhatsApp fallback succeeded."
            mission.add_step(mission.result_summary)
        except Exception as exc:
            logger.exception("Help mission failed")
            mission.status = "failed"
            mission.result_summary = "Kural could not complete the help search."
            mission.add_step(f"Mission failed: {type(exc).__name__}")

    async def run_call_person(self, mission_id: str, exotel_adapter) -> None:
        mission = self._person_missions[mission_id]
        try:
            mission.add_step(f"Calling {mission.name}.")
            call = await exotel_adapter.start_call(
                mission.mission_id,
                mission.phone,
                custom_prompt=self.voice_prompt_for_person(mission),
            )
            mission.call_sids.append(call["call_sid"])
            mission.add_step(f"Call started with {mission.name}.")
            status = await exotel_adapter.wait_for_terminal(call["call_sid"], timeout_seconds=180)
            if status != "completed":
                mission.status = "failed"
                mission.result_summary = f"Could not complete the call to {mission.name}."
                mission.add_step(mission.result_summary)
                return

            mission.status = "searching"
            mission.add_step("Call completed. Extracting the location described by the caller.")
            location = self.get_call_person_location(mission.mission_id)
            mission.location = location

            description = location.get("description") or location.get("raw_description")
            if not description:
                mission.status = "failed"
                mission.result_summary = "The caller did not provide enough location information."
                mission.add_step(mission.result_summary)
                return

            geo = await self.places.geocode(description)
            mission.location.update(geo)
            mission.add_step(f"Location resolved near {geo.get('address', description)}.")

            providers = await self.places.nearby("mechanic", float(geo["lat"]), float(geo["lng"]), 10000)
            if not providers:
                mission.status = "failed"
                mission.result_summary = "No nearby mechanic with a published phone number was found."
                mission.add_step(mission.result_summary)
                return

            for provider in providers[:5]:
                mission.status = "calling"
                mission.add_step(f"Calling {provider.name} near the caller.")
                try:
                    call = await exotel_adapter.start_call(
                        mission.mission_id,
                        provider.phone,
                        custom_prompt=(
                            f"You are Kural calling {provider.name}. A family member is stranded at "
                            f"{geo.get('address', description)} with a tyre puncture. "
                            "Ask if you can reach them, ETA, and visit/service charge. "
                            "You are an AI assistant. Do not confirm payment or booking without approval."
                        ),
                    )
                    status = await exotel_adapter.wait_for_terminal(call["call_sid"], timeout_seconds=180)
                except Exception:
                    status = "failed"

                if status == "completed":
                    mission.status = "done"
                    mission.result_summary = f"Found and contacted {provider.name} near the caller."
                    mission.add_step(mission.result_summary)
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


def demo_provider_phone() -> str | None:
    """HELP_DEMO_PROVIDER_PHONE (E.164): when set, every provider is phoned/messaged at this number instead."""
    raw = (os.getenv("HELP_DEMO_PROVIDER_PHONE") or "").strip()
    if not raw:
        return None
    phone = _normalize_phone(raw)
    return "+91" + phone if len(phone) == 10 and phone[0] in "6789" else phone


def _normalize_phone(value: str) -> str:
    cleaned = re.sub(r"[^0-9+]", "", value)
    if cleaned.startswith("0"):
        return "+91" + cleaned[1:]
    if cleaned.startswith("91") and not cleaned.startswith("+"):
        return "+" + cleaned
    return cleaned
