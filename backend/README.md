# Kural API

FastAPI backend that turns natural-language requests into structured action plans for the Kural Android app.

## Architecture

```
Kural Android app (speech/text transcript)
        |
        | POST /v1/plan
        v
Kural API (FastAPI)
        |
        +-- Google Agent Development Kit (ADK) agent using Gemini when GEMINI_API_KEY is configured
        |
        +-- Mock planner (local development / no-key fallback)
        |
        v
Validated JSON action plan
        |
        v
Android ToolRouter validates and executes device actions
```

The backend does **not** operate the device. It does not access contacts, camera, files, or messaging apps. The Android client owns permissions, contact resolution, user confirmation, and action execution. Never execute actions merely because the model returned them.

## Run with Docker

From the repository root:

```bash
cp .env.example .env
# Add GEMINI_API_KEY to .env to use Gemini. Without it, auto mode uses the mock planner.
docker compose up --build
```

Health: http://localhost:8000/health  
OpenAPI: http://localhost:8000/docs

For a physical Android / Fire tablet, set the Android app's backend URL to your development machine's LAN IP, for example `http://192.168.1.20:8000`. The tablet and computer must be on the same network. Android cleartext HTTP is enabled only for the debug build; use HTTPS in production.

## Run without Docker

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

## Configuration

See the root `.env.example`. Set `PLANNER_PROVIDER=mock` for deterministic local tests, `adk`/`google-adk` to require Google ADK + Gemini, or `auto` to use ADK + Gemini when a key exists and otherwise fall back to mock.

## API

### POST /v1/plan

Request:

```json
{
  "text": "Kural, photo eduthu en paiyanukku anuppu",
  "language": "ta-en",
  "locale": "ta-IN",
  "relationships": {
    "son": "configured relationship exists"
  },
  "available_tools": ["capture_photo", "send_photo"]
}
```

Response shape:

```json
{
  "request_id": "uuid",
  "provider": "mock",
  "spoken_response": "I'll take a photo and prepare it to send to your son.",
  "actions": [
    {
      "name": "capture_photo",
      "arguments": {"purpose": "photo requested by user"},
      "requires_confirmation": false
    },
    {
      "name": "send_photo",
      "arguments": {
        "recipient_relationship": "son",
        "photo_source": "latest_capture"
      },
      "requires_confirmation": true
    }
  ],
  "needs_clarification": false,
  "clarification_question": null,
  "safety_notes": []
}
```

The Android client must map `recipient_relationship` to a user-configured contact and must show the actual recipient and photo before sending. Do not send automatically.

### Mock test

```bash
curl -X POST http://localhost:8000/v1/plan \
  -H 'Content-Type: application/json' \
  -d '{"text":"Take a photo and send it to my son"}'
```

## Tests

```bash
cd backend
pip install pytest httpx
PYTHONPATH=. pytest -q
```

## Security notes

- Keep `GEMINI_API_KEY` on the backend. Never embed it in the APK.
- The LLM proposes intent; Android enforces the tool allowlist, permissions, confirmation, contact resolution, and policy.
- Do not expose this development server directly to the public internet without authentication, rate limiting, HTTPS, and request logging controls.
- The development CORS policy is permissive for the native Android client. Keep credentials disabled.
