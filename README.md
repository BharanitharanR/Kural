# Kural

**Don't learn the phone. Tell it what you want.**

Kural is a voice-first control layer for Android, designed to help people use phone capabilities through natural language rather than navigating app interfaces.

## Try it in 2 minutes (judges)

You need Docker and a Gemini API key ([get one](https://aistudio.google.com/apikey)). Nothing else: no phone, no
Exotel account, no `.env`.

```bash
docker compose up --build
```

Open **http://localhost:8000** in Chrome, paste your Gemini key (it stays in your browser and goes only to Google),
press **Start Kural** and allow the microphone. Kural greets you. Then just talk, for example:

- “என் வீடு Madhapur, Hyderabad” / “My home is in Madhapur, Hyderabad” (say “சரி” when asked)
- “current illa, fan work aagala” → Kural reads out three nearby electricians → say “ரெண்டு” (two) →
  it “calls” the shop and tells you what they said
- “My son is Bharani, number 98765 43210” → “en paiyanukku call pannu, tyre puncture aayiduchu”

Phone calls are **simulated** in this setup (a banner says so): the shop's and your son's side of the call are played
by the server, so the whole flow runs on any laptop. For real calls set `HELP_SIMULATE_CALLS=0` and the Exotel keys
(see `.env.example`). Port 8000 busy? `KURAL_PORT=8080 docker compose up --build`.

The full Kural experience is the Android app for Fire tablets in [`android/`](android/README.md): wake word “Kural”,
mute, a live waveform home screen, and the same help flows.

## Backend

The initial backend is in [backend/](backend/README.md).

```bash
cp .env.example .env
docker compose up --build
```

- API health: http://localhost:8000/health
- API docs: http://localhost:8000/docs
- Planner: Google ADK + Gemini (server-side) with deterministic mock fallback
- Device execution: Android client only

The backend creates action plans. The Android app owns camera/contact permissions, confirmation, and execution.

## Android app

The Kural Android app (Fire tablet / Android, Kotlin + Compose, voice via Gemini Live) is in [`android/`](android/README.md).
