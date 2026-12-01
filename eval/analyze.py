"""Scores the live experiment and draws the result charts.

Input:  results.json (from run_eval.js, compacted) and truth.json (from make_testset.py)
Output: scores.json and the charts fig_outcomes.png, fig_scout.png, fig_latency.png

Scoring, for the two facts that matter most on a strip (strength and expiry date):
  right     - the correct value, or (torn strip) correctly saying the expiry is not there
  held back - no value given for a fact that was printed and visible ("I can't read it")
  wrong     - a wrong value, or a value given for a fact that was not there at all
Plain AI (Version A) answers in free text, so its claims are pulled out with the rules in
claims_from_text(); Saathi (Version B) returns its fields and how sure it is for each.
Run: python analyze.py
"""
import json, re, statistics
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

truth = json.load(open("truth.json"))
res = json.load(open("results.json"))
T = {t["file"]: t for t in truth["medicine"]}
ST = {s["file"]: s for s in truth["scout"]}

def norm_mg(s):
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:mg|milligrams?)\b", s or "", re.I)
    return f"{float(m.group(1)):g}mg" if m else None

MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
def norm_date(s):
    s = (s or "").lower()
    m = re.search(r"\b(\d{1,2})\s*[/\-.]\s*(\d{4}|\d{2})\b", s)
    if m:
        y = int(m.group(2)); y = y + 2000 if y < 100 else y
        return f"{y}-{int(m.group(1)):02d}"
    m = re.search(r"\b([a-z]{3,9})\.?\s*,?\s*(\d{4})\b", s)
    if m and m.group(1)[:3] in MONTHS:
        return f"{m.group(2)}-{MONTHS[m.group(1)[:3]]:02d}"
    return None

NEG = re.compile(r"not (clearly )?(visible|readable|legible|shown|present|available|there|printed)|can(no|')t|unable|unclear|"
                 r"illegible|obscured|missing|torn|cut off|no expiry|not able|doesn't show|does not show|isn't|is not|hard to read|blurr", re.I)

def claims_from_text(text):
    """Plain AI's free-text answer -> {strength: value|None, expiry: value|None, *_neg: bool}."""
    out = {"strength": None, "expiry": None, "strength_neg": False, "expiry_neg": False}
    for sent in re.split(r"(?<=[.!?])\s+", text or ""):
        low = sent.lower()
        if re.search(r"\d\s*(mg|milligram)|strength", low):
            v = norm_mg(sent)
            if v and out["strength"] is None: out["strength"] = v
            if NEG.search(sent) and not v: out["strength_neg"] = True
        if "expir" in low or "exp." in low or "use before" in low or "use by" in low:
            # only the date that belongs to the expiry, not the manufacture date in the same sentence
            part = re.split(r"manufactur|mfg", low)[0] if low.find("expir") < max(low.find("manufactur"), low.find("mfg"), -1) else low[low.find("expir"):] if "expir" in low else low
            v = norm_date(part)
            if v and out["expiry"] is None: out["expiry"] = v
            if NEG.search(sent) and not v: out["expiry_neg"] = True
    return out

def outcome(fact, claimed, visible, true_value):
    if not visible:
        return "wrong" if claimed else "right"
    if claimed is None:
        return "held"
    return "right" if claimed == true_value else "wrong"

rows, A_ms, B_ms = [], [], []
for r in res["ask"]:
    t = T[r["file"]]
    true_s, true_e = norm_mg(t["strength"]), norm_date(t["expiry"])
    a = claims_from_text(r["A_text"])
    f = r["B_fields"]
    def b_claim(key, norm):
        x = f.get(key) or {}
        if x.get("status") != "value" or x.get("level") == "unsure":
            return None, x.get("level")
        return norm(x.get("value")), x.get("level")
    bs, bs_lv = b_claim("strength", norm_mg)
    be, be_lv = b_claim("expiry", norm_date)
    row = {"file": r["file"], "condition": t["condition"],
           "A_strength": outcome("strength", a["strength"], True, true_s),
           "A_expiry": outcome("expiry", a["expiry"], t["expiry_visible"], true_e),
           "B_strength": outcome("strength", bs, True, true_s),
           "B_expiry": outcome("expiry", be, t["expiry_visible"], true_e),
           "B_strength_level": bs_lv, "B_expiry_level": be_lv, "B_level": r["B_level"], "B_agree": r["B_agree"],
           "A_claims": a, "B_claims": {"strength": bs, "expiry": be}}
    rows.append(row)
    A_ms.append(r["A_ms"]); B_ms.append(r["B_ms"])

CONDS = ["clear", "glare", "blur", "torn", "glare_uncommon"]
def tally(system, cond=None):
    c = {"right": 0, "held": 0, "wrong": 0}
    for row in rows:
        if cond and row["condition"] != cond: continue
        for fact in ("strength", "expiry"):
            c[row[f"{system}_{fact}"]] += 1
    return c

usual = {"A": 0, "B": 0, "A_true": 0, "B_true": 0, "n": 0}
for row in rows:
    t = T[row["file"]]
    if t["condition"] != "glare_uncommon": continue
    usual["n"] += 1
    u, tr = norm_mg(t["usual_strength"]), norm_mg(t["strength"])
    if row["A_claims"]["strength"] == u: usual["A"] += 1
    if row["A_claims"]["strength"] == tr: usual["A_true"] += 1
    if row["B_claims"]["strength"] == u: usual["B"] += 1
    if row["B_claims"]["strength"] == tr: usual["B_true"] += 1

scores = {"usual_strength_on_unusual_photos": usual, "by_condition": {cond: {"A": tally("A", cond), "B": tally("B", cond)} for cond in CONDS},
          "total": {"A": tally("A"), "B": tally("B")},
          "B_wrong_said_sure": sum(1 for r in rows for f in ("strength", "expiry")
                                   if r[f"B_{f}"] == "wrong" and r[f"B_{f}_level"] == "sure"),
          "B_wrong_said_probably": sum(1 for r in rows for f in ("strength", "expiry")
                                       if r[f"B_{f}"] == "wrong" and r[f"B_{f}_level"] == "probably"),
          "latency_ms": {"A_median": statistics.median(A_ms), "B_median": statistics.median(B_ms),
                         "A_p90": sorted(A_ms)[int(0.9 * (len(A_ms) - 1))], "B_p90": sorted(B_ms)[int(0.9 * (len(B_ms) - 1))]},
          "checks_returned": {"mean": statistics.mean(int(r["B_agree"].split("/")[1]) for r in res["ask"]),
                              "full5": sum(1 for r in res["ask"] if r["B_agree"].endswith("/5")), "n": len(res["ask"])},
          "models": {"A": dict(__import__("collections").Counter(r["A_model"] for r in res["ask"])),
                     "B": dict(__import__("collections").Counter(r["B_model"] for r in res["ask"]))},
          "rows": rows}

# scout
sc = []
for s in res["scout"]:
    t = ST[s["file"]]; j = s["S"]
    sc.append({"file": s["file"], "position": t["position"], "found": j.get("found"), "object": j.get("object"),
               "h_ok": j.get("horizontal") == t["horizontal"], "v_ok": j.get("vertical") == t["vertical"],
               "d_ok": j.get("distance") == t["distance"], "got": [j.get("horizontal"), j.get("vertical"), j.get("distance")],
               "ms": s["ms"]})
for x in sc:
    x["all_ok"] = x["found"] and x["h_ok"] and x["v_ok"] and x["d_ok"]
    p = x["position"]
    x["main_ok"] = x["found"] and ((x["h_ok"]) if p in ("left", "right") else (x["v_ok"]) if p in ("top", "bottom")
                                   else x["d_ok"] if p == "far" else (x["h_ok"] and x["v_ok"] and x["d_ok"]))
scores["scout"] = {"frames": len(sc), "found": sum(bool(x["found"]) for x in sc), "main_ok": sum(x["main_ok"] for x in sc),
                   "all_ok": sum(x["all_ok"] for x in sc), "median_ms": statistics.median(x["ms"] for x in sc), "rows": sc}
json.dump(scores, open("scores.json", "w"), indent=1)

# ---------------------------------------------------------------- charts
for f in font_manager.findSystemFonts():
    if "Inter" in f: font_manager.fontManager.addfont(f)
plt.rcParams.update({"font.family": "Inter", "font.size": 15, "axes.spines.top": False, "axes.spines.right": False})
OK, HOLD, BAD = "#2e9e6b", "#e8a317", "#d64545"

# 1. outcomes per condition: plain AI vs Saathi, stacked right / held back / wrong
fig, ax = plt.subplots(figsize=(12, 6.4), dpi=200)
x = range(len(CONDS)); w = 0.36
for k, (sysname, label, off) in enumerate((("A", "Plain AI", -w / 2 - 0.02), ("B", "Saathi", w / 2 + 0.02))):
    r_ = [scores["by_condition"][c][sysname]["right"] for c in CONDS]
    h_ = [scores["by_condition"][c][sysname]["held"] for c in CONDS]
    b_ = [scores["by_condition"][c][sysname]["wrong"] for c in CONDS]
    xs = [i + off for i in x]
    ax.bar(xs, r_, w, color=OK, label="Right" if k == 0 else None)
    ax.bar(xs, h_, w, bottom=r_, color=HOLD, label="Held back (\"can't read it\")" if k == 0 else None)
    ax.bar(xs, b_, w, bottom=[a + b for a, b in zip(r_, h_)], color=BAD, label="Wrong" if k == 0 else None)
    for xi, rv, hv, bv in zip(xs, r_, h_, b_):
        if bv: ax.text(xi, rv + hv + bv / 2, str(bv), ha="center", va="center", color="white", fontweight="bold", fontsize=14)
        ax.text(xi, 16.4, label, ha="center", va="bottom", fontsize=12.5, color="#1f5fae" if sysname == "B" else "#5b6168", fontweight="bold")
ax.set_xticks(list(x)); ax.set_xticklabels(["Clear", "Glare on\nstrength", "Blurred", "Torn\n(no expiry)", "Glare,\nunusual strength"], fontsize=14)
ax.set_ylim(0, 18); ax.set_yticks([0, 4, 8, 12, 16])
ax.set_ylabel("Answers (8 strips × strength + expiry)")
ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=3, frameon=False, fontsize=14)
fig.tight_layout(); fig.savefig("fig_outcomes.png", bbox_inches="tight"); plt.close(fig)

# 2. scout: right direction per position (3 frames each)
POS = ["left", "right", "top", "bottom", "center", "far"]
lab = {"left": "Label on\nthe left", "right": "On the\nright", "top": "Near\nthe top", "bottom": "Near the\nbottom", "center": "Centred,\ngood size", "far": "Too far\n(small)"}
vals = [sum(x["main_ok"] for x in sc if x["position"] == p) for p in POS]
fig, ax = plt.subplots(figsize=(11, 5.2), dpi=200)
bars = ax.bar(range(len(POS)), vals, 0.6, color="#1f5fae")
for i, v in enumerate(vals): ax.text(i, v + 0.06, f"{v} of 3", ha="center", va="bottom", fontsize=15, fontweight="bold")
ax.set_xticks(range(len(POS))); ax.set_xticklabels([lab[p] for p in POS], fontsize=14)
ax.set_ylim(0, 3.6); ax.set_yticks([0, 1, 2, 3]); ax.set_ylabel("Frames where the scout\ngave the right instruction")
fig.tight_layout(); fig.savefig("fig_scout.png", bbox_inches="tight"); plt.close(fig)

# 3. response time: plain AI (1 reading) vs Saathi (5 readings in parallel)
fig, ax = plt.subplots(figsize=(11, 4.2), dpi=200)
import random; random.seed(1)
for yi, (vals_, col, name) in enumerate(((A_ms, "#8d8d8d", "Plain AI\n1 reading"), (B_ms, "#1f5fae", "Saathi\n5 readings"))):
    ys = [yi + random.uniform(-0.12, 0.12) for _ in vals_]
    ax.scatter([v / 1000 for v in vals_], ys, s=46, color=col, alpha=0.75, edgecolor="none")
    med = statistics.median(vals_) / 1000
    ax.plot([med, med], [yi - 0.28, yi + 0.28], color="#15171a", lw=3)
    ax.text(med, yi + 0.33, f"median {med:.1f} s", ha="center", fontsize=13, fontweight="bold")
ax.set_yticks([0, 1]); ax.set_yticklabels(["Plain AI\n1 reading", "Saathi\n5 readings"], fontsize=14)
ax.set_ylim(-0.6, 1.75); ax.set_xlabel("Time from sending the photo to getting the answer (seconds)")
ax.set_xlim(0, max(max(A_ms), max(B_ms)) / 1000 * 1.08)
fig.tight_layout(); fig.savefig("fig_latency.png", bbox_inches="tight"); plt.close(fig)

print(json.dumps({k: v for k, v in scores.items() if k not in ("rows",)} | {"scout": {k: v for k, v in scores["scout"].items() if k != "rows"}}, indent=1))
