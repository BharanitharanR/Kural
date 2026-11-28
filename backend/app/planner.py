import json
import logging
from typing import Protocol
from uuid import uuid4

from pydantic import ValidationError

from .config import Settings
from .schemas import ActionName, PlanRequest, PlanResponse, PlannedAction
from .adk_agent import ADKPlanner

logger = logging.getLogger(__name__)

class Planner(Protocol):
    name: str

    async def plan(self, request: PlanRequest, request_id: str) -> PlanResponse: ...


class MockPlanner:
    name = "mock"

    async def plan(self, request: PlanRequest, request_id: str) -> PlanResponse:
        text = request.text.lower()
        if any(word in text for word in ("photo", "picture", "போட்டோ", "புகைப்படம்")) and any(
            word in text for word in ("send", "அனுப்பு", "அனுப்பி")
        ):
            relationship = next(
                (key for key in ("son", "daughter", "mother", "father", "wife", "husband")
                 if key in text),
                None,
            )
            if relationship is None:
                return PlanResponse(
                    request_id=request_id, provider=self.name,
                    spoken_response="யாருக்கு அனுப்ப வேண்டும்? Who should I send it to?",
                    needs_clarification=True,
                    clarification_question="Who should receive the photo?",
                )
            result = PlanResponse(
                request_id=request_id, provider=self.name,
                spoken_response=f"I'll take a photo and prepare it to send to your {relationship}.",
                actions=[
                    PlannedAction(name=ActionName.CAPTURE_PHOTO, arguments={"purpose": "photo requested by user"}),
                    PlannedAction(
                        name=ActionName.SEND_PHOTO,
                        arguments={"recipient_relationship": relationship, "photo_source": "latest_capture"},
                        requires_confirmation=True,
                    ),
                ],
            )
            return validate_plan(result, request)
        return PlanResponse(
            request_id=request_id, provider=self.name,
            spoken_response="I understood your request, but this demo planner does not support that action yet.",
            needs_clarification=True,
            clarification_question="Please try: take a photo and send it to my son.",
            safety_notes=["Mock planner supports the photo-to-relationship demonstration only."],
        )


def validate_plan(plan: PlanResponse, request: PlanRequest) -> PlanResponse:
    """Apply server-side policy to untrusted model output before returning it."""
    allowed = set(request.available_tools or list(ActionName))
    safe_actions: list[PlannedAction] = []
    allowed_relationships = {"son", "daughter", "mother", "father", "wife", "husband", "doctor", "emergency_contact"}
    for action in plan.actions:
        if action.name not in allowed:
            continue
        args = dict(action.arguments)
        if action.name == ActionName.SEND_PHOTO:
            relationship = args.get("recipient_relationship")
            if relationship not in allowed_relationships:
                continue
            args = {"recipient_relationship": relationship, "photo_source": "latest_capture"}
            safe_actions.append(PlannedAction(name=action.name, arguments=args, requires_confirmation=True))
        elif action.name == ActionName.SHARE_TEXT:
            if not isinstance(args.get("text"), str) or not args["text"].strip():
                continue
            safe_actions.append(PlannedAction(name=action.name, arguments=args, requires_confirmation=True))
        elif action.name in {ActionName.CREATE_REMINDER, ActionName.NAVIGATE}:
            safe_actions.append(PlannedAction(name=action.name, arguments=args, requires_confirmation=True))
        else:
            safe_actions.append(PlannedAction(name=action.name, arguments=args, requires_confirmation=action.requires_confirmation))
    plan.actions = safe_actions
    return plan


class GeminiPlanner:
    name = "gemini"

    def __init__(self, settings: Settings):
        if not settings.gemini_api_key:
            raise ValueError("GEMINI_API_KEY is required when planner provider is gemini")
        self.client = genai.Client(api_key=settings.gemini_api_key)
        self.model = settings.gemini_model

    async def plan(self, request: PlanRequest, request_id: str) -> PlanResponse:
        context = {
            "user_text": request.text,
            "language_hint": request.language,
            "locale": request.locale,
            "relationship_labels_available_on_device": list(request.relationships.keys()),
            "available_tools": [tool.value for tool in request.available_tools] if request.available_tools else [a.value for a in ActionName],
        }
        schema = {
            "type": "OBJECT",
            "properties": {
                "spoken_response": {"type": "STRING"},
                "actions": {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "name": {"type": "STRING", "enum": [a.value for a in ActionName]},
                            "arguments": {"type": "OBJECT"},
                            "requires_confirmation": {"type": "BOOLEAN"},
                        },
                        "required": ["name", "arguments", "requires_confirmation"],
                    },
                },
                "needs_clarification": {"type": "BOOLEAN"},
                "clarification_question": {"type": "STRING", "nullable": True},
                "safety_notes": {"type": "ARRAY", "items": {"type": "STRING"}},
            },
            "required": ["spoken_response", "actions", "needs_clarification", "safety_notes"],
        }
        response = await self.client.aio.models.generate_content(
            model=self.model,
            contents=json.dumps(context, ensure_ascii=False),
            config=types.GenerateContentConfig(
                system_instruction="Return the requested Kural action plan as JSON.",
                response_mime_type="application/json",
                response_schema=schema,
                temperature=0.1,
            ),
        )
        try:
            payload = json.loads(response.text or "{}")
            result = PlanResponse.model_validate({**payload, "request_id": request_id, "provider": self.name})
            return validate_plan(result, request)
        except (json.JSONDecodeError, ValidationError, TypeError) as exc:
            logger.exception("Gemini returned an invalid action plan")
            raise ValueError("The planner returned an invalid action plan. Please retry.") from exc


_adk_planner: ADKPlanner | None = None


def build_planner(settings: Settings) -> Planner:
    global _adk_planner
    provider = settings.planner_provider.lower()
    if provider == "mock":
        return MockPlanner()
    if provider in {"adk", "google-adk", "gemini"}:
        if not settings.gemini_api_key:
            raise ValueError("GEMINI_API_KEY is required when using Google ADK")
        if _adk_planner is None:
            _adk_planner = ADKPlanner()
        return ADKPlannerAdapter(_adk_planner)
    if provider == "auto":
        if settings.gemini_api_key:
            if _adk_planner is None:
                _adk_planner = ADKPlanner()
            return ADKPlannerAdapter(_adk_planner)
        return MockPlanner()
    raise ValueError(f"Unsupported PLANNER_PROVIDER: {provider}")


class ADKPlannerAdapter:
    name = "google-adk"

    def __init__(self, planner: ADKPlanner):
        self.planner = planner

    async def plan(self, request: PlanRequest, request_id: str) -> PlanResponse:
        context = {
            "user_text": request.text,
            "language_hint": request.language,
            "locale": request.locale,
            "relationship_labels_available_on_device": list(request.relationships.keys()),
            "available_tools": [tool.value for tool in request.available_tools]
            if request.available_tools
            else [a.value for a in ActionName],
        }
        prompt = (
            "Create a Kural action plan for this request. Return only the required JSON.\n"
            + json.dumps(context, ensure_ascii=False)
        )
        raw = await self.planner.plan(prompt, request_id)
        try:
            payload = json.loads(raw)
            result = PlanResponse.model_validate(
                {**payload, "request_id": request_id, "provider": self.name}
            )
            return validate_plan(result, request)
        except (json.JSONDecodeError, ValidationError, TypeError) as exc:
            logger.exception("ADK returned an invalid action plan")
            raise ValueError("The ADK agent returned an invalid action plan. Please retry.") from exc


def new_request_id() -> str:
    return str(uuid4())
