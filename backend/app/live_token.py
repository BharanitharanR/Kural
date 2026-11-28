import asyncio
from datetime import datetime, timedelta, timezone
import os
from typing import Any

from google import genai


def _create_token_sync(
    api_key: str,
    model: str,
    expire_minutes: int = 30,
    new_session_minutes: int = 2,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    client = genai.Client(
        api_key=api_key,
        http_options={"api_version": "v1alpha"},
    )
    token = client.auth_tokens.create(
        config={
            "uses": 1,
            "expire_time": now + timedelta(minutes=expire_minutes),
            "new_session_expire_time": now + timedelta(minutes=new_session_minutes),
            # Lock only the fields listed below (model, modality, transcription, resumption). Without
            # lock_additional_fields=[], the token's setup replaces the client's whole setup, so the
            # Kural tools and system prompt sent by the tablet are dropped and Gemini cannot act.
            "lock_additional_fields": [],
            "live_connect_constraints": {
                "model": model,
                "config": {
                    "response_modalities": ["AUDIO"],
                    "input_audio_transcription": {},
                    "output_audio_transcription": {},
                    "session_resumption": {},
                },
            },
        }
    )
    return {
        "token": token.name,
        "model": model,
        "expires_at": (now + timedelta(minutes=expire_minutes)).isoformat(),
    }


async def mint_live_token(
    api_key: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    key = api_key or os.getenv("GEMINI_API_KEY")
    if not key:
        raise ValueError("GEMINI_API_KEY is required to mint a Live API token")

    live_model = model or os.getenv("GEMINI_LIVE_MODEL", "gemini-3.8-live")
    return await asyncio.to_thread(_create_token_sync, key, live_model)
