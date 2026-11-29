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
const CATEGORIES = ["electrician", "plumber", "mechanic", "other"];
const CATEGORY_TA = { electrician: "எலக்ட்ரீஷியன்", plumber: "பிளம்பர்", mechanic: "மெக்கானிக்", other: "உதவிக்கு ஆள்" };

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
  request_help: { doc: "Get a tradesperson to the user's home: Kural's server finds the nearest ones, reads out a shortlist, phones the chosen one and reports what they said. The page asks the user to confirm.",
    params: { problem: S("The problem in the user's own words."), category: S("electrician, plumber, mechanic, or other.") }, required: ["problem", "category"], sensitive: true },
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
    who: "You are <b>Arun</b>, working in <b>Dubai</b>. Your mother lives alone in <b>Chennai</b>. Ask Kural to check on her.",
    tryIt: ["“Kural, I'm in Dubai. Can you check on my amma in Chennai? Her name is Lakshmi.”",
            "“Ask if she took her medicines and whether she needs anything.”",
            "“Remind me to call her every evening at 7.”"],
    lang: "en-IN",
    greeting: "The user picked the scenario: an NRI son abroad wants Kural to take care of his mother back home. Greet him in one short sentence in English and ask how you can help with his mother.",
    narration: {
      start: "Scenario one. Arun works in Dubai. His mother lives alone in Chennai. Watch Kural take care of her. First, Arun tells Kural what he needs.",
      user_spoke: "Kural has understood the request. Next, it needs to know who his mother is.",
      "contact:mother": "Kural saved his mother's name. Before calling anyone, Kural always asks Arun for permission.",
      "confirmed:call_contact": "Arun said yes. Kural now phones his mother by itself, in Tamil. Arun is not on that call. In this demo the call is simulated.",
      "mission:done": "The call is over. Kural now tells Arun what his mother said, in his own language.",
      "tool:create_reminder": "Kural set a daily reminder for Arun to call his mother. That is the whole flow.",
    },
    instructions: `SCENARIO (demo): the user is an NRI son living abroad; his mother lives alone in India. Speak to him in English (or the language he uses).
When he asks you to check on his mother: if "mother" is not in the people list, ask her name and save her with save_contact(relationship=mother, name=...) (no phone number is needed in this demo).
Then call call_contact(recipient=mother, purpose=<what he wants you to ask her>, check_in=yes) straight away. Do NOT ask "shall I call her?" yourself: the page asks him.
Kural's server then phones her by itself, in Tamil. When the [Kural update] with her answer arrives, tell him clearly in English, including anything she needs.
Then offer to remind him to call her every day (create_reminder).`,
    steps: [
      { label: "Hear the son's request", detail: "He asks Kural to look after his mother", done: ["user_spoke"] },
      { label: "Know who Amma is", detail: "Her name is saved by voice", done: ["contact:mother"] },
      { label: "Son approves the call", detail: "Kural asks before calling anyone", done: ["confirmed:call_contact"] },
      { label: "Kural calls Amma (in Tamil)", detail: "Wellbeing check: health, medicines, needs", done: ["mission:done"], active: ["mission:calling"] },
      { label: "Report back to the son", detail: "What she said and what she needs", done: ["mission:done"] },
      { label: "Daily check-in", detail: "A reminder to call her every day", done: ["tool:create_reminder"] },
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
  const line = scenario.narration && scenario.narration[name];
  if (line) narrate(line);
}
function renderPipeline() {
  const box = $("pipeline");
  if (!scenario || !scenario.steps.length) { box.hidden = true; return; }
  box.hidden = false;
  $("pipelineTitle").textContent = "Pipeline · " + scenario.title;
  let activeGiven = false;
  $("pipelineSteps").innerHTML = scenario.steps.map((st, i) => {
    const done = st.done.some((e) => seen.has(e));
    let cls = done ? "done" : "";
    if (!done && !activeGiven && (i === 0 || (st.active || []).some((e) => seen.has(e)) || scenario.steps.slice(0, i).every((p) => p.done.some((e) => seen.has(e))))) { cls = "active"; activeGiven = true; }
    const esc = (t) => String(t).replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
    const note = st.done.map((e) => notes[e]).find(Boolean) || (st.active || []).map((e) => notes[e]).find(Boolean);
    const isCallStep = (st.active || []).includes("mission:calling");
    const live = isCallStep && callLines.length && cls !== ""
      ? `<div class="callLines">${callLines.slice(-6).map((l) => `<div><b>${l.speaker === "kural" ? "Kural" : esc(people().mother?.name || "Amma")}:</b> ${esc(l.text)}</div>`).join("")}</div>` : "";
    if (cls === "active") $("nowLine").textContent = st.label + ": " + st.detail;
    return `<li class="${cls}"><span class="dot">${done ? "✓" : ""}</span><div><div class="label">${i + 1}. ${st.label}</div><div class="detail">${st.detail}</div>${note ? `<div class="note">${esc(note)}</div>` : ""}${live}</div></li>`;
  }).join("");
  if (scenario.steps.every((st) => st.done.some((e) => seen.has(e)))) $("nowLine").textContent = "All steps done ✓";
}
function showBrief() {
  const b = $("scenarioBrief");
  if (!scenario) { b.hidden = true; return; }
  b.hidden = false;
  $("briefWho").innerHTML = scenario.who;
  $("briefTry").innerHTML = scenario.tryIt.map((t) => `<li>${t}</li>`).join("");
}
// ---------- narrator: a separate English male voice explaining each step ----------
let narrating = false; const narrationQueue = [];
function pickNarratorVoice() {
  const vs = speechSynthesis.getVoices().filter((v) => /^en/i.test(v.lang));
  const male = ["Daniel", "Alex", "Fred", "Google UK English Male", "Microsoft Guy", "Microsoft David", "Arthur", "Aaron", "Rishi", "Tom", "Oliver", "Male"];
  return male.map((n) => vs.find((v) => v.name.includes(n))).find(Boolean) || vs[0] || null;
}
let heldAudio = [];   // Kural's audio that arrived while the narrator was talking
function narrate(text) {
  if (!$("narratorToggle").checked || !("speechSynthesis" in window)) return Promise.resolve();
  return new Promise((done) => { narrationQueue.push({ text, done }); pumpNarration(); });
}
function pumpNarration() {
  if (narrating || !narrationQueue.length) return;
  if (kuralSpeaking()) { setTimeout(pumpNarration, 400); return; }   // never talk over Kural
  const item = narrationQueue.shift();
  const u = new SpeechSynthesisUtterance(item.text);
  const v = pickNarratorVoice(); if (v) { u.voice = v; u.lang = v.lang; } else u.lang = "en-GB";
  u.rate = 1.0; u.pitch = 0.85;
  u.onend = u.onerror = () => {
    narrating = false; item.done();
    const h = heldAudio; heldAudio = []; h.forEach(play);    // now let Kural speak
    setTimeout(pumpNarration, 250);
  };
  narrating = true; speechSynthesis.speak(u);
}

async function startScenario(id) {
  scenario = SCENARIOS[id] || null; seen.clear();
  Object.keys(notes).forEach((k) => delete notes[k]); callLines = []; convLang = null; lastUserTurn = { text: "", at: 0 };
  if ("speechSynthesis" in window) { speechSynthesis.cancel(); narrationQueue.length = 0; narrating = false; }
  if (scenario && scenario.narration && scenario.narration.start) {
    await Promise.race([narrate(scenario.narration.start), new Promise((r) => setTimeout(r, 15000))]);
  }
  showBrief(); renderPipeline();
  if (!scenario) return;
  if (id === "nri_son" && people().mother) scenarioEvent("contact:mother");
  disconnect();                                   // fresh session with this scenario's instructions
  muted = false; store.set("muted", false);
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
  return `You are Kural, a warm voice helper for an elderly person in India, running in a web browser.
${langRule} Use one or two short, simple sentences. Speak slowly and kindly.
CALLS: you cannot connect, transfer or conference people, and you never "put someone on the line". When Kural phones someone, Kural's server calls them by itself; the user is NOT on that call and cannot talk to them through you. Say only that you are calling them and will report back, then wait quietly for the [Kural update] with the result. Never describe a call you have not been told about.
You act ONLY by calling tools: ${Object.keys(TOOLS).join(", ")}. Never produce code or URLs.
People the user has set up (use the id as "recipient", never a phone number):
${ppl}
"my son"/"en paiyan"/"magan" -> son; "ponnu"/"மகள்" -> daughter; "amma" -> mother; "appa" -> father; anna/thambi -> brother; akka/thangachi -> sister.
Home address: ${homeAddress() || "not set (ask for it if they need help at home)"}.
GETTING HELP: home problems -> request_help right away: "pipe odanjiduchu", "தண்ணி வரல" -> plumber; "current illa", "fan work aagala" -> electrician; vehicle trouble at home -> mechanic. Put their own words in "problem".
A family member in trouble elsewhere ("en paiyanukku call pannu, puncture") -> call_contact(recipient=son, purpose=...).
After a sensitive tool, the page asks the user yes/no itself: do NOT ask "shall I?" yourself; when told the page is waiting, ask the question it gives you.
You will get "[Kural update]" messages with progress: pass each on in one short sentence. When one lists shops and asks which, read them out (number, name, distance) and then call choose_provider with the user's answer ("rendu"/"second" -> 2, a name -> that name, "neengale paathukonga"/"you choose" -> auto).
Never say someone was called, is coming or was messaged unless a [Kural update] says so. If you did not understand, ask again.
Setting up by voice: "My son is Bharani, number 98765 43210" -> save_contact; read the name and number back first. "என் வீடு …" -> set_home_address. "Mute" -> set_setting(mute, on).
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
    generationConfig: { responseModalities: ["AUDIO"] },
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
    if (narrating) return;                     // the narrator is not the user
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
  if (narrating) { heldAudio.push(b64); return; }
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

async function connect(greeting) {
  if (state !== "OFF" || muted) return;
  const key = geminiKey();
  if (!key) { showKeyScreen(); return; }
  setState("CONNECTING");
  try { if (!micCtx) await startMic(); ensureOut(); await outCtx.resume(); }
  catch (e) { setState("OFF"); status("Microphone permission is needed. Allow it and tap the wave."); return; }
  // Each session only touches itself: a late "closed" from a previous session (e.g. after switching
  // scenarios) must not wipe out the new one.
  const sock = new WebSocket(`${LIVE_URL}?key=${encodeURIComponent(key)}`);
  ws = sock;
  sock.onopen = () => { const setup = setupMessage(store.get("model", config.live_model)); sock.send(JSON.stringify(setup)); modelLog("→", setup); };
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
        scenarioEvent("user_spoke", "You: “" + userText.trim().slice(0, 90) + "”");
        modelLog("←", { heard_user_say: userText.trim() });
      }
      if (kuralText.trim()) modelLog("←", { kural_said: kuralText.trim() });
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
  if (name === "request_help" && !homeAddress()) return "முதல்ல உங்க வீட்டு முகவரியை சொல்லுங்க: “என் வீடு …, area, city”.";
  if (name === "save_contact" && a.phone && !normalizePhone(a.phone)) return "நம்பர் சரியா கேட்கல. ஒவ்வொரு எண்ணா மறுபடி சொல்லுங்க.";
  if (name === "set_home_address" && a.address.trim().length < 5) return "முகவரி சரியா கேட்கல. Area, ஊர் சொல்லுங்க.";
  if (name === "set_setting" && (a.setting || "").toLowerCase() !== "mute") return "Only mute can be changed by voice here.";
  return null;
}

async function onToolCall(calls) {
  if (userText.trim()) {
    lastUserTurn = { text: userText.trim(), at: Date.now() };
    lockLanguage(userText);
    scenarioEvent("user_spoke", "You: “" + userText.trim().slice(0, 90) + "”");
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
      if (Date.now() - prior.at < 25000 && prior.text.split(/\s+/).length <= 8 && interpretYesNo(prior.text) === "YES") {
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
        const s = await api("/v1/missions/help", { problem: a.problem, category, location: { address: homeAddress() }, locale: convLang || locale(), session_id: sessionId, simulate: true });
        track(s, `${CATEGORY_TA[category]} தேடல்`); return { result: "searching for help near home; updates will follow" };
      }
      case "call_contact": { const id = a.recipient.toLowerCase(); const p = people()[id];
        // Calls from the studio are always simulated: no real phone rings, so a number is optional.
        const s = await api("/v1/missions/call-person", { relationship: id, name: p.name, phone: p.phone || "+910000000000",
          goal: a.purpose, locale: convLang || (scenario && scenario.lang) || locale(), call_locale: "ta-IN",
          session_id: sessionId, check_in: (a.check_in || "").toLowerCase().startsWith("y"), simulate: true });
        track(s, `Calling ${p.name}`);
        return { result: `Kural's server is now phoning ${p.name} by itself. The user is NOT on this call. Tell the user only that you are calling ${p.name} now and will tell them what she says; then wait for the [Kural update]. Do not describe the call.` }; }
      case "choose_provider": {
        if (!mission || mission.status !== "choosing") return { error: "nothing to choose right now" };
        const s = await api(`/v1/missions/${encodeURIComponent(mission.mission_id)}/choice`, { choice: a.choice });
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
function track(s, title) { missionTitle = title; lastSpoken = null; applyMission(s); clearInterval(missionTimer); missionTimer = setInterval(poll, 3000); }
async function poll() {
  if (!mission) return;
  try { applyMission(await api(`/v1/missions/${encodeURIComponent(mission.mission_id)}`)); } catch {}
}
function applyMission(s) {
  mission = s; renderMission();
  const finished = s.status === "done" || s.status === "failed";
  callLines = s.transcript || [];
  scenarioEvent("mission:" + s.status, finished ? s.result_summary : null);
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
const STATE_TA = { searching: "தேடறேன்…", calling: "Call பண்றேன்…", messaging: "WhatsApp அனுப்பறேன்…", waiting: "பதிலுக்கு காத்திருக்கேன்…", choosing: "எதை கூப்பிடட்டும்?", done: "முடிஞ்சது ✓", failed: "முடியல" };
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
      try { applyMission(await api(`/v1/missions/${encodeURIComponent(mission.mission_id)}/choice`, { choice: b.dataset.pick })); } catch (e) { log("kural", String(e)); }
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
  if (m) { setTimeout(() => { disconnect(); stopMic(); setState("OFF"); }, ws ? 2500 : 0); }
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
function showKeyScreen(msg) { $("keyScreen").hidden = false; if (msg) { $("keyError").textContent = msg; $("keyError").hidden = false; } }

$("startBtn").addEventListener("click", async () => {
  const key = $("keyInput").value.trim() || geminiKey();
  if (!key) { showKeyScreen("Paste your Gemini API key first."); return; }
  sessionStorage.setItem("kural.key", key);
  if ($("rememberKey").checked) localStorage.setItem("kural.key", key);
  $("keyInput").value = "";
  $("keyScreen").hidden = true;
  muted = false; store.set("muted", false);
  status("Pick a scenario above to begin");
  $("scenarioSelect").focus();
});
$("scenarioSelect").addEventListener("change", (e) => startScenario(e.target.value));
wave.addEventListener("click", () => { if (muted) setMuted(false); else if (state === "OFF") connect(); else disconnect(); });
$("muteBtn").addEventListener("click", () => setMuted(!muted));
document.querySelectorAll("[data-panel]").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".panel").forEach((p) => p.hidden = p.id !== b.dataset.panel || !p.hidden);
}));
document.querySelectorAll(".panel .close").forEach((b) => b.addEventListener("click", () => b.closest(".panel").hidden = true));
$("typeForm").addEventListener("submit", async (e) => {
  e.preventDefault(); const t = $("typeInput").value.trim(); if (!t) return; $("typeInput").value = "";
  log("user", t);
  if (pending) { const a = interpretYesNo(t); if (a !== "UNCLEAR") { answer(a === "YES"); return; } }
  if (state === "OFF") { await connect(); }
  const wait = () => new Promise((r) => { const i = setInterval(() => { if (state === "LISTENING") { clearInterval(i); r(); } }, 100); setTimeout(() => { clearInterval(i); r(); }, 8000); });
  await wait(); send({ realtimeInput: { text: t } });
});
$("langSelect").value = locale();
$("langSelect").addEventListener("change", (e) => store.set("locale", e.target.value));
$("modelInput").addEventListener("change", (e) => store.set("model", e.target.value.trim() || config.live_model));
$("forgetKey").addEventListener("click", () => { sessionStorage.removeItem("kural.key"); localStorage.removeItem("kural.key"); disconnect(); showKeyScreen("Key forgotten."); });

// Close the session after a quiet while; a tap on the wave reopens it.
idleTimer = setInterval(() => { if (state === "LISTENING" && !pending && !kuralSpeaking() && Date.now() - lastActivity > IDLE_MS) disconnect(); }, 5000);

(async () => {
  try { config = { ...config, ...(await api("/v1/web-config")) }; } catch {}
  $("simBanner").hidden = !config.simulated_calls;
  $("modelInput").value = store.get("model", config.live_model);
  $("serverInfo").textContent = location.origin + (config.simulated_calls ? " · simulated calls" : " · real calls (Exotel)");
  renderPeople(); setState("OFF");
  // Browsers only allow the mic and sound after a tap, so Kural always starts from this button.
  if (geminiKey()) { $("keyInput").placeholder = "Saved key will be used (or paste a new one)"; $("rememberKey").checked = true; }
})();
