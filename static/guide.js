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

  /* ---------- haptics (Android Chrome; iPhone browsers do not allow vibration) ---------- */
  const HAPTIC = {
    start: [20],                  // guide started
    closer: [12],                 // a small tap: getting closer
    ontarget: [18, 70, 18],       // soft double tap: it is in the right place
    done: [30, 60, 30, 60, 140],  // photo taken, checking now
    wrong: [120, 90, 120],        // this is not the thing you asked for
  };
  function buzz(kind) { try { navigator.vibrate && navigator.vibrate(HAPTIC[kind] || 0); } catch (e) {} }

  return { analyze, toGray, tick, chime, buzz, FW, FH, CW, CH, T };
})();
if (typeof module !== "undefined") module.exports = SaathiGuide;
