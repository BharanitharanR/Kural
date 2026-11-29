> **Status:** the Android app's original assumptions. The backend now owns the contract (`backend/app/schemas.py`); the app adapts to it in `android/app/src/main/java/com/kural/app/network/ApiModels.kt`. The `/v1/live-token` section still describes what the app sends.

# Kural phone ↔ server contract

This is the only thing the Android app and the planner server share.
Either side can be built, tested and replaced without the other as long as this holds.

- The phone owns: speech-to-text, the relationship book (names, phone numbers), the safety
  policy, and every Android action.
- The server owns: turning text into a plan (Gemini or a mock). It never sees phone numbers,
  never executes anything, and its `requires_confirmation` is advisory only.

Transport: plain HTTP JSON, `Content-Type: application/json`, UTF-8. No auth in the MVP.
The phone is configured with a base URL such as `http://192.168.1.20:8000`.

## GET /health

```json
{ "status": "ok" }
```

## POST /v1/plan

### Request

```json
{
  "text": "Kural, photo eduthu en paiyanukku anuppu",
  "language": "ta",
  "context": {
    "relationships": {
      "son": { "name": "Bharani" }
    },
    "now": "2026-11-28T23:40:00+05:30"
  },
  "provider": "mock"
}
```

| field | type | notes |
|---|---|---|
| `text` | string, 1–1000 chars | Transcribed or typed text, sent exactly as received. |
| `language` | string, optional | Hint only (`ta`, `en`, `hi`). The server must not require it. |
| `context.relationships` | object | Keys are relationship ids (list below). Values carry `name` only. **The phone never sends phone numbers.** |
| `context.now` | ISO-8601 string, optional | Device local time, so relative times ("tomorrow at 7") can be resolved. |
| `provider` | `"mock"`, optional | Demo mode sets this so the plan is deterministic even when the server runs Gemini. |

Relationship ids: `son`, `daughter`, `mother`, `father`, `wife`, `husband`, `doctor`, `emergency_contact`.

### Response (200)

```json
{
  "actions": [
    { "tool": "capture_photo", "arguments": {}, "requires_confirmation": false },
    { "tool": "send_photo", "arguments": { "recipient": "son" }, "requires_confirmation": true }
  ],
  "spoken_response": "சரி. Photo எடுக்கிறேன்.",
  "clarification": null,
  "debug": { "provider": "gemini", "raw_llm_output": "..." }
}
```

| field | type | notes |
|---|---|---|
| `actions` | array, 0–5 items | Executed by the phone in order. |
| `spoken_response` | string, ≤300 chars | Shown/spoken to the user before acting. |
| `clarification` | string or null | When set, `actions` is empty and this question is shown to the user (e.g. "Who is 'my nephew'?"). |
| `debug` | object, optional | Only in development. The phone shows it in the developer panel and ignores it otherwise. |

### Tools and arguments

All argument values are strings. Unknown tools or extra/missing arguments make the phone reject the whole plan.

| tool | required arguments | phone confirms? |
|---|---|---|
| `capture_photo` | — | no |
| `send_photo` | `recipient` (relationship id) | **yes, always** |
| `share_text` | `recipient` (relationship id), `text` | **yes, always** |
| `create_reminder` | `time`, `text` | no |
| `open_app` | `app` (plain app name, e.g. `YouTube`) | no |
| `navigate` | `destination` (place text) | no |

`time` formats the phone accepts: `YYYY-MM-DD HH:mm`, `YYYY-MM-DDTHH:mm`, `today HH:mm`,
`tomorrow HH:mm`, `HH:mm` (next occurrence), `in N minutes`, `in N hours`.

`send_photo` must come after a `capture_photo` in the same plan.

`recipient` must be a relationship id that was present in `context.relationships`.
If the user names someone who is not configured, return a `clarification` instead of guessing.

### Errors

Non-200 responses carry `{ "detail": ... }`. The phone shows a plain "I couldn't understand,
please try again" message and logs the status code. It never retries a plan automatically.

## Phone-side guarantees (independent of the server)

- Revalidates every action against the table above.
- Confirmation policy for `send_photo`, `share_text`, `send_message`, `call_contact` is enforced
  on the phone; `requires_confirmation: false` from the server is ignored for these.
- Argument keys starting with `_` are stripped before execution (they are reserved for the phone).
- Resolves `recipient` to a name/number from its own local relationship book.

## POST /v1/live-token (requested from the backend, for Gemini Live voice)

The tablet streams the user's voice directly to the Gemini Live API. It authenticates with a short-lived
**ephemeral token** that the backend mints with its own key. The API key never reaches the tablet.

Request: `{}`. Response (200):

```json
{ "token": "auth_tokens/…", "model": "gemini-3.8-live", "expires_at": "2026-11-29T00:30:00Z" }
```

The backend mints it with `POST https://generativelanguage.googleapis.com/v1beta/auth_tokens` (header
`x-goog-api-key`), e.g. `uses: 1`, `expireTime: +30 min`, `newSessionExpireTime: +2 min`. Recommended: lock the session
with `bidiGenerateContentSetup` so the tablet cannot change the model, prompt or tools. The setup the tablet sends today
is built by `LiveProtocol.setupMessage` + `LivePrompt.build` in the Android app:

- model `models/gemini-3.8-live`, `responseModalities: ["AUDIO"]`, `inputAudioTranscription: {}`, `outputAudioTranscription: {}`
- `tools[0].functionDeclarations`: the six tools above, every parameter `STRING` and required, `behavior: "BLOCKING"`

Any 404 or network error means "no backend token". Until the backend provides one, developers use
`docs/mint_live_token.sh` (debug builds only).

### How the tablet treats Live tool calls

Each `toolCall` is converted to the same untrusted plan as `/v1/plan` and goes through `ActionValidator` →
`ConfirmationPolicy` → `ToolRouter`. For `send_photo` / `share_text`, the tablet answers the call with
`{"status":"waiting_for_user_confirmation","say_to_user":…}` so Gemini can ask aloud. The decision comes only from the
user's button press or their own transcribed words ("அனுப்பு" / "வேண்டாம்"), never from model output. The final result
is sent back as a `realtimeInput.text` tablet update.
