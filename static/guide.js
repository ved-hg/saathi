/* Saathi guided camera helpers: quick checks of each camera frame ON THE PHONE (no AI, no internet),
   soft ticks and haptics. The Guide flow in app.js uses these between the AI "scout" looks.

   Per frame (about 5 times a second):
     light      whole frame, average brightness            -> "It's a bit dark here"
     movement   whole frame, share of pixels that changed  -> "Just hold it still"
     print      centre of the frame, density of strong edges (printed text has lots)
     sharpness  centre, how steep the edges are compared with how strong they are
                (does not depend on contrast, so a pale label and a dark label are judged the same)
     glare      centre, share of blown-out white pixels    -> "There's a shine on it"
*/
const SaathiGuide = (() => {
  "use strict";
  const FW = 160, FH = 120;          // whole frame, small
  const CW = 240, CH = 180;          // centre crop, at most 2x smaller than the camera (keeps blur visible)
  const T = {
    DARK: 45,          // mean brightness 0-255
    MOVE_DIFF: 28,     // a pixel "changed" if it differs by more than this from the last frame
    MOVE: 0.1,         // more than 10% of pixels changed = moving
    EDGE: 40,          // gradient above this = strong edge
    TEXT: 0.04,        // more than 4% strong-edge pixels in the centre = probably print
    SHARP: 0.3,        // sharpness ratio below this = blurred
    GLARE: 0.05,       // more than 5% blown-out pixels in the centre = glare
  };

  function toGray(rgba, n) {
    const g = new Uint8ClampedArray(n);
    for (let i = 0, j = 0; j < n; i += 4, j++) g[j] = (rgba[i] * 77 + rgba[i + 1] * 150 + rgba[i + 2] * 29) >> 8;
    return g;
  }

  // Is this small grey frame too dark to read? (Used before a tap-to-read photo, to switch the light on.)
  function isDark(full) {
    let sum = 0;
    for (let i = 0; i < full.length; i++) sum += full[i];
    return full.length > 0 && sum / full.length < T.DARK;
  }

  // full: FWxFH grey, prev: previous full frame (or null), crop: CWxCH grey of the centre.
  function analyze(full, prev, crop) {
    let sum = 0;
    for (let i = 0; i < full.length; i++) sum += full[i];
    const mean = sum / full.length;

    let moved = 0, sampled = 0;
    if (prev) for (let i = 0; i < full.length; i += 3) { sampled++; if (Math.abs(full[i] - prev[i]) > T.MOVE_DIFF) moved++; }
    const motion = sampled ? moved / sampled : 0;

    let edges = 0, gsum = 0, lsum = 0, hot = 0, area = 0;
    for (let y = 1; y < CH - 1; y++) for (let x = 1; x < CW - 1; x++) {
      const i = y * CW + x, c = crop[i];
      area++;
      if (c >= 250) hot++;
      const g = Math.abs(crop[i + 1] - crop[i - 1]) + Math.abs(crop[i + CW] - crop[i - CW]);
      if (g > T.EDGE) {
        edges++; gsum += g;
        lsum += Math.abs(4 * c - crop[i - 1] - crop[i + 1] - crop[i - CW] - crop[i + CW]);
      }
    }
    const edge = edges / area, sharp = gsum ? lsum / gsum : 0, glare = hot / area;
    const dark = mean < T.DARK, text = edge > T.TEXT;
    const q = dark ? 0 :
      0.35 * Math.min(1, edge / 0.1) + 0.35 * Math.min(1, sharp / 0.45) +
      0.2 * (1 - Math.min(1, motion / 0.3)) + 0.1 * (1 - Math.min(1, glare / 0.1));
    return {
      mean, dark, motion, moving: motion > T.MOVE, edge, text,
      sharp, blurry: text && sharp < T.SHARP, glare, glary: glare > T.GLARE, q,
    };
  }

  /* ---------- sound: soft ticks that come from the side to move to ---------- */
  let ac = null;
  function ctx() {
    if (!ac) { const AC = window.AudioContext || window.webkitAudioContext; if (AC) ac = new AC(); }
    if (ac && ac.state === "suspended") ac.resume();
    return ac;
  }
  function note(freq, at, dur, gain, pan, type) {
    const a = ctx(); if (!a) return;
    const t = a.currentTime + at, o = a.createOscillator(), g = a.createGain();
    o.type = type || "sine"; o.frequency.value = freq;
    g.gain.setValueAtTime(0.0001, t);
    g.gain.exponentialRampToValueAtTime(gain, t + 0.008);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    let n = o.connect(g);
    if (pan && a.createStereoPanner) { const p = a.createStereoPanner(); p.pan.value = Math.max(-1, Math.min(1, pan)); n = n.connect(p); }
    n.connect(a.destination); o.start(t); o.stop(t + dur + 0.02);
  }
  // q 0..1: higher and a little louder when closer to a good photo. pan -1 left .. +1 right.
  function tick(q, pan) { try { note(420 + 520 * q, 0, 0.045, 0.08 + 0.1 * q, pan, "triangle"); } catch (e) {} }
  function chime(kind) {
    try {
      if (kind === "found") { note(523, 0, 0.18, 0.18); note(659, 0.12, 0.22, 0.18); }
      else if (kind === "done") { note(523, 0, 0.16, 0.2); note(659, 0.11, 0.16, 0.2); note(784, 0.22, 0.3, 0.2); }
      else if (kind === "wrong") { note(392, 0, 0.2, 0.18); note(330, 0.16, 0.28, 0.18); }
    } catch (e) {}
  }

  /* ---------- haptics: only three feelings, nothing to memorise ----------
       tap    a tiny tick: "I felt your touch" (photo, mode, holding the help strip)
       pulse  while guiding: short pulses that get FASTER and STRONGER as the thing gets closer to the right spot
              (the voice says which way; the pulses say "warmer")
       there  one long, strong buzz: you are there, hold still. Then quiet, so the buzz does not shake the photo.
     Android Chrome vibrates; iPhone browsers have no vibration API, so on iOS 18+ each pulse becomes one light tap. */
  const HAPTIC = {
    tap: [30],
    there: [380],
  };
  const hasNav = typeof navigator !== "undefined";
  const canVibrate = hasNav && typeof navigator.vibrate === "function";
  const isIOS = hasNav && (/iP(hone|ad|od)/.test(navigator.userAgent || "") ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1));
  let iosSwitch = null;
  function iosTap() {
    try {
      if (!iosSwitch) {
        const l = document.createElement("label"); l.setAttribute("aria-hidden", "true");
        l.style.cssText = "position:fixed;left:-200px;top:-200px;opacity:0;pointer-events:none";
        const i = document.createElement("input"); i.type = "checkbox"; i.setAttribute("switch", ""); i.tabIndex = -1;
        l.appendChild(i); document.body.appendChild(l); iosSwitch = l;
      }
      iosSwitch.click();
    } catch (e) {}
  }
  function pattern(p) {
    if (!p) return;
    p = Array.isArray(p) ? p : [p];
    if (canVibrate) { try { navigator.vibrate(p); } catch (e) {} return; }
    if (!isIOS) return;
    let t = 0;
    for (let k = 0; k < p.length; k += 2) { setTimeout(iosTap, t); t += (p[k] || 0) + (p[k + 1] || 0); }
  }
  function buzz(kind) { pattern(HAPTIC[kind]); }
  // closeness 0..1 -> a pulse from 15 ms (far) to 55 ms (nearly there); the caller sets how often (faster when closer).
  function pulse(closeness) { const c = Math.max(0, Math.min(1, closeness || 0)); pattern([Math.round(15 + 40 * c)]); }

  /* ---------- steering: where is the thing, and which one move fixes it first ----------
     r = scout reply. r.box = [ymin, xmin, ymax, xmax] on a 0-1000 grid (Gemini's box format), when the AI gave one.
     Without a box we fall back to the scout's thirds. Big offsets are fixed first, then "too close",
     then small offsets, then "too far" (moving closer also enlarges any offset, so centre it first).
     minSize: how big the thing must be in the picture before it counts as close enough (0.3 normally; a retry
     after a "not sure" answer asks for more, so the small print comes out bigger). */
  function steer(r, minSize) {
    if (!r || !r.found) return { dir: "", big: false, posOk: false, size: null };
    let cx = 0.5, cy = 0.5, w = 0, h = 0, hasBox = false;
    const b = r.box;
    if (Array.isArray(b) && b.length === 4 && b.every(v => typeof v === "number")) {
      const [y0, x0, y1, x1] = b.map(v => Math.max(0, Math.min(1000, v)) / 1000);
      w = x1 - x0; h = y1 - y0;
      if (w > 0.02 && h > 0.02) { hasBox = true; cx = (x0 + x1) / 2; cy = (y0 + y1) / 2; }
    }
    if (!hasBox) {
      cx = r.horizontal === "left" ? 0.2 : r.horizontal === "right" ? 0.8 : 0.5;
      cy = r.vertical === "top" ? 0.2 : r.vertical === "bottom" ? 0.8 : 0.5;
    }
    const dx = cx - 0.5, dy = cy - 0.5, size = hasBox ? Math.max(w, h) : null;
    const tooClose = r.distance === "too_close" || (hasBox && w > 0.96 && h > 0.96);
    const tooFar = !tooClose && (r.distance === "too_far" || (hasBox && size < (minSize || 0.3)));
    let dir = "", big = false;
    if (Math.abs(dx) > 0.26) { dir = dx < 0 ? "left" : "right"; big = true; }
    else if (Math.abs(dy) > 0.28) { dir = dy < 0 ? "up" : "down"; big = true; }
    else if (tooClose) dir = "back";
    else if (Math.abs(dx) > 0.16) dir = dx < 0 ? "left" : "right";   // a little off-centre is fine: the photo is
    else if (Math.abs(dy) > 0.18) dir = dy < 0 ? "up" : "down";      // full size, so fewer tiny corrections
    else if (tooFar) { dir = "closer"; big = size !== null && size < 0.18; }
    return { dir, big, posOk: !dir, dx, dy, size, hasBox };
  }

  /* ---------- understanding a spoken answer ---------- */
  const DEV = s => String(s || "").replace(/[०-९]/g, d => "०१२३४५६७८९".indexOf(d));
  const LV_WORD = { one: 1, won: 1, "1": 1, ek: 1, "एक": 1, "वन": 1, first: 1,
                    two: 2, to: 2, too: 2, "2": 2, do: 2, "दो": 2, "टू": 2, second: 2,
                    three: 3, tree: 3, free: 3, "3": 3, teen: 3, "तीन": 3, "थ्री": 3, third: 3 };
  const NUM_LATIN = { ten: 10, twenty: 20, thirty: 30, forty: 40, fifty: 50, sixty: 60, seventy: 70, eighty: 80, ninety: 90,
                      hundred: 100, tees: 30, chalis: 40, pachas: 50, saath: 60, sattar: 70, assi: 80, nabbe: 90, sau: 100 };
  const NUM_DEV = { "बीस": 20, "तीस": 30, "चालीस": 40, "पचास": 50, "साठ": 60, "सत्तर": 70, "अस्सी": 80, "नब्बे": 90, "सौ": 100,
                    "थर्टी": 30, "फोर्टी": 40, "फिफ्टी": 50, "सिक्स्टी": 60, "सेवेंटी": 70, "एटी": 80, "एट्टी": 80, "नाइंटी": 90, "हंड्रेड": 100 };
  // Level from what the person said: "level two", "30 percent", "completely blind", "बिल्कुल नहीं दिखता". 0 = not understood.
  // Percentages are how much sight is LOST: up to about 50% = level 1, up to about 90% = level 2, more = level 3.
  function parseLevel(text) {
    const t = " " + DEV(text).toLowerCase().replace(/[.,!?।"']/g, " ").replace(/\s+/g, " ") + " ";
    const lv = t.match(/(?:level|lebel|leval|labal|लेवल|स्तर)\s*(one|won|first|two|too|to|second|three|tree|free|third|1|2|3|ek|do|teen|एक|दो|तीन|वन|टू|थ्री)(?=\s)/);
    if (lv && LV_WORD[lv[1]]) return LV_WORD[lv[1]];
    let n = null;
    const dg = t.match(/(\d{1,3})\s*(%|percent|per cent|pratishat|प्रतिशत|परसेंट|पर्सेंट)?/);
    if (dg) {
      const v = +dg[1];
      if (dg[2] || v >= 10) n = v;
      else if (v >= 1 && v <= 3) return v;
    }
    if (n === null) for (const [w, v] of Object.entries(NUM_LATIN)) if (new RegExp("\\b" + w + "\\b").test(t)) { n = v; break; }
    if (n === null) for (const [w, v] of Object.entries(NUM_DEV)) if (t.includes(w)) { n = v; break; }
    if (n !== null && n > 0) return n <= 55 ? 1 : n < 95 ? 2 : 3;
    if (/(low vision|very little|very low|hardly|barely|mostly blind|severe|blurry|blurred|bahut kam|बहुत कम|धुंधला|ज़्यादा नहीं|ज्यादा नहीं)/.test(t)) return 2;
    if (/(partial|partly|a little|little bit|some sight|slightly|mild|thoda|thora|थोड़ा|थोडा|कुछ कुछ|कुछ-कुछ)/.test(t)) return 1;
    if (/(complete|completely|fully|totally|total|no sight|cannot see|can't see|cant see|can not see|nothing|zero|bilkul|poora|pura|\bblind\b|बिल्कुल|बिलकुल|पूरा|पूरी तरह|कुछ नहीं|नहीं दिखता|अंधा|अंधी|ब्लाइंड|कंप्लीट)/.test(t)) return 3;
    return 0;
  }
  // A phone number from speech: digits only (with a leading + kept). "" if it does not look like a number.
  function parsePhone(text) {
    const t = DEV(text);
    const plus = /^\s*\+/.test(t) || /\bplus\b/i.test(t);
    const d = t.replace(/\D/g, "");
    if (d.length < 10 || d.length > 13) return "";
    return (plus ? "+" : "") + d;
  }

  return { analyze, isDark, toGray, tick, chime, buzz, pulse, pattern, steer, parseLevel, parsePhone, HAPTIC, FW, FH, CW, CH, T };
})();
if (typeof module !== "undefined") module.exports = SaathiGuide;
