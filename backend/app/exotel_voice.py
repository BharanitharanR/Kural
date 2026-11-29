from __future__ import annotations

import base64
import json
import logging
import os
import struct
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import WebSocket

logger = logging.getLogger(__name__)


def _resample_pcm16(payload: bytes, source_rate: int, target_rate: int) -> bytes:
    """Dependency-free PCM16 mono resampling for the telephony bridge."""
    if source_rate == target_rate:
        return payload
    usable = len(payload) // 2 * 2
    if usable == 0:
        return b""
    samples = struct.unpack("<" + "h" * (usable // 2), payload[:usable])

    if source_rate == 8000 and target_rate == 16000:
        out = bytearray()
        for sample in samples:
            out.extend(struct.pack("<hh", sample, sample))
        return bytes(out)

    if source_rate == 24000 and target_rate == 8000:
        count = len(samples) // 3
        return struct.pack("<" + "h" * count, *samples[: count * 3 : 3])

    ratio = target_rate / source_rate
    count = max(1, int(len(samples) * ratio))
    output = [samples[min(len(samples) - 1, int(i / ratio))] for i in range(count)]
    return struct.pack("<" + "h" * len(output), *output)


@dataclass(frozen=True)
class ExotelConfig:
    api_key: str
    api_token: str
    account_sid: str
    exophone: str
    public_base_url: str


class ExotelVoiceAdapter:
    """Real outbound Exotel + Gemini Live bridge.

    Exotel owns PSTN. Kural owns the WebSocket bridge and conversation policy.
    The Mission Runtime remains independent of the telephony provider.
    """

    def __init__(
        self,
        config: ExotelConfig,
        gemini_api_key: str,
        gemini_live_model: str,
    ) -> None:
        self.config = config
        self.gemini_api_key = gemini_api_key
        self.gemini_live_model = gemini_live_model

    async def start_call(self, mission_id: str, phone_number: str) -> dict[str, Any]:
        stream_url = (
            f"{self.config.public_base_url.rstrip('/')}/v1/missions/human-api/"
            f"telephony/stream?mission_id={mission_id}"
        )
        # Exotel accounts live on one cluster: api.exotel.com (Singapore) or api.in.exotel.com (Mumbai).
        # The wrong one returns 401, so it is configurable.
        host = os.getenv("EXOTEL_API_HOST", "api.in.exotel.com")
        url = f"https://{host}/v1/Accounts/{self.config.account_sid}/Calls/connect.json"
        data = {
            "From": phone_number,
            "CallerId": self.config.exophone,
            "StreamUrl": stream_url,
            "StreamType": "bidirectional",
            "TimeLimit": 300,
        }

        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                url,
                data=data,
                auth=(self.config.api_key, self.config.api_token),
            )
            response.raise_for_status()
            payload = response.json()

        call = payload.get("Call", payload.get("call", {}))
        call_sid = call.get("Sid") or call.get("sid")
        if not call_sid:
            raise RuntimeError(f"Exotel response did not contain a call SID: {payload}")

        return {"call_sid": call_sid, "status": call.get("Status", "queued")}

    async def bridge(self, websocket: WebSocket, mission_id: str) -> None:
        import websockets

        await websocket.accept()

        gemini_url = (
            "wss://generativelanguage.googleapis.com/ws/"
            "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
        )
        setup = {
            "setup": {
                "model": f"models/{self.gemini_live_model}",
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {
                        "voiceConfig": {
                            "prebuiltVoiceConfig": {"voiceName": "Puck"}
                        }
                    },
                },
                "systemInstruction": {
                    "parts": [{
                        "text": (
                            "You are Kural, an AI assistant calling on behalf of the user. "
                            "This is a test call to the user's own phone. Speak naturally in "
                            "Hindi. Start by saying that you are Kural and this is a test call, "
                            "then ask whether the person can hear you. Keep responses short "
                            "and conversational. Never claim that a real booking or payment "
                            "has happened."
                        )
                    }]
                },
                "inputAudioTranscription": {},
                "outputAudioTranscription": {},
            }
        }

        async with websockets.connect(
            gemini_url,
            additional_headers={"x-goog-api-key": self.gemini_api_key},
            max_size=None,
            ping_interval=20,
            ping_timeout=20,
        ) as gemini:
            await gemini.send(json.dumps(setup))
            setup_response = json.loads(await gemini.recv())
            if "setupComplete" not in setup_response:
                raise RuntimeError(f"Gemini Live setup failed: {setup_response}")

            await gemini.send(json.dumps({
                "clientContent": {
                    "turns": [{
                        "role": "user",
                        "parts": [{
                            "text": "The call has just been answered. Greet the person now."
                        }],
                    }],
                    "turnComplete": True,
                }
            }))

            async def exotel_to_gemini() -> None:
                while True:
                    event = json.loads(await websocket.receive_text())
                    event_type = event.get("event")

                    if event_type == "media":
                        pcm8 = base64.b64decode(event["media"]["payload"])
                        pcm16 = _resample_pcm16(pcm8, 8000, 16000)
                        await gemini.send(json.dumps({
                            "realtimeInput": {
                                "audio": {
                                    "mimeType": "audio/pcm;rate=16000",
                                    "data": base64.b64encode(pcm16).decode("ascii"),
                                }
                            }
                        }))
                    elif event_type == "stop":
                        break

            async def gemini_to_exotel() -> None:
                async for raw in gemini:
                    message = json.loads(raw)
                    model_turn = message.get("serverContent", {}).get("modelTurn", {})
                    for part in model_turn.get("parts", []):
                        inline_data = part.get("inlineData")
                        if not inline_data:
                            continue
                        if "audio/pcm" not in inline_data.get("mimeType", ""):
                            continue

                        pcm24 = base64.b64decode(inline_data["data"])
                        pcm8 = _resample_pcm16(pcm24, 24000, 8000)
                        if pcm8:
                            await websocket.send_text(json.dumps({
                                "event": "media",
                                "media": {
                                    "payload": base64.b64encode(pcm8).decode("ascii")
                                },
                            }))

            import asyncio
            await asyncio.gather(exotel_to_gemini(), gemini_to_exotel())


def build_exotel_adapter(
    *,
    api_key: str | None,
    api_token: str | None,
    account_sid: str | None,
    exophone: str | None,
    public_base_url: str | None,
    gemini_api_key: str | None,
    gemini_live_model: str,
) -> ExotelVoiceAdapter:
    missing = [
        name
        for name, value in {
            "EXOTEL_API_KEY": api_key,
            "EXOTEL_API_TOKEN": api_token,
            "EXOTEL_ACCOUNT_SID": account_sid,
            "EXOTEL_NUMBER": exophone,
            "KURAL_PUBLIC_URL": public_base_url,
            "GEMINI_API_KEY": gemini_api_key,
        }.items()
        if not value
    ]
    if missing:
        raise ValueError("Missing telephony configuration: " + ", ".join(missing))

    return ExotelVoiceAdapter(
        ExotelConfig(
            api_key=api_key or "",
            api_token=api_token or "",
            account_sid=account_sid or "",
            exophone=exophone or "",
            public_base_url=public_base_url or "",
        ),
        gemini_api_key or "",
        gemini_live_model,
    )
