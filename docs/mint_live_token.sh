#!/usr/bin/env bash
# Development only, until the backend serves POST /v1/live-token.
# Mints a short-lived Gemini Live *ephemeral token* on THIS computer and hands it to Kural on the tablet over adb.
# The API key stays in your shell and goes only to Google; the APK never contains it.
#
#   export GEMINI_API_KEY=...        # your key, in your own terminal
#   ./docs/mint_live_token.sh        # optional: HOURS=4 ANDROID_SERIAL=<serial>
set -euo pipefail
# Or point KURAL_ENV_FILE at the backend's .env; the key is read from it and never printed.
if [ -z "${GEMINI_API_KEY:-}" ] && [ -n "${KURAL_ENV_FILE:-}" ]; then
  GEMINI_API_KEY=$(grep -E '^GEMINI_API_KEY=' "$KURAL_ENV_FILE" | head -1 | cut -d= -f2- | tr -d '"'"'"' \r')
fi
: "${GEMINI_API_KEY:?Set GEMINI_API_KEY (or KURAL_ENV_FILE) first}"
HOURS="${HOURS:-8}"
ADB=(adb)
[ -n "${ANDROID_SERIAL:-}" ] && ADB=(adb -s "$ANDROID_SERIAL")

expire=$(python3 -c "import datetime as d;print((d.datetime.now(d.timezone.utc)+d.timedelta(hours=$HOURS)).strftime('%Y-%m-%dT%H:%M:%SZ'))")
# uses=0: every mic tap opens a new Live session, so the token may start several sessions until it expires.
body=$(printf '{"uses":0,"expireTime":"%s","newSessionExpireTime":"%s"}' "$expire" "$expire")

token=$(curl -sS -X POST "https://generativelanguage.googleapis.com/v1beta/auth_tokens" \
  -H "x-goog-api-key: ${GEMINI_API_KEY}" -H "Content-Type: application/json" -d "$body" |
  python3 -c 'import sys,json; d=json.load(sys.stdin); n=d.get("name"); print(n) if n else sys.exit("Gemini refused: "+json.dumps(d)[:400])')

"${ADB[@]}" shell am start -n com.kural.app/.MainActivity --es live_token "$token" >/dev/null
echo "Kural has a Gemini Live token valid until $expire (UTC). Tap the mic and speak."
