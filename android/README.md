# Kural — Android app

> Don't learn the phone. Tell it what you want.

Kural is a voice-native operating layer for an Android / Amazon Fire tablet. It is a normal Android app, not a ROM or a launcher.
It is built for elderly and non-tech-savvy users who can say what they want but struggle to work smartphone interfaces.

This folder holds the **Android app** (the execution layer). The backend (FastAPI + Gemini) is in [`../backend`](../backend).
The backend's `schemas.py` is the source of truth for `/v1/plan`; the app adapts to it in `network/ApiModels.kt`.
The app's original expectations and the Live-token notes are in [../docs/ANDROID_API_CONTRACT.md](../docs/ANDROID_API_CONTRACT.md).

## Problem

A son calls his mother: *"Amma, photo eduthu enakku anuppunga."* She has to open the camera, take the photo,
find the gallery, open WhatsApp, find her son, attach the photo and send it. Each of those steps can stop her.

## Solution

She says: **"Kural, photo eduthu en paiyanukku anuppu."** Kural:

1. understands the request (planner server, Gemini),
2. opens its own large, simple camera,
3. resolves "en paiyan" (my son) to the contact saved on the tablet,
4. asks: *"Photo எடுத்துட்டேன். உங்க மகனுக்கு (Bharani) அனுப்பட்டுமா?"* — big **அனுப்பு** / **Cancel** buttons, or she can say "anuppu",
5. hands the photo to Android's share sheet, and reports *"அனுப்பிட்டேன்."*

## Architecture

```
USER ── voice / text ──► KURAL APP
                           │  text only
                           ▼
                     Planner (interface)
              ┌────────────┼──────────────────┐
     RemotePlanner   RemotePlanner+mock   MockPlanner
     (server/Gemini)  (server mock)       (on device, demo/offline)
                           │  untrusted plan
                           ▼
                     ActionValidator  ── unknown tool / bad args / unknown recipient → reject
                           ▼
                  ConfirmationPolicy  ── send_photo, share_text … always ask (phone decides)
                           ▼
                      ToolRouter  ── sequential, stops on error or "no"
       ┌───────────┬───────────┼────────────┬───────────┬───────────┐
 capture_photo send_photo create_reminder open_app  navigate  share_text
   (CameraX)   (share sheet) (AlarmManager) (launcher) (geo:/web) (share sheet)
```

**The LLM never touches Android APIs.** It proposes a plan; the app validates it, applies its own confirmation
policy, and executes. The Gemini key lives only on the server.

Code map (`android/app/src/main/java/com/kural/app/`):

| package | what |
|---|---|
| `KuralEngine.kt` | input → plan → validate → confirm → act → report. No Android types: unit-tested. |
| `KuralViewModel.kt` | Wires the engine to the UI: confirmation gate, camera handoff, voice. |
| `planner/` | `Planner` interface, `RemotePlanner`, on-device `MockPlanner`, `ActionValidator`, `ConfirmationPolicy`. |
| `network/` | `KuralApi` (OkHttp), request/response models, strict parser. |
| `tools/` | `PhoneTool`, `ToolRouter`, the six tools, Android implementations (`AndroidTools.kt`). |
| `camera/` | `KuralCameraController` (CameraX preview + capture → FileProvider `content://` URI). |
| `contacts/` | `RelationshipStore` (on device), `ContactResolver` (demo-safe). |
| `voice/` | `SpeechInput`, `AndroidSpeechInput`, `MockSpeechInput`, voice yes/no, text-to-speech. |
| `debug/` | Developer trace (phones masked) and structured logging. |
| `ui/` | Home, conversation, mic, confirmation card, camera, people setup, settings, developer panel. |

## Why voice

People like the mother in the example already know how to say what they want. Kural removes the interface between saying it and getting it done.
Typing stays available, both for testing and for anyone who prefers it. Both enter the exact same pipeline.

## Android setup

Requirements: JDK 17+ (21 tested), Android SDK platform 34, and Gradle 8.9 (the included wrapper downloads it).

```bash
cd android
```

```bash
./gradlew :app:assembleDebug
```

The APK is written to `android/app/build/outputs/apk/debug/app-debug.apk`.

## Fire tablet setup

1. On the tablet: **Settings → Device Options → About Fire Tablet**, tap **Serial Number** 7 times to unlock Developer Options.
2. **Settings → Device Options → Developer Options → USB debugging: ON** (also turn on **Enable ADB** if shown).
3. Connect over USB and accept the "Allow USB debugging?" prompt on the tablet.

```bash
adb devices
```

```bash
adb install -r android/app/build/outputs/apk/debug/app-debug.apk
```

If several devices are attached, add `-s <serial>` from `adb devices`. The app does not use Google Play Services.

## Connecting to the planner server

The tablet reaches the server over your LAN, never `localhost` (on the tablet, localhost is the tablet itself).

1. Start the backend on your computer (see the backend repo; typically `docker compose up --build`, port 8000).
2. Find the computer's LAN IP (macOS: `ipconfig getifaddr en0`).
3. In Kural: **Settings → Planner server** → `http://<LAN-IP>:8000` → **Test**. It should show "✓ Connected".
4. Choose **Planner: Server (Gemini)**.

The default URL is set at build time in `android/app/build.gradle.kts` (`DEFAULT_BACKEND_URL`) and can always be changed in Settings.

## Planner modes

| mode | needs server | use |
|---|---|---|
| Server (Gemini) | yes | the real thing |
| Server mock | yes | tests the network path with a deterministic plan (`"provider":"mock"`) |
| On-device mock | no | offline development, unit tests, demo mode |

## Running the demo

1. **People**: set **Son** (name, phone).
2. **Settings → Demo mode: ON** (optional). In demo mode the plan is deterministic and **every recipient becomes
   the demo contact, which has no phone number**, so a demo can never reach a real family member by accident.
3. Tap **▶ Demo** or type `Kural, photo eduthu en paiyanukku anuppu` → **RUN**.
4. The camera opens: tap the big button. Confirm with **அனுப்பு** (or say "anuppu"). Pick the app in the share sheet.
5. Open **Debug** to show the chain: user input ↓ planner request ↓ LLM response ↓ validated plan ↓ tool execution ↓ tool result.

Other things to try:

- `Open YouTube.`
- `Go to Hyderabad airport.`
- `Tomorrow at 7 remind me to leave for work and open Maps.`
- `Tell my son I'll reach home at 8.`

## Voice (Gemini Live)

Fire tablets have **no Android speech recogniser** (verified on a Fire Max 11; the only voice service is Alexa). So Kural's
mic streams audio straight to the **Gemini Live API**:

```
mic (16 kHz PCM) ──WebSocket──► Gemini Live (gemini-3.8-live)
                                  │ hears Tamil/Tanglish/Hindi/English, speaks back
                                  ▼ toolCall: capture_photo, send_photo(recipient=son) …
              ActionValidator → ConfirmationPolicy → ToolRouter (on the tablet)
                                  │ result
                                  ▼ toolResponse ──► Gemini says "அனுப்பிட்டேன்"
```

- Authentication uses a short-lived **ephemeral token**, never the API key. It comes from the backend's `POST /v1/live-token`
  ([contract](../docs/ANDROID_API_CONTRACT.md)). Until the backend serves it, run this on your computer with the tablet on adb:

  ```bash
  export GEMINI_API_KEY=your-key
  ```

  ```bash
  ../docs/mint_live_token.sh
  ```

  The script mints a token valid for 8 hours and hands it to the debug app over adb. The key stays in your shell.
- Tap the mic once and speak. You can interrupt Kural: while it talks, the tablet's echo cancelling removes most of its own
  voice and only clearly louder sound (you, close to the tablet) is passed on, so Gemini stops and listens
  (`live/BargeInGate.kt`; the Debug trace shows the mic level heard while Kural spoke, for tuning). Tap again to stop;
  the session also closes after 90 s of silence. Phone calls can be interrupted too: the backend paces audio to Exotel
  and clears it when the caller talks.
- Gemini never confirms anything. For `send_photo`/`share_text` it is told "waiting for the user" and may ask aloud,
  but only the **அனுப்பு / Cancel** buttons, or the user's own transcribed "அனுப்பு" / "வேண்டாம்", release the action.
- Settings → Voice lets you switch to Android's recogniser on devices that have one (language ta-IN / en-IN / hi-IN).
- Cost: Live is billed per token (about 32 audio tokens per second). Check your AI Studio rate-limit page for your tier.

## Setting Kural up by voice

Nothing needs to be typed. Tap the mic and say, for example:

- "என் மகன் பெயர் Bharani, நம்பர் 98765 43210" / "My son is Bharani, number …" → `save_contact`
- "Remove my son" → `remove_contact`; "Who have you saved?" → `list_contacts` (numbers masked)
- "Don't speak your answers" → `set_setting` (only `speak_replies`; demo mode is not voice-changeable)

Kural reads the name and number back; the tablet then asks for confirmation before saving, removing or changing
anything. A misheard number is reported before you are asked. The keyboard is hidden behind "⌨ Type instead".
Relationships: son, daughter, mother, father, wife, husband, brother, sister, friend, doctor, emergency contact.

## Real phone calls (Human API, backend)

The backend can ring a phone through Exotel and let Gemini Live talk on the call (starts in Hindi, follows the
caller's language - Tamil, Tanglish, English...). Needed in the repo-root `.env`: `EXOTEL_API_KEY`,
`EXOTEL_API_TOKEN`, `EXOTEL_ACCOUNT_SID`, `EXOTEL_NUMBER`, plus `EXOTEL_API_HOST` (`api.exotel.com` for
Singapore-cluster accounts, `api.in.exotel.com` for Mumbai) and `KURAL_PUBLIC_URL` - a public `wss://` base that
reaches the backend's `/v1/missions/human-api/telephony/stream` (only that path needs to be public). Trial Exotel
accounts can only call verified numbers.

Port note: on a Mac that also runs another service on :8000, run the backend on another port (e.g. `--port 8010`)
and set the tablet's server URL to match.

## Home screen, wake word and mute

- Home is just **KURAL** and a live waveform (green: you, terracotta: Kural). The text conversation and a keyboard
  (only for when you can't speak) are on the **Conversation** screen.
- When the app opens, Kural connects and says it is ready. After a quiet minute the conversation ends and the tablet
  listens for its name (**"Kural" / "குரல்"**, changeable by voice: "இனிமே ‘அம்மா’ன்னு கூப்பிட்டா கேளு"). Speech
  without the name is ignored silently (`live/WakeWord.kt`).
- **Mute** turns the mic fully off (also "Kural, mute" by voice); only a tap turns it back on.
- Yes/no questions are answered by voice ("சரி" / "வேண்டாம்"); buttons hide behind "Tap instead".

## Getting help (backend missions)

"current illa" / "pipe odanjiduchu" → `request_help`; "en paiyanukku call pannu, puncture" → `call_contact`. The backend
finds nearby shops (Google Places if `GOOGLE_PLACES_API_KEY` is set, else OpenStreetMap), Kural reads out three and
you pick one by voice, Kural phones it (Exotel + Gemini Live), and tells you what they said. Set your home address by
voice first ("என் வீடு …, area, city").

**Demo safety:** start the backend with `HELP_DEMO_PROVIDER_PHONE=<a verified number>` so every "shop" call goes to
that number instead of a real business. `docs/dev_mission_stub.py` is a scripted stand-in backend for UI work.

## Safety

- The phone, not the LLM, decides what needs confirmation: `send_photo`, `share_text`, `send_message` and `call_contact` always ask.
- Any unknown tool, missing or extra argument, non-string value, unconfigured recipient, or `send_photo` without a photo
  rejects the whole plan before anything runs.
- Argument keys starting with `_` are reserved for the phone, so a planner cannot pre-confirm an action.
- The planner sees relationship ids and names only. Phone numbers never leave the tablet.
- Photos live in the app cache; older ones are deleted. They are shared only as `content://` URIs.
- Logs carry event names only (`planner_started`, `tool_completed`, `confirmation_requested`…). They never contain keys, numbers, message text or images.

## Testing

```bash
cd android && ./gradlew :app:testDebugUnitTest
```

64 JVM tests cover the voice-setup tools (save/remove/list contacts, settings), the backend plan parser, the Gemini Live protocol and controller (tool calls, phone-side confirmation), the ToolRouter, ActionValidator, RelationshipStore, MockSpeechInput and voice yes/no, the on-device MockPlanner,
reminder time parsing, KuralApi against a MockWebServer, and the end-to-end mock flow
*"Photo eduthu en paiyanukku anuppu" → capture_photo → send_photo → confirmation → shared*.

## Troubleshooting

| symptom | fix |
|---|---|
| "Cannot reach planner server" | Use the LAN IP, not localhost; same Wi-Fi; allow port 8000 through the computer's firewall; **Settings → Test**. |
| Mic is grey | No speech recogniser on the tablet: type, or use a dictation keyboard. |
| `adb devices` is empty | Re-plug USB, accept the prompt on the tablet, try another cable (charge-only cables don't work). |
| Share sheet lacks WhatsApp | The app isn't installed; Kural uses whatever apps can receive images. |
| Directions open in the browser | No map app on the tablet; Kural falls back to a maps web search. |

## Limitations

- `send_photo` opens Android's share sheet addressed to the resolved person; the user still taps the target app/chat once.
  Direct delivery needs a messaging integration: replace `AndroidSharer` (the `Sharer` interface).
- Voice on Fire needs a Gemini Live token (backend endpoint or the dev script) and internet.
- Reminders are local notifications; they do not survive a reboot yet.

## Roadmap

- Direct messaging integration behind `Sharer` (e.g. WhatsApp Business API, SMS).
- On-device or server STT (Whisper) behind `SpeechInput` for Fire tablets.
- `call_contact`, `send_message` and emergency actions (already in the confirmation policy).
- Re-arm reminders after reboot.
