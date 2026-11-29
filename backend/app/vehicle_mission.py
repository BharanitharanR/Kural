from __future__ import annotations

import base64
import json
import logging
import os
from dataclasses import asdict, dataclass, field
from uuid import uuid4

import httpx

from .mission_store import MissionStore

logger = logging.getLogger(__name__)


@dataclass
class VehicleMission:
    mission_id: str
    session_id: str
    status: str = "COLLECTING"
    vehicle: dict = field(default_factory=dict)
    problem: dict = field(default_factory=dict)
    evidence: list[dict] = field(default_factory=list)
    ai_assessment: dict = field(default_factory=dict)
    transcript: list[dict] = field(default_factory=list)
    next_question: str | None = None
    result: dict = field(default_factory=dict)


class VehicleMissionRuntime:
    """Backend-only vehicle diagnosis pipeline for the Kural OS demo.

    Gemini extracts facts from text/images. Kural deterministically decides what
    information is still missing and therefore what to ask next.
    """

    def __init__(self, store: MissionStore | None = None) -> None:
        self.store = store or MissionStore()
        self._missions: dict[str, VehicleMission] = {}

    def create(self, session_id: str) -> VehicleMission:
        mission = VehicleMission(mission_id=str(uuid4()), session_id=session_id)
        self._missions[mission.mission_id] = mission
        self._persist(mission)
        return mission

    def get(self, mission_id: str) -> VehicleMission:
        if mission_id not in self._missions:
            row = self.store.get(mission_id)
            if not row or row["mission_type"] != "vehicle_diagnosis":
                raise ValueError("Vehicle mission not found")
            self._missions[mission_id] = self._from_snapshot(row["snapshot"])
        return self._missions[mission_id]

    async def process(
        self,
        mission_id: str,
        text: str,
        image_data_url: str | None = None,
    ) -> VehicleMission:
        mission = self.get(mission_id)
        mission.transcript.append({"speaker": "owner", "text": text})
        facts = await self._extract(text, mission, image_data_url)
        self._merge(mission, facts)

        if image_data_url:
            mission.evidence.append({
                "type": "image",
                "label": "owner-provided vehicle image",
                "mime_type": image_data_url.split(";", 1)[0].replace("data:", ""),
            })

        mission.next_question = self._next_question(mission)
        mission.status = "READY_TO_CONTACT" if mission.next_question is None else "COLLECTING"
        if mission.next_question:
            mission.transcript.append({"speaker": "kural", "text": mission.next_question})
        else:
            mission.transcript.append({
                "speaker": "kural",
                "text": "I have enough information to contact a mechanic.",
            })
        self._persist(mission)
        return mission

    async def contact_mechanic(self, mission_id: str) -> VehicleMission:
        mission = self.get(mission_id)
        if mission.status not in {"READY_TO_CONTACT", "MECHANIC_CONTACTING", "MECHANIC_COMPLETE"}:
            raise ValueError("Collect the required vehicle information before contacting a mechanic")

        mission.status = "MECHANIC_CONTACTING"
        self._persist(mission)

        summary = self._mechanic_context(mission)
        mission.transcript.extend([
            {
                "speaker": "kural",
                "text": (
                    "Hello, I'm Kural, an AI voice operating system calling on behalf of the owner. "
                    f"{summary}"
                ),
            },
            {
                "speaker": "mechanic",
                "text": "Can you tell me the make, model and what exactly happens when you try to start it?",
            },
            {
                "speaker": "kural",
                "text": self._mechanic_answer(mission),
            },
            {
                "speaker": "mechanic",
                "text": "I can come at 6 PM. The visit charge is ₹200. I will confirm the repair cost after inspection.",
            },
        ])
        mission.result = {
            "provider_name": "Ravi Bike Service",
            "availability": "18:00",
            "visit_charge_inr": 200,
            "repair_cost": "after inspection",
            "mechanic_summary": self._mechanic_answer(mission),
        }
        mission.status = "AWAITING_APPROVAL"
        self._persist(mission)
        return mission

    def _next_question(self, mission: VehicleMission) -> str | None:
        vehicle = mission.vehicle
        problem = mission.problem

        if not vehicle.get("category"):
            return "Is it a car, motorcycle, scooter, or another type of vehicle?"
        if not vehicle.get("make") or not vehicle.get("model"):
            return "What is the make and model?"
        if not problem.get("symptoms"):
            return "What happens when you try to start it? Tell me exactly what you hear or see."
        if not problem.get("onset"):
            return "When did the problem start?"
        if not mission.evidence:
            return "Can you send me a photo of the dashboard or the part that's showing the problem?"
        return None

    def _mechanic_context(self, mission: VehicleMission) -> str:
        v = mission.vehicle
        p = mission.problem
        possible = mission.ai_assessment.get("possible_issues", [])
        issue_text = ", ".join(possible) if possible else "no specific issue has been confirmed"
        return (
            f"The vehicle is a {v.get('category', 'vehicle')}, {v.get('make', 'unknown make')} "
            f"{v.get('model', 'unknown model')}. The reported problem is {p.get('summary', 'vehicle will not start')}. "
            f"Symptoms: {', '.join(p.get('symptoms', [])) or 'not provided'}. "
            f"Possible issues from the owner's evidence: {issue_text}. "
            "These are observations, not a confirmed diagnosis."
        )

    def _mechanic_answer(self, mission: VehicleMission) -> str:
        v = mission.vehicle
        p = mission.problem
        evidence = mission.ai_assessment.get("image_observations", [])
        answer = (
            f"It is a {v.get('make', 'unknown')} {v.get('model', 'unknown')}. "
            f"The owner reports: {p.get('summary', 'it will not start')}. "
            f"The symptoms are {', '.join(p.get('symptoms', [])) or 'not specified'}."
        )
        if evidence:
            answer += f" I also have this image evidence: {'; '.join(evidence)}."
        return answer

    async def _extract(self, text: str, mission: VehicleMission, image_data_url: str | None) -> dict:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            return self._fallback_extract(text)

        model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
        parts = [{
            "text": (
                "Extract vehicle mission facts from the owner's latest message. "
                "Do not invent missing facts. Infer obvious categories: 'bike' means "
                "two_wheeler, 'scooter' means two_wheeler, 'car' means car. "
                "Return JSON only. Existing mission context follows:\n"
                + json.dumps({
                    "vehicle": mission.vehicle,
                    "problem": mission.problem,
                    "ai_assessment": mission.ai_assessment,
                }, ensure_ascii=False)
                + "\nLatest owner message:\n"
                + text
            )
        }]
        if image_data_url:
            try:
                header, encoded = image_data_url.split(",", 1)
                mime_type = header.split(":", 1)[1].split(";", 1)[0]
                parts.append({
                    "inline_data": {
                        "mime_type": mime_type,
                        "data": encoded,
                    }
                })
                parts[0]["text"] += (
                    "\nAn image is attached. Describe only visible evidence. "
                    "Do not claim a precise mechanical diagnosis from an image alone."
                )
            except ValueError:
                logger.warning("Invalid image data URL supplied to vehicle mission")

        schema = {
            "type": "OBJECT",
            "properties": {
                "vehicle": {
                    "type": "OBJECT",
                    "properties": {
                        "category": {"type": "STRING"},
                        "make": {"type": "STRING"},
                        "model": {"type": "STRING"},
                    },
                },
                "problem": {
                    "type": "OBJECT",
                    "properties": {
                        "summary": {"type": "STRING"},
                        "symptoms": {"type": "ARRAY", "items": {"type": "STRING"}},
                        "onset": {"type": "STRING"},
                    },
                },
                "ai_assessment": {
                    "type": "OBJECT",
                    "properties": {
                        "image_observations": {"type": "ARRAY", "items": {"type": "STRING"}},
                        "possible_issues": {"type": "ARRAY", "items": {"type": "STRING"}},
                        "confidence": {"type": "NUMBER"},
                    },
                },
            },
        }

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": schema,
                "temperature": 0.1,
            },
        }
        async with httpx.AsyncClient(timeout=25) as client:
            response = await client.post(
                url,
                params={"key": api_key},
                json=payload,
            )
        response.raise_for_status()
        body = response.json()
        candidate = body.get("candidates", [{}])[0]
        content = candidate.get("content", {})
        output = "".join(p.get("text", "") for p in content.get("parts", []))
        return json.loads(output)

    @staticmethod
    def _fallback_extract(text: str) -> dict:
        lower = text.lower()
        vehicle = {}
        if any(word in lower for word in ("bike", "motorcycle", "scooter", "two wheeler", "two-wheeler")):
            vehicle["category"] = "two_wheeler"
        elif "car" in lower:
            vehicle["category"] = "car"

        problem = {}
        if any(word in lower for word in ("won't start", "will not start", "doesn't start", "not starting")):
            problem["summary"] = "vehicle will not start"
        return {"vehicle": vehicle, "problem": problem}

    def _merge(self, mission: VehicleMission, facts: dict) -> None:
        for key in ("vehicle", "problem", "ai_assessment"):
            incoming = facts.get(key) or {}
            current = getattr(mission, key)
            for field_name, value in incoming.items():
                if value not in (None, "", [], {}):
                    if isinstance(value, list) and isinstance(current.get(field_name), list):
                        current[field_name] = list(dict.fromkeys(current[field_name] + value))
                    else:
                        current[field_name] = value

    def _persist(self, mission: VehicleMission) -> None:
        self.store.save(
            mission.mission_id,
            "vehicle_diagnosis",
            mission.status,
            asdict(mission),
            mission.session_id,
        )

    @staticmethod
    def _from_snapshot(data: dict) -> VehicleMission:
        return VehicleMission(**data)
