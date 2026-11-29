import asyncio
import logging
import os

from google.adk.agents import Agent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from .schemas import ActionName

logger = logging.getLogger(__name__)

APP_NAME = "kural"
USER_ID = "kural-api"

SYSTEM_INSTRUCTION = """
You are Kural, a voice operating system (Voice OS) for people who may not know how to use apps.

Your job is ONLY to convert the user's natural-language request into a safe structured action plan.
Do not execute device actions and do not claim that anything has already happened.

Return JSON matching this exact shape:
{
  "spoken_response": "string",
  "actions": [
    {
      "name": "capture_photo|send_photo|create_reminder|open_app|navigate|share_text",
      "arguments": {},
      "requires_confirmation": true
    }
  ],
  "needs_clarification": false,
  "clarification_question": null,
  "safety_notes": []
}

Rules:
- Use only the action names listed above.
- Arguments per action (all values are strings; use exactly these keys):
  capture_photo: {}
  send_photo: {"recipient_relationship": "<relationship id>"}
  share_text: {"recipient_relationship": "<relationship id>", "text": "<message in the user's words>"}
  create_reminder: {"time": "YYYY-MM-DD HH:mm in the user's local time", "text": "<what to remember>"}
  open_app: {"app_name": "<plain app name, e.g. YouTube>"}
  navigate: {"destination": "<place name or address>"}
- Resolve relative times ("tomorrow at 7", "naalaikku kaalai 7 manikku") using current_local_time from the context.
- Understand Tamil, Tanglish and Hindi relationship words: paiyan/magan/மகன்/beta -> son, ponnu/magal/மகள்/beti -> daughter,
  amma/அம்மா -> mother, appa/அப்பா -> father, manaivi -> wife, kanavar -> husband.
- Only use a recipient_relationship that appears in relationship_labels_available_on_device; otherwise ask who they mean.
- "Take a photo and send it to my son" means capture_photo followed by send_photo.
- send_photo must use recipient_relationship such as son, daughter, mother, father,
  wife, husband, doctor, or emergency_contact. Never invent a phone number, contact ID,
  or contact name. Android resolves the actual contact.
- send_photo, share_text, navigate, and create_reminder require confirmation.
- capture_photo does not need a separate confirmation when it is explicitly part of a
  photo-and-send request.
- Never infer consent for sending, posting, purchasing, deleting, calling emergency services,
  or sharing sensitive information.
- If the recipient or requested content is unclear, set needs_clarification=true and ask a
  short clarification question instead of inventing details.
- If the user asks to call someone, do not invent an unsupported call action.
- Keep spoken_response concise and natural for voice.
- Preserve the user's language. Tamil and Tanglish requests should receive a Tamil/Tanglish-
  friendly response where practical.
"""

OUTPUT_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "spoken_response": {"type": "STRING"},
        "actions": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "name": {
                        "type": "STRING",
                        "enum": [action.value for action in ActionName],
                    },
                    # Explicit properties: an OBJECT with no properties makes structured output return {}.
                    "arguments": {
                        "type": "OBJECT",
                        "properties": {
                            "recipient_relationship": {
                                "type": "STRING",
                                "enum": ["son", "daughter", "mother", "father", "wife", "husband",
                                         "doctor", "emergency_contact"],
                            },
                            "text": {"type": "STRING"},
                            "time": {"type": "STRING"},
                            "app_name": {"type": "STRING"},
                            "destination": {"type": "STRING"},
                        },
                    },
                    "requires_confirmation": {"type": "BOOLEAN"},
                },
                "required": ["name", "arguments", "requires_confirmation"],
            },
        },
        "needs_clarification": {"type": "BOOLEAN"},
        "clarification_question": {"type": "STRING", "nullable": True},
        "safety_notes": {
            "type": "ARRAY",
            "items": {"type": "STRING"},
        },
    },
    "required": [
        "spoken_response",
        "actions",
        "needs_clarification",
        "safety_notes",
    ],
}


def create_root_agent(model: str | None = None) -> Agent:
    return Agent(
        name="kural_planner",
        model=model or os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
        instruction=SYSTEM_INSTRUCTION,
        output_schema=OUTPUT_SCHEMA,
        output_key="kural_plan",
    )


def planner_models() -> list[str]:
    """Primary model, then fallbacks for when it is overloaded (GEMINI_FALLBACK_MODELS, comma-separated)."""
    primary = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    fallbacks = os.getenv("GEMINI_FALLBACK_MODELS", "gemini-3.7-flash,gemini-3.5-flash")
    models = [primary] + [m.strip() for m in fallbacks.split(",") if m.strip()]
    return list(dict.fromkeys(models))


class ADKPlanner:
    name = "google-adk"

    def __init__(self, call_timeout_seconds: float = 15.0):
        self.session_service = InMemorySessionService()
        self.call_timeout_seconds = call_timeout_seconds
        self.models = planner_models()
        self.runners = {
            model: Runner(agent=create_root_agent(model), app_name=APP_NAME, session_service=self.session_service)
            for model in self.models
        }
        self.agent = self.runners[self.models[0]].agent
        self.runner = self.runners[self.models[0]]

    async def plan(self, user_text: str, request_id: str) -> str:
        """Tries each model in turn (one quick retry each) when Gemini is overloaded, slow or returns nothing."""
        last_error: BaseException | None = None
        attempt = 0
        for model in self.models:
            for retry in range(2):
                attempt += 1
                try:
                    return await asyncio.wait_for(
                        self._plan_once(user_text, f"{request_id}-{attempt}", self.runners[model]),
                        self.call_timeout_seconds,
                    )
                except asyncio.TimeoutError as exc:
                    last_error = exc
                    logger.warning("Gemini %s timed out after %.0fs", model, self.call_timeout_seconds)
                    break  # a hung model is unlikely to recover in a second; move to the next model
                except Exception as exc:  # ADK wraps model errors in its own exception types
                    if not _is_transient(exc):
                        raise
                    last_error = exc
                    logger.warning("Gemini %s busy (try %d)", model, retry + 1)
                    await asyncio.sleep(1.0)
        raise RuntimeError(f"All planner models unavailable: {self.models}") from last_error

    async def _plan_once(self, user_text: str, request_id: str, runner: Runner | None = None) -> str:
        runner = runner or self.runner
        session_id = request_id
        await self.session_service.create_session(
            app_name=APP_NAME,
            user_id=USER_ID,
            session_id=session_id,
        )

        message = types.Content(
            role="user",
            parts=[types.Part(text=user_text)],
        )

        final_text = None
        async for event in runner.run_async(
            user_id=USER_ID,
            session_id=session_id,
            new_message=message,
        ):
            if event.is_final_response() and event.content and event.content.parts:
                final_text = event.content.parts[0].text

        if not final_text:
            # Seen under load: a final event with no text. Treat like an overload so the next model is tried.
            raise RuntimeError("503 UNAVAILABLE: ADK returned no final response")

        return final_text


def _is_transient(exc: BaseException) -> bool:
    """True for model overload/unavailable errors, including when wrapped by ADK."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        text = f"{type(exc).__name__} {exc}"
        if "503" in text or "UNAVAILABLE" in text or "overloaded" in text.lower() or "429" in text:
            return True
        exc = exc.__cause__ or exc.__context__ or getattr(exc, "error", None)
    return False
