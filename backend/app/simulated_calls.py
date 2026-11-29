"""A pretend phone line, so the whole help flow works on any laptop with no Exotel account and no real phones.

Used when HELP_SIMULATE_CALLS=1 (the docker-compose default) or when Exotel keys are missing. It has the same
interface as ExotelVoiceAdapter (start_call / wait_for_terminal). Instead of ringing anyone, it waits a few seconds
and writes what the other side "said" into the mission transcript, so the rest of the pipeline (choosing a shop,
summarising the call, working out a stranded person's location) runs exactly as it does with real calls.
"""
from __future__ import annotations

import asyncio
import os
from itertools import count
from typing import Any

PERSON_LINES = [
    ("kural", "வணக்கம், நான் குரல். உங்க குடும்பத்துக்காக கூப்பிடறேன். நீங்க எங்க இருக்கீங்க?"),
    ("person", "I am on the Outer Ring Road near the Hyderabad airport toll plaza. My car tyre is punctured."),
    ("kural", "சரி, பக்கத்துல ஒரு mechanic-ஐ தேடி கூப்பிடறேன்."),
    ("person", "Okay, thank you."),
]

CHECK_IN_LINES = [
    ("kural", "வணக்கம் அம்மா, நான் குரல். உங்க பையன் உங்களைப் பத்தி விசாரிக்கச் சொன்னார். எப்படி இருக்கீங்க?"),
    ("person", "நல்லா இருக்கேன்ப்பா. காலையில மாத்திரை சாப்பிட்டேன். கொஞ்சம் முட்டி வலி மட்டும் இருக்கு."),
    ("kural", "சரிம்மா. ஏதாவது வேணுமா?"),
    ("person", "வீட்டுல காய்கறி தீர்ந்துடுச்சு. சனிக்கிழமை டாக்டர் appointment இருக்கு, கூட யாராவது வந்தா நல்லா இருக்கும்."),
    ("kural", "சரிம்மா, உங்க பையன் கிட்ட சொல்லிடறேன். பத்திரமா இருங்க."),
]

PROVIDER_LINES = [
    ("kural", "வணக்கம், நான் குரல், ஒரு AI voice operating system. உங்களால வந்து உதவ முடியுமா? எவ்வளவு நேரம் ஆகும், charge எவ்வளவு?"),
    ("person", "ஆமா, இருபது நிமிஷத்துல வரேன். Visit charge முன்னூறு ரூபாய்."),
    ("kural", "நன்றி, அவங்களுக்கு சொல்லிடறேன்."),
]


def simulate_calls() -> bool:
    """True when calls should be pretend: asked for, or no Exotel account configured."""
    if os.getenv("HELP_SIMULATE_CALLS", "").strip() == "1":
        return True
    needed = ("EXOTEL_API_KEY", "EXOTEL_API_TOKEN", "EXOTEL_ACCOUNT_SID", "EXOTEL_NUMBER")
    return not all(os.getenv(name) for name in needed)


class SimulatedCalls:
    def __init__(self, runtime, delay_s: float | None = None) -> None:
        self.runtime = runtime
        self.delay_s = float(os.getenv("HELP_SIMULATED_CALL_SECONDS", "6")) if delay_s is None else delay_s
        self._ids = count(1)
        self._calls: dict[str, tuple[str, list[tuple[str, str]]]] = {}
        self._per_mission: dict[str, int] = {}
        self.max_calls = 3  # pretend shops are played by Gemini: three are enough to compare offers

    async def start_call(self, mission_id: str, phone_number: str, custom_prompt: str | None = None) -> dict[str, Any]:
        # A call-person mission phones the person first, then a mechanic; a help mission only phones providers.
        n = self._per_mission.get(mission_id, 0)
        self._per_mission[mission_id] = n + 1
        mission = self.runtime.get(mission_id)
        is_person = type(mission).__name__ == "CallPersonMission" and n == 0
        call_sid = f"sim-{next(self._ids)}"
        script = (CHECK_IN_LINES if getattr(mission, "check_in", False) else PERSON_LINES) if is_person else PROVIDER_LINES
        # With Kural's real call prompt, Gemini plays the other side (a family member, a shop, a mechanic), so the
        # conversation fits whatever the user asked for. No phone rings. Falls back to the fixed lines above.
        if custom_prompt and os.getenv("KURAL_SIM_WITH_GEMINI", "1") != "0":
            try:
                from .negotiation import simulate_person_call, simulate_shop_call
                if is_person:
                    script = await simulate_person_call(self.runtime.long_text, custom_prompt, mission.name, mission.relationship)
                elif type(mission).__name__ == "HelpMission":
                    provider = mission.providers[mission.current_provider_index]
                    script = await simulate_shop_call(self.runtime.long_text, custom_prompt, provider.name, mission.category)
                else:  # the mechanic a stranded family member needs
                    script = await simulate_shop_call(self.runtime.long_text, custom_prompt, "a nearby mechanic", "mechanic")
            except Exception:
                pass
        self._calls[call_sid] = (mission_id, script)
        return {"call_sid": call_sid, "status": "queued"}

    async def wait_for_terminal(self, call_sid: str, timeout_seconds: int = 60) -> str:
        mission_id, lines = self._calls.pop(call_sid)
        await asyncio.sleep(self.delay_s)
        for speaker, text in lines:
            self.runtime.attach_transcript(mission_id, speaker, "", text)
        return "completed"
