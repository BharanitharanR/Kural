// Web Kural: the browser version of the Kural tablet app.
// Voice goes straight from this browser to Gemini Live with the user's own key; the Kural backend (same origin)
// only runs "missions": finding nearby help, placing calls (real via Exotel, or simulated), and reporting back.
// Safety rules mirror the Android app: Gemini proposes, the page validates, sensitive actions need the user's own
// spoken (or tapped) yes, and Kural's own voice can never count as that yes.
"use strict";

const $ = (id) => document.getElementById(id);
const LIVE_URL = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent";
const IDLE_MS = 120000;

// ---------- small storage helpers ----------
const store = {
  get(k, d = null) { try { return JSON.parse(localStorage.getItem("kural." + k)) ?? d; } catch { return d; } },
  set(k, v) { localStorage.setItem("kural." + k, JSON.stringify(v)); },
};
const sessionId = store.get("sessionId") || (() => { const id = crypto.randomUUID(); store.set("sessionId", id); return id; })();
const locale = () => store.get("locale", "ta-IN");
const people = () => store.get("people", {});
const homeAddress = () => store.get("home", null);
function geminiKey() { return sessionStorage.getItem("kural.key") || localStorage.getItem("kural.key"); }

const RELATIONSHIPS = {
  son: "மகன்", daughter: "மகள்", mother: "அம்மா", father: "அப்பா", wife: "மனைவி", husband: "கணவர்",
  brother: "சகோதரர்", sister: "சகோதரி", friend: "நண்பர்", doctor: "டாக்டர்", emergency_contact: "அவசர தொடர்பு",
};
const CATEGORIES = ["electrician", "plumber", "mechanic", "pharmacy", "other"];
const CATEGORY_TA = { electrician: "எலக்ட்ரீஷியன்", plumber: "பிளம்பர்", mechanic: "மெக்கானிக்", pharmacy: "மருந்துக்கடை", other: "உதவிக்கு ஆள்" };

// ---------- phone numbers (same rules as the app) ----------
function normalizePhone(raw) {
  const digits = (raw || "").replace(/\D/g, "");
  if (raw && raw.trim().startsWith("+") && digits.length >= 8 && digits.length <= 15) return "+" + digits;
  if (digits.length === 10 && /[6-9]/.test(digits[0])) return "+91" + digits;
  if (digits.length === 11 && digits.startsWith("0")) return "+91" + digits.slice(1);
  if (digits.length === 12 && digits.startsWith("91")) return "+" + digits;
  return null;
}
const spoken = (p) => { const l = p.startsWith("+91") ? p.slice(3) : p; return l.length === 10 ? `${l.slice(0, 5)} ${l.slice(5)}` : l; };

// ---------- voice yes / no (port of VoiceConfirmation) ----------
const YES = ["anuppu", "anupu", "anupunga", "anuppunga", "அனுப்பு", "அனுப்புங்க", "send", "send it", "yes", "ok", "okay",
  "sari", "சரி", "aamaa", "aama", "ஆமா", "ஆமாம்", "haan", "ha", "bhejo", "bhej do", "हाँ", "भेजो", "save", "semi", "சேமி",
  "correct", "seri", "kooppidu", "koopidu", "கூப்பிடு", "கூப்பிடுங்க", "call", "call pannu", "pannu", "pannunga", "பண்ணு",
  "பண்ணுங்க", "ஓகே", "yeah", "yep", "sure", "go ahead", "do it", "please", "theek", "ठीक", "kar do", "bulao", "haa"];
const NO = ["cancel", "no", "vendam", "venda", "வேண்டாம்", "வேணாம்", "illa", "இல்ல", "stop", "nahi", "mat bhejo", "नहीं",
  "venam", "vendaam", "venaam", "don't", "dont", "இல்லை", "mat", "pannadhe", "பண்ணாதே", "கூப்பிடாதே"];
const SUFFIXES = ["ங்க", "ங்கள்", "nga", "ngo", "ga", "ji", "ஜி"];
function interpretYesNo(heard) {
  const text = heard.toLowerCase().trim().replace(/[.!?।]+$/, "");
  const words = text.split(/[\s,.!?।]+/).filter(Boolean);
  const m = (p) => p.includes(" ") ? text.includes(p) : words.some((w) => w === p || SUFFIXES.some((s) => w === p + s));
  if (NO.some(m)) return "NO";
  if (YES.some(m)) return "YES";
  return "UNCLEAR";
}

// ---------- tools Gemini may call (validated here; the page decides) ----------
const S = (description) => ({ type: "STRING", description });
const TOOLS = {
  request_help: { doc: "Get a local business to help (a tradesperson, or a pharmacy for medicines): Kural's server finds the nearest ones from the live location or the home address, checks local prices and reviews online, reads out a shortlist, phones them, negotiates within the user's limit, and reports the best offer. Nothing is booked or paid. The page asks the user to confirm.",
    params: { problem: S("What is needed, in the user's own words (for medicines: each name, strength and quantity)."), category: S("electrician, plumber, mechanic, pharmacy, or other."),
      where: S("home = the saved home address (e.g. the mother's home); here = the device's live location. Default home."),
      ceiling_inr: S("The most the user said they will pay, in rupees, digits only. Omit if they did not say."),
      allow: S("Alternatives the user allowed, e.g. 'generic substitutes ok'. Omit if they did not say.") },
    required: ["problem", "category"], optional: ["where", "ceiling_inr", "allow"], sensitive: true },
  choose_provider: { doc: "Pass on the user's pick from the shortlist Kural just read out: 1, 2, 3, auto (let Kural choose), or the shop name.",
    params: { choice: S("1, 2 or 3, auto, or the shop name as said.") }, required: ["choice"] },
  call_contact: { doc: "Have Kural's server phone a family member. check_in=yes: a wellbeing call (talk, then report what they said). check_in=no: they are in trouble somewhere (e.g. stranded with a puncture): find out where they are and send a mechanic there. The page asks the user to confirm.",
    params: { recipient: S("Relationship id, e.g. son or mother."), purpose: S("Why Kural is calling them / what to ask."), check_in: S("yes for a wellbeing check-in, no for finding them and sending help.") }, required: ["recipient", "purpose"], optional: ["check_in"], sensitive: true },
  set_home_address: { doc: "Save the user's home address (area and city at least), where help should come. Read it back first; the page also asks to confirm.",
    params: { address: S("The address as said: house/street, area, city.") }, required: ["address"], sensitive: true },
  save_contact: { doc: "Add or update a person in the user's family list. Read the name (and number, if given) back first; the page also asks to confirm. In this studio a number is optional.",
    params: { relationship: S("son, daughter, mother, father, wife, husband, brother, sister, friend, doctor or emergency_contact."), name: S("Name as said."), phone: S("Digits only, e.g. 9876543210. Omit if not said.") }, required: ["relationship", "name"], optional: ["phone"], sensitive: true },
  remove_contact: { doc: "Remove a person from the family list. The page asks to confirm.", params: { relationship: S("Relationship id.") }, required: ["relationship"], sensitive: true },
  list_contacts: { doc: "Read back who is in the family list (numbers masked).", params: {}, required: [] },
  navigate: { doc: "Show directions to a place (opens Google Maps).", params: { destination: S("Place name or address.") }, required: ["destination"] },
  open_app: { doc: "Open a web app by name, e.g. YouTube, Maps, WhatsApp.", params: { app: S("App name.") }, required: ["app"] },
  create_reminder: { doc: "Set a reminder in this browser.", params: { time: S("'in N minutes' or 'HH:mm' (24h, today)."), text: S("Reminder text.") }, required: ["time", "text"] },
  set_setting: { doc: "Turn mute on (microphone fully off; only a tap turns it back on).", params: { setting: S("mute"), value: S("on or off") }, required: ["setting", "value"], sensitive: true },
};

// ---------- scenario studio ----------
// Each scenario: who the judge plays, lines to try, extra instructions for Kural, its opening line, and the
// pipeline steps with the events that complete them. Calls from this page are always simulated.
const SCENARIOS = {
  nri_son: {
    title: "NRI son: “Take care of my mom”",
    who: "You are the son abroad. Your Kural app is your interface to your mother, her Kural at home, and the Kural OS working between you.",
    tryIt: [],
    lang: "en-IN",
    greeting: "You are the son using your Kural app. Greet him in one short, warm sentence in English and ask what he needs. Do not call any tool.",
    narration: {
      start: "A son living abroad uses the Kural app to stay connected to his mother in India. Kural OS works between them, while his mother's Kural is at home.",
      user_spoke: "The son is speaking to Kural through his Kural app.",
      "contact:mother": "Kural OS has the mother's details. Before calling anyone, Kural always asks the son first.",
      "rx:shared": "The son shared the prescription through his Kural app. Kural OS read the medicines and saved them to MemBannk.",
      "help:preparing": "Kural OS is checking what it remembers, where the mother lives, and local pharmacy prices and reviews.",
      "help:calling": "Kural OS is calling a nearby pharmacy and negotiating on the son's behalf. In this studio the shop is played by Gemini.",
      "help:done": "Kural OS compared the offers and is bringing the best one back to the son's Kural app. Nothing is ordered without his yes.",
      "confirmed:call_contact": "The son said yes in his Kural app. Kural OS now calls the mother through her Kural at home. The son is not on that call.",
      "mission:done": "The mother's Kural call is over. Kural OS brings the result back to the son's Kural app.",
      "tool:create_reminder": "Kural OS saved the reminder to the son's Kural app.",
    },
    // Guardrails only: the person demoing drives the conversation.
    instructions: `GUARDRAILS for this demo:
- The user is the son living abroad and is speaking through his own Kural app. Kural is a voice operating system, not a helper persona.
- Follow the user. Do only what the user asks; do not plan ahead, suggest the next step or call tools on your own.
- Speak only English with the son, even if a name, a word or an update is in another language.
- Never pretend to be anyone else and never put the user on a call. A call is made by Kural OS alone; the son is not on that call.
- Every action should be described in terms of the Kural ecosystem: the son's Kural app, Kural OS, or the mother's Kural at home.
- To call a family member use call_contact (check_in=yes when it is to see how they are). If that person is not in the people list, ask the user for their name and save them with save_contact first (a phone number is not needed in this demo).
- Before calling anyone the page asks the user to confirm; do not ask it yourself.
- Never say what the other person said until the [Kural update] with the result of the call arrives; then tell the user exactly that, nothing invented.
- Medicines or a service for his mother: request_help (category pharmacy for medicines) with where=home, the medicines with strength and quantity in "problem", and ceiling_inr / allow only if the user said them. Kural OS researches prices, calls the shops and negotiates; report its best offer exactly. Nothing is ordered or paid unless the user says so.
- A [Kural update] may say the user shared a prescription: read the medicines back briefly and ask what they want done.`,
    steps: [
      { layer: "son", device: "Son's Kural app", label: "Son speaks to Kural", detail: "Voice request enters Kural through the son's phone", done: ["user_spoke"] },
      { layer: "os", device: "Kural OS", label: "Kural understands the request", detail: "Intent, memory and policy are handled in the Kural OS layer", done: ["contact:mother"] },
      { layer: "son", device: "Son's Kural app", label: "Prescription shared", detail: "The son shares the prescription from his phone", done: ["rx:shared"] },
      { layer: "os", device: "Kural OS", label: "Medicine + memory", detail: "Gemini reads the prescription; MemBannk keeps the useful memory", done: ["rx:shared"] },
      { layer: "os", device: "Kural OS", label: "Find and compare pharmacies", detail: "Searches local prices, reviews and availability near Mom", done: ["help:preparing", "help:searching", "help:calling"] },
      { layer: "os", device: "Kural OS", label: "Kural negotiates", detail: "Calls pharmacies and gathers the real offers", done: ["help:done"], active: ["help:calling"] },
      { layer: "son", device: "Son's Kural app", label: "Best offer returns to the son", detail: "Kural reports the best option; nothing is ordered without his yes", done: ["help:done"] },
      { layer: "os", device: "Kural OS", label: "Kural OS starts the family call", detail: "The call is made by Kural, not by the son", done: ["mission:done"], active: ["mission:calling"] },
      { layer: "mom", device: "Mom's Kural at home", label: "Mom talks to Kural", detail: "Her tablet/home device is where Kural speaks with her", done: ["mission:done"], active: ["mission:calling"] },
      { layer: "son", device: "Son's Kural app", label: "Son gets the result", detail: "Kural reports only what Mom actually said", done: ["mission:done"] },
    ],
  },
  free: {
    title: "Free conversation",
    who: "Talk to Kural about anything: setting up people, getting help at home, calling family.",
    tryIt: ["“current illa, fan work aagala”", "“My son is Bharani, number 98765 43210”"],
    greeting: "Kural was just opened. Say in one short, warm sentence that you are awake and ready, and what they can ask (for example: help if the current goes off, or calling their son). Do not call any tool.",
    instructions: "",
    steps: [],
  },
};
let scenario = null;            // the selected SCENARIOS entry
const seen = new Set();         // events seen in this scenario run
const notes = {};               // event -> what happened, shown under the step
let callLines = [];             // the phone conversation of the current job, shown live

function scenarioEvent(name, note) {
  if (!scenario) return;
  if (note) notes[name] = note;
  if (seen.has(name)) { if (note) renderPipeline(); return; }
  seen.add(name); renderPipeline();
  const clip = (narrationClips[scenarioId] || {})[name];
  const line = clip || (scenario.narration && scenario.narration[name]);
  if (line) narrate(line, clip ? `narration/${scenarioId}/${name.replace(/:/g, "_")}.mp3` : null);
}
function renderPipeline() {
  const box = $("pipeline");
  if (!scenario || !scenario.steps.length) { box.hidden = true; return; }
  box.hidden = false;
  $("pipelineTitle").textContent = "Kural ecosystem · " + scenario.title;

  const columns = [
    { key: "son", title: "Son's Kural app", sub: "The son abroad · voice interface" },
    { key: "os", title: "Kural OS", sub: "Agents · memory · calls · policy" },
    { key: "mom", title: "Mom's Kural at home", sub: "Her tablet / home device" },
  ];

  const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
  let activeColumn = null;
  const rendered = columns.map((col) => {
    const steps = scenario.steps.map((st, i) => ({ st, i })).filter(({ st }) => st.layer === col.key);
    let activeGiven = false;
    const cards = steps.map(({ st, i }) => {
      const done = st.done.some((e) => seen.has(e));
      let cls = done ? "done" : "";
      if (!done && !activeGiven && ((st.active || []).some((e) => seen.has(e)) || scenario.steps.slice(0, i).every((p) => p.done.some((e) => seen.has(e))))) {
        cls = "active";
        activeGiven = true;
        if (!activeColumn) activeColumn = col.key;
      }
      const note = st.done.map((e) => notes[e]).find(Boolean) || (st.active || []).map((e) => notes[e]).find(Boolean);
      const isCallStep = (st.active || []).includes("mission:calling");
      const live = isCallStep && col.key === "mom" && callLines.length && cls !== ""
        ? `<div class="callLines">${callLines.slice(-8).map((l) => `<div><b>${l.speaker === "kural" ? "Kural" : esc(callWith || "Them")}:</b> ${esc(l.text)}${l.en ? `<div class="gloss">${esc(l.en)}</div>` : ""}</div>`).join("")}</div>`
        : "";
      return `<div class="ecoStep ${cls}">
        <div class="stepTop"><span class="stepNo">${done ? "✓" : String(i + 1).padStart(2, "0")}</span><span class="stepLabel">${esc(st.label)}</span></div>
        <div class="stepDetail">${esc(st.detail)}</div>
        <span class="where">${esc(st.device)}</span>
        ${note ? `<div class="note">${esc(note)}</div>` : ""}
        ${live}
      </div>`;
    }).join("");
    return `<div class="ecoColumn ${col.key}">
      <div class="ecoHead"><div class="device">${col.key === "os" ? "KURAL OS" : "DEVICE"}</div><h3>${esc(col.title)}</h3><p>${esc(col.sub)}</p></div>
      <div class="ecoSteps">${cards || '<div class="ecoStep done"><div class="stepLabel">Waiting</div><div class="stepDetail">This part of the ecosystem is ready.</div></div>'}</div>
    </div>`;
  }).join("");

  $("pipelineSteps").innerHTML = rendered;

  const activeStep = scenario.steps.find((st) =>
    !st.done.some((e) => seen.has(e)) && ((st.active || []).some((e) => seen.has(e)) ||
      scenario.steps.slice(0, scenario.steps.indexOf(st)).every((p) => p.done.some((e) => seen.has(e))))
  );
  if (activeStep) $("nowLine").textContent = `${activeStep.device}: ${activeStep.label} · ${activeStep.detail}`;
  else if (scenario.steps.every((st) => st.done.some((e) => seen.has(e)))) $("nowLine").textContent = "The Kural mission is complete.";
  else $("nowLine").textContent = "Kural is ready.";
}
function showBrief() {
  const b = $("scenarioBrief");
  if (!scenario) { b.hidden = true; return; }
  b.hidden = false;
  $("briefWho").innerHTML = scenario.who;
  $("briefTry").innerHTML = scenario.tryIt.map((t) => `<li>${t}</li>`).join(""); $("briefTry").hidden = !scenario.tryIt.length;
}
// ---------- narrator: a separate English male voice (Gemini "Charon", pre-made MP3s) explaining each step ----------
// narration/lines.json holds the narrator's lines; narration/<scenario>/<event>.mp3 are made from it by generate.py.
// A line without an MP3 falls back to the browser's own voice.
let narrationClips = {};
fetch("narration/lines.json").then((r) => r.json()).then((d) => { narrationClips = d.scenarios || {}; }).catch(() => {});
let scenarioId = null;
let narrating = false; const narrationQueue = []; let narrationAudio = null;
function pickNarratorVoice() {
  const vs = speechSynthesis.getVoices().filter((v) => /^en/i.test(v.lang));
  const male = ["Daniel", "Alex", "Fred", "Google UK English Male", "Microsoft Guy", "Microsoft David", "Arthur", "Aaron", "Rishi", "Tom", "Oliver", "Male"];
  return male.map((n) => vs.find((v) => v.name.includes(n))).find(Boolean) || vs[0] || null;
}
let heldAudio = [];   // Kural's audio that arrived while the narrator (or the family call) was playing
function holdingKural() { return narrating || onCall; }
function flushHeld() { if (holdingKural()) return; const h = heldAudio; heldAudio = []; h.forEach(play); }
function narrate(text, url) {
  if (!$("narratorToggle").checked) return Promise.resolve();
  return new Promise((done) => { narrationQueue.push({ text, url, done }); pumpNarration(); });
}
function pumpNarration() {
  if (narrating || !narrationQueue.length) return;
  if (kuralSpeaking() || onCall) { setTimeout(pumpNarration, 400); return; }   // never talk over Kural or the call
  const item = narrationQueue.shift();
  narrating = true;
  let finished = false;
  const finish = () => {
    if (finished) return; finished = true;
    narrating = false; narrationAudio = null; item.done();
    flushHeld();                                             // now let Kural speak
    setTimeout(pumpNarration, 250);
  };
  const browserVoice = () => {
    if (!("speechSynthesis" in window)) { finish(); return; }
    const u = new SpeechSynthesisUtterance(item.text);
    const v = pickNarratorVoice(); if (v) { u.voice = v; u.lang = v.lang; } else u.lang = "en-GB";
    u.rate = 1.0; u.pitch = 0.85; u.onend = u.onerror = finish;
    speechSynthesis.speak(u);
  };
  if (!item.url) { browserVoice(); return; }
  const au = new Audio(item.url); narrationAudio = au;
  au.onended = finish;
  au.onerror = () => { if (!finished && narrationAudio === au) { narrationAudio = null; browserVoice(); } };
  au.play().catch(() => { if (!finished && narrationAudio === au) { narrationAudio = null; browserVoice(); } });
}
function stopNarration() {
  if ("speechSynthesis" in window) speechSynthesis.cancel();
  if (narrationAudio) { narrationAudio.onended = narrationAudio.onerror = null; narrationAudio.pause(); narrationAudio = null; }
  narrationQueue.length = 0; narrating = false;
}

// ---------- a family member's call, live: Gemini writes the conversation, Gemini voices speak it ----------
// Studio only. No phone rings: Kural (one Gemini voice) talks with the family member (another), the lines appear as they
// are spoken, and the result goes back to the son through the Live session.
let onCall = false, callSrc = null, callWith = "";
const CALL_LANGUAGE = "Tamil";   // the language the family member at home speaks
const CALL_TEXT_MODEL = "gemini-3.8-flash";
const CALL_VOICES = { Kural: "Kore", Them: "Gacrux" };   // "Them" = the family member being called
// Flash-lite models first after the main one: on a free-tier key they still answer in about a second.
const TEXT_FALLBACKS = ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-lite-latest", "gemini-4-neon", "gemini-3.7-flash"];
const modelCooldown = {};   // model -> time until which it is skipped (it just said 429/503)
async function gemini(model, body) {
  const all = model === CALL_TEXT_MODEL ? TEXT_FALLBACKS : [model];
  const ready = all.filter((m) => (modelCooldown[m] || 0) <= Date.now());
  let last = "";
  for (const m of (ready.length ? ready : all)) {
    let r;
    try {
      r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${m}:generateContent`, {
        method: "POST", headers: { "Content-Type": "application/json", "x-goog-api-key": geminiKey() }, body: JSON.stringify(body),
        signal: AbortSignal.timeout(30000) });
    } catch { modelCooldown[m] = Date.now() + 300000; last = `Gemini ${m} timed out`; continue; }
    if (r.ok) return r.json();
    last = `Gemini ${m} HTTP ${r.status}`;
    if ([429, 503].includes(r.status)) modelCooldown[m] = Date.now() + 300000;
    if (![429, 500, 503, 404].includes(r.status)) break;
  }
  throw new Error(last);
}

// ---------- prescription photo: Gemini reads it; MemBannk keeps it; Kural is told ----------
async function readPrescription(file) {
  const b64 = await new Promise((ok, no) => { const fr = new FileReader(); fr.onload = () => ok(String(fr.result).split(",")[1]); fr.onerror = no; fr.readAsDataURL(file); });
  log("user", `📎 Prescription shared (${file.name})`);
  scenarioEvent("rx:reading", "Reading the prescription…");
  const ask = `Read this prescription. Reply with ONLY JSON: {"patient": "...", "doctor": "...", "date": "...", "medicines": [{"name": "...", "strength": "...", "dose": "e.g. 1-0-1", "per_day": number, "days": number or null, "quantity": number or null}], "notes": "..."}. Use only what is written; "" if unreadable.`;
  try {
    let rx;
    if (geminiKey()) {
      const r = await gemini(CALL_TEXT_MODEL, { contents: [{ parts: [{ inlineData: { mimeType: file.type || "image/jpeg", data: b64 } }, { text: ask }] }],
        generationConfig: { responseMimeType: "application/json" } });
      rx = JSON.parse(r.candidates[0].content.parts.map((x) => x.text || "").join(""));
    } else {
      rx = await api("v1/prescription/read", { mime_type: file.type || "image/jpeg", data: b64 });   // the server's key
    }
    const meds = (rx.medicines || []).map((m) => `${m.name} ${m.strength || ""} (${m.dose || (m.per_day ? m.per_day + "/day" : "")}${m.quantity ? ", qty " + m.quantity : ""})`.replace(/\s+/g, " ").trim());
    modelLog("←", { prescription: rx });
    scenarioEvent("rx:shared", "Medicines: " + (meds.join("; ") || "could not read"));
    fetch("v1/memory/fact", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind: "prescription", text: `Prescription${rx.patient ? " for " + rx.patient : ""}${rx.date ? " dated " + rx.date : ""}: ${meds.join("; ")}. ${rx.notes || ""}`, tags: ["mother", "medicines", "prescription"] }) }).catch(() => {});
    if (state === "LISTENING") update(`The user shared a prescription photo. Medicines read from it: ${meds.join("; ") || "nothing readable"}`,
      `In English, read the medicines back briefly and ask what they would like Kural to do. Do not call any tool.`);
  } catch (e) {
    scenarioEvent("rx:shared", "Could not read the prescription: " + (e.message || e));
  }
}
async function writeCall(name, relationship, purpose) {
  const ask = `Write a realistic phone call in spoken ${CALL_LANGUAGE} (${CALL_LANGUAGE} script) between "Kural", an AI voice operating system (warm and respectful on the phone), and "Them": ${name}, the user's ${relationship}. Kural is calling on the user's behalf; the user is NOT on the call.
What the user asked Kural to do on this call: "${purpose}".
Kural says who it is and who asked it to call, then does only what the user asked, kindly and patiently. ${name} answers naturally, like a real ${relationship} would; no emergencies. Kural promises only to pass the message on; it does not promise to send anything or anyone. 6 to 10 short turns, under a minute spoken.
Return JSON only: {"lines":[{"speaker":"Kural" or "Them","text":"the line in ${CALL_LANGUAGE}","en":"its English meaning"}],"summary_en":"2 or 3 sentences for the user: only what ${name} actually said"}`;
  const call = { contents: [{ role: "user", parts: [{ text: ask }] }], generationConfig: { responseMimeType: "application/json", temperature: 0.9 } };
  modelLog("→", { call_script_request: { model: CALL_TEXT_MODEL, prompt: ask } });
  const r = await gemini(CALL_TEXT_MODEL, call);
  const out = JSON.parse(r.candidates[0].content.parts.map((x) => x.text || "").join(""));
  if (!out.lines?.length) throw new Error("empty call script");
  out.lines = out.lines.filter((l) => l.text).map((l) => ({ speaker: /kural/i.test(l.speaker) ? "Kural" : "Them", ta: l.text, en: l.en || "" }));
  modelLog("←", { call_script: out });
  return out;
}
// Each line is spoken by a Gemini Live voice (Live is not limited like the TTS models): Kural in one voice, the
// family member in another. Up to three lines are voiced at once.
function liveSay(text, voice, lang, actor) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(`${LIVE_URL}?key=${encodeURIComponent(geminiKey())}`);
    const chunks = []; const timer = setTimeout(() => { ws.close(); reject(new Error("Live voice timed out")); }, 30000);
    ws.onopen = () => ws.send(JSON.stringify({ setup: { model: "models/" + (store.get("model", config.live_model) || "gemini-3.8-live"),
      generationConfig: { responseModalities: ["AUDIO"], speechConfig: { languageCode: lang, voiceConfig: { prebuiltVoiceConfig: { voiceName: voice } } } },
      systemInstruction: { parts: [{ text: actor + " Read the user's text aloud exactly as written, word for word, and say nothing else." }] } } }));
    ws.onmessage = async (ev) => {
      const msg = JSON.parse(typeof ev.data === "string" ? ev.data : await ev.data.text());
      if (msg.setupComplete) { ws.send(JSON.stringify({ realtimeInput: { text } })); return; }
      const c = msg.serverContent || {};
      (c.modelTurn?.parts || []).forEach((p) => { if (p.inlineData?.data) chunks.push(int16FromB64(p.inlineData.data)); });
      if (c.turnComplete) {
        clearTimeout(timer); ws.close();
        const out = new Int16Array(chunks.reduce((n, c2) => n + c2.length, 0)); let o = 0;
        chunks.forEach((c2) => { out.set(c2, o); o += c2.length; });
        resolve(out);
      }
    };
    ws.onerror = () => { clearTimeout(timer); reject(new Error("Live voice failed")); };
  });
}
const CALL_LOCALES = { Tamil: "ta-IN", Hindi: "hi-IN", English: "en-IN" };
async function voiceCall(lines) {
  const lang = CALL_LOCALES[CALL_LANGUAGE] || "ta-IN";
  const actors = { Kural: "You are Kural, an AI voice operating system, warm and respectful on a phone call.",
                   Them: "You are an elderly family member on a phone call: affectionate, unhurried." };
  const out = new Array(lines.length); let next = 0;
  async function worker() { while (next < lines.length) { const i = next++; out[i] = await liveSay(lines[i].ta, CALL_VOICES[lines[i].speaker], lang, actors[lines[i].speaker]); } }
  await Promise.all([worker(), worker(), worker()]);
  return out;                                              // one 24 kHz mono PCM clip per line
}
function playCall(clips, lines) {
  return new Promise((resolve) => {
    ensureOut();
    const gap = Math.round(0.35 * 24000);                   // a short pause between turns
    const pcm = new Int16Array(clips.reduce((n, c) => n + c.length + gap, 0));
    const starts = []; let o = 0;
    clips.forEach((c) => { starts.push(o / 24000); pcm.set(c, o); o += c.length + gap; });
    const buf = outCtx.createBuffer(1, pcm.length, 24000);
    const ch = buf.getChannelData(0);
    for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768;
    const src = outCtx.createBufferSource(); src.buffer = buf; src.connect(outGain); callSrc = src;
    // Each line appears exactly when its voice starts.
    const timers = lines.map((l, i) => setTimeout(() => { callLines.push({ speaker: l.speaker === "Kural" ? "kural" : "them", text: l.ta, en: l.en }); renderPipeline(); }, starts[i] * 1000));
    src.onended = () => { timers.forEach(clearTimeout); callSrc = null; resolve(src.stopped ? false : true); };
    src.start();
  });
}
async function liveCheckInCall(id, p, a) {
  const run = scenarioId;
  callLines = [];
  scenarioEvent("mission:calling", `📞 Calling ${p.name} in ${CALL_LANGUAGE}… (Gemini is writing and voicing the call)`);
  try {
    callWith = p.name;
    const script = await writeCall(p.name, rel(id), a.purpose);
    const pcm = await voiceCall(script.lines);
    if (run !== scenarioId) return;                           // the judge switched scenario meanwhile
    while (narrating || narrationQueue.length || kuralSpeaking()) await new Promise((r) => setTimeout(r, 300));
    onCall = true;
    notes["mission:calling"] = `📞 On the call with ${p.name} (both voices are Gemini)`; renderPipeline();
    const completed = await playCall(pcm, script.lines);
    onCall = false;
    if (!completed || run !== scenarioId) { flushHeld(); return; }
    callLines = script.lines.map((l) => ({ speaker: l.speaker === "Kural" ? "kural" : "them", text: l.ta, en: l.en }));
    scenarioEvent("mission:done", script.summary_en);
    log("kural", script.summary_en);
    flushHeld();
    update(`Result of the call with ${p.name}: ${script.summary_en}`,
      `Tell the user clearly in ${LANG_NAMES[convLang || (scenario && scenario.lang) || locale()] || "English"}, in two or three short sentences, exactly what ${p.name} said. Do not add anything and do not suggest a next step.`);
  } catch (e) {
    onCall = false; flushHeld();
    modelLog("!", { live_call_failed: String(e.message || e), fallback: "simulated call on the server" });
    try { await serverCall(id, p, a, true); } catch (err) { update(`The call to ${p.name} could not be made: ${err.message || err}`); }
  }
}
// "📞 Real calls" ticked: Kural's server really dials (Exotel). Otherwise every call is simulated.
function realCalls() { return !!$("realCalls")?.checked; }
async function serverCall(id, p, a, checkIn) {
  const real = realCalls();
  const s = await api("v1/missions/call-person", { relationship: id, name: p.name, phone: real ? normalizePhone(p.phone) : (p.phone || "+910000000000"),
    goal: a.purpose, locale: convLang || (scenario && scenario.lang) || locale(), call_locale: "ta-IN",
    session_id: sessionId, check_in: checkIn, simulate: !real });
  track(s, `Calling ${p.name}`);
}

async function startScenario(id) {
  scenario = SCENARIOS[id] || null; scenarioId = scenario ? id : null; seen.clear();
  Object.keys(notes).forEach((k) => delete notes[k]); callLines = []; convLang = (scenario && scenario.lang) || null; lastUserTurn = { text: "", at: 0 };
  stopNarration();
  if (callSrc) { callSrc.stopped = true; try { callSrc.stop(); } catch {} } onCall = false;
  const intro = (narrationClips[id] || {}).start || (scenario && scenario.narration && scenario.narration.start);
  if (intro) {
    await Promise.race([narrate(intro, (narrationClips[id] || {}).start ? `narration/${id}/start.mp3` : null), new Promise((r) => setTimeout(r, 25000))]);
  }
  showBrief(); renderPipeline();
  if (!scenario) return;
  disconnect();                                   // fresh session with this scenario's instructions
  muted = false; store.set("muted", false);
  if (!hasLiveCredentials()) {
    status("Scenario loaded. Use the no-key mission panel below, or add a Gemini key in Settings for live conversation.");
    return;
  }
  await connect(scenario.greeting);
}

const LANG_NAMES = { "ta-IN": "Tamil", "hi-IN": "Hindi", "en-IN": "English" };
let convLang = null;          // the user's language, locked after they first speak
let lastUserTurn = { text: "", at: 0 };
function detectLang(text) {
  if (/[\u0B80-\u0BFF]/.test(text)) return "ta-IN";
  if (/[\u0900-\u097F]/.test(text)) return "hi-IN";
  return /[a-z]/i.test(text) ? "en-IN" : null;
}
// Noise, static or a stray word is transcribed too: only a real sentence (3+ words) moves the pipeline.
function realSpeech(text) { return text.trim().split(/\s+/).filter((w) => /\p{L}{2,}/u.test(w)).length >= 3; }
function lockLanguage(text) {
  if (convLang || text.trim().split(/\s+/).length < 3) return;
  const l = detectLang(text);
  if (!l) return;
  convLang = l;
  update(`The user speaks ${LANG_NAMES[l]}`, `From now on reply ONLY in ${LANG_NAMES[l]} for the rest of this conversation, even when an update is in another language (translate it). Do not switch because of a short or unclear reply. Do not say anything about this now.`);
}

function prompt() {
  const ppl = Object.entries(people()).map(([id, p]) => `- ${id}: ${p.name}`).join("\n") || "(none configured)";
  const lang = LANG_NAMES[convLang || (scenario && scenario.lang) || locale()] || "Tamil";
  const langRule = convLang
    ? `LANGUAGE: the user speaks ${lang}. Reply ONLY in ${lang} for the whole conversation. Never switch because of a short or unclear word, or because an update or tool result is in another language: translate it into ${lang}.`
    : `LANGUAGE: start in ${lang}. Once the user speaks, reply in their language and keep that ONE language for the whole conversation. Never switch because of a short or unclear word, or because an update or tool result is in another language: translate it.`;
  return `You are Kural, a voice Operating System for people who should not have to learn apps. In this scenario, the user is a son living abroad and speaking through his own Kural app. Kural OS is the layer between the son, his mother, external services and other agents. The mother's Kural runs at home on her tablet/device.
${langRule} Use one or two short, natural sentences. Speak warmly and clearly.
ROLE: You are the voice interface of the son's Kural app. Do not behave like a generic helper. Tell the son what Kural OS is doing, what it needs from him, and what it has completed.
ECOSYSTEM: When relevant, make the location of the action clear in plain language: "On your Kural app...", "Kural OS is...", or "At your mother's Kural at home...". Do not expose implementation details, JSON or pipeline mechanics.
CALLS: you cannot connect, transfer or conference people, and you never "put someone on the line". When Kural OS phones someone, it calls them by itself; the son is NOT on that call. Say that Kural is calling and will report back, then wait quietly for the [Kural update] with the result. Never describe a call you have not been told about.
You act ONLY by calling tools: ${Object.keys(TOOLS).join(", ")}. Never produce code or URLs.
People the user has set up (use the id as "recipient", never a phone number):
${ppl}
"my son"/"en paiyan"/"magan" -> son; "ponnu"/"மகள்" -> daughter; "amma" -> mother; "appa" -> father; anna/thambi -> brother; akka/thangachi -> sister.
Home address: ${homeAddress() || "not set (ask for it if they need help at home)"}.
GETTING HELP: home problems -> request_help right away: "pipe odanjiduchu", "தண்ணி வரல" -> plumber; "current illa", "fan work aagala" -> electrician; vehicle trouble at home -> mechanic. Put their own words in "problem".
After a sensitive tool, the page asks the user yes/no itself: do NOT ask "shall I?" yourself; when told the page is waiting, ask the question it gives you.
You will get "[Kural update]" messages with progress: pass each on in one short sentence, and make clear which part of the ecosystem is doing it when useful. When one lists shops and asks which, read them out (number, name, distance) and then call choose_provider with the user's answer ("rendu"/"second" -> 2, a name -> that name, "neengale paathukonga"/"you choose" -> auto).
Never say someone was called, is coming or was messaged unless a [Kural update] says so. If you did not understand, ask again.
Setting up by voice: "My son is Bharani, number 98765 43210" -> save_contact; read the name and number back first. "என் வீடு …" -> set_home_address. "Mute" -> set_setting(mute, on).
${remembered.length ? "\nWHAT KURAL REMEMBERS (MemBannk, earlier conversations and jobs; use only if relevant, never invent beyond it):\n" + remembered.map((r) => "- " + r).join("\n") : ""}
${scenario && scenario.instructions ? "\n" + scenario.instructions : ""}`;
}

function setupMessage(model) {
  const decls = Object.entries(TOOLS).map(([name, t]) => {
    const d = { name, description: t.doc, behavior: "BLOCKING" };
    if (Object.keys(t.params).length) d.parameters = { type: "OBJECT", properties: t.params, required: t.required };
    return d;
  });
  return { setup: {
    model: model.startsWith("models/") ? model : "models/" + model,
    generationConfig: { responseModalities: ["AUDIO"],
      ...(convLang ? { speechConfig: { languageCode: convLang } } : {}) },   // Kural's voice stays in this language
    systemInstruction: { parts: [{ text: prompt() }] },
    tools: [{ functionDeclarations: decls }],
    inputAudioTranscription: {}, outputAudioTranscription: {},
    realtimeInputConfig: { automaticActivityDetection: { silenceDurationMs: 900 } },
  } };
}

// ---------- state ----------
let ws = null, state = "OFF"; // OFF | CONNECTING | LISTENING
let muted = store.get("muted", false);
let micCtx = null, micNode = null, micStream = null, micAnalyser = null;
let outCtx = null, outGain = null, outAnalyser = null, playHead = 0, playing = [];
let userText = "", kuralText = "", lastActivity = 0, idleTimer = null;
let pending = null;            // { calls, request } while waiting for the user's yes/no
let heardDuringConfirm = false;
let mission = null, missionTimer = null, missionTitle = "", lastSpoken = null;
let config = { live_model: "gemini-3.8-live", simulated_calls: false };
let demoRecognition = null;
let demoMissionState = null;

function hasLiveCredentials() { return !!(geminiKey() || config.server_key); }
function updateDemoModeNotice() {
  const note = $("demoModeNote");
  if (!note) return;
  note.textContent = hasLiveCredentials()
    ? "Live Gemini voice is available. The sample mission buttons below remain clearly labelled simulations."
    : "No API key is configured. Explore Kural with illustrative demo data; no real calls, bookings, orders, provider searches or payments occur.";
}

// ---------- conversation log ----------
function log(who, text) {
  if (!text || !text.trim()) return;
  const el = document.createElement("div");
  el.className = "msg " + who;
  el.textContent = text.trim();
  $("log").appendChild(el);
  $("log").scrollTop = $("log").scrollHeight;
}

// ---------- audio ----------
function b64FromInt16(buf) {
  const bytes = new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(s);
}
function int16FromB64(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Int16Array(bytes.buffer);
}
function kuralSpeaking() { return outCtx && playHead > outCtx.currentTime + 0.05; }

async function startMic() {
  micStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
  micCtx = new AudioContext();
  await micCtx.audioWorklet.addModule("mic-worklet.js");
  const src = micCtx.createMediaStreamSource(micStream);
  micAnalyser = micCtx.createAnalyser(); micAnalyser.fftSize = 512;
  micNode = new AudioWorkletNode(micCtx, "mic-processor");
  micNode.port.onmessage = (e) => {
    if (!ws || ws.readyState !== 1 || state !== "LISTENING" || muted) return;
    // While Kural asks for a yes/no, its own words must never be heard as the user's answer.
    if (pending && kuralSpeaking()) return;
    if (holdingKural()) return;                // the narrator and the family call are not the user
    send({ realtimeInput: { audio: { mimeType: "audio/pcm;rate=16000", data: b64FromInt16(e.data) } } });
  };
  src.connect(micAnalyser); src.connect(micNode);
}
function stopMic() {
  micStream?.getTracks().forEach((t) => t.stop());
  micCtx?.close(); micCtx = micNode = micStream = micAnalyser = null;
}
function ensureOut() {
  if (outCtx) return;
  outCtx = new AudioContext({ sampleRate: 24000 });
  outGain = outCtx.createGain();
  outAnalyser = outCtx.createAnalyser(); outAnalyser.fftSize = 512;
  outGain.connect(outAnalyser); outAnalyser.connect(outCtx.destination);
}
function play(b64) {
  if (holdingKural()) { heldAudio.push(b64); return; }
  ensureOut();
  const pcm = int16FromB64(b64);
  const buf = outCtx.createBuffer(1, pcm.length, 24000);
  const ch = buf.getChannelData(0);
  for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768;
  const src = outCtx.createBufferSource();
  src.buffer = buf; src.connect(outGain);
  playHead = Math.max(playHead, outCtx.currentTime + 0.03);
  src.start(playHead); playHead += buf.duration;
  playing.push(src); src.onended = () => { playing = playing.filter((p) => p !== src); };
}
function clearPlayback() {
  heldAudio = [];
  playing.forEach((p) => { try { p.stop(); } catch {} });
  playing = []; if (outCtx) playHead = outCtx.currentTime;
}

// ---------- Gemini Live session ----------
function send(obj) {
  if (ws && ws.readyState === 1) {
    ws.send(JSON.stringify(obj));
    if (!obj.realtimeInput?.audio) modelLog("→", obj);
  }
}
function modelLog(dir, obj) {
  const el = $("modelLog"); if (!el) return;
  let text;
  if (obj.setup) { text = "setup: model " + obj.setup.model + ", system instructions + " + (obj.setup.tools?.[0]?.functionDeclarations?.length || 0) + " tools (shown above)"; showModelSetup(obj.setup); }
  else text = JSON.stringify(obj, null, 1);
  el.textContent += `${new Date().toLocaleTimeString()} ${dir} ${text}\n\n`;
  if (el.textContent.length > 60000) el.textContent = el.textContent.slice(-50000);
  el.scrollTop = el.scrollHeight;
}
function showModelSetup(setup) {
  $("modelPrompt").textContent = setup.systemInstruction?.parts?.[0]?.text || "";
  $("modelTools").textContent = JSON.stringify(setup.tools?.[0]?.functionDeclarations || [], null, 2);
}
function update(text, instruction) {
  instruction = instruction || `Tell the user this in one short sentence, in ${LANG_NAMES[convLang || (scenario && scenario.lang) || locale()] || "their language"}.`;
  send({ realtimeInput: { text: `[Kural update, not the user] ${text}. ${instruction}` } });
}
function touch() { lastActivity = Date.now(); }

// ---------- MemBannk: every turn is saved; what Kural remembers goes into the prompt ----------
let remembered = [];
function rememberTurn(role, text) {
  if (!text || !text.trim()) return;
  fetch("v1/memory/turn", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, role, text: text.trim().slice(0, 4000) }) }).catch(() => {});
}
async function recallMemory() {
  try {
    const q = "family mother medicines prescription limits pharmacy shops prices recent jobs " + (scenario ? scenario.title : "");
    const r = await Promise.race([api("v1/memory/recall", { query: q, limit: 6 }), new Promise((_, no) => setTimeout(() => no(new Error("slow")), 3000))]);
    remembered = (r.items || []).slice(0, 6);
  } catch { remembered = []; }
}


// ---------- no-key hackathon demo ----------
function demoEscape(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[ch]));
}

function buildDemoMission(text) {
  const q = text.toLowerCase();
  if (/\b(cab|taxi|uber|ola|airport|ride)\b/.test(q)) return {
    title: "Cab booking",
    summary: "Kural has understood that you need a ride. The destination and final booking would be confirmed with you.",
    steps: ["Travel intent captured", "Sample mobility options prepared", "Fare and arrival time compared", "Your approval is required before booking"],
    options: ["Sample cab A · 6 min away · ₹220 (illustrative)", "Sample cab B · 9 min away · ₹185 (illustrative)"],
    approval: "Review the cab option and confirm the ride"
  };
  if (/\b(food|hungry|order|dinner|lunch|breakfast|meal|restaurant)\b/.test(q)) return {
    title: "Food discovery and order",
    summary: "Kural has understood that you want food. In a live setup it would use your location and preferences to find suitable options.",
    steps: ["Food request captured", "Sample kitchens and menus prepared", "Delivery estimates and totals compared", "Your approval is required before ordering"],
    options: ["Sample kitchen A · 30–35 min · ₹180 (illustrative)", "Sample kitchen B · 25–30 min · ₹220 (illustrative)"],
    approval: "Review the food option and confirm the order"
  };
  if (/\b(parking|park|car space|parking spot)\b/.test(q)) return {
    title: "Parking discovery",
    summary: "Kural has understood that you need parking. A live mission would check nearby facilities and current availability.",
    steps: ["Parking intent captured", "Sample parking locations prepared", "Walking distance and hourly rate compared", "You choose before navigating or reserving"],
    options: ["Sample lot A · 4 min walk · ₹40/hour (illustrative)", "Sample lot B · 7 min walk · ₹30/hour (illustrative)"],
    approval: "Choose a parking option"
  };
  if (/\b(mechanic|bike|scooter|puncture|repair|electrician|plumber|pharmacy)\b/.test(q)) return {
    title: "Local service discovery",
    summary: "Kural has understood that you need a nearby service provider. Human API can connect to a business even when it has no software API.",
    steps: ["Service request captured", "A live mission would discover nearby providers", "Kural would call and collect availability and quotes", "Your approval is required before booking"],
    options: ["Sample service partner A · visit today · quote not verified", "Sample service partner B · availability not verified"],
    approval: "Review the sample provider options"
  };
  if (/\b(amma|mom|mother|check on|family|son|stranded|find my)\b/.test(q)) return {
    title: "Family communication mission",
    summary: "Kural has understood that you want to reach or check on someone. A live mission could call, retry and escalate according to your instructions.",
    steps: ["Relationship and intent identified", "Preferred contact route would be resolved", "Kural would request permission before calling", "A live call and any retry/escalation would be tracked"],
    options: [],
    approval: "This keyless demo does not place family calls."
  };
  return {
    title: "Intent captured",
    summary: "Kural starts with what you want done, not which app you need to open. This request needs live AI or a more specific instruction to plan further.",
    steps: ["Your request was captured", "Choose a sample mission above or configure Gemini for live interpretation"],
    options: [],
    approval: "No external action was taken."
  };
}

function renderDemoMission(mission) {
  const el = $("demoMission");
  if (!el || !mission) return;
  const options = mission.options.length
    ? '<div class="demoOptions"><h4>Illustrative options</h4>' + mission.options.map((o) => '<div class="demoOption">' + demoEscape(o) + '</div>').join("") + '</div>'
    : "";
  const actions = mission.options.length
    ? '<div class="demoActions"><button id="demoApprove" class="primary" type="button">Simulate approval</button><button id="demoCancel" class="outline" type="button">Cancel mission</button></div>'
    : '<div class="demoActions"><button id="demoDismiss" class="outline" type="button">Close</button></div>';
  el.hidden = false;
  el.innerHTML = '<div class="demoMissionTop"><span class="demoPill">KEYLESS DEMO · SIMULATED</span><span class="demoState">' + demoEscape(mission.state || "Ready for review") + '</span></div>' +
    '<h2>' + demoEscape(mission.title) + '</h2><p class="demoSummary">' + demoEscape(mission.summary) + '</p>' +
    '<ol class="demoSteps">' + mission.steps.map((step) => '<li>' + demoEscape(step) + '</li>').join("") + '</ol>' +
    options +
    '<p class="demoDisclosure">' + demoEscape(mission.disclosure || "Illustrative data only. No live provider was contacted and no booking, order, payment or phone call was made.") + '</p>' +
    actions;

  $("demoApprove")?.addEventListener("click", () => {
    mission.state = "Demo approval recorded";
    mission.summary = "Your approval was captured in the simulation. No booking, order, payment or call was made.";
    mission.steps = mission.steps.concat(["Demo approval captured; no external action executed"]);
    mission.options = [];
    mission.disclosure = "Simulation only. No external action was executed.";
    renderDemoMission(mission);
    log("kural", "Your demo approval was recorded. No real booking, order, payment or call was made.");
    status("Demo approval recorded · no external action taken.");
  });
  $("demoCancel")?.addEventListener("click", () => {
    mission.state = "Cancelled in demo";
    mission.summary = "The simulated mission was cancelled. Nothing was booked, ordered, paid for or called.";
    mission.options = [];
    renderDemoMission(mission);
    status("Demo mission cancelled.");
  });
  $("demoDismiss")?.addEventListener("click", () => { el.hidden = true; });
}

function runDemoIntent(text) {
  const request = String(text || "").trim();
  if (!request) return;
  log("user", request);
  const mission = buildDemoMission(request);
  mission.request = request;
  mission.state = "Ready for review";
  mission.disclosure = "Keyless simulation with illustrative sample data. No real provider was searched or contacted, and no booking, order, payment or phone call was made.";
  demoMissionState = mission;
  renderDemoMission(mission);
  log("kural", mission.summary + " " + mission.approval);
  status("Keyless demo mission ready · simulated only.");
  $("demoMission").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function stopDemoVoice() {
  const active = demoRecognition;
  demoRecognition = null;
  if (active) { try { active.stop(); } catch {} }
  if (state === "LISTENING") setState("OFF");
}

function startDemoVoice() {
  const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Speech) {
    status("Keyless demo is ready. This browser does not provide speech recognition; type a request below.");
    $("demoInput")?.focus();
    return;
  }
  if (demoRecognition) { stopDemoVoice(); return; }
  const recognition = new Speech();
  let received = false;
  recognition.lang = locale();
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;
  recognition.onresult = (event) => {
    const transcript = event.results?.[0]?.[0]?.transcript || "";
    if (!transcript.trim()) return;
    received = true;
    demoRecognition = null;
    state = "OFF";
    try { recognition.stop(); } catch {}
    runDemoIntent(transcript);
  };
  recognition.onerror = (event) => {
    if (demoRecognition !== recognition) return;
    demoRecognition = null;
    setState("OFF");
    status(event.error === "not-allowed"
      ? "Microphone permission was denied. Type a request below or allow microphone access."
      : "Voice capture is unavailable. Type a request below to continue.");
  };
  recognition.onend = () => {
    if (demoRecognition !== recognition) return;
    demoRecognition = null;
    setState("OFF");
    if (!received) status("No speech captured. Tap the waveform to try again or type a request below.");
  };
  try {
    demoRecognition = recognition;
    state = "LISTENING";
    status("Listening · browser speech recognition · keyless demo");
    recognition.start();
  } catch {
    demoRecognition = null;
    setState("OFF");
    status("Could not start voice capture. Type a request below to continue.");
  }
}

async function submitIntent(text) {
  const request = String(text || "").trim();
  if (!request) return;
  if (!hasLiveCredentials()) { runDemoIntent(request); return; }
  log("user", request);
  if (pending) {
    const decision = interpretYesNo(request);
    if (decision !== "UNCLEAR") { answer(decision === "YES"); return; }
  }
  if (state === "OFF") await connect();
  const wait = () => new Promise((resolve) => {
    const timer = setInterval(() => {
      if (state === "LISTENING") { clearInterval(timer); resolve(); }
    }, 100);
    setTimeout(() => { clearInterval(timer); resolve(); }, 8000);
  });
  await wait();
  if (state === "LISTENING" && ws) send({ realtimeInput: { text: request } });
  else status("Live voice did not connect. Configure a Gemini key in Settings or use the keyless sample missions.");
}

async function connect(greeting) {
  if (state !== "OFF" || muted) return;
  const key = geminiKey();
  if (!key && !config.server_key) { startDemoVoice(); return; }
  setState("CONNECTING");
  let liveUrl = `${LIVE_URL}?key=${encodeURIComponent(key || "")}`, liveModel = store.get("model", config.live_model);
  if (!key) {
    // No key of their own: Kural's server mints a one-use, 30-minute Live token; its key never reaches this browser.
    try {
      const t = await api("v1/live-token", {});
      liveUrl = `${LIVE_URL}Constrained?access_token=${encodeURIComponent(t.token)}`; liveModel = t.model || liveModel;
    } catch (e) { setState("OFF"); status(/429/.test(e.message) ? "This demo is busy right now. Try again in a while, or use your own Gemini key." : "Could not start Kural: " + e.message); return; }
  }
  await recallMemory();
  try { if (!micCtx) await startMic(); ensureOut(); await outCtx.resume(); }
  catch (e) { setState("OFF"); status("Microphone permission is needed. Allow it and tap the wave."); return; }
  // Each session only touches itself: a late "closed" from a previous session (e.g. after switching
  // scenarios) must not wipe out the new one.
  const sock = new WebSocket(liveUrl);
  ws = sock;
  sock.onopen = () => { const setup = setupMessage(liveModel); sock.send(JSON.stringify(setup)); modelLog("→", setup); };
  sock.onmessage = async (ev) => {
    if (ws !== sock) return;
    const text = typeof ev.data === "string" ? ev.data : await ev.data.text();
    let msg; try { msg = JSON.parse(text); } catch { return; }
    if (msg.toolCall || msg.setupComplete || msg.goAway) modelLog("←", msg);
    handle(msg, greeting); greeting = null;
  };
  sock.onclose = (ev) => {
    if (ws !== sock) return;
    const wasConnecting = state === "CONNECTING";
    ws = null; setState("OFF"); clearPlayback();
    if (wasConnecting || (ev.code !== 1000 && ev.reason)) {
      const why = ev.reason || `connection closed (${ev.code})`;
      status(/key|API_KEY|permission|401|403/i.test(why) ? "Gemini rejected the key: " + why : "Voice disconnected: " + why + ". Tap the wave to retry.");
      log("kural", "Voice disconnected: " + why);
    }
  };
}
function disconnect() { if (ws) ws.close(1000, "done"); ws = null; setState("OFF"); clearPlayback(); }

async function handle(msg, greeting) {
  if (msg.setupComplete) {
    setState("LISTENING"); touch();
    if (greeting) update(greeting, "Do not call any tool.");
    if (pending) update(`The page is waiting for the user's yes or no to: "${pending.request}"`, "Ask them this now, in one short sentence. Do not call any tool.");
    return;
  }
  const c = msg.serverContent;
  if (c) {
    (c.modelTurn?.parts || []).forEach((p) => { if (p.inlineData?.data) play(p.inlineData.data); });
    if (c.inputTranscription?.text) {
      touch(); userText += c.inputTranscription.text;
      if (pending) {
        const a = interpretYesNo(userText);
        if (a !== "UNCLEAR") { const t = userText; userText = ""; log("user", t); answer(a === "YES"); }
        else if (userText.trim()) heardDuringConfirm = true;
      }
    }
    if (c.outputTranscription?.text) { touch(); kuralText += c.outputTranscription.text; }
    if (c.interrupted) clearPlayback();
    if (c.turnComplete) {
      if (pending && heardDuringConfirm) {
        heardDuringConfirm = false;
        update("The user's reply was not a clear yes or no, so nothing was done yet",
          talkLang() === "en-IN" ? "Ask again in one short English sentence: they can say yes to go ahead or no to cancel. Do not call any tool."
            : "Ask again in one short sentence: they can say 'சரி' to go ahead or 'வேண்டாம்' to cancel. Do not call any tool.");
      }
      if (userText.trim()) {
        lastUserTurn = { text: userText.trim(), at: Date.now() };
        lockLanguage(userText);
        if (realSpeech(userText)) scenarioEvent("user_spoke", "You: “" + userText.trim().slice(0, 90) + "”");
        modelLog("←", { heard_user_say: userText.trim() });
      }
      if (kuralText.trim()) modelLog("←", { kural_said: kuralText.trim() });
      rememberTurn("user", userText); rememberTurn("kural", kuralText);
      log("user", userText); log("kural", kuralText); userText = ""; kuralText = "";
    }
  }
  if (msg.toolCall?.functionCalls) await onToolCall(msg.toolCall.functionCalls);
  if (msg.goAway) disconnect();
}

function respond(results) { send({ toolResponse: { functionResponses: results } }); }

// ---------- tools ----------
function validate(call) {
  const t = TOOLS[call.name];
  if (!t) return `unknown tool ${call.name}`;
  const args = call.args || {};
  for (const r of t.required) if (typeof args[r] !== "string" || !args[r].trim()) return `missing ${r}`;
  const allowed = new Set([...t.required, ...(t.optional || [])]);
  for (const k of Object.keys(args)) if (!allowed.has(k)) return `unexpected argument ${k}`;
  if (args.relationship && !RELATIONSHIPS[args.relationship.toLowerCase()]) return "unknown relationship";
  if (args.recipient && !people()[args.recipient.toLowerCase()]) return `nobody saved as ${args.recipient}; offer to add them with save_contact`;
  return null;
}

function talkLang() { return convLang || (scenario && scenario.lang) || locale(); }
function confirmationText(name, a) {
  if (talkLang() === "en-IN") {
    const rel = (r) => (r || "").toLowerCase().replace("_", " ");
    switch (name) {
      case "request_help": return `Shall I find a ${a.category || "helper"} near home and call them? (${a.problem})`;
      case "call_contact": { const p = people()[a.recipient.toLowerCase()]; return `Shall I call your ${rel(a.recipient)} ${p ? p.name : ""} now? (${a.purpose})`; }
      case "set_home_address": return `Your home address: ${a.address}. Shall I save it?`;
      case "save_contact": { const ph = a.phone ? normalizePhone(a.phone) : null; return `Your ${rel(a.relationship)}: ${a.name}${ph ? ", number " + spoken(ph) : ""}. Shall I save that?`; }
      case "remove_contact": return `Remove your ${rel(a.relationship)}?`;
      case "set_setting": return "Shall I mute the microphone?";
    }
    return "Shall I go ahead?";
  }
  switch (name) {
    case "request_help": { const c = CATEGORIES.includes((a.category || "").toLowerCase()) ? a.category.toLowerCase() : "other";
      return `வீட்டுக்கு பக்கத்துல ஒரு ${CATEGORY_TA[c]}-ஐ தேடி call பண்ணட்டுமா? (${a.problem})`; }
    case "call_contact": { const p = people()[a.recipient.toLowerCase()];
      return `உங்க ${RELATIONSHIPS[a.recipient.toLowerCase()]} ${p.name}-க்கு Kural call பண்ணட்டுமா? (${a.purpose})`; }
    case "set_home_address": return `உங்க வீட்டு முகவரி: ${a.address}. சேமிக்கட்டுமா?`;
    case "save_contact": { const ph = a.phone ? normalizePhone(a.phone) : null;
      return `உங்க ${RELATIONSHIPS[a.relationship.toLowerCase()]}: ${a.name}${ph ? ", நம்பர் " + spoken(ph) : ""}. சேமிக்கட்டுமா?`; }
    case "remove_contact": return `உங்க ${RELATIONSHIPS[a.relationship.toLowerCase()]}-ஐ நீக்கட்டுமா?`;
    case "set_setting": return "Mic-ஐ mute பண்ணட்டுமா?";
  }
  return "இதை செய்யட்டுமா?";
}

// Checks that must pass before asking the user anything (returns a message to say, or null).
function precheck(name, a) {
  if (name === "request_help" && (a.where || "home").toLowerCase() !== "here" && !homeAddress()) return "முதல்ல உங்க வீட்டு முகவரியை சொல்லுங்க: “என் வீடு …, area, city”.";
  if (name === "save_contact" && a.phone && !normalizePhone(a.phone)) return "நம்பர் சரியா கேட்கல. ஒவ்வொரு எண்ணா மறுபடி சொல்லுங்க.";
  if (name === "set_home_address" && a.address.trim().length < 5) return "முகவரி சரியா கேட்கல. Area, ஊர் சொல்லுங்க.";
  if (name === "set_setting" && (a.setting || "").toLowerCase() !== "mute") return "Only mute can be changed by voice here.";
  return null;
}

async function onToolCall(calls) {
  if (userText.trim()) {
    lastUserTurn = { text: userText.trim(), at: Date.now() };
    lockLanguage(userText);
    if (realSpeech(userText)) scenarioEvent("user_spoke", "You: “" + userText.trim().slice(0, 90) + "”");
  }
  touch(); log("user", userText); userText = "";
  if (pending) { respond(calls.map((c) => ({ id: c.id, name: c.name, response: { error: "busy: waiting for the user's yes or no" } }))); return; }
  const results = [];
  for (const call of calls) {
    const a = call.args || {};
    const bad = validate(call);
    if (bad) { results.push({ id: call.id, name: call.name, response: { error: "rejected by the page: " + bad } }); continue; }
    const problem = precheck(call.name, a);
    if (problem) { results.push({ id: call.id, name: call.name, response: { error: problem } }); continue; }
    if (TOOLS[call.name].sensitive && !(call.name === "set_setting" && a.value.toLowerCase() === "off")) {
      if (pending) { results.push({ id: call.id, name: call.name, response: { error: "one thing at a time: ask again after the user answers" } }); continue; }
      // The user may already have said yes to Kural's own question just before this ("yes, please call her").
      const prior = lastUserTurn;
      if (Date.now() - prior.at < 25000 && prior.text.split(/\s+/).length <= 5 && interpretYesNo(prior.text) === "YES") {
        lastUserTurn = { text: "", at: 0 };
        scenarioEvent("confirmed:" + call.name, "You said: “" + prior.text + "”");
        results.push({ id: call.id, name: call.name, response: await run(call.name, a) });
        continue;
      }
      // Otherwise answer Gemini now ("waiting"), then let the user's own voice decide.
      const q = confirmationText(call.name, a);
      results.push({ id: call.id, name: call.name, response: { status: "waiting_for_user_confirmation", say_to_user: q,
        instruction: "Ask the user this question now. Do not call any tool. The page will report the result." } });
      pending = { call, request: q }; heardDuringConfirm = false; showConfirm(q);
      continue;
    }
    results.push({ id: call.id, name: call.name, response: await run(call.name, a) });
  }
  if (results.length) respond(results);
}

async function answer(yes) {
  if (!pending) return;
  const { call } = pending; pending = null; hideConfirm();
  if (!yes) { update(`${call.name}: the user said no; nothing was done`); return; }
  scenarioEvent("confirmed:" + call.name, "You said yes");
  const r = await run(call.name, call.args || {});
  update(`${call.name}: ${r.result || r.error}`);
}

async function run(name, a) {
  try {
    switch (name) {
      case "save_contact": { const p = people(); p[a.relationship.toLowerCase()] = { name: a.name.trim(), phone: a.phone ? normalizePhone(a.phone) : (p[a.relationship.toLowerCase()]?.phone || null) };
        store.set("people", p); renderPeople(); scenarioEvent("contact:" + a.relationship.toLowerCase()); return { result: `${a.name} saved as ${a.relationship}` }; }
      case "remove_contact": { const p = people(); delete p[a.relationship.toLowerCase()]; store.set("people", p); renderPeople(); return { result: "removed" }; }
      case "list_contacts": { const e = Object.entries(people());
        return { result: e.length ? e.map(([id, p]) => `${id}: ${p.name}${p.phone ? " (…" + p.phone.slice(-2) + ")" : ""}`).join("; ") : "nobody saved yet" }; }
      case "set_home_address": store.set("home", a.address.trim()); renderPeople(); return { result: "home address saved" };
      case "navigate": openLink(`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(a.destination)}`, `Directions: ${a.destination}`);
        return { result: "opened directions in a new tab" };
      case "open_app": { const app = a.app.toLowerCase();
        const url = { youtube: "https://www.youtube.com", maps: "https://maps.google.com", whatsapp: "https://web.whatsapp.com", gmail: "https://mail.google.com" }[app]
          || `https://www.google.com/search?q=${encodeURIComponent(a.app)}`;
        openLink(url, a.app); return { result: `opened ${a.app}` }; }
      case "create_reminder": return remind(a.time, a.text);
      case "set_setting": setMuted(a.value.toLowerCase() === "on"); return { result: a.value.toLowerCase() === "on" ? "muted; the mic turns off now" : "unmuted" };
      case "request_help": {
        const category = CATEGORIES.includes(a.category.toLowerCase()) ? a.category.toLowerCase() : "other";
        // Where: the saved home (e.g. the mother's) or this device's live location. Kural's server turns it into an
        // area for price research and nearby shops.
        const here = (a.where || "").toLowerCase() === "here" || !homeAddress();
        const geo = here ? await liveLocation() : null;
        const location = geo ? { ...geo, address: homeAddress() || undefined } : { address: homeAddress(), source: "home" };
        if (!location.address && location.lat == null) return { error: "no location: allow location in the browser, or say the home address first" };
        const ceiling = parseInt(String(a.ceiling_inr || "").replace(/\D/g, ""), 10);
        const s = await api("v1/missions/help", { problem: a.problem, category, location, locale: convLang || locale(), session_id: sessionId,
          simulate: !realCalls(), ceiling_inr: Number.isFinite(ceiling) ? ceiling : undefined, allow: a.allow || undefined });
        track(s, `${category === "pharmacy" ? "Pharmacy order" : CATEGORY_TA[category] + " தேடல்"}`, "help");
        return { result: `Kural's server is now finding ${category === "pharmacy" ? "pharmacies" : category + "s"} near ${geo ? "the live location" : "home"}, checking prices and reviews, and will negotiate. Tell the user that in one sentence, then wait for the [Kural update]. Do not invent prices or shops.` };
      }
      case "call_contact": { const id = a.recipient.toLowerCase(); const p = people()[id];
        const checkIn = (a.check_in || "").toLowerCase().startsWith("y");
        if (realCalls() && !normalizePhone(p.phone || "")) return { error: `To really call ${p.name}, save their phone number first (say it, or add it under People).` };
        if (checkIn && scenario && !realCalls() && geminiKey()) liveCheckInCall(id, p, a);   // a live Gemini conversation (not awaited)
        else await serverCall(id, p, a, checkIn);
        return { result: `Kural is now phoning ${p.name} by itself. The user is NOT on this call. Tell the user only that you are calling ${p.name} now and will tell them what she says; then wait for the [Kural update]. Do not describe the call.` }; }
      case "choose_provider": {
        if (!mission || mission.status !== "choosing") return { error: "nothing to choose right now" };
        const s = await api(`v1/missions/${encodeURIComponent(mission.mission_id)}/choice`, { choice: a.choice });
        applyMission(s); return { result: "picked; calling them now" };
      }
    }
  } catch (e) { return { error: String(e.message || e) }; }
  return { error: "not available in the web version" };
}

function openLink(url, label) {
  const w = window.open(url, "_blank", "noopener");
  if (!w) { const el = document.createElement("div"); el.className = "msg kural"; el.innerHTML = `<a href="${url}" target="_blank" rel="noopener">${label} ↗</a>`; $("log").appendChild(el); }
}

function remind(time, text) {
  let ms = null; const t = time.trim().toLowerCase();
  const m1 = t.match(/^in\s+(\d+)\s*(minutes?|mins?|hours?|hrs?)$/);
  const m2 = t.match(/^(\d{1,2}):(\d{2})$/);
  if (m1) ms = +m1[1] * (m1[2].startsWith("h") ? 3600000 : 60000);
  else if (m2) { const d = new Date(); d.setHours(+m2[1], +m2[2], 0, 0); if (d <= new Date()) d.setDate(d.getDate() + 1); ms = d - new Date(); }
  if (ms == null) return { error: "say a time like 'in 10 minutes' or '18:30'" };
  scenarioEvent("tool:create_reminder", `Reminder: ${time}: ${text}`);
  if ("Notification" in window && Notification.permission === "default") Notification.requestPermission();
  setTimeout(() => {
    if ("Notification" in window && Notification.permission === "granted") new Notification("Kural", { body: text });
    log("kural", "⏰ " + text); if (state === "LISTENING") update(`Reminder time: ${text}`);
  }, ms);
  return { result: `reminder set for ${time}` };
}

// ---------- missions (backend) ----------
async function api(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  if (!r.ok) throw new Error(`server ${r.status}: ${(await r.text()).slice(0, 160)}`);
  return r.json();
}
let missionKind = "call";
function track(s, title, kind) { missionTitle = title; missionKind = kind || "call"; lastSpoken = null; applyMission(s); clearInterval(missionTimer); missionTimer = setInterval(poll, 3000); }
// The device's live location (browser permission), or null. Coordinates go in the request body, never a URL.
function liveLocation() {
  if (!navigator.geolocation) return Promise.resolve(null);
  return new Promise((resolve) => navigator.geolocation.getCurrentPosition(
    (p) => resolve({ lat: p.coords.latitude, lng: p.coords.longitude, accuracy_m: Math.round(p.coords.accuracy), captured_at: new Date(p.timestamp).toISOString(), source: "browser" }),
    () => resolve(null), { enableHighAccuracy: true, timeout: 8000, maximumAge: 60000 }));
}
async function poll() {
  if (!mission) return;
  try { applyMission(await api(`v1/missions/${encodeURIComponent(mission.mission_id)}`)); } catch {}
}
function applyMission(s) {
  mission = s; renderMission();
  const finished = s.status === "done" || s.status === "failed";
  callLines = s.transcript || [];
  scenarioEvent((missionKind === "help" ? "help:" : "mission:") + s.status, finished ? s.result_summary : (s.steps || []).slice(-1)[0]?.text);
  renderPipeline();
  if (finished) clearInterval(missionTimer);
  // Only the outcome (or a shortlist to choose from) goes to the model. In-between steps are shown on screen only,
  // so the model never improvises a call it hasn't been told about.
  const say = s.status === "choosing" ? s.spoken_update : finished ? (s.result_summary || s.spoken_update) : null;
  if (say && say !== lastSpoken) {
    lastSpoken = say; log("kural", say);
    if (s.status === "choosing") update(say, "Read these options to the user slowly and ask which one to call, or whether Kural should choose. When they answer, call choose_provider.");
    else update(`Result of the call: ${say}`);
  }
}
const STATE_TA = { preparing: "விலை, review பாக்கறேன்…", searching: "தேடறேன்…", calling: "Call பண்றேன்…", messaging: "WhatsApp அனுப்பறேன்…", waiting: "பதிலுக்கு காத்திருக்கேன்…", choosing: "எதை கூப்பிடட்டும்?", done: "முடிஞ்சது ✓", failed: "முடியல" };
function renderMission() {
  const el = $("missionCard");
  if (!mission) { el.hidden = true; return; }
  el.hidden = false; el.className = "card" + (mission.status === "done" ? " done" : "");
  const esc = (t) => String(t).replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
  let html = `<h3>${esc(missionTitle)}</h3><div class="state">${esc(STATE_TA[mission.status] || mission.status)}</div>`;
  if (mission.status === "choosing" && mission.options?.length) {
    html += mission.options.map((o) => `<div class="option">${o.index}. ${esc(o.name)}${o.distance_m != null ? " · " + (o.distance_m < 1000 ? o.distance_m + " m" : (o.distance_m / 1000).toFixed(1) + " km") : ""}${o.rating ? " · " + o.rating + "★" : ""}</div>`).join("");
    html += `<div class="say">🎤 சொல்லுங்க: “ஒன்னு”, “ரெண்டு”, “மூணு”, அல்லது “நீங்களே”</div><div class="row"><button class="link" id="tapChoose">Tap instead</button></div>`;
  } else {
    html += `<ul>${(mission.steps || []).slice(-5).map((s) => `<li>${esc(s.text)}</li>`).join("")}</ul>`;
    if (mission.result_summary) html += `<div class="summary">${esc(mission.result_summary)}</div>`;
    if (mission.status === "done" || mission.status === "failed") html += `<div class="row"><button class="link" id="closeMission">சரி</button></div>`;
  }
  el.innerHTML = html;
  $("closeMission")?.addEventListener("click", () => { mission = null; renderMission(); });
  $("tapChoose")?.addEventListener("click", () => {
    $("tapChoose").parentElement.innerHTML = mission.options.map((o) => `<button class="primary" data-pick="${o.index}">${o.index}. ${esc(o.name)}</button>`).join("") +
      `<button class="outline" data-pick="auto">நீங்களே தேர்ந்தெடுங்க</button>`;
    el.querySelectorAll("[data-pick]").forEach((b) => b.addEventListener("click", async () => {
      try { applyMission(await api(`v1/missions/${encodeURIComponent(mission.mission_id)}/choice`, { choice: b.dataset.pick })); } catch (e) { log("kural", String(e)); }
    }));
  });
}

// ---------- confirmation card (voice first) ----------
function showConfirm(q) {
  const el = $("confirmCard"); el.hidden = false;
  el.innerHTML = `<div class="q">${q.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]))}</div>
    <div class="say">${talkLang() === "en-IN" ? "🎤 Say “yes” or “no”" : "🎤 சொல்லுங்க: “சரி” அல்லது “வேண்டாம்”"}</div><div class="row"><button class="link" id="tapConfirm">Tap instead</button></div>`;
  $("tapConfirm").addEventListener("click", () => {
    $("tapConfirm").parentElement.innerHTML = `<button class="primary" id="yesBtn">சரி</button><button class="outline" id="noBtn">Cancel</button>`;
    $("yesBtn").onclick = () => answer(true); $("noBtn").onclick = () => answer(false);
  });
  status(talkLang() === "en-IN" ? "Say “yes” or “no”" : "சொல்லுங்க: “சரி” அல்லது “வேண்டாம்”");
}
function hideConfirm() { $("confirmCard").hidden = true; setState(state); }

// ---------- mute / status / UI ----------
function status(t) { $("status").textContent = t; }
function setState(s) {
  state = s;
  if (muted) status("Mute ஆகியிருக்கு. Mic ஆஃப்.");
  else if (pending) status(talkLang() === "en-IN" ? "Say “yes” or “no”" : "சொல்லுங்க: “சரி” அல்லது “வேண்டாம்”");
  else status({ OFF: "பேச அலையை தொடுங்க · Tap the wave to talk", CONNECTING: "இணைக்கிறேன்…", LISTENING: "கேட்கிறேன்… பேசுங்க" }[s]);
  $("muteBtn").textContent = muted ? "🎤 Mic ஆன் பண்ணு" : "🔇 Mute";
  $("muteBtn").className = muted ? "primary" : "outline";
}
function setMuted(m) {
  muted = m; store.set("muted", m);
  if (m) { stopDemoVoice(); setTimeout(() => { disconnect(); stopMic(); setState("OFF"); }, ws ? 2500 : 0); }
  else connect("Kural was just unmuted. Say in one short, warm sentence that you are listening.");
  setState(state);
}
function renderPeople() {
  const e = Object.entries(people());
  $("peopleList").innerHTML = e.length ? e.map(([id, p]) => `<li>${RELATIONSHIPS[id] || id}: ${p.name}${p.phone ? " · …" + p.phone.slice(-2) : ""}</li>`).join("") : "<li>Nobody yet. Say “My son is …, number …”.</li>";
  $("homeLine").textContent = "Home: " + (homeAddress() || "not set. Say “என் வீடு …, area, city”.");
}

// ---------- waveform ----------
const wave = $("wave"), g = wave.getContext("2d");
const BARS = 56, hist = new Float32Array(BARS), owner = new Array(BARS).fill(0);
let lastShift = 0;
function level(an) {
  if (!an) return 0;
  const d = new Float32Array(an.fftSize); an.getFloatTimeDomainData(d);
  let s = 0; for (const v of d) s += v * v; return Math.min(1, Math.sqrt(s / d.length) * 6);
}
function draw(t) {
  const dpr = window.devicePixelRatio || 1;
  if (wave.width !== wave.clientWidth * dpr) { wave.width = wave.clientWidth * dpr; wave.height = wave.clientHeight * dpr; }
  if (t - lastShift > 35) {
    lastShift = t;
    const u = muted ? 0 : level(micAnalyser), k = level(outAnalyser);
    hist.copyWithin(0, 1); owner.copyWithin(0, 1);
    hist[BARS - 1] = hist[BARS - 2] * 0.35 + Math.max(u, k) * 0.65;
    owner[BARS - 1] = k > 0.03 && k >= u ? 2 : u > 0.06 ? 1 : 0;
  }
  const W = wave.width, H = wave.height, slot = W / BARS, bw = slot * 0.55, listening = state !== "OFF" && !muted;
  g.clearRect(0, 0, W, H);
  for (let i = 0; i < BARS; i++) {
    const idle = listening ? 0.04 + 0.025 * Math.sin(t / 450 + i * 0.35) : 0.012;
    const edge = Math.max(0.25, Math.sin(Math.PI * (i + 0.5) / BARS));
    const h = Math.max(4 * dpr, Math.max(hist[i], idle) * edge * H * 0.95);
    g.fillStyle = !listening ? "#B9B1A5" : owner[i] === 2 ? "#B8462E" : owner[i] === 1 ? "#2F6B3A" : "rgba(47,107,58,.45)";
    const x = i * slot + (slot - bw) / 2, y = H / 2 - h / 2, r = bw / 2;
    g.beginPath(); g.roundRect ? g.roundRect(x, y, bw, h, r) : g.rect(x, y, bw, h); g.fill();
  }
  requestAnimationFrame(draw);
}
requestAnimationFrame(draw);

// ---------- wiring ----------
function showKeyScreen(msg) {
  $("keyScreen").hidden = false;
  $("keyError").hidden = !msg;
  if (msg) $("keyError").textContent = msg;
}
function closeKeyScreen() { $("keyScreen").hidden = true; }

$("openKeySettings").addEventListener("click", () => showKeyScreen());
$("continueDemo").addEventListener("click", () => {
  closeKeyScreen();
  updateDemoModeNotice();
  status("Keyless demo ready. Type a request or tap the waveform to speak.");
  $("demoInput")?.focus();
});
$("startBtn").addEventListener("click", async () => {
  const key = $("keyInput").value.trim() || geminiKey();
  if (!key && !config.server_key) { showKeyScreen("Add a Gemini key for live voice, or continue without a key."); return; }
  if (key) { sessionStorage.setItem("kural.key", key); if ($("rememberKey").checked) localStorage.setItem("kural.key", key); }
  $("keyInput").value = "";
  closeKeyScreen();
  muted = false; store.set("muted", false);
  updateDemoModeNotice();
  await connect();
});
$("scenarioSelect").addEventListener("change", (e) => startScenario(e.target.value));
wave.addEventListener("click", () => {
  if (muted) setMuted(false);
  else if (demoRecognition) stopDemoVoice();
  else if (state === "OFF") connect();
  else disconnect();
});
$("demoSpeak")?.addEventListener("click", () => connect());
$("muteBtn").addEventListener("click", () => setMuted(!muted));
document.querySelectorAll("[data-panel]").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".panel").forEach((p) => p.hidden = p.id !== b.dataset.panel || !p.hidden);
}));
document.querySelectorAll(".panel .close").forEach((b) => b.addEventListener("click", () => b.closest(".panel").hidden = true));
$("typeForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("typeInput").value.trim();
  if (!text) return;
  $("typeInput").value = "";
  await submitIntent(text);
});
$("demoForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("demoInput").value.trim();
  if (!text) return;
  $("demoInput").value = "";
  await submitIntent(text);
});
document.querySelectorAll("[data-demo-intent]").forEach((button) => {
  button.addEventListener("click", () => runDemoIntent(button.dataset.demoIntent));
});
$("langSelect").value = locale();
$("langSelect").addEventListener("change", (e) => store.set("locale", e.target.value));
$("modelInput").addEventListener("change", (e) => store.set("model", e.target.value.trim() || config.live_model));
$("forgetKey").addEventListener("click", () => {
  sessionStorage.removeItem("kural.key");
  localStorage.removeItem("kural.key");
  disconnect();
  closeKeyScreen();
  updateDemoModeNotice();
  status("Gemini key forgotten. Kural remains available in keyless demo mode.");
});

// Close the session after a quiet while; a tap on the wave reopens it.
idleTimer = setInterval(() => { if (state === "LISTENING" && !pending && !kuralSpeaking() && Date.now() - lastActivity > IDLE_MS) disconnect(); }, 5000);

(async () => {
  try { config = { ...config, ...(await api("v1/web-config")) }; } catch {}
  $("simBanner").hidden = !config.simulated_calls;
  // Opened through the public share link: calls are always simulated, so the "Real calls" switch is hidden.
  if (config.public) { const rc = $("realCalls"); if (rc) { rc.checked = false; rc.closest("label").hidden = true; } }
  $("modelInput").value = store.get("model", config.live_model);
  $("serverInfo").textContent = location.origin + (config.simulated_calls ? " · simulated calls" : " · real calls (Exotel)");
  renderPeople(); setState("OFF");
  // The home screen is always usable without credentials. Only live voice needs Gemini.
  if (geminiKey()) {
    $("keyInput").placeholder = "Saved key will be used (or paste a new one)";
    $("rememberKey").checked = true;
  }
  if (config.server_key) {
    $("keyLabel").textContent = "Your Gemini API key (optional)";
    $("keyInput").placeholder = "Leave empty to use the server one-use token";
  }
  updateDemoModeNotice();
  if (!hasLiveCredentials()) status("No-key demo ready. Type a request, choose a sample mission, or tap the waveform for browser voice capture.");
})();

// The demo's sample prescription (fictional doctor and patient), shared with one click.
$("rxSample")?.addEventListener("click", async () => {
  const r = await fetch("samples/sample-prescription.pdf");
  readPrescription(new File([await r.blob()], "sample-prescription.pdf", { type: "application/pdf" }));
});
$("rxFile")?.addEventListener("change", (e) => { const f = e.target.files?.[0]; if (f) readPrescription(f); e.target.value = ""; });
