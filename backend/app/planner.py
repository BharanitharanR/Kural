import json
import logging
from typing import Protocol
from uuid import uuid4
from pydantic import ValidationError

from google import genai
from google.genai import types
from .config import Settings
from .schemas import ActionName, PlanRequest, PlanResponse, PlannedAction

logger = logging.getLogger(__name__)

SYSTEM_INSTRUCTION = """
You are Kural, a voice-first phone assistant for people who may not know how to use apps.
Convert the user's request into a concise, safe, structured action plan.
Return JSON only, matching this schema:
{
  "spoken_response": "string",
  "actions": [{"name": "capture_photo|send_photo|create_reminder|open_app|navigate|share_text",
               "arguments": {}, "requires_confirmation": true}],
  "needs_clarification": false,
  "clarification_question": null,
  "safety_notes": []
}

Rules:
- Never claim an action has already happened. You only plan actions.
- Use only the listed action names and arguments supported below.
- A photo request like "take a photo and send it to my son" must produce capture_photo
  followed by send_photo. For send_photo, arguments may include recipient_relationship="son";
  do not invent contact names, phone numbers, or contact IDs.
- Mark send_photo, sharing, navigation to a destination, and reminders as requiring
  confirmation. capture_photo itself does not require a separate confirmation when it
  is part of a user-requested photo-and-send workflow.
- Never infer consent for sending, posting, purchasing, deleting, calling emergency services,
  or sharing sensitive data. Ask for clarification when the target or content is unclear.
- Resolve relationship labels from context only as hints. The device resolves actual contacts.
- Prefer simple spoken language. Respect the input language; Tamil/Tanglish requests should
  receive a Tamil/Tanglish-friendly spoken_response where possible.
- If user asks to call someone, do not invent a call action. Ask them to use the device dialer.
- Arguments:
  capture_photo: {"purpose": "optional short description"}
  send_photo: {"recipient_relationship": "son|daughter|mother|father|wife|husband|doctor|emergency_contact",
               "photo_source": "latest_capture"}
  create_reminder: {"title": "string", "when_text": "string"}
  open_app: {"app_name": "string"}
  navigate: {"destination": "string"}
  share_text: {"text": "string", "recipient_relationship": "optional relationship"}
"""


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
            return PlanResponse(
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
                system_instruction=SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                response_schema=schema,
                temperature=0.1,
            ),
        )
        try:
            payload = json.loads(response.text or "{}")
            # Apply request-level tool allowlist after parsing, never trust model output alone.
            allowed = set(request.available_tools or list(ActionName))
            payload["actions"] = [a for a in payload.get("actions", []) if a.get("name") in allowed]
            result = PlanResponse.model_validate({**payload, "request_id": request_id, "provider": self.name})
            return result
        except (json.JSONDecodeError, ValidationError, TypeError) as exc:
            logger.exception("Gemini returned an invalid action plan")
            raise ValueError("The planner returned an invalid action plan. Please retry.") from exc


def build_planner(settings: Settings) -> Planner:
    provider = settings.planner_provider.lower()
    if provider == "mock":
        return MockPlanner()
    if provider == "gemini":
        return GeminiPlanner(settings)
    if provider == "auto":
        return GeminiPlanner(settings) if settings.gemini_api_key else MockPlanner()
    raise ValueError(f"Unsupported PLANNER_PROVIDER: {provider}")


def new_request_id() -> str:
    return str(uuid4())
