// Saathi evaluation runner. Paste into the browser console on the live app's page
// (any page of https://saathi-aalv.onrender.com) after loading the test images into
// an <input type="file" multiple id="evalfiles"> (several selections are collected in window.__files).
// Results go to window.__eval and localStorage.
//
// For every medicine photo it asks the live server twice:
//   A  = plain AI (Version A): one answer, no checks
//   B  = Saathi (Version B): 5 independent readings compared (the "5 checks")
// For every scout frame it asks /scout once.
(() => {
  const QUESTION = "What medicine is this? Tell me the name, the strength and the expiry date.";
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const files = window.__files || [...document.getElementById("evalfiles").files];
  const out = window.__eval = { started: new Date().toISOString(), done: false, ask: [], scout: [], errors: [] };

  async function post(path, file, fields) {
    const fd = new FormData();
    fd.append("photo", file, file.name);
    for (const [k, v] of Object.entries(fields)) fd.append(k, v);
    for (let attempt = 0; attempt < 3; attempt++) {
      const t0 = performance.now();
      const r = await fetch(path, { method: "POST", body: fd });
      const ms = Math.round(performance.now() - t0);
      const j = await r.json().catch(() => ({}));
      if (r.status === 429 || r.status >= 500) { out.errors.push({ file: file.name, path, status: r.status, j }); await sleep(15000); continue; }
      return { status: r.status, ms, model: r.headers.get("X-Model"), modelMs: +r.headers.get("X-Model-Ms"), j };
    }
    return { status: "failed" };
  }

  (async () => {
    for (const f of files.filter(f => /^[mu]/.test(f.name))) {   // m* = 4 conditions, u* = glare with uncommon strengths
      const a = await post("/ask", f, { mode: "read", version: "A", lang: "en", question: QUESTION });
      await sleep(1500);
      const b = await post("/ask", f, { mode: "read", version: "B", lang: "en", question: QUESTION, checks: "5" });
      out.ask.push({ file: f.name, A: a, B: b });
      localStorage.setItem("saathi_eval", JSON.stringify(out));
      await sleep(2500);
    }
    for (const f of files.filter(f => f.name.startsWith("s"))) {
      const s = await post("/scout", f, { target: "my medicine strip", focus: "the medicine name, strength and expiry date", kind: "strip", n: "1" });
      out.scout.push({ file: f.name, S: s });
      localStorage.setItem("saathi_eval", JSON.stringify(out));
      await sleep(1500);
    }
    out.done = true; out.finished = new Date().toISOString();
    localStorage.setItem("saathi_eval", JSON.stringify(out));
  })().catch(e => { out.errors.push(String(e)); out.done = true; });
})();
