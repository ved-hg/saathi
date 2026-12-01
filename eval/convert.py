"""Turns the compact rows copied out of the browser into results.json for analyze.py."""
import json
def ask_rows(path):
    out = []
    for r in json.load(open(path)):
        (file, a_text, a_ms, a_model, a_status, b_text, b_level, b_agree, b_checks, nm, st, ex, b_ms, b_model, b_status) = r
        f = lambda x: None if x is None else {"status": x[0], "value": x[1], "level": x[2], "agree": x[3]}
        out.append({"file": file, "A_text": a_text, "A_ms": a_ms, "A_model": a_model, "A_status": a_status,
                    "B_text": b_text, "B_level": b_level, "B_agree": b_agree, "B_checks": b_checks,
                    "B_fields": {"name": f(nm), "strength": f(st), "expiry": f(ex)}, "B_ms": b_ms, "B_model": b_model, "B_status": b_status})
    return out
ask = ask_rows("raw_ask_main.json")
try: ask += ask_rows("raw_ask_extra.json")
except FileNotFoundError: pass
scout = [{"file": r[0], "ms": r[2], "model": r[3], "S": {"found": r[4], "object": r[5], "match": r[6], "horizontal": r[7],
          "vertical": r[8], "distance": r[9], "parts": r[10].split("+") if r[10] else [], "next": r[11]}}
         for r in json.load(open("raw_scout.json"))]
json.dump({"run": "live app saathi-aalv.onrender.com, 1 Dec 2026", "ask": ask, "scout": scout}, open("results.json", "w"), indent=1)
print(len(ask), "answers,", len(scout), "scout frames")
