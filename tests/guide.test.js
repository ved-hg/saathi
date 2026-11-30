// On-phone frame checks on synthetic frames. Run: node tests/guide.test.js
const G = require("../static/guide.js");
const { FW, FH, CW, CH } = G;

// A grey scene; "print" = dark strokes on a white label in the centre.
function scene(W, H, { label = true, scale = 1, blur = 0, glare = 0, shift = 0, bg = 110 } = {}) {
  let g = new Float32Array(W * H);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const X = x + shift;
    let v = bg + 25 * Math.sin(X / 7) * Math.cos(y / 9);                      // textured background
    const inLabel = label && x > W * 0.15 && x < W * 0.85 && y > H * 0.2 && y < H * 0.8;
    if (inLabel) v = ((X >> 1) % 4 === 0 && (y >> 2) % 3 !== 0) ? 35 : 225;  // letter-like strokes
    if (inLabel && glare && y < H * (0.2 + 0.6 * glare)) v = 255;
    g[y * W + x] = v * scale;
  }
  for (let r = 0; r < blur; r++) {
    const n = new Float32Array(W * H);
    for (let y = 1; y < H - 1; y++) for (let x = 1; x < W - 1; x++) {
      let s = 0; for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) s += g[(y + dy) * W + x + dx];
      n[y * W + x] = s / 9;
    }
    g = n;
  }
  return Uint8ClampedArray.from(g);
}
const frame = o => [scene(FW, FH, o), scene(CW, CH, o)];

let fail = 0;
function expect(name, cond, a) {
  if (!cond) fail++;
  const f = k => typeof a[k] === "number" ? a[k].toFixed(2) : a[k];
  console.log(`${cond ? "PASS" : "FAIL"}  ${name.padEnd(26)} q=${f("q")} edge=${f("edge")} sharp=${f("sharp")} glare=${f("glare")} motion=${f("motion")} mean=${f("mean")}`);
}

let [f, c] = frame({});
let a = G.analyze(f, f, c);
expect("sharp print, steady", a.text && !a.blurry && !a.glary && !a.moving && !a.dark && a.q > 0.8, a);
const good = a.q;

[f, c] = frame({ blur: 3 }); a = G.analyze(f, f, c);
expect("blurred print", a.blurry, a);

[f, c] = frame({ glare: 0.4 }); a = G.analyze(f, f, c);
expect("glare on the label", a.glary, a);

[f, c] = frame({ scale: 0.3 }); a = G.analyze(f, f, c);
expect("too dark", a.dark && a.q === 0, a);

[f, c] = frame({ label: false }); a = G.analyze(f, f, c);
expect("no print in the centre", !a.text && a.q < good, a);

const [f2] = frame({ shift: 6 });
[f, c] = frame({}); a = G.analyze(f2, f, c);
expect("phone shaking", a.moving, a);

const [f3] = frame({ shift: 1 });
[f, c] = frame({}); a = G.analyze(f3, f, c);
expect("tiny tremor is not shaking", !a.moving, a);

[f, c] = frame({ scale: 0.75 }); a = G.analyze(f, f, c);
expect("dimmer label still sharp", !a.blurry && !a.dark, a);

[f, c] = frame({ blur: 3 }); const b = G.analyze(f, f, c);
expect("blur lowers quality", b.q < good, b);

console.log(fail ? `${fail} failed` : "all passed");
process.exit(fail ? 1 : 0);
