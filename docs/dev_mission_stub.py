#!/usr/bin/env python3
"""Development stand-in for the backend's mission endpoints, until the real ones exist.

Serves POST /v1/missions/help, POST /v1/missions/call-person and GET /v1/missions/{id} with a scripted,
time-based story (search -> call -> no answer -> WhatsApp via Adiyan -> done). Every other path is forwarded
to the real Kural backend, so Gemini Live tokens and /v1/plan keep working.

    python3 docs/dev_mission_stub.py            # listens on :8011, forwards to http://127.0.0.1:8010
    STUB_PORT=8011 KURAL_BACKEND=http://127.0.0.1:8010 python3 docs/dev_mission_stub.py

Then point the tablet's server URL at http://<this computer's LAN IP>:8011.
No real calls or messages are made. Phone numbers and addresses are never printed.
"""
import json
import os
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("STUB_PORT", "8011"))
BACKEND = os.environ.get("KURAL_BACKEND", "http://127.0.0.1:8010").rstrip("/")
# STUB_FORWARD_ALL=1: no scripted missions, forward everything (lets a tablet set to :8011 use the real backend).
FORWARD_ALL = os.environ.get("STUB_FORWARD_ALL") == "1"
MISSIONS = {}

LABEL = {"electrician": "electrician", "plumber": "plumber", "mechanic": "mechanic"}
TA = {"electrician": "எலக்ட்ரீஷியன்", "plumber": "பிளம்பர்", "mechanic": "மெக்கானிக்"}


OPTIONS = [
    {"index": 1, "name": "Ramesh Services", "distance_m": 800, "rating": 4.6, "open_now": True},
    {"index": 2, "name": "Sri Murugan Services", "distance_m": 1600, "rating": 4.2, "open_now": True},
    {"index": 3, "name": "City Repairs", "distance_m": 2900, "rating": None, "open_now": None},
]
CHOICE_WORDS = {"1": ["1", "one", "first", "onnu", "ஒன்னு"], "2": ["2", "two", "second", "rendu", "ரெண்டு"],
                "3": ["3", "three", "third", "moonu", "மூணு"], "auto": ["auto", "you", "nee", "neenga", "நீங்களே"]}


def resolve(choice):
    text = (choice or "").strip().lower()
    for key, words in CHOICE_WORDS.items():
        if any(text == w or text.startswith(w + " ") for w in words):
            return key
    for o in OPTIONS:
        if text and text in o["name"].lower():
            return str(o["index"])
    return None


def help_story(category):
    """Before the user picks: search, then "choosing" (see status()). After: the chosen shop's story."""
    en, ta = LABEL.get(category, "helper"), TA.get(category, "உதவியாளர்")
    return [
        (0, "searching", f"Looking for {en}s near home", f"பக்கத்துல {ta} தேடறேன்.", None),
    ]


def after_choice(pick):
    name = OPTIONS[0 if pick == "auto" else int(pick) - 1]["name"]
    first = f"நானே {name}-ஐ தேர்ந்தெடுத்தேன்; கூப்பிடறேன்." if pick == "auto" else f"{name}-ஐ கூப்பிடறேன்."
    return [
        (0, "calling", f"{'Kural' if pick == 'auto' else 'User'} picked {name}. Calling", first, None),
        (8, "calling", f"{name} answered; explaining the problem and the address", f"{name} எடுத்தாங்க. பிரச்சனையை சொல்றேன்.", None),
        (16, "done", f"{name} is coming at 4 pm; visit charge ₹300", f"{name} 4 மணிக்கு வர்றாங்க. Visit charge 300 ரூபாய்.",
         f"{name} is coming at 4 pm; visit charge ₹300."),
    ]


def call_story(name):
    return [
        (0, "calling", f"Calling {name}", f"{name}-க்கு call பண்றேன்.", None),
        (6, "waiting", f"Talking to {name}: asking where he is", f"{name} கிட்ட பேசறேன். எங்க இருக்கார்னு கேக்கறேன்.", None),
        (14, "searching", "Location worked out: NH44, about 3 km past Krishnagiri toll", "Krishnagiri toll தாண்டி 3 km-ல இருக்கார். பக்கத்து mechanic தேடறேன்.", None),
        (20, "calling", "Calling Selvam Tyres (4 km)", "Selvam Tyres-க்கு call பண்றேன்.", None),
        (28, "done", "Selvam Tyres is sending a mechanic; ETA 25 minutes; told " + name,
         f"Selvam Tyres mechanic 25 நிமிஷத்துல {name} இருக்கற இடத்துக்கு வர்றார். {name}-க்கும் சொல்லிட்டேன்.",
         f"Selvam Tyres is sending a mechanic to {name}; about 25 minutes."),
    ]


def status(mission_id):
    m = MISSIONS[mission_id]
    elapsed = time.time() - m["started"]
    if m.get("kind") == "help" and m.get("picked_at") is None and elapsed >= 4:
        listing = "  ".join(f"{o['index']}. {o['name']}, {o['distance_m']} m" for o in OPTIONS)
        return {"mission_id": mission_id, "status": "choosing",
                "steps": [{"at": "+0s", "text": "Looking for help near home"}, {"at": "+4s", "text": "Found 3; asking the user to pick"}],
                "spoken_update": f"3 பேர் கிடைச்சாங்க. {listing}. எதை கூப்பிடட்டும்? இல்லன்னா நானே தேர்ந்தெடுக்கட்டுமா?",
                "result_summary": None, "options": OPTIONS}
    story, since = m["story"], elapsed
    if m.get("picked_at") is not None:
        story, since = after_choice(m["pick"]), time.time() - m["picked_at"]
    passed = [s for s in story if s[0] <= since]
    _, state, _, spoken, summary = passed[-1]
    return {
        "mission_id": mission_id,
        "status": state,
        "steps": [{"at": f"+{s[0]}s", "text": s[2]} for s in passed],
        "spoken_update": spoken,
        "result_summary": summary,
        "options": [],
    }


class Handler(BaseHTTPRequestHandler):
    def _json(self, code, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def do_POST(self):
        if FORWARD_ALL:
            return self._forward("POST")
        if self.path == "/v1/missions/help":
            req = json.loads(self._body() or b"{}")
            mid = "help-" + uuid.uuid4().hex[:8]
            MISSIONS[mid] = {"started": time.time(), "story": help_story(req.get("category")), "kind": "help"}
            print(f"[stub] help mission {mid}: category={req.get('category')} problem_chars={len(req.get('problem', ''))} "
                  f"has_address={bool((req.get('location') or {}).get('address'))} locale={req.get('locale')}", flush=True)
            return self._json(200, status(mid))
        if self.path.startswith("/v1/missions/") and self.path.endswith("/choice"):
            mid = self.path.split("/")[3]
            req = json.loads(self._body() or b"{}")
            m = MISSIONS.get(mid)
            pick = resolve(req.get("choice"))
            if not m or m.get("picked_at") is not None or status(mid)["status"] != "choosing" or pick is None:
                return self._json(409, {"detail": "not waiting for a choice, or not one of the options"})
            m["pick"], m["picked_at"] = pick, time.time()
            print(f"[stub] {mid}: user chose {pick}", flush=True)
            return self._json(200, status(mid))
        if self.path == "/v1/missions/call-person":
            req = json.loads(self._body() or b"{}")
            mid = "call-" + uuid.uuid4().hex[:8]
            MISSIONS[mid] = {"started": time.time(), "story": call_story(req.get("name") or "them")}
            phone = req.get("phone") or ""
            print(f"[stub] call mission {mid}: relationship={req.get('relationship')} "
                  f"phone_e164={phone.startswith('+') and len(phone) >= 11} goal_chars={len(req.get('goal', ''))}", flush=True)
            return self._json(200, status(mid))
        self._forward("POST")

    def do_GET(self):
        if FORWARD_ALL:
            return self._forward("GET")
        if self.path.startswith("/v1/missions/"):
            mid = self.path.rsplit("/", 1)[-1]
            if mid not in MISSIONS:
                return self._json(404, {"detail": "unknown mission"})
            return self._json(200, status(mid))
        self._forward("GET")

    def _forward(self, method):
        body = self._body() if method == "POST" else None
        req = urllib.request.Request(BACKEND + self.path, data=body, method=method,
                                     headers={"Content-Type": self.headers.get("Content-Type", "application/json")})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data, code, ctype = r.read(), r.status, r.headers.get("Content-Type", "application/json")
        except urllib.error.HTTPError as e:
            data, code, ctype = e.read(), e.code, "application/json"
        except Exception as e:  # backend down
            return self._json(502, {"detail": f"backend unreachable: {type(e).__name__}"})
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):  # request lines only, no bodies
        print("[stub] " + fmt % args, flush=True)


if __name__ == "__main__":
    print(f"[stub] {'FORWARD-ALL' if FORWARD_ALL else 'missions'} on :{PORT}, everything else -> {BACKEND}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
