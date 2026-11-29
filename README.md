# Kural

**Don't learn the phone. Tell it what you want.**

Kural is a voice-first control layer for Android, designed to help people use phone capabilities through natural language rather than navigating app interfaces.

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
