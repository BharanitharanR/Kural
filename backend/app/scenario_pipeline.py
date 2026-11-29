from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from uuid import uuid4

import httpx


@dataclass
class ScenarioPipeline:
    pipeline_id: str
    session_id: str
    persona: str
    title: str
    goal: str
    context: dict = field(default_factory=dict)
    steps: list[dict] = field(default_factory=list)
    capabilities: list[str] = field(default_factory=list)
    success_criteria: list[str] = field(default_factory=list)
    pending_questions: list[str] = field(default_factory=list)
    raw_request: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


class ScenarioPipelineRuntime:
    """Builds a custom Kural demo pipeline from spoken scenario intent.

    The browser owns the voice session. This runtime turns the conversation into
    a reusable, structured pipeline that can later be connected to real Kural
    capabilities such as Human API, image analysis, approval and verification.
    """

    def __init__(self) -> None:
        self._pipelines: dict[str, ScenarioPipeline] = {}

    async def design(self, text: str, session_id: str | None = None) -> ScenarioPipeline:
        pid = str(uuid4())
        sid = session_id or str(uuid4())
        data = await self._generate(text)
        pipeline = ScenarioPipeline(
            pipeline_id=pid,
            session_id=sid,
            persona=data.get("persona", "owner_intake"),
            title=data.get("title", "Kural scenario"),
            goal=data.get("goal", text),
            context=data.get("context", {}),
            steps=data.get("steps", []),
            capabilities=data.get("capabilities", []),
            success_criteria=data.get("success_criteria", []),
            pending_questions=data.get("pending_questions", []),
            raw_request=text,
        )
        self._pipelines[pid] = pipeline
        return pipeline

    def get(self, pipeline_id: str) -> ScenarioPipeline:
        try:
            return self._pipelines[pipeline_id]
        except KeyError as exc:
            raise ValueError("Scenario pipeline not found") from exc

    async def _generate(self, text: str) -> dict:
        key = os.getenv("GEMINI_API_KEY")
        if not key:
            return self._fallback(text)

        model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
        schema = {
            "type": "OBJECT",
            "properties": {
                "persona": {
                    "type": "STRING",
                    "enum": ["owner_intake", "autonomous_caller", "response_agent"],
                },
                "title": {"type": "STRING"},
                "goal": {"type": "STRING"},
                "context": {"type": "OBJECT"},
                "steps": {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "name": {"type": "STRING"},
                            "instruction": {"type": "STRING"},
                            "kind": {"type": "STRING"},
                        },
                    },
                },
                "capabilities": {"type": "ARRAY", "items": {"type": "STRING"}},
                "success_criteria": {"type": "ARRAY", "items": {"type": "STRING"}},
                "pending_questions": {"type": "ARRAY", "items": {"type": "STRING"}},
            },
            "required": [
                "persona",
                "title",
                "goal",
                "context",
                "steps",
                "capabilities",
                "success_criteria",
                "pending_questions",
            ],
        }
        instruction = """You are the Kural OS scenario architect.
Turn a user's spoken description into a concrete executable demo pipeline.
There are exactly three persona flavors:
1. owner_intake: Kural interviews the business/user, gathers facts and evidence.
2. autonomous_caller: Kural becomes the caller and contacts another person/business, carrying the gathered context and answering their questions.
3. response_agent: Kural receives a query and responds using the scenario context.

Infer the persona from the request. Do not ask for a category that is already obvious.
For example, 'my bike won't start' means vehicle category two_wheeler and should lead to make/model.
Do not invent facts. Put unknown required information in pending_questions.
Return JSON only."""
        payload = {
            "contents": [{
                "role": "user",
                "parts": [{"text": instruction + "\n\nScenario:\n" + text}],
            }],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": schema,
                "temperature": 0.1,
            },
        }
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        async with httpx.AsyncClient(timeout=25) as client:
            response = await client.post(url, params={"key": key}, json=payload)
        response.raise_for_status()
        body = response.json()
        output = "".join(
            part.get("text", "")
            for part in body.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        )
        return json.loads(output)

    @staticmethod
    def _fallback(text: str) -> dict:
        lower = text.lower()
        persona = "owner_intake"
        if any(x in lower for x in ("call them", "call the mechanic", "autonomous", "you call", "speak to the")):
            persona = "autonomous_caller"
        elif any(x in lower for x in ("answer", "respond", "reply to", "customer asks")):
            persona = "response_agent"
        return {
            "persona": persona,
            "title": "Custom Kural scenario",
            "goal": text,
            "context": {},
            "steps": [
                {"name": "Understand", "instruction": "Extract intent and known facts.", "kind": "reason"},
                {"name": "Collect", "instruction": "Ask only for missing information.", "kind": "voice"},
                {"name": "Execute", "instruction": "Use the appropriate Kural capability.", "kind": "action"},
                {"name": "Verify", "instruction": "Confirm the outcome and report it.", "kind": "verify"},
            ],
            "capabilities": ["voice", "mission_context"],
            "success_criteria": ["The scenario completes with the requested outcome."],
            "pending_questions": [],
        }
