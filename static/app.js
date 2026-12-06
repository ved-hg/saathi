/* Saathi front end. Talks only to our own backend (POST /ask); the AI key never reaches the phone. */
(() => {
"use strict";

// If the page is hosted somewhere else than the backend, put the backend's https address here.
const API_BASE = "";
const TIMEOUT_MS = 20000;

const $ = s => document.querySelector(s);
const S = {
  mode: "scene", lang: "auto", cond: "B", lastLang: "en",
  stream: null, busy: false, listening: false, question: "", pendingQ: null,
  lastDetail: "", lastSpeak: "", lastAnswer: "", log: [], checks: 5, lv: 0,
  alertAt: {}, errTimes: [], pendingErrors: "", lastImg: null, lastImgAt: 0
};

/* ---------- saved settings ---------- */
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }
};
(() => {
  const saved = store.get("saathi", {});
  S.lang = saved.lang || "auto"; S.cond = saved.cond || "B"; S.lastLang = saved.lastLang || "en";
  S.checks = [1, 3, 5].includes(saved.checks) ? saved.checks : 5;
  S.lv = [1, 2, 3].includes(saved.lv) ? saved.lv : 0;   // 0 = not chosen yet: ask on first open
  $("#phone").value = saved.phone || ""; $("#pid").value = saved.pid || ""; $("#task").value = saved.task || "";
  S.log = store.get("saathi_log", []);
})();
function persist() {
  store.set("saathi", { lang: S.lang, cond: S.cond, lastLang: S.lastLang, checks: S.checks, lv: S.lv, phone: $("#phone").value, pid: $("#pid").value, task: $("#task").value });
}

/* ---------- camera ---------- */
async function startCamera() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { $("#stage").classList.add("nocam"); return; }
  try {
    S.stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 } }, audio: false });
    const v = $("#cam"); v.srcObject = S.stream; await v.play().catch(() => {});
    $("#stage").classList.remove("nocam");
    keepAwake();
    S.torch = false;
    try { const c = S.stream.getVideoTracks()[0].getCapabilities(); S.torchOk = !!(c && c.torch); } catch (e) { S.torchOk = false; }
  } catch (e) { S.stream = null; $("#stage").classList.add("nocam"); }
}
// Keep the screen on while Saathi is open: a screen that dims or locks in the middle of the guide stops the camera.
// The browser drops the lock whenever the page is hidden, so it is asked for again when Saathi comes back.
/* ---------- email the caretaker (Levels 2 and 3) ----------
   Five situations, sent automatically to the caretaker set on the server (CARETAKER_EMAIL; the phone cannot choose
   who gets it): 1) still not sure after 3 tries, 2) an expired medicine or food, 3) the help strip / "call my helper",
   4) "email my caretaker", 5) three errors within 5 minutes. At most one email per situation every 10 minutes (the
   server also limits it), and Saathi always says when it has emailed. Level 1 sends nothing. */
const ALERT_GAP = 10 * 60 * 1000;
const EMAILED = ["I've emailed your caretaker.", "मैंने आपके सहायक को ईमेल कर दिया है।"];
const EMAIL_INTENT = /((e-?mail|mail|send|message|bhej|भेज|ईमेल|मेल).*(care ?taker|helper|family|son|daughter|beta|beti|सहायक|देखभाल|बेटा|बेटी))|((care ?taker|helper|सहायक).*(ko )?(e-?mail|mail|bhej|भेज|ईमेल))/i;
async function alertCaretaker(kind, said, photo, force) {
  if (S.lv < 2) return false;
  const now = Date.now();
  if (!force && now - (S.alertAt[kind] || 0) < ALERT_GAP) return false;
  const fd = new FormData();
  fd.append("kind", kind); fd.append("said", (said || "").slice(0, 600)); fd.append("level", String(S.lv));
  if (photo) fd.append("photo", photo, "photo.jpg");
  try {
    const r = await fetch(API_BASE + "/alert", { method: "POST", body: fd, keepalive: !photo });
    if (!r.ok) return false;
    S.alertAt[kind] = now;
    return true;
  } catch (e) { return false; }
}
// Say "I've emailed your caretaker" after the answer has been spoken (and only if nothing new has started).
function emailThenSay(sent, spoken) {
  Promise.all([sent, spoken]).then(([ok]) => { if (ok && !S.busy && !G.on && !S.listening) say(T(...EMAILED)); });
}
async function emailByVoice() {
  if (S.lv < 2) { tell("Emails to your caretaker are only for levels 2 and 3.", "सहायक को ईमेल सिर्फ़ लेवल 2 और 3 में जाता है।", "Email"); return; }
  const recent = S.lastImg && Date.now() - S.lastImgAt < ALERT_GAP;
  const photo = recent ? S.lastImg : await grabFrame();
  const ok = await alertCaretaker("asked", recent ? S.lastAnswer : "", photo, true);
  if (ok) tell(recent ? "I've emailed your caretaker the photo and what I read." : "I've emailed your caretaker a photo.",
               recent ? "मैंने आपके सहायक को फ़ोटो और जो पढ़ा, वह ईमेल कर दिया है।" : "मैंने आपके सहायक को एक फ़ोटो ईमेल कर दी है।", "Email");
  else tell("Sorry, I couldn't send the email just now. Let's try again in a moment.",
            "माफ़ कीजिए, अभी ईमेल नहीं जा पाया। एक पल बाद फिर से कोशिश करते हैं।", "Email");
}
// 5) Saathi keeps failing: 3 errors within 5 minutes. With no internet the email waits until it is back.
const ERR_WORDS = { offline: "no internet", timeout: "it took too long", ai_unavailable: "the AI was busy",
                    rate_limited: "too many questions at once", no_key: "the AI key is missing", bad_key: "the AI key was refused" };
function noteError(code, spoken) {
  const now = Date.now();
  S.errTimes = S.errTimes.filter(t => now - t < 5 * 60 * 1000).concat([now]);
  S.errCodes = (S.errCodes || []).concat([ERR_WORDS[code] || "an unexpected error"]).slice(-3);
  if (S.errTimes.length < 3 || S.lv < 2) return;
  const said = "Saathi failed 3 times in the last few minutes: " + S.errCodes.join(", ") + ".";
  S.errTimes = []; S.errCodes = [];
  if (code === "offline") { S.pendingErrors = said; return; }
  const sent = alertCaretaker("errors", said);
  Promise.all([sent, spoken]).then(([ok]) => {
    if (ok && !S.busy) say(T("I've let your caretaker know that Saathi is having trouble.", "मैंने आपके सहायक को बता दिया है कि साथी में दिक्कत आ रही है।"));
    else if (!ok) S.pendingErrors = said;
  });
}

// The phone's light (torch). Only where the browser allows it (Android Chrome does); elsewhere Saathi asks the person
// to move somewhere brighter instead. Never on while Saathi is hidden.
async function setTorch(on) {
  if (!S.torchOk || !cameraAlive()) return false;
  try {
    await S.stream.getVideoTracks()[0].applyConstraints({ advanced: [{ torch: !!on }] });
    S.torch = !!on; return true;
  } catch (e) { S.torchOk = false; S.torch = false; return false; }
}
const LIGHT = {
  on: ["It's dark, so I've turned on the phone's light.", "अँधेरा है, इसलिए मैंने फ़ोन की लाइट जला दी है।"],
  voiceOn: ["Light on.", "लाइट जला दी।"],
  voiceOff: ["Light off.", "लाइट बंद कर दी।"],
  none: ["This phone doesn't let me turn on the light. Please move to a brighter spot.",
         "यह फ़ोन मुझे लाइट जलाने नहीं देता। कृपया रोशनी वाली जगह पर चलिए।"],
};
// "light on" / "torch off" / "batti jalao" / "लाइट बंद करो": short commands only, so a question about a light bill is not one.
function lightIntent(q) {
  const t = (q || "").toLowerCase().trim();
  if (!t || t.split(/\s+/).length > 6 || !/(light|torch|flash|batti|बत्ती|लाइट|टॉर्च|फ्लैश)/.test(t)) return "";
  if (/(\boff\b|band|bujha|बंद|बुझा)/.test(t)) return "off";
  if (/(\bon\b|jala|chalu|chaalu|जला|चालू)/.test(t)) return "on";
  return "";
}
async function lightByVoice(on) {
  if (!on) { await setTorch(false); S.torchUserOff = true; tell(...LIGHT.voiceOff, "Light"); return; }
  S.torchUserOff = false;
  if (await setTorch(true)) tell(...LIGHT.voiceOn, "Light"); else tell(...LIGHT.none, "Light");
}
// Before a tap-to-read photo: if the picture is too dark and the light can be switched on, switch it on first.
async function lightIfDark() {
  const v = $("#cam");
  if (!S.torchOk || S.torch || S.torchUserOff || !cameraAlive() || !v.videoWidth) return;
  const { FW, FH } = SaathiGuide;
  if (!SaathiGuide.isDark(grey(v, 0, 0, v.videoWidth, v.videoHeight, FW, FH, "f"))) return;
  if (!(await setTorch(true))) return;
  if (!S.lightSaid) { S.lightSaid = true; say(T(...LIGHT.on)); }
  await sleep(700);                       // let the camera adjust to the light before the photo
}

let wakeLock = null;
async function keepAwake() {
  if (wakeLock || !("wakeLock" in navigator) || document.visibilityState !== "visible") return;
  try {
    wakeLock = await navigator.wakeLock.request("screen");
    wakeLock.addEventListener("release", () => { wakeLock = null; });
  } catch (e) { wakeLock = null; }
}
function cameraAlive() { return S.stream && S.stream.getVideoTracks().some(t => t.readyState === "live"); }
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible" && G.on) guideStop(false);
  if (document.visibilityState !== "visible" && S.torch) setTorch(false);
  if (document.visibilityState === "visible" && !cameraAlive()) startCamera();
  if (document.visibilityState === "visible") keepAwake();
});
document.addEventListener("pointerdown", keepAwake, { passive: true });   // some browsers only grant it after a touch
startCamera();

function toJpeg(src, w, h) {
  return new Promise(resolve => {
    const max = 1280, r = Math.min(1, max / Math.max(w, h));
    const c = document.createElement("canvas"); c.width = Math.round(w * r); c.height = Math.round(h * r);
    c.getContext("2d").drawImage(src, 0, 0, c.width, c.height);
    c.toBlob(b => resolve(b), "image/jpeg", 0.85);
  });
}
function grabFrame() {
  const v = $("#cam");
  if (!cameraAlive() || !v.videoWidth) return Promise.resolve(null);
  return toJpeg(v, v.videoWidth, v.videoHeight);
}
function fileToBlob(f) {
  return new Promise(resolve => {
    const img = new Image();
    img.onload = async () => { const b = await toJpeg(img, img.naturalWidth, img.naturalHeight); URL.revokeObjectURL(img.src); resolve(b); };
    img.onerror = () => resolve(null);
    img.src = URL.createObjectURL(f);
  });
}

/* ---------- beeps + vibration (Web Audio) ---------- */
let ac = null;
function audio() {
  if (!ac) { const AC = window.AudioContext || window.webkitAudioContext; if (AC) ac = new AC(); }
  if (ac && ac.state === "suspended") ac.resume();
  return ac;
}
function tone(freq, start, dur) {
  const a = audio(); if (!a) return;
  const o = a.createOscillator(), g = a.createGain();
  o.type = "sine"; o.frequency.value = freq;
  const t = a.currentTime + start;
  g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.4, t + 0.015); g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
  o.connect(g).connect(a.destination); o.start(t); o.stop(t + dur + 0.02);
}
const vibrate = p => SaathiGuide.pattern(p);   // Android vibration, or single taps on iPhone (iOS 18+)
// Returns how long the sound lasts (ms) so speech starts after it.
function cue(kind) {
  try {
    if (kind === "high") { tone(784, 0, 0.3); return 380; }                        // 1 beep: sure
    if (kind === "mid") { tone(587, 0, 0.13); tone(587, 0.22, 0.13); return 480; } // 2 beeps: probably
    if (kind === "low") { tone(330, 0, 0.6); return 680; }                     // 1 low long tone: not sure
    if (kind === "shutter") { tone(1200, 0, 0.05); SaathiGuide.buzz("tap"); return 60; }                   // photo taken
  } catch (e) {}
  return 0;
}

/* ---------- speech out (speechSynthesis) ---------- */
const isHindi = t => /[ऀ-ॿ]/.test(t || "");
let voices = [];
function loadVoices() { try { voices = speechSynthesis.getVoices() || []; } catch (e) { voices = []; } }
if ("speechSynthesis" in window) { loadVoices(); speechSynthesis.addEventListener && speechSynthesis.addEventListener("voiceschanged", loadVoices); }
// A calm, natural voice: the phone's best-sounding voice for the language (natural / neural / enhanced / Google
// voices first), never a robotic or novelty one. Spoken a touch lower and slower than the default, so it is smooth and
// easy to listen to rather than high and chirpy.
const VOICE = { rate: 0.92, pitch: 0.95 };
const NOVELTY = /(espeak|compact|albert|bad news|bahh|bells|boing|bubbles|cellos|good news|jester|organ|superstar|trinoids|whisper|wobble|zarvox|fred|junior|ralph|grandma|grandpa|rocko|shelley|eddy|flo|reed|sandy)/i;
const NICE = /(natural|neural|enhanced|premium|wavenet|studio)/i;
const voiceCache = {};
function pickVoice(lang) {
  if (voiceCache[lang] && voices.includes(voiceCache[lang])) return voiceCache[lang];
  const norm = v => (v.lang || "").replace("_", "-").toLowerCase();
  const want = lang.toLowerCase(), base = want.slice(0, 2);
  const score = v => {
    const l = norm(v); let sc = 0;
    if (l === want) sc += 6; else if (l.startsWith(base + "-in")) sc += 5; else if (l.startsWith(base)) sc += 2; else return -99;
    if (NICE.test(v.name)) sc += 3;
    if (/google/i.test(v.name)) sc += 2;
    if (NOVELTY.test(v.name)) sc -= 10;
    return sc;
  };
  let best = null, bestSc = -1;
  for (const v of voices) { const sc = score(v); if (sc > bestSc) { best = v; bestSc = sc; } }
  if (best) voiceCache[lang] = best;
  return best;
}
let utter = null; // keep a reference so Chrome doesn't garbage-collect it mid-sentence
function say(text) {
  if (!text) return;
  S.lastSpeak = text;
  if (!("speechSynthesis" in window)) return;
  const wasBusy = speechSynthesis.speaking || speechSynthesis.pending;
  speechSynthesis.cancel();
  const go = () => {
    utter = new SpeechSynthesisUtterance(text);
    utter.lang = isHindi(text) ? "hi-IN" : "en-IN";
    const v = pickVoice(utter.lang); if (v) utter.voice = v;
    utter.rate = VOICE.rate; utter.pitch = VOICE.pitch;
    speechSynthesis.speak(utter);
  };
  wasBusy ? setTimeout(go, 80) : go();
}
function stopSpeech() { try { speechSynthesis.cancel(); } catch (e) {} }
// Like say(), but resolves when the sentence has been spoken (with a time limit: some phones never fire onend).
function sayP(text, rate) {
  return new Promise(resolve => {
    if (!text) return resolve();
    S.lastSpeak = text;
    if (!("speechSynthesis" in window)) return resolve();
    let done = false; const fin = () => { if (!done) { done = true; resolve(); } };
    try { speechSynthesis.cancel(); } catch (e) {}
    setTimeout(() => {
      try {
        utter = new SpeechSynthesisUtterance(text);
        utter.lang = isHindi(text) ? "hi-IN" : "en-IN";
        const v = pickVoice(utter.lang); if (v) utter.voice = v;
        utter.rate = VOICE.rate * (rate || 1); utter.pitch = VOICE.pitch;
        utter.onend = fin; utter.onerror = fin;
        speechSynthesis.speak(utter);
      } catch (e) { fin(); }
    }, 70);
    setTimeout(fin, 1200 + text.length * 80);
  });
}
// iOS / some Android builds only allow speech + audio after a first touch: unlock both on the first tap.
let unlocked = false;
document.addEventListener("pointerdown", () => {
  if (unlocked) return; unlocked = true; audio();
  try { const u = new SpeechSynthesisUtterance(" "); u.volume = 0; speechSynthesis.speak(u); } catch (e) {}
}, { capture: true });

/* ---------- display ---------- */
function show(text, state, conf, interim, hazard) {
  const a = $("#answer"); a.textContent = text; a.lang = isHindi(text) ? "hi" : "en";
  $("#state").textContent = state || "";
  const card = $("#card"); card.classList.toggle("low", conf === "low"); card.classList.toggle("hz", !!hazard);
  $("#pip").innerHTML = conf === "high" ? "<i></i>" : (conf === "low" || conf === "mid") ? "<i></i><i></i>" : "";
  if (!interim) $("#detail").classList.remove("show");
}
const T = (en, hi) => (S.lang === "hi" || (S.lang === "auto" && S.lastLang === "hi")) ? hi : en;
function tell(en, hi, state) { const t = T(en, hi); show(t, state); say(t); }

/* ---------- ask the backend ---------- */
async function callBackend(blob, question, extra) {
  const fd = new FormData();
  fd.append("photo", blob, "photo.jpg");
  fd.append("question", question || "");
  fd.append("mode", S.mode);
  fd.append("version", S.cond);
  fd.append("lang", S.lang);
  fd.append("last_lang", S.lastLang);
  if (S.cond === "B") fd.append("checks", String(S.checks));
  for (const k of ["views", "searched", "focus"]) if (extra && extra[k] !== undefined) fd.append(k, String(extra[k]));
  if (extra && extra.retry && S.chain) fd.append("prior", JSON.stringify(S.chain.prior));
  // Only a plain photo may get "which one should I read?": not after they chose, nor in the Guide (it knows the target).
  if (extra) fd.append("noask", "1");
  const ctl = new AbortController(); const timer = setTimeout(() => ctl.abort(), TIMEOUT_MS);
  try {
    const r = await fetch(API_BASE + "/ask", { method: "POST", body: fd, signal: ctl.signal });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { const e = new Error(j.message || "HTTP " + r.status); e.code = j.error || "http"; throw e; }
    return { res: j, modelMs: r.headers.get("X-Model-Ms") || "", model: r.headers.get("X-Model") || "" };
  } catch (e) {
    if (e.name === "AbortError") { e.code = "timeout"; }
    else if (!e.code) { e.code = "offline"; }
    throw e;
  } finally { clearTimeout(timer); }
}
// Something went wrong: say sorry, keep it calm, and offer to try again together.
const ERR = {
  rate_limited: ["Sorry, I've had a lot of questions just now. Let's wait a few seconds, then tap again.", "माफ़ कीजिए, अभी बहुत सवाल आ गए। कुछ सेकंड रुककर फिर से टैप कीजिए।"],
  timeout: ["Sorry, that took too long. Let's try again, just tap the screen.", "माफ़ कीजिए, बहुत देर हो गई। चलिए फिर से कोशिश करते हैं, बस स्क्रीन पर टैप कीजिए।"],
  offline: ["Sorry, I can't reach the internet right now. Please check it, and then we'll try again.", "माफ़ कीजिए, अभी इंटरनेट नहीं मिल रहा। कृपया उसे देख लीजिए, फिर दोबारा कोशिश करेंगे।"],
  no_key: ["Saathi is not set up yet. The AI key is missing on the server.", "साथी अभी तैयार नहीं है। सर्वर पर AI key नहीं है।"],
  bad_key: ["Saathi's AI key was not accepted. Please ask your helper to check it.", "साथी की AI key काम नहीं कर रही। अपने सहायक से जाँच करवाइए।"],
  ai_unavailable: ["Sorry, I'm a little busy right now. Let's try again in a moment.", "माफ़ कीजिए, मैं अभी थोड़ा व्यस्त हूँ। एक पल बाद फिर से कोशिश करते हैं।"],
  _: ["Sorry, something went wrong. Let's try that again, just tap the screen.", "माफ़ कीजिए, कुछ गड़बड़ हो गई। चलिए फिर से कोशिश करते हैं, बस स्क्रीन पर टैप कीजिए।"]
};

async function ask(question, blob, extra) {
  if (S.busy) return;
  S.busy = true; stopSpeech(); cue("shutter");
  if (!(extra && extra.retry)) S.chain = null;      // a new question starts a new set of tries
  if (!blob) await lightIfDark();
  const img = blob || await grabFrame();
  if (!img) { S.busy = false; S.pendingQ = question || null; $("#file").click(); return; }
  const q = (question || "").trim();
  const url = URL.createObjectURL(img); $("#still").src = url; $("#stage").classList.add("frozen", "working");
  const checking = S.cond === "B" && S.mode !== "scene" && S.checks > 1;
  show(isHindi(q) ? (checking ? "ध्यान से जाँच रहा हूँ…" : "देख रहा हूँ…") : checking ? T("Checking carefully…", "ध्यान से जाँच रहा हूँ…") : T("Looking…", "देख रहा हूँ…"),
       q ? "You asked: " + q : "Photo taken", null, true);
  const t0 = performance.now();
  const row = Object.assign({ q, mode: S.mode, guided: "", guide_ms: "", scouts: "", views: "" }, extra && extra.log);
  try {
    const { res, modelMs, model } = await callBackend(img, q, extra);
    const ms = Math.round(performance.now() - t0);
    if (res.lang === "hi" || res.lang === "en") { S.lastLang = res.lang; persist(); }
    const b = S.cond === "B";
    const level = b ? (["sure", "probably", "unsure"].includes(res.level) ? res.level : res.confidence === "high" ? "sure" : "unsure") : null;
    const conf = level === "sure" ? "high" : level === "probably" ? "mid" : level ? "low" : null;
    S.lastDetail = res.detail || ""; S.lastAnswer = res.speak || "";
    if (b && !extra && Array.isArray(res.ask_which) && res.ask_which.length > 1) {
      // Several things in the photo and no way to tell which one they mean: ask politely, listen, and read that one
      // from the same photo (no need to aim again).
      show(res.speak, T("Which one?", "कौन सा?"), "low");
      logRow(Object.assign(row, { ms, modelMs, model, conf: "low", level: "ask", agree: res.agree || "", checks: res.checks || 1,
        answer: res.speak, detail: "", hazard: false, lang: res.lang || "", error: "" }));
      sayP(res.speak, 1).then(() => chooseItem(img));
      return;
    }
    const high = b && ["medicine", "food", "money"].includes(res.kind);
    const tries = S.chain ? S.chain.tries : 1;
    const parts = Array.isArray(res.recheck) ? res.recheck.filter(p => PART.en[p]) : [];
    if (high && parts.length && tries < 3 && cameraAlive()) {
      // Not sure: don't stop at "please try again". Guide them closer for just the unclear part and read again.
      const lang = res.lang === "hi" ? "hi" : "en";
      S.chain = S.chain || { tries: 1, prior: [], gkind: (extra && extra.gkind) || GKIND[res.kind] || "other" };
      S.chain.prior = S.chain.prior.concat([res.fields || {}]).slice(-2);
      S.chain.tries = tries + 1; S.chain.lastSpeak = res.speak || ""; S.chain.lang = lang;
      const words = parts.map(p => PART[lang][p]).join(lang === "hi" ? " और " : " and ");
      const line = (tries === 1 ? RETRY.first[lang] : RETRY.again[lang]).replace("{p}", words);
      show(line, T("Not sure – let's get closer", "पक्का नहीं – पास से देखते हैं"), "low");
      logRow(Object.assign(row, { ms, modelMs, model, conf: "low", level, agree: res.agree || "", checks: res.checks || 1,
        answer: res.speak, detail: "", hazard: !!res.hazard, lang: res.lang || "", error: "", retry: "closer for " + parts.join("+") }));
      const kind = S.chain.gkind, minSize = tries === 1 ? 0.45 : 0.6;
      setTimeout(() => sayP(line, 1).then(() => {
        if (S.chain && !G.on && !S.busy) guideStart("", { kind, parts, lang, minSize });
      }), cue("low"));
      return;
    }
    const finalUnsure = high && S.chain && level === "unsure";
    if (finalUnsure) res.speak = (res.speak || "") + " " + RETRY.helper[S.chain.lang || "en"];
    const photos = +res.photos || 1;
    S.chain = null;
    let label = !b ? "Answer" : level === "sure" ? T("Sure", "पक्का") : level === "probably" ? T("Probably – not fully sure", "शायद – पूरा पक्का नहीं")
      : T("Not sure – please try again", "पक्का नहीं – फिर से कोशिश कीजिए");
    const m = /^(\d+)\/(\d+)$/.exec(res.agree || "");
    if (b && photos > 1) label += T(` · checked in ${photos} photos`, ` · ${photos} फ़ोटो में जाँचा`);
    else if (b && m && +m[2] > 1) label += T(` · ${m[1]} of ${m[2]} checks agree`, ` · ${m[2]} में से ${m[1]} जाँच एक जैसी`);
    show(res.speak, label, conf, false, b && res.hazard);
    const wait = conf ? cue(conf) : 0;   // Version A: no beeps at all
    const spoken = new Promise(done => setTimeout(() => sayP(res.speak).then(done), wait));
    logRow(Object.assign(row, { ms, modelMs, model, conf: b ? conf : "n/a", level: level || "n/a", agree: res.agree || "", checks: res.checks || 1,
      answer: res.speak, detail: res.detail || "", hazard: !!res.hazard, lang: res.lang || "", error: "", photos }));
    S.lastImg = img; S.lastImgAt = Date.now();
    if (S.pendingErrors) { const p = S.pendingErrors; S.pendingErrors = ""; alertCaretaker("errors", p); }   // back online
    // Email the caretaker (Levels 2 and 3): 1) still not sure after 3 tries, 2) an expired medicine or food.
    if (finalUnsure) emailThenSay(alertCaretaker("unsure", res.speak, img), spoken);
    else if (b && res.hazard && ["medicine", "food"].includes(res.kind)) emailThenSay(alertCaretaker("expired", res.speak, img), spoken);
  } catch (e) {
    const ms = Math.round(performance.now() - t0);
    const [en, hi] = ERR[e.code] || ERR._;
    const t = T(en, hi); show(t, "Error");
    const spoken = sayP(t);
    logRow(Object.assign(row, { ms, modelMs: "", model: "", conf: "", answer: "", detail: "", hazard: "", lang: "", error: e.code + ": " + e.message }));
    noteError(e.code, spoken);
  } finally {
    S.busy = false; $("#stage").classList.remove("working");
    setTimeout(() => { if (!S.busy) $("#stage").classList.remove("frozen"); URL.revokeObjectURL(url); }, 6000);
  }
}

/* ---------- input: only two gestures, the same at every level ----------
   tap = take a photo, double tap = speak to Saathi. Nothing else to learn. (The strip at the very bottom is separate:
   press and hold it to call the helper.) Everything else is asked by voice: "find my medicine", "what's in front of
   me", "say that again", "change level", "light on". A slide or a two-finger touch does nothing. */
let sx = null, sy = null, moved = false, lastTap = 0, tapT = null;
const ptrs = new Set();
const tapEl = $("#tap");
tapEl.addEventListener("pointerdown", e => {
  ptrs.add(e.pointerId);
  if (ptrs.size >= 2) { sx = null; return; }
  sx = e.clientX; sy = e.clientY; moved = false;
});
tapEl.addEventListener("pointermove", e => {
  if (sx !== null && Math.hypot(e.clientX - sx, e.clientY - sy) > 30) moved = true;
});
tapEl.addEventListener("pointercancel", e => { ptrs.delete(e.pointerId); sx = null; });
tapEl.addEventListener("pointerup", e => {
  ptrs.delete(e.pointerId);
  if (sx === null) return;
  sx = null;
  if (!moved && !ptrs.size) tapped();
});
// Keyboard / screen reader activation (TalkBack, VoiceOver, Enter, Space) arrives as a click with detail 0.
tapEl.addEventListener("click", e => { if (e.detail === 0) takePhoto(null); });
function tapped() {
  if (S.listening) { stopListening(); return; }
  const now = performance.now();
  if (tapT && now - lastTap < 350) { clearTimeout(tapT); tapT = null; askByVoice(); return; }   // double tap
  lastTap = now;
  tapT = setTimeout(() => { tapT = null; takePhoto(null); }, 350);
}
function askByVoice() { if (S.busy) return; SaathiGuide.buzz("tap"); startListening(); }
function takePhoto(q) {
  if (G.on) { guideTap(); return; }
  if (S.busy || S.listening) return;
  if (!cameraAlive()) { S.pendingQ = q; $("#file").click(); return; }
  ask(q);
}

const MODES = ["scene", "read", "note"];
const MODE_NAME = { scene: ["What's ahead", "सामने क्या है"], read: ["Read text", "पढ़िए"], note: ["Money", "कौन सा नोट"] };
function setMode(m, announce) {
  S.mode = m;
  document.querySelectorAll("nav button").forEach(b => b.setAttribute("aria-pressed", b.dataset.mode === m ? "true" : "false"));
  if (announce) { const [en, hi] = MODE_NAME[m]; SaathiGuide.buzz("tap"); tell(en, hi, "Mode"); }
}
document.querySelectorAll("nav button").forEach(b => b.addEventListener("click", () => setMode(b.dataset.mode, true)));

/* ---------- Speak: Web Speech API ---------- */
let rec = null;
$("#mic").addEventListener("click", () => {
  if (S.listening) { stopListening(); return; }
  if (S.busy) return;
  startListening();
});
function startListening(msgEn, msgHi) {
  stopSpeech(); S.question = "";
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    if (G.on) return false;   // the guide shows buttons instead
    tell("Voice input does not work in this browser. Tap the screen to ask.", "इस ब्राउज़र में बोलकर पूछना काम नहीं करता। स्क्रीन पर टैप कीजिए।", "Voice off"); return false;
  }
  rec = new SR();
  // Auto: the Hindi recogniser also writes English words in English letters, so it handles both.
  rec.lang = S.lang === "en" ? "en-IN" : "hi-IN";
  rec.interimResults = true; rec.continuous = false; rec.maxAlternatives = 1;
  rec.onresult = ev => { let t = ""; for (const r of ev.results) t += r[0].transcript; S.question = t; show(t, "Listening", null, true); };
  rec.onerror = ev => {
    if (G.on && G.stage === "target") { S.listening = false; $("#mic").setAttribute("aria-pressed", "false"); return; }  // buttons stay on screen
    if (ev.error === "not-allowed" || ev.error === "service-not-allowed") { S.listening = false; $("#mic").setAttribute("aria-pressed", "false");
      tell("Microphone permission is off. Please allow the microphone for this site.", "माइक्रोफ़ोन की अनुमति बंद है। इस साइट के लिए माइक चालू कीजिए।", "Voice off"); }
  };
  rec.onend = () => finishListening();
  try {
    rec.start(); S.listening = true; $("#mic").setAttribute("aria-pressed", "true");
    cue("shutter"); show(T(msgEn || "Listening… please ask your question.", msgHi || "सुन रहा हूँ… अपना सवाल पूछिए।"), "Listening");
    return true;
  } catch (e) { S.listening = false; return false; }
}
function stopListening() { if (rec) try { rec.stop(); } catch (e) {} if (S.onceRec) try { S.onceRec.stop(); } catch (e) {} }
// Listen once and return what was said: { text, error }. Used for short answers (level, phone number).
// After "Which one should I read?": hear the answer and read that item from the same photo.
async function chooseItem(img) {
  if (S.busy || G.on || S.listening) return;
  const { text } = await listenOnce(7000);
  const t = (text || "").trim();
  if (!t) {
    tell("That's okay. Double tap and tell me which one whenever you're ready.",
         "कोई बात नहीं। जब तैयार हों, दो बार छूकर बताइए कौन सा।", "Ready");
    return;
  }
  ask(t, img, { chosen: 1 });
}
function listenOnce(timeoutMs) {
  return new Promise(resolve => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) return resolve({ text: "", error: "unsupported" });
    let text = "", err = "", done = false;
    const r = new SR();
    r.lang = (S.lang === "hi" || (S.lang === "auto" && S.lastLang === "hi")) ? "hi-IN" : "en-IN";
    r.interimResults = true; r.continuous = false; r.maxAlternatives = 1;
    r.onresult = ev => { text = ""; for (const x of ev.results) text += x[0].transcript; show(text, T("Listening", "सुन रहा हूँ"), null, true); };
    r.onerror = ev => { err = (ev && ev.error) || "error"; };
    const fin = () => { if (done) return; done = true; S.listening = false; S.onceRec = null; resolve({ text: text.trim(), error: err }); };
    r.onend = fin;
    S.onceRec = r;
    try { r.start(); S.listening = true; cue("shutter"); } catch (e) { err = "start"; fin(); }
    setTimeout(() => { try { r.stop(); } catch (e) {} setTimeout(fin, 800); }, timeoutMs || 8000);
  });
}
function finishListening() {
  if (!S.listening) return; S.listening = false; $("#mic").setAttribute("aria-pressed", "false");
  const q = S.question.trim();
  if (q && /(change (the |my )?level|level (one|two|three|1|2|3)\b|लेवल|स्तर बदल)/i.test(q)) {
    const lv = SaathiGuide.parseLevel(q); if (G.on) guideStop(false);
    lv ? applyLevel(lv, true) : showPicker(false); return;
  }
  if (q && /(call (my |the )?(helper|family|someone|help|assistant)|help me call|madad bulao|मदद बुलाओ|फ़ोन करो|फोन करो|call karo)/i.test(q)) {
    if (G.on) guideStop(false); callHelp(); return;
  }
  if (EMAIL_INTENT.test(q)) { emailByVoice(); return; }
  const lightCmd = lightIntent(q);
  if (lightCmd) { lightByVoice(lightCmd === "on"); return; }
  if (G.on) { guideHeard(q); return; }
  if (q && S.cond === "B" && GUIDE_INTENT.test(q)) { guideStart(q); return; }
  if (!q) { tell("I did not hear a question. Tap the screen to take a photo.", "सवाल सुनाई नहीं दिया। फ़ोटो लेने के लिए स्क्रीन पर टैप कीजिए।", "Ready"); return; }
  if (/^(more|tell me more|aur batao|aur bataiye|और बताओ|और बताइए|और बताइये)[.।]?$/i.test(q)) { more(); return; }
  if (/^(repeat|say (that |it )?again|again|what did you say|dobara|dobara bolo|phir se bolo|दोबारा|फिर से)/i.test(q)) {
    const t = S.lastAnswer || S.lastSpeak;
    if (t) say(t); else tell("Nothing to repeat yet. Tap the screen to take a photo.", "अभी दोहराने को कुछ नहीं है। फ़ोटो के लिए स्क्रीन छुइए।", "Repeat");
    return;
  }
  // Pick the mode from the question when it is obvious.
  if (/(read|padh|पढ़|पढ|expiry|dawai|dawa|दवा|दवाई|medicine|tablet|likha|लिखा)/i.test(q)) setMode("read");
  else if (/(note|rupee|rupay|rupaye|paise|paisa|पैस|नोट|रुपय|रुपए|money|currency)/i.test(q)) setMode("note");
  else if (/(front|ahead|saamne|samne|सामने|aage|आगे|raasta|rasta|रास्ता|around)/i.test(q)) setMode("scene");
  if (!cameraAlive()) {
    S.pendingQ = q;
    tell("Now tap the screen and take the photo.", "अब स्क्रीन पर टैप करके फ़ोटो लीजिए।", "Question saved");
    return;
  }
  ask(q);
}

/* ---------- More / Help ---------- */
function more() {
  if (!S.lastDetail) { tell("There is nothing more to add.", "इसके बारे में और जानकारी नहीं है।", "More"); return; }
  $("#detail").textContent = S.lastDetail; $("#detail").lang = isHindi(S.lastDetail) ? "hi" : "en"; $("#detail").classList.add("show");
  say(S.lastDetail);
}
$("#more").addEventListener("click", more);

let holdT = null, called = false;
const helpBtn = $("#help");
helpBtn.addEventListener("contextmenu", e => e.preventDefault());
helpBtn.addEventListener("pointerdown", () => {
  called = false; helpBtn.classList.add("holding");
  holdT = setTimeout(() => { called = true; helpBtn.classList.remove("holding"); callHelp(); }, 900);
});
["pointerup", "pointerleave", "pointercancel"].forEach(ev => helpBtn.addEventListener(ev, () => { clearTimeout(holdT); helpBtn.classList.remove("holding"); }));
helpBtn.addEventListener("click", e => {
  if (called) { called = false; return; }       // the long press already called
  if (e.detail === 0) { callHelp(); return; }     // screen reader double-tap / keyboard: call straight away
  tell("Press and hold Help to call your family member.", "परिवार वाले को फ़ोन करने के लिए Help को दबाकर रखिए।", "Help");
});
async function callHelp() {
  if (G.on) guideStop(false);
  alertCaretaker("help", S.lastAnswer ? "The last thing Saathi read for them: " + S.lastAnswer : "");   // 3) asked for help
  const n = $("#phone").value.replace(/[^\d+]/g, "");
  if (!n) { await setupHelper(); return; }
  SaathiGuide.buzz("there");
  show(T("Calling your helper ", "सहायक को फ़ोन कर रहे हैं ") + n, "Help");
  say(T("Calling your helper.", "आपके सहायक को फ़ोन कर रहे हैं।"));
  setTimeout(() => { window.location.href = "tel:" + n; }, 900);
}
// No number yet: ask for it by voice, read it back digit by digit, and save it.
async function setupHelper() {
  const ask = ["No helper number is saved yet. After the beep, please say the phone number.", "अभी कोई सहायक का नंबर नहीं है। बीप के बाद फ़ोन नंबर बोलिए।"];
  show(T(ask[0], ask[1]), "Help"); await sayP(T(ask[0], ask[1]));
  const { text } = await listenOnce(10000);
  const num = SaathiGuide.parsePhone(text);
  if (!num) { tell("I didn't get a phone number. Press and hold the bottom strip to try again.", "फ़ोन नंबर समझ नहीं आया। फिर से कोशिश करने के लिए नीचे की पट्टी दबाकर रखिए।", "Help"); return; }
  $("#phone").value = num; persist();
  const spaced = num.replace(/\d/g, d => d + " ").trim();
  SaathiGuide.buzz("tap");
  tell(`Saved ${spaced}. Press and hold the bottom strip again to call.`, `नंबर ${spaced} सेव हो गया। फ़ोन करने के लिए नीचे की पट्टी फिर से दबाकर रखिए।`, "Help");
}
// The strip at the very bottom: press and hold about a second to call the helper. No words on it; the phone ticks
// while it is held, so a blind user can feel the call coming and let go to cancel.
const strip = $("#helpStrip");
let stripT = null, stripTick = null, stripFired = false;
strip.addEventListener("contextmenu", e => e.preventDefault());
strip.addEventListener("pointerdown", e => {
  e.preventDefault(); e.stopPropagation();
  stripFired = false; strip.classList.add("holding"); SaathiGuide.buzz("tap");
  let k = 0;
  stripTick = setInterval(() => { k++; SaathiGuide.pulse(k / 4); try { tone(440 + 110 * k, 0, 0.05); } catch (x) {} }, 300);
  stripT = setTimeout(() => { clearInterval(stripTick); strip.classList.remove("holding"); stripFired = true; callHelp(); }, 1200);
});
["pointerup", "pointerleave", "pointercancel"].forEach(ev => strip.addEventListener(ev, () => {
  clearTimeout(stripT); clearInterval(stripTick); strip.classList.remove("holding");
}));
strip.addEventListener("click", e => { if (e.detail === 0 && !stripFired) callHelp(); });   // screen reader / keyboard

/* ---------- Guide (Version B): find the thing, steer the phone with sound + touch, then read it with the checks ----------
   1. Ask what to find (voice, or big buttons).            4. Bottles / strips: turn or flip it, keep the sides that matter.
   2. On the phone, 5x a second: light, shake, blur, glare. 5. When the parts we need are seen: buzz, then the 5 checks.
   3. AI scout every ~2 s on a small frame: is it there, is it the right thing, where, what is readable.
   Words are soft and rare; the ticks do most of the guiding (faster = closer, left/right ear = which way). */
const SCOUT_GAP = 800;           // ms between scout looks (slows down automatically if the server says "too many")
const GUIDE_INTENT = /(help me (find|read|see)|find my|guide|take me to|where is|where's|kahan|kahaan|कहाँ|कहां|dhund|dhoond|ढूँढ|ढूंढ|madad karo|मदद करो)/i;
const HINGLISH_Q = /\b(kya|hai|kaun|meri|mera|mere|dawai|dawa|dikhao|batao|padho|dhundo|dhoondo|wala|wali|yeh|ye|ki|ka|ko|mujhe)\b/i;
const KIND = {
  strip:    { en: "your medicine strip", hi: "दवा का पत्ता", mode: "read", need: ["name", "expiry"], turn: "flip", focus: "the medicine name, strength and expiry date", fhi: "दवा का नाम, ताक़त और एक्सपायरी तारीख" },
  bottle:   { en: "your bottle", hi: "आपकी बोतल", mode: "read", need: ["name", "expiry"], turn: "rotate", focus: "the medicine name, strength and expiry date", fhi: "दवा का नाम, ताक़त और एक्सपायरी तारीख" },
  medicine: { en: "your medicine", hi: "दवा", mode: "read", need: ["name", "expiry"], turn: "rotate", focus: "the medicine name, strength and expiry date", fhi: "दवा का नाम, ताक़त और एक्सपायरी तारीख" },
  food:     { en: "the food packet", hi: "खाने का पैकेट", mode: "read", need: ["name", "expiry"], turn: "rotate", focus: "the product name and expiry date", fhi: "सामान का नाम और एक्सपायरी तारीख" },
  // A box or packet could be anything (a bulb, soap, a charger): read what it is; no expiry unless it turns out to be food.
  packet:   { en: "the packet", hi: "पैकेट", mode: "read", need: ["name"], turn: "rotate", focus: "what it is, its name and the most useful printed facts", fhi: "यह क्या है, उसका नाम और ज़रूरी बातें" },
  note:     { en: "the note", hi: "नोट", mode: "note", need: ["value"], turn: "flip", focus: "the value of the note", fhi: "नोट की क़ीमत" },
  sign:     { en: "the sign", hi: "बोर्ड", mode: "read", need: ["text"], turn: "", focus: "the main words on the sign", fhi: "बोर्ड पर लिखे मुख्य शब्द" },
  paper:    { en: "the paper", hi: "काग़ज़", mode: "read", need: ["text"], turn: "flip", focus: "the heading and the important details", fhi: "शीर्षक और ज़रूरी बातें" },
  other:    { en: "it", hi: "उसे", mode: "read", need: ["text"], turn: "rotate", focus: "what it is and any important printed text", fhi: "यह क्या है और उस पर ज़रूरी लिखावट" },
};
// Not sure about a medicine, food or money: guide closer and read again (3 tries in all), then say so honestly.
const GKIND = { medicine: "medicine", food: "food", money: "note" };
const RETRY = {
  first: { en: "I couldn't read the {p} clearly. Let's bring it closer, I'll guide you.",
           hi: "{p} साफ़ नहीं पढ़ पाया। चलिए, इसे थोड़ा पास लाते हैं, मैं बताता रहूँगा।" },
  again: { en: "Still not clear. Let's try once more, a little closer.",
           hi: "अब भी साफ़ नहीं है। एक बार और, थोड़ा और पास से कोशिश करते हैं।" },
  helper: { en: "If you need help, hold the bottom strip to call your helper.",
            hi: "मदद चाहिए तो नीचे की पट्टी दबाकर रखिए, आपके सहायक को फ़ोन लग जाएगा।" },
};
const FOCUS = {
  expiry: { need: ["expiry"], focus: "the expiry date", fhi: "एक्सपायरी तारीख" },
  strength: { need: ["strength"], focus: "the strength (mg)", fhi: "ताक़त (mg)" },
};
const PART = { en: { name: "name", strength: "strength", expiry: "expiry date", value: "value", text: "writing" },
               hi: { name: "नाम", strength: "ताक़त", expiry: "एक्सपायरी तारीख", value: "क़ीमत", text: "लिखावट" } };
// Soft, polite phrases. Several variants so repeated help does not sound robotic.
const GP = {
  ask: { en: ["What would you like me to help you find? You can say: my medicine strip, a bottle, a note, or a sign. Or choose on the screen."],
         hi: ["मैं किस चीज़ को ढूँढने में मदद करूँ? आप कह सकते हैं: दवा का पत्ता, बोतल, नोट, या बोर्ड। या स्क्रीन पर चुन लीजिए।"] },
  again: { en: ["Sorry, I didn't catch that. Please choose on the screen, or press Speak and tell me."],
           hi: ["माफ़ कीजिए, सुनाई नहीं दिया। स्क्रीन पर चुन लीजिए, या Speak दबाकर बताइए।"] },
  // Short on purpose: Saathi is already looking while this is said.
  start: { en: ["Okay, let's find {t}. Move the phone slowly. A long buzz means hold still."],
           hi: ["ठीक है, {t} ढूँढते हैं। फ़ोन धीरे-धीरे घुमाइए। लंबा कंपन मतलब रुक जाइए।"] },
  ask3: { en: ["What would you like me to help you find? Just tell me: my medicine strip, a bottle, a note, a food packet, a sign, or a letter."],
          hi: ["मैं किस चीज़ को ढूँढने में मदद करूँ? बस बताइए: दवा का पत्ता, बोतल, नोट, खाने का पैकेट, बोर्ड, या चिट्ठी।"] },
  again3: { en: ["Sorry, I didn't catch that. Please tell me again."], hi: ["माफ़ कीजिए, सुनाई नहीं दिया। फिर से बताइए।"] },
  seen: { en: ["I can see it."], hi: ["दिख गया।"] },
  notfound: { en: ["I can't see it yet. Move the phone slowly around.", "Still looking. Keep moving slowly."],
              hi: ["अभी दिख नहीं रहा। फ़ोन धीरे-धीरे इधर-उधर घुमाइए।", "अभी ढूँढ रहा हूँ। धीरे-धीरे घुमाते रहिए।"] },
  // Directions are short so they arrive while still true. Big = far off; S = small correction.
  left: { en: ["Move the phone left.", "Further left."], hi: ["फ़ोन बाएँ ले जाइए।", "और बाएँ।"] },
  leftS: { en: ["A little left.", "Just a bit left."], hi: ["थोड़ा बाएँ।", "बस थोड़ा बाएँ।"] },
  right: { en: ["Move the phone right.", "Further right."], hi: ["फ़ोन दाएँ ले जाइए।", "और दाएँ।"] },
  rightS: { en: ["A little right.", "Just a bit right."], hi: ["थोड़ा दाएँ।", "बस थोड़ा दाएँ।"] },
  up: { en: ["Move the phone up.", "Further up."], hi: ["फ़ोन ऊपर कीजिए।", "और ऊपर।"] },
  upS: { en: ["A little up.", "Just a bit up."], hi: ["थोड़ा ऊपर।", "बस थोड़ा ऊपर।"] },
  down: { en: ["Move the phone down.", "Further down."], hi: ["फ़ोन नीचे कीजिए।", "और नीचे।"] },
  downS: { en: ["A little down.", "Just a bit down."], hi: ["थोड़ा नीचे।", "बस थोड़ा नीचे।"] },
  closer: { en: ["Move much closer.", "Closer still."], hi: ["काफ़ी पास लाइए।", "और पास।"] },
  closerS: { en: ["A little closer.", "Just a bit closer."], hi: ["थोड़ा पास।", "बस थोड़ा और पास।"] },
  back: { en: ["A little further away. It's too close."], hi: ["थोड़ा दूर कीजिए, अभी बहुत पास है।"] },
  backS: { en: ["A little further away."], hi: ["थोड़ा दूर कीजिए।"] },
  ontarget: { en: ["That's it. Hold still."], hi: ["बस, ऐसे ही रोकिए।"] },
  dark: { en: ["It's a bit dark here. Could we try near a light?"], hi: ["यहाँ थोड़ा अँधेरा है। क्या रोशनी के पास चल सकते हैं?"] },
  lightOn: { en: ["It's dark, so I've turned on the phone's light."], hi: ["अँधेरा है, इसलिए मैंने फ़ोन की लाइट जला दी है।"] },
  lightGlare: { en: ["The light is making a shine, so I've turned it off. Please tilt it a little."],
                hi: ["लाइट से चमक आ रही है, इसलिए मैंने उसे बंद कर दिया। इसे थोड़ा तिरछा कीजिए।"] },
  glare: { en: ["There's a shine on it. Please tilt it slightly away from the light."], hi: ["उस पर चमक है। रोशनी से थोड़ा तिरछा कीजिए।"] },
  steady: { en: ["Good. Hold still.", "That's good. Hold it there."], hi: ["बढ़िया, बस रुकिए।", "ठीक है, ऐसे ही पकड़े रहिए।"] },
  unfold: { en: ["It looks folded. Could you open it out flat?"], hi: ["यह मुड़ा हुआ लगता है। क्या इसे सीधा खोल देंगे?"] },
  rotate: { en: ["Now please turn it slowly, a little at a time."], hi: ["अब इसे धीरे-धीरे, थोड़ा-थोड़ा घुमाइए।"] },
  flip: { en: ["Please turn it over to the other side."], hi: ["कृपया इसे पलटकर दूसरी तरफ़ दिखाइए।"] },
  rotateFor: { en: ["I can read the {have}. Now please turn it slowly so I can find the {need}.", "Keep turning slowly, please. I'm looking for the {need}."],
               hi: ["{have} पढ़ लिया। अब धीरे-धीरे घुमाइए ताकि {need} भी दिख जाए।", "धीरे-धीरे घुमाते रहिए। मैं {need} ढूँढ रहा हूँ।"] },
  flipFor: { en: ["I can read the {have}. Please turn it over so I can find the {need}."], hi: ["{have} पढ़ लिया। कृपया इसे पलटिए ताकि {need} भी दिख जाए।"] },
  wrong: { en: ["That looks like {obj}, not {t}. Keep moving, or tap to read it.", "That's {obj}. Keep looking."],
           hi: ["यह {obj} लगता है, {t} नहीं। घुमाते रहिए, या पढ़वाने के लिए टैप कीजिए।", "यह {obj} है। ढूँढते रहिए।"] },
  slow: { en: ["Take your time, I'm still looking. You can tap the screen any time and I'll read whatever is in front of the camera."],
          hi: ["आराम से, मैं अभी देख रहा हूँ। आप कभी भी स्क्रीन पर टैप करें, जो सामने है मैं वही पढ़ दूँगा।"] },
  soundsOnly: { en: ["I can't reach the internet well right now, so I'll guide you with sounds, and take the photo when it looks clear."],
                hi: ["अभी इंटरनेट ठीक से नहीं मिल रहा, इसलिए मैं आवाज़ों से मदद करूँगा, और साफ़ दिखते ही फ़ोटो ले लूँगा।"] },
  got: { en: ["Got it, thank you. Let me check that carefully."], hi: ["मिल गया, धन्यवाद। अब ध्यान से जाँच रहा हूँ।"] },
  stopped: { en: ["Okay, I've stopped. Press Guide whenever you need me."], hi: ["ठीक है, रोक दिया। जब ज़रूरत हो, Guide दबाइए।"] },
  stopped3: { en: ["Okay, I've stopped. Double tap whenever you need me."], hi: ["ठीक है, रोक दिया। जब ज़रूरत हो, दो बार छुइए।"] },
  nocam3: { en: ["I need the camera for this. Please ask someone to allow the camera, then ask me again."],
            hi: ["इसके लिए कैमरा चाहिए। किसी से कैमरा की अनुमति दिलवाइए, फिर मुझसे दोबारा कहिए।"] },
  focus: { en: ["Okay, I'll look for the {f}."], hi: ["ठीक है, मैं {f} ढूँढूँगा।"] },
  what: { en: ["It looks like {obj}."], hi: ["यह {obj} लगता है।"] },
  nocam: { en: ["I need the camera for this. Please allow the camera, then press Guide again."],
           hi: ["इसके लिए कैमरा चाहिए। कृपया कैमरा की अनुमति दीजिए, फिर Guide दबाइए।"] },
  onlyB: { en: ["The guide is part of Saathi version B."], hi: ["गाइड साथी के वर्शन B में है।"] },
};

const G = { on: false, stage: "" };
const sleep = ms => new Promise(r => setTimeout(r, ms));

function guessLang(q) {
  if (S.lang === "hi" || S.lang === "en") return S.lang;
  if (isHindi(q) || HINGLISH_Q.test(q || "")) return "hi";
  return q && /[a-z]/i.test(q) ? "en" : S.lastLang;
}
function parseTarget(q) {
  const t = (q || "").toLowerCase();
  let kind = "other";
  if (/(bottle|botal|bottal|बोतल|syrup|sirap|सिरप|शीशी|shishi|jar|डिब्बी)/.test(t)) kind = "bottle";
  else if (/(strip|patta|patti|पत्ता|पत्ती|पट्टी|tablet|goli|गोली|capsule|कैप्सूल)/.test(t)) kind = "strip";
  else if (/(note|rupee|rupay|rupaye|paise|paisa|पैस|नोट|रुपय|रुपए|money|currency|coin|sikka|सिक्का)/.test(t)) kind = "note";
  else if (/(biscuit|बिस्कुट|chips|namkeen|नमकीन|food|khana|खाना|milk|doodh|दूध|masala|मसाला|juice|atta|आटा|chai|tea|coffee|snack)/.test(t)) kind = "food";
  else if (/(packet|pack|box|carton|dibba|डिब्बा|पैकेट)/.test(t)) kind = "packet";
  else if (/(sign|board|बोर्ड|poster|पोस्टर|shop|dukaan|दुकान|plate)/.test(t)) kind = "sign";
  else if (/(paper|letter|bill|form|document|card|kagaz|kaagaz|काग़ज़|कागज|चिट्ठी|बिल|फ़ॉर्म|report|रिपोर्ट)/.test(t)) kind = "paper";
  else if (/(medicine|dawai|dawa|davai|दवा|दवाई|medic)/.test(t)) kind = "medicine";
  let focus = "";
  if (/(expiry|expire|\bexp\b|kab tak|एक्सपायरी|तारीख|\bdate\b)/.test(t)) focus = "expiry";
  else if (/(\bmg\b|strength|power|kitne mg|ताक़त|ताकत)/.test(t)) focus = "strength";
  return { kind, focus };
}
function phrase(key, vars) {
  const g = S.lv === 3 && GP[key + "3"] ? GP[key + "3"] : GP[key];
  const set = g[G.lang] || g.en;
  G.variant[key] = (G.variant[key] || 0) + 1;
  let t = set[(G.variant[key] - 1) % set.length];
  for (const [k, v] of Object.entries(vars || {})) t = t.split("{" + k + "}").join(v);
  return t;
}
function partsWords(list) { return list.map(p => PART[G.lang][p] || p).join(G.lang === "hi" ? " और " : " and "); }
function withArticle(obj) { return G.lang === "hi" ? obj : (/^[aeiou]/i.test(obj) ? "an " : "a ") + obj; }

// Speak a guidance line: gently, never on top of another, and not the same line again too soon.
function gsay(key, vars, force, prefix) {
  const now = performance.now();
  // Gentle, not chatty: the same direction is repeated only after 2.5 s (other lines after 5 s), however often the
  // camera looks. A new, different instruction is never held back by the previous one.
  const dirKey = /^(left|right|up|down|closer|back)S?$/.test(key);
  const gap = key === G.saidKey ? (dirKey ? 2500 : 5000) : 500;
  if (!force && (G.talking || now - G.saidAt < gap)) return Promise.resolve();
  G.saidKey = key; G.saidAt = now;
  const text = (prefix ? prefix + " " : "") + phrase(key, vars);
  show(text, G.lang === "hi" ? "गाइड" : "Guide", null, true);
  G.talking = true;
  return sayP(text, 1.15).then(() => { G.talking = false; G.saidAt = performance.now(); });   // short directions a touch quicker
}

function paintGuide() {
  const b = $("#guide");
  b.setAttribute("aria-pressed", G.on ? "true" : "false");
  b.textContent = G.on ? "Stop" : "Guide";
  b.setAttribute("aria-label", G.on ? "Stop the guide" : "Guide: I help you point the camera at what you want to read");
  $("#chips").hidden = !(G.on && G.stage === "target");
  document.body.classList.toggle("guiding", G.on);
  $("#tap").setAttribute("aria-label", G.on ? "Tap to read it now" : "Tap anywhere to take a photo and ask Saathi");
}

async function guideStart(fromQuestion, retry) {
  if (G.on) return;
  if (S.cond !== "B") { tell(GP.onlyB.en[0], GP.onlyB.hi[0], "Guide"); return; }
  Object.assign(G, {
    on: true, stage: "target", lang: guessLang(fromQuestion || ""), variant: {}, target: "", kind: "other", focusText: "", fhi: "",
    need: [], question: "", have: new Set(), readParts: new Set(), frames: [], seen: [], seenWords: new Set(), last: null, lastAt: 0, local: null, prev: null,
    pan: 0, prevScore: 0, wasOnTarget: false, seenOnce: false, override: false, lostN: 0, wrongN: 0, darkN: 0, okN: 0, noNew: 0,
    fails: 0, scoutDown: false, gap: SCOUT_GAP, scoutN: 0, startedAt: performance.now(), collectAt: 0, saidAt: 0, saidKey: "",
    talking: false, slowSaid: false, timers: [], askN: 0, retry: false, minSize: 0, lightAuto: false, lightGlare: false, glareN: 0,
    prevClose: null, kinds: [], kindLearned: "", intro: false,
  });
  stopSpeech(); paintGuide(); SaathiGuide.buzz("tap");
  if (!cameraAlive()) await startCamera();
  if (!cameraAlive()) { await gsay("nocam", null, true); guideStop(false); return; }
  G.timers.push(setInterval(localLoop, 200));
  if (retry) {
    // After a "not sure" answer: no "what should I find?" question. Same item, only the unclear parts, and it must
    // come closer than usual before a photo is kept (the retry line has already been spoken).
    const k = KIND[retry.kind] || KIND.other;
    G.lang = retry.lang === "hi" ? "hi" : "en";
    Object.assign(G, { retry: true, minSize: retry.minSize || 0.45, target: k[G.lang] || k.en, kind: retry.kind,
                       need: retry.parts.slice(), focusText: "the " + retry.parts.map(p => PART.en[p] || p).join(" and "),
                       fhi: retry.parts.map(p => PART.hi[p] || p).join(" और "), stage: "search", startedAt: performance.now() });
    setMode(k.mode); paintGuide();
    tickLoop(); scoutLoop();
    return;
  }
  if (fromQuestion && parseTarget(fromQuestion).kind !== "other") { setTarget(fromQuestion); return; }
  paintGuide();
  const firstChip = document.querySelector("#chips button"); if (firstChip) firstChip.focus();
  await gsay("ask", null, true);
  if (G.on && G.stage === "target" && !S.listening) {
    startListening("Listening… tell me what to find.", "सुन रहा हूँ… बताइए क्या ढूँढना है।");
  }
}

function setTarget(q, kindOverride) {
  const p = parseTarget(q);
  const kind = kindOverride || p.kind;
  const k = KIND[kind] || KIND.other;
  const f = FOCUS[p.focus] && kind !== "note" && kind !== "sign" ? FOCUS[p.focus] : null;
  if (!kindOverride) G.lang = guessLang(q);
  if (G.lang === "hi" || G.lang === "en") { S.lastLang = G.lang; persist(); }
  Object.assign(G, { target: q, kind, need: (f || k).need.slice(), focusText: (f || k).focus, fhi: (f || k).fhi,
                     stage: "search", startedAt: performance.now() });
  setMode(k.mode);
  paintGuide();
  // Start looking straight away; while the opening line is spoken, looks only update the touch (handleScout).
  G.intro = true;
  gsay("start", { t: k[G.lang] || k.en }, true).then(() => {
    G.intro = false;
    if (G.on && (G.stage === "search" || G.stage === "collect") && G.need.length && G.need.every(p => G.have.has(p))) guideFinish("ready");
  });
  tickLoop();
  scoutLoop();
}

function guideHeard(q) {
  const t = (q || "").trim();
  if (G.stage === "target") {
    if (!t) {
      G.askN++;
      if (S.lv === 3 && G.askN > 2) { guideStop(true); return; }   // no buttons to fall back on: don't loop forever
      gsay("again", null, true).then(() => {
        if (S.lv === 3 && G.on && G.stage === "target" && !S.listening) startListening("Listening… tell me what to find.", "सुन रहा हूँ… बताइए क्या ढूँढना है।");
      });
      return;
    }
    setTarget(t); return;
  }
  if (!t) return;
  if (/^(stop|bas|band|ruk|ruko|enough|cancel|बस|रुको|रुकिए|बंद)/i.test(t)) { G.frames.length ? guideFinish("manual") : guideStop(true); return; }
  if (/(read( it)? now|padho|abhi|पढ़ो|पढ़िए|अभी)/i.test(t)) { guideFinish("manual"); return; }
  if (/(what is (it|this)|kya hai|क्या है)/i.test(t)) {
    const obj = G.last && G.last.found ? G.last.object : (G.lang === "hi" ? "अभी कुछ साफ़ नहीं" : "nothing clear yet");
    gsay("what", { obj: G.last && G.last.found ? withArticle(obj) : obj }, true); return;
  }
  const p = parseTarget(t);
  if (p.focus && FOCUS[p.focus]) {
    Object.assign(G, { need: FOCUS[p.focus].need.slice(), focusText: FOCUS[p.focus].focus, fhi: FOCUS[p.focus].fhi });
    gsay("focus", { f: G.lang === "hi" ? G.fhi : G.focusText }, true);
    if (G.need.every(x => G.have.has(x))) guideFinish("ready");
    return;
  }
  if (p.kind !== "other") { G.stage = "target"; G.have = new Set(); G.readParts = new Set(); G.frames = []; G.seenOnce = false; setTarget(t); return; }
  G.question = t;   // anything else: their own question, asked when we read it
}

function guideTap() {
  if (G.stage === "search" || G.stage === "collect") { G.override = true; guideFinish("manual"); }
}

function stopGuideLoops() {
  (G.timers || []).forEach(clearInterval); G.timers = [];
  clearTimeout(G.tickT);
}
// Too dark during the Guide: switch the light on if we can (not if the person switched it off, or it made a shine),
// otherwise ask them to move somewhere brighter.
function darkHelp(prefix) {
  if (S.torchOk && !S.torch && !S.torchUserOff && !G.lightGlare) {
    setTorch(true).then(ok => {
      if (!G.on) return;
      if (ok) { G.lightAuto = true; G.darkN = 0; gsay("lightOn", null, true, prefix); } else gsay("dark", null, false, prefix);
    });
    return;
  }
  gsay("dark", null, false, prefix);
}
function guideStop(announce) {
  if (!G.on) return;
  stopGuideLoops();
  G.on = false; G.stage = "";
  if (S.listening) stopListening();
  paintGuide();
  if (announce && G.retry && S.chain && S.chain.lastSpeak) {
    const t = S.chain.lastSpeak + " " + RETRY.helper[S.chain.lang]; S.chain = null;
    show(t, T("Not sure", "पक्का नहीं"), "low"); say(t); return;
  }
  if (announce) { G.lang = G.lang || "en"; const t = phrase("stopped"); show(t, "Guide"); say(t); }
}

/* -- on-phone checks, 5 times a second -- */
const gc = {};
function grey(video, sx, sy, sw, sh, w, h, key) {
  if (!gc[key]) { const c = document.createElement("canvas"); c.width = w; c.height = h; gc[key] = c.getContext("2d", { willReadFrequently: true }); }
  gc[key].drawImage(video, sx, sy, sw, sh, 0, 0, w, h);
  return SaathiGuide.toGray(gc[key].getImageData(0, 0, w, h).data, w * h);
}
function localLoop() {
  if (!G.on || G.stage === "checking") return;
  const v = $("#cam"); if (!v.videoWidth) return;
  const { FW, FH, CW, CH } = SaathiGuide, vw = v.videoWidth, vh = v.videoHeight;
  const full = grey(v, 0, 0, vw, vh, FW, FH, "f");
  const cw = Math.min(vw * 0.35, CW * 2), ch = cw * CH / CW;
  const crop = grey(v, (vw - cw) / 2, (vh - ch) / 2, cw, ch, CW, CH, "c");
  const a = SaathiGuide.analyze(full, G.prev, crop);
  G.prev = full; G.local = a;
  if (G.stage === "target") return;
  if (a.dark) { if (++G.darkN % 40 === 8) darkHelp(); } else G.darkN = 0;   // after 1.6 s of dark, then every 8 s
  // Our own light can make a shine on a shiny strip or bottle: then it goes off again, once, and we ask for a tilt.
  if (G.lightAuto && S.torch && a.glary && !a.dark) {
    if (++G.glareN === 5) { G.lightAuto = false; G.lightGlare = true; setTorch(false); gsay("lightGlare", null, true); }
  } else G.glareN = 0;
  // No AI scout (no internet / quota): take the photo on the phone's own checks.
  if (G.scoutDown && G.stage === "search") {
    if (a.text && !a.blurry && !a.moving && !a.glary && !a.dark) { if (++G.okN >= 6) guideFinish("local"); }
    else { G.okN = 0; if (a.glary) gsay("glare"); else if (a.blurry || a.moving) gsay("steady"); }
  }
  if (!G.slowSaid && G.stage === "search" && performance.now() - G.startedAt > 45000) { G.slowSaid = true; gsay("slow", null, true); }
  if (/debug/i.test(location.hash)) $("#gdebug").textContent =
    `${G.stage} light ${a.mean | 0} move ${a.motion.toFixed(2)} print ${a.edge.toFixed(2)} sharp ${a.sharp.toFixed(2)} glare ${(a.glare * 100).toFixed(1)}% ` +
    `q ${a.q.toFixed(2)} | scout ${G.last ? [G.last.found, G.last.match, G.last.horizontal, G.last.vertical, G.last.distance, G.last.parts.join("+"), G.last.next].join(" ") : "-"} ` +
    `| have ${[...G.have].join("+")} need ${G.need.join("+")} gap ${G.gap | 0}${G.scoutDown ? " SOUNDS-ONLY" : ""}`;
}

/* -- soft ticks: faster and higher = closer to a good photo; left/right ear = which way to move -- */
// How near the right spot is it? 0 = far off or lost .. 1 = centred and big enough. Used for the "closer" buzz.
function closeness(st) {
  if (!st || st.dx === undefined) return 0;
  const off = Math.min(1, (Math.abs(st.dx || 0) + Math.abs(st.dy || 0)) / 0.6);
  const want = G.minSize || 0.3;
  const big = st.hasBox && st.size ? Math.min(1, st.size / want) : (st.dir === "closer" ? 0.5 : 1);
  return Math.max(0, Math.min(1, 0.6 * (1 - off) + 0.4 * big));
}
// The quick looks also say what the thing really is. Once two looks agree that it is not a medicine or food (an LED
// pack, a charger, a letter), stop looking for an expiry date or strength: read its name or words instead.
function learnKind(r) {
  if (!r.kind) return;
  G.kinds = (G.kinds || []).concat([r.kind]).slice(-2);
  if (G.kinds.length < 2 || G.kinds[0] !== G.kinds[1] || G.kindLearned === r.kind) return;
  const kind = r.kind;
  if (kind === "medicine" || kind === "food") return;
  G.kindLearned = kind;
  const keep = G.need.filter(p => p !== "expiry" && p !== "strength");
  G.need = keep.length ? keep : [kind === "money" ? "value" : kind === "product" ? "name" : "text"];
  if (kind === "money" && !G.need.includes("value")) G.need = ["value"];
  G.focusText = kind === "money" ? "the value of the note" : "what it is, its name and the most useful printed facts";
  G.fhi = kind === "money" ? "नोट की क़ीमत" : "यह क्या है, उसका नाम और ज़रूरी बातें";
}
function scoutScore(r) {
  if (!r) return 0.2;
  if (!r.found) return 0.1;
  const st = SaathiGuide.steer(r, G.minSize);
  const off = Math.min(1, (Math.abs(st.dx || 0) + Math.abs(st.dy || 0)) / 0.6);
  return 0.35 + (r.match !== "no" ? 0.1 : 0) + 0.3 * (1 - off) + (st.dir === "closer" || st.dir === "back" ? 0 : 0.15)
    + ((r.parts || []).length ? 0.1 : 0);
}
function guideQuality() {
  const lq = G.local ? G.local.q : 0;
  if (G.scoutDown) return lq;
  const fresh = G.last && performance.now() - G.lastAt < 5000;
  return Math.max(0, Math.min(1, 0.6 * (fresh ? scoutScore(G.last) : 0.25) + 0.4 * lq));
}
function tickLoop() {
  clearTimeout(G.tickT);
  if (!G.on || G.stage === "checking") return;
  const q = guideQuality();
  const talking = G.talking || ("speechSynthesis" in window && speechSynthesis.speaking);
  // No constant ticking or buzzing: with the AI looking, a soft tick and a small buzz come only when the person really
  // gets closer (handleScout). Steady ticks remain only when the AI cannot be reached (sounds-only guiding).
  if (G.scoutDown && !talking && !S.listening && G.stage !== "target") SaathiGuide.tick(q, G.pan);
  G.tickT = setTimeout(tickLoop, Math.round(1000 - 760 * q));
}

/* -- AI scout: one quick look at a small frame -- */
function snap() {
  const v = $("#cam");
  if (!cameraAlive() || !v.videoWidth) return Promise.resolve(null);
  const r = Math.min(1, 1280 / Math.max(v.videoWidth, v.videoHeight));
  const c = document.createElement("canvas"); c.width = Math.round(v.videoWidth * r); c.height = Math.round(v.videoHeight * r);
  c.getContext("2d").drawImage(v, 0, 0, c.width, c.height);
  const k = 512 / Math.max(c.width, c.height);
  const s = document.createElement("canvas"); s.width = Math.round(c.width * k); s.height = Math.round(c.height * k);
  s.getContext("2d").drawImage(c, 0, 0, s.width, s.height);
  const blob = (cv, q) => new Promise(res => cv.toBlob(res, "image/jpeg", q));
  return Promise.all([blob(c, 0.85), blob(s, 0.7)]).then(([hi, lo]) => ({ hi, lo }));
}
async function scoutLoop() {
  const me = G.scoutLoopN = (G.scoutLoopN || 0) + 1;     // a newer loop (new target, new guide) replaces this one
  const mine = () => G.on && G.scoutLoopN === me && G.stage !== "checking";
  while (mine() && (G.stage === "search" || G.stage === "collect")) {
    const t0 = performance.now();
    // Look often (about every 0.8 s) so "getting closer" is felt quickly. Speaking is throttled separately (gsay), and a
    // look that lands while a hint is still being spoken only updates the vibration, not the words (see handleScout).
    for (let w = 0; G.on && S.listening && w < 8000; w += 100) await sleep(100);
    for (let k = 0; k < 3 && G.local && G.local.moving; k++) await sleep(100);
    if (!mine()) return;
    await scoutOnce();
    if (!mine()) return;
    await sleep(Math.max(100, G.gap - (performance.now() - t0)));
  }
}
async function scoutOnce() {
  const shot = await snap(); if (!shot || !G.on) return;
  const L = G.local;                       // phone checks at the moment this frame was taken
  const fd = new FormData();
  fd.append("photo", shot.lo, "scout.jpg"); fd.append("target", G.target); fd.append("focus", G.focusText);
  fd.append("kind", G.kind); fd.append("seen", G.seen.join(" | ").slice(-300)); fd.append("n", String(G.scoutN++));
  const ctl = new AbortController(), tm = setTimeout(() => ctl.abort(), 9000);
  let res = null;
  try {
    const r = await fetch(API_BASE + "/scout", { method: "POST", body: fd, signal: ctl.signal });
    res = await r.json().catch(() => ({}));
    if (!r.ok) return scoutTrouble(r.status === 429 ? "rate_limited" : res.error);
  } catch (e) { return scoutTrouble("offline"); } finally { clearTimeout(tm); }
  if (G.scoutDown) G.okN = 0;
  G.fails = 0; G.scoutDown = false; G.gap = Math.max(SCOUT_GAP, G.gap * 0.8);
  if (G.on && G.stage !== "checking") handleScout(res, shot.hi, L);
}
function scoutTrouble(code) {
  G.fails++;
  G.gap = Math.min(6000, G.gap * 1.6);
  if (code === "bad_key" || code === "no_key") {
    const [en, hi] = ERR[code]; guideStop(false); const t = T(en, hi); show(t, "Error"); say(t); return;
  }
  if (G.fails >= 3 && !G.scoutDown) { G.scoutDown = true; G.okN = 0; gsay("soundsOnly", null, true); }
}

function addSeen(text) {
  const words = (text || "").toLowerCase().match(/[a-z0-9ऀ-ॿ]+/g) || [];
  const fresh = words.filter(w => w.length > 1 && !G.seenWords.has(w));
  fresh.forEach(w => G.seenWords.add(w));
  if (fresh.length >= 2) { G.seen.push(text); return true; }
  return false;
}

function handleScout(r, hi, L) {
  G.last = r; G.lastAt = performance.now();
  const st = SaathiGuide.steer(r, G.minSize);
  G.pan = st.dir === "left" || st.dir === "right" ? Math.max(-0.9, Math.min(0.9, (st.dx || 0) * 2.4)) : 0;
  const score = scoutScore(r);
  if (!r.found) {
    if (++G.lostN >= 2 && !G.intro) gsay("notfound");
    G.prevScore = score; G.wasOnTarget = false; G.prevClose = null; return;
  }
  G.lostN = 0;
  const k = KIND[G.kind] || KIND.other;
  if (r.match === "no" && !G.override) {
    if (G.intro) { G.prevScore = score; G.prevClose = null; return; }   // let the opening line finish
    if (++G.wrongN === 1 || G.wrongN % 4 === 0) {
      SaathiGuide.chime("wrong");
      gsay("wrong", { obj: withArticle(r.object), t: k[G.lang] || k.en }, true);
    }
    G.prevScore = score; G.prevClose = null; return;
  }
  G.wrongN = 0;
  learnKind(r);

  // Keep this frame if it shows a part we still need, and the phone was steady when it was taken.
  const steady = !L || (!L.moving && !L.blurry);
  const newParts = r.parts.filter(p => G.need.includes(p) && !G.have.has(p));
  const newText = addSeen(r.text);
  if (steady) r.parts.forEach(p => G.readParts.add(p));
  if (newParts.length && steady && (!G.retry || st.posOk)) {
    G.frames.push({ blob: hi, parts: newParts });
    if (G.frames.length > 3) G.frames.shift();
    newParts.forEach(p => G.have.add(p));
    G.noNew = 0;
  } else if (newText) G.noNew = 0;
  else if (G.stage === "collect") G.noNew++;

  // Touch, only when it means something: a soft tick and a small buzz each time a look shows the thing really nearer
  // the right spot (stronger the nearer it is), nothing while it is not getting better, and one long, strong buzz on
  // arriving (then quiet, so the phone does not shake while the photo is taken).
  const posOk = st.posOk;
  const close = closeness(st);
  if (posOk && !G.wasOnTarget) SaathiGuide.buzz("there");
  else if (!posOk && G.prevClose !== null && close - G.prevClose >= 0.05) {
    SaathiGuide.pulse(close); if (!G.talking) SaathiGuide.tick(close, G.pan);
  }
  G.wasOnTarget = posOk; G.prevScore = score; G.prevClose = close;

  if (G.need.every(p => G.have.has(p))) { if (!G.intro) guideFinish("ready"); return; }
  if (G.stage === "collect" && (G.noNew >= 4 || performance.now() - G.collectAt > 20000)) { guideFinish("searched"); return; }
  // This look was taken while the last hint was still being spoken: the person has not had time to act on it yet,
  // so it only updated the touch above. The words wait for the next look.
  if (G.talking || performance.now() - G.saidAt < 250) return;
  let prefix = "";
  if (!G.seenOnce) { G.seenOnce = true; SaathiGuide.chime("found"); prefix = phrase("seen"); }

  if (!posOk) {
    gsay(st.big ? st.dir : st.dir + "S", null, !!prefix, prefix);
    return;
  }
  if ((L && L.dark) || r.next === "light") { darkHelp(prefix); return; }
  if (r.next === "tilt" || (L && L.glary)) { gsay("glare", null, false, prefix); return; }
  if (r.next === "unfold") { gsay("unfold", null, false, prefix); return; }
  if (r.next === "steady" || (L && (L.moving || L.blurry))) { gsay("steady", null, false, prefix); return; }
  if (G.have.size || r.next === "rotate" || r.next === "flip") {
    if (G.stage !== "collect") { G.stage = "collect"; G.collectAt = performance.now(); G.noNew = 0; }
    const turn = r.next === "flip" || r.next === "rotate" ? r.next : (k.turn || "rotate");
    const missing = G.need.filter(p => !G.have.has(p));
    const read = ["name", "strength", "expiry", "value", "text"].filter(p => G.readParts.has(p) && !missing.includes(p));
    if (G.have.size) gsay(turn === "flip" ? "flipFor" : "rotateFor", { have: partsWords(read), need: partsWords(missing) }, !!prefix, prefix);
    else gsay(turn, null, !!prefix, prefix);
    return;
  }
  gsay("steady", null, !!prefix, prefix);
}

/* -- done: up to 3 sides side by side, then the 5 checks -- */
async function collage(blobs) {
  const imgs = await Promise.all(blobs.map(b => createImageBitmap(b)));
  const H = Math.min(900, ...imgs.map(i => i.height)), gap = 12;
  const ws = imgs.map(i => Math.round(i.width * H / i.height));
  const c = document.createElement("canvas");
  c.width = ws.reduce((a, b) => a + b, 0) + gap * (imgs.length - 1); c.height = H;
  const x = c.getContext("2d"); x.fillStyle = "#fff"; x.fillRect(0, 0, c.width, c.height);
  let left = 0; imgs.forEach((im, i) => { x.drawImage(im, left, 0, ws[i], H); left += ws[i] + gap; });
  return new Promise(res => c.toBlob(res, "image/jpeg", 0.85));
}
async function guideFinish(reason) {
  if (!G.on || G.stage === "checking" || G.stage === "target") return;
  G.stage = "checking";
  stopGuideLoops();
  if (S.listening) stopListening();
  SaathiGuide.chime("done");
  let frames = G.frames.map(f => f.blob);
  if (!frames.length || reason === "manual" || reason === "local") {
    const now = await snap();
    if (now) frames = frames.concat([now.hi]).slice(-3);
  }
  if (!frames.length) { guideStop(false); return; }
  const blob = frames.length > 1 ? await collage(frames) : frames[0];
  await gsay("got", null, true);
  const k = KIND[G.kind] || KIND.other;
  const q = G.question || (G.lang === "hi" ? `कृपया ${G.fhi} पढ़कर बताइए।` : `Please read ${G.focusText}.`);
  const extra = { views: frames.length, searched: reason === "searched" ? 1 : 0, focus: G.focusText, retry: G.retry, gkind: G.kind,
                  log: { guided: reason, guide_ms: Math.round(performance.now() - G.startedAt), scouts: G.scoutN, views: frames.length } };
  G.on = false; G.stage = ""; paintGuide();
  setMode(k.mode);
  await ask(q, blob, extra);
}
$("#guide").addEventListener("click", () => { G.on ? guideStop(true) : guideStart(""); });
document.querySelectorAll("#chips button").forEach(b => b.addEventListener("click", e => {
  e.stopPropagation();
  if (G.on && G.stage === "target") { if (S.listening) { S.listening = false; try { rec.abort(); } catch (x) {} $("#mic").setAttribute("aria-pressed", "false"); } setTarget(b.dataset.say, b.dataset.kind); }
}));

/* Camera fallback (no live camera / permission denied): the phone's own camera app */
$("#file").addEventListener("change", async e => {
  const f = e.target.files && e.target.files[0]; e.target.value = "";
  const q = S.pendingQ; S.pendingQ = null;
  if (!f) return;
  const b = await fileToBlob(f);
  if (b) ask(q, b); else tell("Could not open that photo. Please try again.", "वह फ़ोटो नहीं खुली। फिर से कोशिश कीजिए।", "Error");
});

/* ---------- reply language ---------- */
const LANGS = ["auto", "hi", "en"], LANG_LABEL = { auto: "Auto", hi: "हिंदी", en: "English" };
function paintLang() { $("#langBtn").textContent = LANG_LABEL[S.lang]; $("#langBtn").setAttribute("aria-label", "Reply language: " + (S.lang === "hi" ? "Hindi" : S.lang === "en" ? "English" : "Auto")); }
$("#langBtn").addEventListener("click", () => {
  S.lang = LANGS[(LANGS.indexOf(S.lang) + 1) % 3]; paintLang(); persist();
  const t = S.lang === "hi" ? "अब जवाब हिंदी में" : S.lang === "en" ? "Replies in English" : "Replies in the language you speak";
  show(t, "Language"); say(t);
});
paintLang();

/* ---------- hidden study settings: tap the "Saathi" title 5 times, or open the link with #study ---------- */
let titleTaps = 0, titleT = null;
$("#title").addEventListener("click", () => { titleTaps++; clearTimeout(titleT); titleT = setTimeout(() => titleTaps = 0, 1500); if (titleTaps >= 5) { titleTaps = 0; openStudy(); } });
$("#closeStudy").addEventListener("click", () => { persist(); $("#study").close(); });
$("#study").addEventListener("close", persist);
function openStudy() { stopSpeech(); paintCond(); paintLog(); runChecks(); $("#study").showModal(); }
if (/study/i.test(location.hash)) setTimeout(openStudy, 300);
window.addEventListener("hashchange", () => { if (/study/i.test(location.hash)) openStudy(); });
document.querySelectorAll("[data-cond]").forEach(b => b.addEventListener("click", () => { S.cond = b.dataset.cond; paintCond(); persist(); }));
document.querySelectorAll("[data-checks]").forEach(b => b.addEventListener("click", () => { S.checks = +b.dataset.checks; paintCond(); persist(); }));
function paintCond() {
  document.querySelectorAll("[data-cond]").forEach(b => b.setAttribute("aria-pressed", b.dataset.cond === S.cond ? "true" : "false"));
  document.querySelectorAll("[data-checks]").forEach(b => b.setAttribute("aria-pressed", +b.dataset.checks === S.checks ? "true" : "false"));
  document.body.classList.toggle("vA", S.cond === "A");
  if (S.cond === "A" && G.on) guideStop(false);
  $("#condNote").textContent = S.cond === "A"
    ? "Version A is a plain AI assistant: long answers, no beeps, no confidence, no advice on retaking the photo. This is the baseline."
    : "Version B is Saathi: answers of 25 words or less, dangers first, the Guide button, and for Read and Money the AI checks several times " +
      "and compares: one beep = sure, two beeps = probably, one low tone = not sure (it will not guess on medicine or money).";
}
["#pid", "#phone", "#task"].forEach(s => $(s).addEventListener("change", persist));

async function runChecks() {
  const out = [];
  out.push(window.isSecureContext ? "✓ Secure (https) page" : "✗ Not https: camera and mic will not work. Open the https link.");
  out.push(cameraAlive() ? "✓ Live camera on" : "• Live camera off (taps will open the phone camera instead)");
  out.push((window.SpeechRecognition || window.webkitSpeechRecognition) ? "✓ Voice questions supported" : "✗ Voice questions not supported in this browser (use Chrome)");
  loadVoices();
  const hi = pickVoice("hi-IN"), en = pickVoice("en-IN");
  out.push(hi ? `✓ Hindi voice: ${hi.name}` : "✗ No Hindi voice found. Android: Settings › Text-to-speech › Google › install Hindi.");
  out.push(en ? `✓ English voice: ${en.name}` : "• No English voice listed yet");
  $("#checks").innerText = out.join("\n") + "\n• Server: checking…";
  try {
    const r = await fetch(API_BASE + "/health", { cache: "no-store" }); const j = await r.json();
    out.push(j.ok ? `✓ Server ready (${j.provider}: ${j.model})` : "✗ Server has no AI key. Set GEMINI_API_KEY on the server.");
  } catch (e) { out.push("✗ Server not reachable"); }
  $("#checks").innerText = out.join("\n");
}
$("#testHi").addEventListener("click", () => say("नमस्ते, मैं साथी हूँ। यह 500 रुपये का नोट है।"));
$("#testEn").addEventListener("click", () => say("Hello, I am Saathi. This is a 500 rupee note."));

/* ---------- study log + CSV ---------- */
function logRow(r) {
  S.log.push(Object.assign({
    n: S.log.length + 1, time: new Date().toISOString(),
    participant: $("#pid").value.trim(), condition: S.cond, task: $("#task").value.trim(), ui_lang: S.lang
  }, r));
  store.set("saathi_log", S.log);
  if ($("#study").open) paintLog();
}
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
function paintLog() {
  $("#logBody").innerHTML = S.log.slice().reverse().map(r =>
    `<tr><td>${r.n}</td><td>${esc(r.condition)}</td><td>${esc(r.mode)}</td><td>${esc(r.error ? "error" : r.conf)}</td><td>${esc(r.ms)}</td><td>${esc(r.q)}</td><td>${esc(r.answer || r.error)}</td></tr>`).join("");
  $("#logNote").textContent = S.log.length ? `${S.log.length} question(s) saved on this phone.` : "Nothing recorded yet.";
}
const COLS = [
  ["n", "n"], ["time", "timestamp"], ["participant", "participant"], ["condition", "version"], ["task", "task"], ["mode", "mode"],
  ["q", "question"], ["ui_lang", "language_setting"], ["lang", "reply_language"], ["answer", "answer"], ["detail", "detail"],
  ["conf", "confidence"], ["level", "level"], ["agree", "checks_agree"], ["checks", "checks"], ["hazard", "hazard"], ["ms", "response_time_ms"], ["modelMs", "model_time_ms"], ["model", "model"], ["guided", "guided"], ["guide_ms", "guide_time_ms"],
  ["scouts", "scout_looks"], ["views", "sides_sent"], ["retry", "retry"], ["photos", "photos_combined"], ["error", "error"]
];
function csv() {
  const cell = v => `"${String(v ?? "").replace(/"/g, '""')}"`;
  return "﻿" + COLS.map(c => c[1]).join(",") + "\r\n" + S.log.map(r => COLS.map(c => cell(r[c[0]])).join(",")).join("\r\n") + "\r\n";
}
$("#exportCsv").addEventListener("click", () => {
  if (!S.log.length) { $("#logNote").textContent = "Nothing to export yet."; return; }
  const name = `saathi_${($("#pid").value || "session").replace(/\W+/g, "_")}_${new Date().toISOString().slice(0, 10)}.csv`;
  try {
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([csv()], { type: "text/csv;charset=utf-8" }));
    a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    $("#logNote").textContent = `Downloaded ${name} (${S.log.length} rows).`;
  } catch (e) { $("#logNote").textContent = "The browser blocked the download."; }
});
let clearArm = false;
$("#clearLog").addEventListener("click", () => {
  if (!clearArm) { clearArm = true; $("#clearLog").textContent = "Tap again to clear"; setTimeout(() => { clearArm = false; $("#clearLog").textContent = "Clear log"; }, 2500); return; }
  clearArm = false; $("#clearLog").textContent = "Clear log"; S.log = []; store.set("saathi_log", []); paintLog();
});

// Wake the server early (free hosting sleeps when idle) so the first answer is fast.
fetch(API_BASE + "/health", { cache: "no-store" }).then(r => r.json()).then(j => {
  if (!j.ok) show("Saathi is not set up yet: the AI key is missing on the server.", "Setup");
}).catch(() => {});
/* ---------- vision levels ---------- */
// Short on purpose: the team explains the app in person; the phone only confirms.
const LV = {
  1: ["Level 1 is ready.", "लेवल 1 तैयार है।"],
  2: ["Level 2 is ready.", "लेवल 2 तैयार है।"],
  3: ["Level 3 is ready.", "लेवल 3 तैयार है।"],
};
const LV_ASK = ["How much of your sight have you lost? Please say thirty percent, eighty percent, or completely blind.",
                "आपकी नज़र कितनी कम है? कहिए: तीस प्रतिशत, अस्सी प्रतिशत, या बिल्कुल नहीं दिखता।"];
const LV_RETRY = ["Sorry, I didn't get that. Please say thirty percent, eighty percent, or completely blind.",
                  "माफ़ कीजिए, समझ नहीं आया। कहिए: तीस प्रतिशत, अस्सी प्रतिशत, या बिल्कुल नहीं दिखता।"];
const LV_NOMIC = ["I can't use the microphone. Touch the top of the screen for level one, the middle for level two, or the bottom for level three.",
                  "माइक्रोफ़ोन नहीं चल रहा। लेवल एक के लिए स्क्रीन के ऊपर, लेवल दो के लिए बीच में, और लेवल तीन के लिए नीचे छुइए।"];
const LV_DEFAULT = ["I'll start with level three.", "मैं लेवल तीन से शुरू कर रहा हूँ।"];
function applyLevel(lv, announce, byDefault) {
  S.lv = lv; persist();
  document.body.classList.remove("lv1", "lv2", "lv3"); document.body.classList.add("lv" + lv);
  $("#lvlBtn").textContent = "Level " + lv;
  document.querySelectorAll("[data-lvset]").forEach(b => b.setAttribute("aria-pressed", +b.dataset.lvset === lv ? "true" : "false"));
  if (announce) {
    SaathiGuide.buzz("tap");
    const pre = byDefault ? T(LV_DEFAULT[0], LV_DEFAULT[1]) + " " : "";
    tell(pre + LV[lv][0], pre + LV[lv][1], "Level " + lv);
  }
}
// Ask "how much of your sight have you lost?", listen, and switch straight to that level. Up to three tries;
// then Level 3, which needs no sight at all. Touching a band still works the whole time.
let pickRun = 0;
async function askLevelByVoice() {
  const run = ++pickRun;
  const open = () => run === pickRun && !$("#levelPick").hidden;
  for (let attempt = 0; attempt < 3; attempt++) {
    if (!open()) return;
    const q = attempt === 0 ? LV_ASK : LV_RETRY;
    show(T(q[0], q[1]), "Level");
    await sayP(T(q[0], q[1]));
    if (!open()) return;
    const { text, error } = await listenOnce(7000);
    if (!open()) return;
    if (/not-allowed|service-not-allowed|unsupported|audio-capture/.test(error)) { tell(LV_NOMIC[0], LV_NOMIC[1], "Level"); return; }
    const lv = SaathiGuide.parseLevel(text);
    if (lv) { chooseLevel(lv); return; }
  }
  if (open()) chooseLevel(3, true);
}
function chooseLevel(lv, byDefault) {
  pickRun++;
  if (S.onceRec) try { S.onceRec.abort(); } catch (e) {}
  S.listening = false;
  $("#levelPick").hidden = true;
  applyLevel(lv, true, byDefault);
}
// Every open starts here: three big bands (top = level 1, middle = 2, bottom = 3), so the level is always chosen, never
// carried over by surprise. Speech only works after a touch, so on opening "Say it" asks by voice; from the Level
// button (or "change level") the voice question starts by itself.
function showPicker(fresh) {
  if (G.on) guideStop(false);
  if (S.listening) stopListening();
  stopSpeech();
  $("#levelPick").hidden = false; $("#lpStart").hidden = !fresh;
  document.querySelectorAll("#levelPick [data-lv]").forEach(b => b.classList.toggle("last", +b.dataset.lv === S.lv));
  if (fresh) { const b = document.querySelector(`#levelPick [data-lv="${S.lv || 3}"]`); if (b) b.focus(); } else askLevelByVoice();
}
$("#lpStart").addEventListener("click", () => { $("#lpStart").hidden = true; askLevelByVoice(); });
document.querySelectorAll("#levelPick [data-lv]").forEach(b => b.addEventListener("click", () => chooseLevel(+b.dataset.lv)));
$("#lvlBtn").addEventListener("click", () => showPicker(false));
document.querySelectorAll("[data-lvset]").forEach(b => b.addEventListener("click", () => applyLevel(+b.dataset.lvset, false)));
if (!(window.SpeechRecognition || window.webkitSpeechRecognition)) document.body.classList.add("nosr");   // level 3 then keeps the big buttons for the guide
const urlLv = +(new URLSearchParams(location.search).get("level") || 0);   // a helper can set it up with ?level=3
if ([1, 2, 3].includes(urlLv)) applyLevel(urlLv, false);
else { if (S.lv) applyLevel(S.lv, false); else document.body.classList.add("lv1"); showPicker(true); }

paintCond();
})();
