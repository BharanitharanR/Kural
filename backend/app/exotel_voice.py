from __future__ import annotations

import base64
import json
import re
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

    async def start_call(self, mission_id: str, phone_number: str, custom_prompt: str | None = None) -> dict[str, Any]:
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
            if response.is_error:
                import re as _re
                detail = _re.sub(r"\d{6,}", lambda m: "…" + m.group()[-2:], response.text[:400])
                logger.error("Exotel refused the call: HTTP %s %s", response.status_code, detail)
            response.raise_for_status()
            payload = response.json()

        call = payload.get("Call", payload.get("call", {}))
        call_sid = call.get("Sid") or call.get("sid")
        if not call_sid:
            raise RuntimeError(f"Exotel response did not contain a call SID: {payload}")

        return {"call_sid": call_sid, "status": call.get("Status", "queued")}

    async def get_call_status(self, call_sid: str) -> str:
        host = os.getenv("EXOTEL_API_HOST", "api.in.exotel.com")
        url = f"https://{host}/v1/Accounts/{self.config.account_sid}/Calls/{call_sid}.json"
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(
                url,
                auth=(self.config.api_key, self.config.api_token),
            )
            if response.is_error:
                import re as _re
                detail = _re.sub(r"\d{6,}", lambda m: "…" + m.group()[-2:], response.text[:400])
                logger.error("Exotel refused the call: HTTP %s %s", response.status_code, detail)
            response.raise_for_status()
            payload = response.json()
        call = payload.get("Call", payload.get("call", {}))
        return str(call.get("Status", "unknown")).lower()

    async def wait_for_terminal(self, call_sid: str, timeout_seconds: int = 60) -> str:
        import asyncio
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        while asyncio.get_running_loop().time() < deadline:
            status = await self.get_call_status(call_sid)
            if status in {"completed", "failed", "busy", "no-answer"}:
                return status
            await asyncio.sleep(2)
        return "no-answer"

    async def bridge(self, websocket: WebSocket, mission_id: str | None, resolve_mission=None, prompt_resolver=None, transcript_sink=None,
                     options_resolver=None) -> str | None:
        """Bridge an answered Exotel call to Gemini Live.

        Exotel drops query parameters from StreamUrl, so the call is identified from Exotel's
        "start" event (call_sid / custom_parameters) via resolve_mission(call_sid, params) -> mission_id.
        Returns the mission id that was bridged, or None if the call could not be matched.
        """
        import websockets

        await websocket.accept()

        # Exotel sends "connected" then "start" before any media.
        stream_sid = None
        for _ in range(5):
            first = json.loads(await websocket.receive_text())
            if first.get("event") == "start":
                start = first.get("start") or {}
                stream_sid = first.get("stream_sid") or start.get("stream_sid")
                call_sid = start.get("call_sid") or first.get("call_sid")
                params = start.get("custom_parameters") or {}
                mission_id = mission_id or params.get("mission_id")
                if not mission_id and resolve_mission is not None:
                    mission_id = resolve_mission(call_sid, params)
                logger.info("Exotel stream started call_sid=%s matched_mission=%s media_format=%s",
                            call_sid, bool(mission_id), start.get("media_format"))
                break
        if not mission_id:
            await websocket.close(code=1008, reason="unknown call")
            return None

        gemini_url = (
            "wss://generativelanguage.googleapis.com/ws/"
            "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
        )
        # Per call: calls to businesses use the extended-thinking Live model and may search the web mid-call.
        options = (options_resolver(mission_id) if options_resolver else None) or {}
        setup = {
            "setup": {
                "model": f"models/{options.get('model') or self.gemini_live_model}",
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
                            prompt_resolver(mission_id) if prompt_resolver else (
                                "You are Kural, an AI voice operating system, calling on behalf of the user. "
                                "Start by greeting the person and explain that you are Kural, an AI voice operating system. "
                                "LANGUAGE: reply in the language the other person is speaking (Indian languages or English; "
                                "never another foreign language because a noisy reply sounded like one). "
                                "Keep responses short and conversational. Never claim that a booking or payment "
                                "has happened unless the backend explicitly confirms it."
                            )
                        )
                    }]
                },
                "inputAudioTranscription": {},
                "outputAudioTranscription": {},
                **({"tools": options["tools"]} if options.get("tools") else {}),
            }
        }

        if options.get("thinking_level"):
            setup["setup"]["generationConfig"]["thinkingConfig"] = {"thinkingLevel": options["thinking_level"]}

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
                            "text": ("The call has just been answered. Greet the person now, in the language your "
                                     "instructions say to start in, and follow those instructions.")
                        }],
                    }],
                    "turnComplete": True,
                }
            }))

            stats = {"in_frames": 0, "in_bytes": 0, "out_msgs": 0, "out_bytes": 0}
            # Kural can't press "hang up", so the bridge ends the call itself once nobody has spoken for a while
            # (after the goodbye) or the call has gone on too long.
            import time as _time
            call_started = _time.monotonic()
            last_speech = {"at": _time.monotonic()}
            # A goodbye from either side lets the call end after a short pause; a long quiet first gets a nudge.
            call_state = {"goodbye": False, "nudged": False}
            _bye = re.compile(r"\b(bye|goodbye|good bye|take care|thank you,? bye)\b|போயிட்டு வா|வச்சிடறேன்|வைக்கிறேன்|अलविदा|नमस्ते,? बाद में", re.I)

            async def exotel_to_gemini() -> None:
                while True:
                    try:
                        event = json.loads(await websocket.receive_text())
                    except Exception:  # Exotel hung up, or we did (hang-up after silence)
                        return
                    event_type = event.get("event")
                    if event_type != "media":
                        logger.info("Exotel event %s", event_type)
                    else:
                        stats["in_frames"] += 1
                        stats["in_bytes"] += len(event.get("media", {}).get("payload", "")) * 3 // 4
                        if stats["in_frames"] % 100 == 1:
                            logger.info("call audio stats %s", stats)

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

            out_buffer = bytearray()
            import asyncio
            # Gemini makes audio faster than real time. If it all went to Exotel at once, Exotel would keep playing
            # a whole sentence after the caller interrupts. AudioPacer keeps at most ~0.3 s queued at Exotel.
            pacer = AudioPacer(lambda chunk: send_audio(chunk))

            async def send_audio(pcm8: bytes) -> None:
                message = {"event": "media", "media": {"payload": base64.b64encode(pcm8).decode("ascii")}}
                if stream_sid:
                    message["stream_sid"] = stream_sid
                await websocket.send_text(json.dumps(message))
                stats["out_msgs"] += 1
                stats["out_bytes"] += len(pcm8)

            async def gemini_to_exotel() -> None:
                async for raw in gemini:
                    message = json.loads(raw)
                    content = message.get("serverContent", {})
                    for key in ("inputTranscription", "outputTranscription"):
                        if content.get(key, {}).get("text"):
                            last_speech["at"] = _time.monotonic()
                            call_state["nudged"] = False
                            text = content[key]["text"]
                            if _bye.search(text):
                                call_state["goodbye"] = True
                            logger.info("gemini %s: %s", key, text)
                            if transcript_sink:
                                speaker = "person" if key == "inputTranscription" else "kural"
                                transcript_sink(mission_id, speaker, "", text)
                    if content.get("interrupted") or content.get("turnComplete"):
                        logger.info("gemini %s; stats %s", "interrupted" if content.get("interrupted") else "turnComplete", stats)
                    if content.get("interrupted"):
                        # The caller started talking: drop what Kural hasn't said yet, here and at Exotel.
                        out_buffer.clear()
                        dropped = pacer.clear()
                        clear = {"event": "clear"}
                        if stream_sid:
                            clear["stream_sid"] = stream_sid
                        await websocket.send_text(json.dumps(clear))
                        logger.info("barge-in: dropped %d queued chunks, sent clear to Exotel", dropped)
                    model_turn = message.get("serverContent", {}).get("modelTurn", {})
                    for part in model_turn.get("parts", []):
                        inline_data = part.get("inlineData")
                        if not inline_data:
                            continue
                        if "audio/pcm" not in inline_data.get("mimeType", ""):
                            continue

                        pcm24 = base64.b64decode(inline_data["data"])
                        out_buffer.extend(_resample_pcm16(pcm24, 24000, 8000))
                        # Exotel wants multiples of 320 bytes (20 ms @ 8 kHz PCM16), >= 3200 bytes per message.
                        while len(out_buffer) >= 3200:
                            chunk = bytes(out_buffer[:3200])
                            del out_buffer[:3200]
                            pacer.put(chunk)
                    if message.get("serverContent", {}).get("turnComplete") and out_buffer:
                        tail = bytes(out_buffer)
                        del out_buffer[:]
                        tail += b"\x00" * ((320 - len(tail) % 320) % 320)
                        pacer.put(tail)

            async def hang_up_when_done() -> None:
                # Kural never hangs up by default: the person ends the call (Exotel's TimeLimit caps it at 300 s).
                # After NUDGE_S of quiet Kural is asked to answer or check the person can hear it. The automatic
                # hang-ups below are off unless set above 0: after HANGUP_S of quiet, BYE_S after a goodbye, MAX_S.
                nudge_s = float(os.getenv("CALL_NUDGE_SILENCE_S", "12"))
                quiet_s = float(os.getenv("CALL_HANGUP_SILENCE_S", "0")) or float("inf")
                bye_s = float(os.getenv("CALL_GOODBYE_SILENCE_S", "0")) or float("inf")
                max_s = float(os.getenv("CALL_MAX_SECONDS", "0")) or float("inf")
                while True:
                    await asyncio.sleep(1)
                    now = _time.monotonic()
                    quiet = now - last_speech["at"]
                    reason = None
                    if call_state["goodbye"] and quiet > bye_s and pacer.idle():
                        reason = f"goodbye, then {bye_s:.0f}s quiet"
                    elif quiet > quiet_s and pacer.idle():
                        reason = f"no speech for {quiet_s:.0f}s"
                    elif quiet > nudge_s and pacer.idle() and not call_state["nudged"] and not call_state["goodbye"]:
                        call_state["nudged"] = True
                        logger.info("line quiet for %.0fs: nudging Kural", quiet)
                        try:
                            await gemini.send(json.dumps({"clientContent": {"turns": [{"role": "user", "parts": [{"text": (
                                "[The line has been quiet. If the person asked you something (for example to speak another "
                                "language), answer it now in that language. Otherwise ask once, briefly and kindly, whether "
                                "they can hear you.]")}]}], "turnComplete": True}}))
                        except Exception:
                            pass
                    elif now - call_started > max_s:
                        reason = f"call longer than {max_s:.0f}s"
                    if reason:
                        logger.info("hanging up: %s", reason)
                        await websocket.close()
                        return

            pacer_task = asyncio.create_task(pacer.run())
            hangup_task = asyncio.create_task(hang_up_when_done())
            try:
                done, pending = await asyncio.wait(
                    [asyncio.ensure_future(exotel_to_gemini()), asyncio.ensure_future(gemini_to_exotel()), hangup_task],
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
            finally:
                pacer_task.cancel()
                hangup_task.cancel()
        return mission_id


class AudioPacer:
    """Sends 8 kHz PCM16 chunks at about playback speed, at most `lead_s` ahead, so an interruption
    only has to throw away a fraction of a second of speech."""

    BYTES_PER_SECOND = 16000  # 8 kHz * 2 bytes

    def __init__(self, send, lead_s: float = 0.3, clock=None, sleep=None) -> None:
        import asyncio
        import time
        self._send = send
        self._lead = lead_s
        self._clock = clock or time.monotonic
        self._sleep = sleep or asyncio.sleep
        self._queue: "asyncio.Queue[bytes]" = asyncio.Queue()
        self._start = 0.0
        self._sent_s = 0.0

    def put(self, chunk: bytes) -> None:
        self._queue.put_nowait(chunk)

    def idle(self) -> bool:
        """Nothing queued and everything sent has had time to play."""
        return self._queue.empty() and self._clock() - self._start >= self._sent_s

    def clear(self) -> int:
        dropped = 0
        while not self._queue.empty():
            self._queue.get_nowait()
            dropped += 1
        self._sent_s = 0.0  # Exotel is told to clear too, so nothing is playing now
        self._start = self._clock()
        return dropped

    async def run(self) -> None:
        while True:
            chunk = await self._queue.get()
            now = self._clock()
            played = now - self._start
            if played >= self._sent_s:  # everything sent so far has played: start a fresh timeline
                self._start, self._sent_s, played = now, 0.0, 0.0
            ahead = self._sent_s - played
            if ahead > self._lead:
                await self._sleep(ahead - self._lead)
            await self._send(chunk)
            self._sent_s += len(chunk) / self.BYTES_PER_SECOND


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
