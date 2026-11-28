import os

from google.adk.agents import Agent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from .schemas import ActionName

APP_NAME = "kural"
USER_ID = "kural-api"

SYSTEM_INSTRUCTION = """
You are Kural, a voice-first phone assistant for people who may not know how to use apps.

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
                    "arguments": {"type": "OBJECT"},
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


def create_root_agent() -> Agent:
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    return Agent(
        name="kural_planner",
        model=model,
        instruction=SYSTEM_INSTRUCTION,
        output_schema=OUTPUT_SCHEMA,
        output_key="kural_plan",
    )


class ADKPlanner:
    name = "google-adk"

    def __init__(self):
        self.agent = create_root_agent()
        self.session_service = InMemorySessionService()
        self.runner = Runner(
            agent=self.agent,
            app_name=APP_NAME,
            session_service=self.session_service,
        )

    async def plan(self, user_text: str, request_id: str) -> str:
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
        async for event in self.runner.run_async(
            user_id=USER_ID,
            session_id=session_id,
            new_message=message,
        ):
            if event.is_final_response() and event.content and event.content.parts:
                final_text = event.content.parts[0].text

        if not final_text:
            raise RuntimeError("ADK returned no final response")

        return final_text
