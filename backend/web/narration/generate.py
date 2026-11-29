"""Turn the narrator's lines (lines.json) into MP3s, spoken by a Gemini Live voice.

    GEMINI_API_KEY=... python backend/web/narration/generate.py          # all lines
    GEMINI_API_KEY=... python backend/web/narration/generate.py nri_son  # one scenario
    ... generate.py --force                                               # remake existing files

Uses the Live API (not the TTS models, whose free tier allows only 10 requests a day). Writes
backend/web/narration/<scenario>/<event>.mp3 (':' becomes '_'), 6 dB below full scale so nothing clips. Needs ffmpeg
and the websockets package. The page plays these files and falls back to the browser's voice for any line without one.
"""
import asyncio
import base64
import json
import os
import pathlib
import subprocess
import sys
import tempfile

import websockets

HERE = pathlib.Path(__file__).resolve().parent
LIVE = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
ACTOR = ("You are a voice actor. Read the user's text aloud exactly as written, word for word, as a calm, warm "
         "documentary narrator in clear Indian English, at an unhurried pace. Say nothing else.")


def safe(event: str) -> str:
    return event.replace(":", "_")


async def speak(text: str, cfg: dict, key: str) -> bytes:
    async with websockets.connect(LIVE, additional_headers={"x-goog-api-key": key}, max_size=None) as ws:
        await ws.send(json.dumps({"setup": {
            "model": f"models/{cfg.get('model', 'gemini-3.8-live')}",
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                "languageCode": "en-IN", "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": cfg["voice"]}}}},
            "systemInstruction": {"parts": [{"text": ACTOR}]}}}))
        json.loads(await ws.recv())  # setupComplete
        await ws.send(json.dumps({"realtimeInput": {"text": text}}))
        pcm = b""
        while True:
            msg = json.loads(await ws.recv())
            content = msg.get("serverContent", {})
            for part in content.get("modelTurn", {}).get("parts", []):
                if "inlineData" in part:
                    pcm += base64.b64decode(part["inlineData"]["data"])
            if content.get("turnComplete"):
                return pcm  # 16-bit mono PCM, 24 kHz


def main() -> None:
    key = os.environ.get("GEMINI_API_KEY") or sys.exit("Set GEMINI_API_KEY")
    cfg = json.loads((HERE / "lines.json").read_text(encoding="utf-8"))
    only = {a for a in sys.argv[1:] if not a.startswith("--")}
    for scenario, lines in cfg["scenarios"].items():
        if only and scenario not in only:
            continue
        out_dir = HERE / scenario
        out_dir.mkdir(exist_ok=True)
        for event, text in lines.items():
            target = out_dir / f"{safe(event)}.mp3"
            if target.exists() and "--force" not in sys.argv:
                continue
            pcm = asyncio.run(speak(text, cfg, key))
            with tempfile.NamedTemporaryFile(suffix=".pcm") as f:
                f.write(pcm)
                f.flush()
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", f.name,
                                "-af", "silenceremove=stop_periods=-1:stop_duration=0.6:stop_threshold=-45dB,volume=-6dB",
                                "-b:a", "64k", str(target)], check=True)
            print(f"{scenario}/{target.name}: {len(pcm) / 48000:.1f}s")


if __name__ == "__main__":
    main()
