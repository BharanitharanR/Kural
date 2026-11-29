from __future__ import annotations

import asyncio
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from uuid import uuid4

from .mission_store import MissionStore


@dataclass
class MockProvider:
    provider_id: str
    name: str
    phone: str
    language: str = "hi-IN"


@dataclass
class Mission:
    mission_id: str
    status: str
    goal: str
    provider: MockProvider
    result: dict
    transcript: list[dict]
    approval_required: bool = True
    approved: bool = False
    session_id: str | None = None


class HumanAPIMissionRuntime:
    """Deterministic Human API runtime used for the hackathon mock-call demo.

    The mock simulates the same lifecycle that a real telephony adapter will use:
    discover -> call -> converse -> extract -> await approval -> confirm.
    """

    def __init__(self, store: MissionStore | None = None) -> None:
        self._missions: dict[str, Mission] = {}
        self.store = store or MissionStore()
        self._providers = [
            MockProvider(
                provider_id="mechanic-demo-001",
                name="Ravi Bike Service",
                phone="+919999999999",
            )
        ]

    def create(self, goal: str, session_id: str | None = None) -> Mission:
        mission_id = str(uuid4())
        provider = self._providers[0]
        mission = Mission(
            mission_id=mission_id,
            status="DISCOVERING_PROVIDER",
            goal=goal,
            provider=provider,
            result={},
            transcript=[],
            session_id=session_id,
        )
        self._missions[mission_id] = mission
        self._persist(mission)
        return mission

    async def run_mock_call(self, mission_id: str) -> Mission:
        mission = self._get(mission_id)
        mission.status = "CONTACTING_PROVIDER"
        self._persist(mission)
        await asyncio.sleep(0.05)

        mission.status = "CONVERSATION"
        self._persist(mission)
        mission.transcript.extend(
            [
                {
                    "speaker": "kural",
                    "language": "hi-IN",
                    "text": (
                        "नमस्ते, मैं कुरल हूँ, भारणी का AI असिस्टेंट। "
                        "उनकी बाइक स्टार्ट नहीं हो रही है। क्या आप आज उनके घर आकर बाइक देख सकते हैं?"
                    ),
                },
                {
                    "speaker": "provider",
                    "language": "hi-IN",
                    "text": "हाँ, मैं शाम को छह बजे आ सकता हूँ।",
                },
                {
                    "speaker": "kural",
                    "language": "hi-IN",
                    "text": "ठीक है। विज़िट का चार्ज कितना होगा?",
                },
                {
                    "speaker": "provider",
                    "language": "hi-IN",
                    "text": (
                        "दो सौ रुपये विज़िट चार्ज है। बाइक देखने के बाद ही रिपेयर का खर्च बता पाऊँगा।"
                    ),
                },
            ]
        )

        await asyncio.sleep(0.05)
        mission.status = "RESULT_EXTRACTED"
        self._persist(mission)
        mission.result = {
            "availability": "18:00",
            "home_visit": True,
            "visit_charge_inr": 200,
            "repair_cost": "after inspection",
            "language": "hi-IN",
            "provider_name": mission.provider.name,
        }

        mission.status = "AWAITING_APPROVAL"
        self._persist(mission)
        return mission

    async def approve(self, mission_id: str) -> Mission:
        mission = self._get(mission_id)
        if mission.status != "AWAITING_APPROVAL":
            raise ValueError(f"Mission is not awaiting approval: {mission.status}")

        mission.approved = True
        mission.status = "COMMITTING"
        self._persist(mission)
        await asyncio.sleep(0.05)

        mission.transcript.extend(
            [
                {
                    "speaker": "kural",
                    "language": "hi-IN",
                    "text": "ठीक है, छह बजे आ जाइए। हम कन्फर्म कर रहे हैं।",
                },
                {
                    "speaker": "provider",
                    "language": "hi-IN",
                    "text": "ठीक है, मैं छह बजे पहुँच जाऊँगा।",
                },
            ]
        )
        mission.status = "COMMITTED"
        self._persist(mission)
        return mission

    def find_by_call_sid(self, call_sid: str) -> str | None:
        """Find the mission whose outbound call has this Exotel CallSid."""
        for mission in self._missions.values():
            if (mission.result or {}).get("call_sid") == call_sid:
                return mission.mission_id
        row = self.store.find_by_call_sid(call_sid)
        if row and row["mission_type"] == "human_api":
            self._missions[row["mission_id"]] = self._from_snapshot(row["snapshot"])
            return row["mission_id"]
        return None

    def update_result_from_transcript(self, mission_id: str) -> Mission:
        mission = self.get(mission_id)
        text = " ".join(item.get("text", "") for item in mission.transcript)
        result = dict(mission.result)

        time_match = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(AM|PM|am|pm)\b", text)
        if time_match:
            hour = int(time_match.group(1))
            minute = time_match.group(2) or "00"
            meridiem = time_match.group(3).upper()
            result["availability"] = f"{hour:02d}:{minute} {meridiem}"
        else:
            hindi_times = {"छह": "18:00", "सात": "19:00", "आठ": "20:00", "पाँच": "17:00", "पांच": "17:00"}
            for word, value in hindi_times.items():
                if word in text and "बजे" in text:
                    result["availability"] = value
                    break

        charge_match = re.search(r"(?:₹|Rs\.?|INR)\s*(\d{2,6})|\b(\d{2,6})\s*(?:rupees|रुपये|रुपए)", text, re.I)
        if charge_match:
            result["visit_charge_inr"] = int(charge_match.group(1) or charge_match.group(2))
        elif "दो सौ" in text or "दो सौ रुपये" in text:
            result["visit_charge_inr"] = 200

        if result.get("availability") or result.get("visit_charge_inr") is not None:
            result["provider_name"] = mission.provider.name
            mission.result = result
            self._persist(mission)
        return mission

    def get(self, mission_id: str) -> Mission:
        if mission_id not in self._missions:
            row = self.store.get(mission_id)
            if row and row["mission_type"] == "human_api":
                self._missions[mission_id] = self._from_snapshot(row["snapshot"])
        return self._get(mission_id)

    def find_active(self, session_id: str) -> Mission | None:
        row = self.store.active_for_session(session_id)
        if not row:
            return None
        try:
            return self.get(row["mission_id"])
        except ValueError:
            return None

    def _persist(self, mission: Mission) -> None:
        self.store.save(
            mission.mission_id, "human_api", mission.status, asdict(mission), mission.session_id
        )

    @staticmethod
    def _from_snapshot(data: dict) -> Mission:
        return Mission(
            mission_id=data["mission_id"],
            status=data["status"],
            goal=data["goal"],
            provider=MockProvider(**data["provider"]),
            result=data.get("result", {}),
            transcript=data.get("transcript", []),
            approval_required=data.get("approval_required", True),
            approved=data.get("approved", False),
            session_id=data.get("session_id"),
        )

    def _get(self, mission_id: str) -> Mission:
        try:
            return self._missions[mission_id]
        except KeyError as exc:
            raise ValueError(f"Mission not found: {mission_id}") from exc

