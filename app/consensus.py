"""Saathi's 5 checks (from the Candor design).

One AI answer can be confidently wrong: it may "read" a strength or an expiry date that is
hidden under glare. So for Read and Money, the server asks the AI several times independently,
compares the key facts (medicine name, strength, expiry date, note value, main text) and only
states what most checks agree on:

    sure      most checks agree            -> said plainly, 1 beep
    probably  a smaller majority agrees    -> "probably ...", 2 beeps
    not sure  the checks disagree          -> on medicine / money / food: no guess, says what the
                                              checks disagreed on and how to retake; 1 low tone

Pure Python, no network: unit-tested in tests/test_consensus.py.
"""
from __future__ import annotations

import datetime as _dt
import math
import re
from collections import Counter
from difflib import SequenceMatcher

FIELDS = ("name", "strength", "expiry", "value", "text")
KEY_FIELDS = {
    "medicine": ("name", "strength", "expiry"),
    "food": ("name", "expiry"),
    "money": ("value",),
    "product": ("name",),          # a bulb, battery, soap...: its name; no strength, no expiry (falls back to text)
    "document": ("text",),
    "sign": ("text",),
    "other": ("text",),
}
KINDS = tuple(KEY_FIELDS)
HIGH_STAKES = {"medicine", "money", "food"}
REASONS = ("none", "glare", "blur", "cut_off", "dark", "small_print", "folded", "other")
ORDER = {"unsure": 0, "probably": 1, "sure": 2}

MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8,
          "sep": 9, "oct": 10, "nov": 11, "dec": 12}
MONTH_NAME = {
    "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September",
           "October", "November", "December"],
    "hi": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर",
           "नवंबर", "दिसंबर"],
}

_EMPTY = {"", "none", "null", "n/a", "na", "-", "unknown", "not visible", "not readable", "unreadable",
          "not applicable", "nil", "not found", "not clear", "unclear"}
_NAME_FILLER = {"tablet", "tablets", "tab", "tabs", "ip", "bp", "usp", "capsule", "capsules", "cap", "caps",
                "syrup", "suspension", "injection", "drops", "cream", "ointment", "gel", "strip", "the"}
_WORD_NUM = {"ten": "10", "twenty": "20", "fifty": "50", "one hundred": "100", "hundred": "100",
             "two hundred": "200", "five hundred": "500", "two thousand": "2000"}


# ---------------------------------------------------------------- normalising one field
def clean(v) -> str:
    s = re.sub(r"\s+", " ", str(v if v is not None else "")).strip()
    return "" if s.lower().strip(" .:") in _EMPTY else s


def _year(y: str) -> int:
    n = int(y)
    return 2000 + n if n < 100 else n


def norm_strength(s: str) -> str:
    t = s.lower().replace("µ", "mc").replace("μ", "mc")
    t = re.sub(r"milli\s?grams?", "mg", t)
    t = re.sub(r"micro\s?grams?", "mcg", t)
    t = re.sub(r"milli\s?lit(er|re)s?", "ml", t)
    pairs = re.findall(r"(\d+(?:\.\d+)?)\s*(mcg|mg|gm|g|ml|iu|%|units?)(?![a-z])", t)
    if pairs:
        out = []
        for num, unit in pairs:
            unit = "g" if unit == "gm" else "unit" if unit.startswith("unit") else unit
            out.append(f"{float(num):g}{unit}")
        return "+".join(out)
    nums = re.findall(r"\d+(?:\.\d+)?", t)
    return "+".join(f"{float(n):g}" for n in nums) or re.sub(r"\W+", "", t)


def norm_expiry(s: str) -> str:
    """'03/2027', 'MAR 27', 'March-2027', '15.03.2027', '2027-03' -> '2027-03'. Year only -> '2027'."""
    t = s.lower()
    t = re.sub(r"\b(exp(iry)?|expires?|use before|use by|best before|bb|date)\b\.?:?", " ", t)
    m = re.search(r"([a-z]{3,9})[\s\-/.,']*(\d{2,4})\b", t)
    if m and m.group(1)[:3] in MONTHS:
        return f"{_year(m.group(2)):04d}-{MONTHS[m.group(1)[:3]]:02d}"
    m = re.search(r"\b(20\d{2})[\-/.](\d{1,2})\b", t)
    if m and 1 <= int(m.group(2)) <= 12:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}"
    m = re.search(r"\b\d{1,2}[\-/.](\d{1,2})[\-/.](\d{2,4})\b", t)
    if m and 1 <= int(m.group(1)) <= 12:
        return f"{_year(m.group(2)):04d}-{int(m.group(1)):02d}"
    m = re.search(r"\b(\d{1,2})[\-/.](\d{2,4})\b", t)
    if m and 1 <= int(m.group(1)) <= 12:
        return f"{_year(m.group(2)):04d}-{int(m.group(1)):02d}"
    m = re.search(r"\b(20\d{2})\b", t)
    if m:
        return m.group(1)
    return re.sub(r"\W+", "", t)


def norm_value(s: str) -> str:
    t = s.lower()
    for words, num in sorted(_WORD_NUM.items(), key=lambda kv: -len(kv[0])):
        t = t.replace(words, num)
    nums = re.findall(r"\d[\d,]*", t)
    return nums[0].replace(",", "") if nums else re.sub(r"\W+", "", t)


def norm_name(s: str) -> str:
    t = re.sub(r"\d+(?:\.\d+)?\s*(mcg|mg|gm|g|ml|iu|%)(?![a-z])", " ", s.lower())
    words = [w for w in re.findall(r"[a-z0-9ऀ-ॿ]+", t) if w not in _NAME_FILLER]
    return " ".join(words)


def norm_text(s: str) -> str:
    return " ".join(re.findall(r"[a-z0-9ऀ-ॿ]+", s.lower()))


NORM = {"strength": norm_strength, "expiry": norm_expiry, "value": norm_value, "name": norm_name, "text": norm_text}


def same(field: str, a: str, b: str) -> bool:
    """Do two normalised values of one field mean the same thing?"""
    if a == b:
        return True
    if not a or not b:
        return False
    if field == "name":
        # The first word is usually the brand: "Philips 9W LED" and "Wipro 9W LED" are different things even though
        # most of the letters match. (A reading of only the brand, "Dolo" for "Dolo 650", still matches below.)
        fa, fb = a.split()[0], b.split()[0]
        if min(len(fa), len(fb)) >= 3 and fa[:3] != fb[:3] and SequenceMatcher(None, fa, fb).ratio() < 0.75:
            return False
        x, y = a.replace(" ", ""), b.replace(" ", "")
        if min(len(x), len(y)) >= 4 and (x in y or y in x):
            return True
        return SequenceMatcher(None, x, y).ratio() >= 0.82
    if field == "text":
        A, B = set(a.split()), set(b.split())
        if A and B and len(A & B) / min(len(A), len(B)) >= 0.6:
            return True
        return SequenceMatcher(None, a, b).ratio() >= 0.75
    return False


# ---------------------------------------------------------------- comparing the checks
def _clusters(field: str, raws: list[str]) -> list[dict]:
    """Group the readings of one field into answers that mean the same thing. Empty = 'not read'."""
    groups: list[dict] = []
    for raw in raws:
        n = NORM[field](raw) if raw else ""
        for g in groups:
            if (n == "" and g["norm"] == "") or (n and g["norm"] and same(field, g["norm"], n)):
                g["raws"].append(raw)
                break
        else:
            groups.append({"norm": n, "raws": [raw]})
    for g in groups:
        g["count"] = len(g["raws"])
        if g["norm"]:
            c = Counter(g["raws"])
            g["display"] = max(c, key=lambda r: (c[r], len(r)))
    groups.sort(key=lambda g: (-g["count"], g["norm"] == ""))
    return groups


def _level(agree: int, n: int, high: bool) -> str:
    if n >= 3:
        sure, probably = (math.ceil(0.8 * n), math.ceil(0.6 * n)) if high else (math.ceil(0.6 * n), math.ceil(0.4 * n))
    elif n == 2:
        sure, probably = (3, 2) if high else (2, 1)   # two checks can never make a high-stakes answer "sure"
    else:
        sure, probably = 1, 1                        # one check: caller uses the reading's own "unclear" list
    return "sure" if agree >= sure else "probably" if agree >= probably else "unsure"


def _field(field: str, readings: list[dict], high: bool) -> dict:
    n = len(readings)
    raws = [clean(r.get(field)) for r in readings]
    groups = _clusters(field, raws)
    valued = [g for g in groups if g["norm"]]
    empty = next((g["count"] for g in groups if not g["norm"]), 0)
    unclear = sum(1 for r in readings if field in (r.get("unclear") or []))
    out = {"field": field, "total": n,
           "variants": [(g["display"], g["norm"], g["count"]) for g in valued]}
    if not valued or empty > valued[0]["count"]:
        out.update(status="unreadable" if unclear and unclear * 2 >= max(1, empty) else "missing",
                   level=None, agree=empty, value="", norm="")
        return out
    best = valued[0]
    if n == 1:
        level = "unsure" if field in (readings[0].get("unclear") or []) else "sure"
        if high and level == "sure" and readings[0].get("reason") not in (None, "", "none"):
            level = "probably"
    else:
        level = _level(best["count"], n, high)
        if len(valued) > 1 and valued[1]["count"] == best["count"]:
            level = "unsure"                         # a tie between two different answers is never "probably"
    out.update(status="value", level=level, agree=best["count"], value=best["display"], norm=best["norm"])
    return out


def merge_tries(fields: dict, prior: list | None) -> int:
    """Earlier tries of the same item: other photos, taken seconds before and from further away. Changes `fields`
    in place and returns how many photos the answer now rests on.

    * A value that comes out on top in two different photos (each at least "probably") is sure.
    * If an earlier photo was sure or probably of a DIFFERENT value, the two photos disagree: not sure.
    * A part that was read (sure / probably) in an earlier photo but not this time is kept from that photo.
      This matters because a retry goes closer for the unclear part, and the closer photo may cut off the name."""
    olds_by_field: dict[str, list[tuple[str, str]]] = {}
    for p in (prior or [])[-2:]:
        if not isinstance(p, dict):
            continue
        for name, o in p.items():
            if name in NORM and isinstance(o, dict) and o.get("level") in ("sure", "probably"):
                v = clean(o.get("value"))
                if v and NORM[name](v):
                    olds_by_field.setdefault(name, []).append((v, o["level"]))
    used = False
    for name, f in fields.items():
        olds = olds_by_field.get(name)
        if not olds:
            continue
        if f["status"] == "value" and f["level"] in ("sure", "probably"):
            match = [o for o in olds if same(name, NORM[name](o[0]), f["norm"])]
            clash = [o for o in olds if not same(name, NORM[name](o[0]), f["norm"])]
            if clash and not match:
                f.update(level="unsure", clash=True)
                f["variants"] = f["variants"] + [(o[0], NORM[name](o[0]), 1) for o in clash[:1]]
                used = True
            elif match and f["level"] == "probably":
                f.update(level="sure", photos=2)
                used = True
            elif match:
                used = True
        else:
            best = max(olds, key=lambda o: ORDER[o[1]])
            f.update(status="value", value=best[0], norm=NORM[name](best[0]), level=best[1], carried=True)
            used = True
    return 2 if used else 1


def recheck_parts(kind: str, fields: dict, searched: bool) -> list[str]:
    """For medicine, food and money: the key parts that deserve another, closer look (a not-sure value, or a part
    the readings saw but could not read, or one not seen yet when the person has not turned the item around)."""
    if kind not in HIGH_STAKES:
        return []
    out = []
    for name, f in fields.items():
        if (f["status"] == "value" and f["level"] == "unsure") or f["status"] == "unreadable" or \
           (f["status"] == "missing" and not searched):
            out.append(name)
    return out


def _majority(values: list[str], default: str) -> str:
    vals = [v for v in values if v]
    return Counter(vals).most_common(1)[0][0] if vals else default


# ---------------------------------------------------------------- what to say
LABEL = {
    "en": {"name": "name", "strength": "strength", "expiry": "expiry date", "value": "value", "text": "writing"},
    "hi": {"name": "नाम", "strength": "ताक़त (mg)", "expiry": "एक्सपायरी तारीख", "value": "क़ीमत", "text": "लिखावट"},
}
HI_FEM = {"strength", "expiry", "value", "text"}   # Hindi grammatical gender of the label

TIP = {
    "en": {"glare": "Please tilt it a little away from the light and try again.",
           "blur": "Please hold the phone still for a moment and try again.",
           "cut_off": "Please move the phone back a little so the whole label fits.",
           "dark": "Please move to a brighter place and try again.",
           "small_print": "Please bring the phone a little closer and try again.",
           "folded": "Please open it out flat and try again.",
           "other": "Please turn it a little and try again."},
    "hi": {"glare": "कृपया इसे रोशनी से थोड़ा तिरछा करके फिर कोशिश कीजिए।",
           "blur": "कृपया फ़ोन एक पल स्थिर रखकर फिर कोशिश कीजिए।",
           "cut_off": "कृपया फ़ोन थोड़ा पीछे कीजिए ताकि पूरा लेबल आ जाए।",
           "dark": "कृपया थोड़ी रोशनी वाली जगह पर फिर कोशिश कीजिए।",
           "small_print": "कृपया फ़ोन थोड़ा पास लाकर फिर कोशिश कीजिए।",
           "folded": "कृपया इसे सीधा खोलकर फिर कोशिश कीजिए।",
           "other": "कृपया इसे थोड़ा घुमाकर फिर कोशिश कीजिए।"},
}


def expiry_words(norm: str, lang: str) -> str:
    m = re.fullmatch(r"(\d{4})-(\d{2})", norm or "")
    if m:
        return f"{MONTH_NAME[lang][int(m.group(2)) - 1]} {m.group(1)}"
    return norm


def _expired(norm: str, today: _dt.date) -> str:
    """'past', 'this_month' or ''."""
    m = re.fullmatch(r"(\d{4})-(\d{2})", norm or "")
    if not m:
        return ""
    ym, now = (int(m.group(1)), int(m.group(2))), (today.year, today.month)
    return "past" if ym < now else "this_month" if ym == now else ""


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


def _variants_text(f: dict, lang: str) -> str:
    vs = [v for v in f["variants"] if v[1]][:3]
    if len(vs) < 2:
        return ""
    show = [expiry_words(v[1], lang) if f["field"] == "expiry" else v[0] for v in vs]
    if lang == "hi":
        return "कुछ जाँचों में " + ", कुछ में ".join(show) + " आया।"
    return "Some checks said " + ", others ".join(show) + "."


def _not_sure_sentence(f: dict, lang: str, high: bool) -> str:
    lab = LABEL[lang][f["field"]]
    if lang == "hi":
        s = f"{lab} साफ़ नहीं पढ़ पाया" + (", इसलिए अंदाज़ा नहीं लगाऊँगा।" if high else "।")
    else:
        s = f"I couldn't read the {lab} clearly" + (", so I won't guess." if high else ".")
    v = _variants_text(f, lang)
    return s + (" " + v if v else "")


def _missing_sentence(f: dict, lang: str, searched: bool) -> str:
    lab = LABEL[lang][f["field"]]
    if lang == "hi":
        fem = f["field"] in HI_FEM
        if f["status"] == "unreadable":
            return f"{lab} साफ़ नहीं पढ़ पाया।"
        if searched:
            return f"मैंने चारों तरफ़ देखा, पर {lab} नहीं मिल{'ी' if fem else 'ा'}।"
        return f"मुझे {lab} नहीं दिख{'ी' if fem else 'ा'}।"
    if f["status"] == "unreadable":
        # The readings think the field is there but unclear. Don't claim we saw it: on a torn strip it may be gone.
        return f"I couldn't read the {lab}."
    if searched:
        return f"I looked all around, but couldn't find the {lab}."
    return f"I couldn't see the {lab}."


def _with_level(text: str, level: str, lang: str) -> str:
    if level == "probably":
        return ("शायद " if lang == "hi" else "probably ") + text
    return text


def _say_label_value(kind: str, fields: dict, lang: str, high: bool, searched: bool, today: _dt.date):
    """Builds the spoken sentences for medicine / food. Returns (sentences, hazard, worst_level)."""
    first, said, unsure, missing = [], [], [], []
    hazard = False
    name, strength, expiry = fields.get("name"), fields.get("strength"), fields.get("expiry")

    # 1. name and strength
    parts = []
    for f in (name, strength):
        if not f:
            continue
        if f["status"] != "value":
            missing.append(f)
        elif f["level"] == "unsure" and high:
            unsure.append(f)
        else:
            parts.append(f)
    if parts:
        if len(parts) == 2 and parts[0]["level"] == parts[1]["level"]:
            said.append(_cap(_with_level(f"{parts[0]['value']} {parts[1]['value']}", parts[0]["level"], lang)))
        else:
            said.append(", ".join(_with_level(p["value"], p["level"], lang) for p in parts))
            said[-1] = _cap(said[-1])

    # 2. expiry date (with an expired / expires-this-month warning)
    if expiry:
        if expiry["status"] != "value":
            missing.append(expiry)
        elif expiry["level"] == "unsure" and high:
            unsure.append(expiry)
        else:
            words = expiry_words(expiry["norm"], lang)
            state = _expired(expiry["norm"], today)
            prob = expiry["level"] == "probably"
            if state == "past":
                hazard = True
                first.append(("सावधान। यह " + ("शायद " if prob else "") + f"{words} में एक्सपायर हो चुकी है।") if lang == "hi"
                             else f"Careful. This {'probably ' if prob else ''}expired in {words}.")
            elif state == "this_month":
                said.append(("यह " + ("शायद " if prob else "") + "इसी महीने एक्सपायर होगी।") if lang == "hi"
                            else f"It {'probably ' if prob else ''}expires this month, {words}.")
            else:
                said.append((("एक्सपायरी शायद " if prob else "एक्सपायरी ") + words) if lang == "hi"
                            else ("Expiry probably " if prob else "Expiry ") + words)

    out = first + [s.rstrip("।.") + ("।" if lang == "hi" else ".") for s in said]
    out += [_not_sure_sentence(f, lang, high) for f in unsure]
    out += [_missing_sentence(f, lang, searched) for f in missing]
    return out, hazard, bool(unsure or missing)


def _say_money(f: dict, lang: str, coin: bool) -> list[str]:
    if f["status"] != "value":
        return ["इस फ़ोटो में नोट या सिक्के की क़ीमत नहीं दिखी।" if lang == "hi"
                else "I couldn't find the value of a note or coin in this photo."]
    v = f["norm"] or f["value"]
    thing_en, thing_hi = ("coin", "सिक्का") if coin else ("note", "नोट")
    if f["level"] == "sure":
        return [f"यह {v} रुपये का {thing_hi} है।" if lang == "hi" else f"This is a {v} rupee {thing_en}."]
    if f["level"] == "probably":
        return [f"यह शायद {v} रुपये का {thing_hi} है, पर मैं पूरी तरह पक्का नहीं हूँ।" if lang == "hi"
                else f"This is probably a {v} rupee {thing_en}, but I'm not fully sure."]
    s = ("मैं पक्के तौर पर नहीं पहचान पाया कि यह कितने का है, इसलिए अंदाज़ा नहीं लगाऊँगा।" if lang == "hi"
         else "I'm not sure about the value, so I won't guess.")
    vs = [x for x in f["variants"] if x[1]][:3]
    if len(vs) >= 2:
        show = [x[1] for x in vs]
        s += (" कुछ जाँचों में " + ", कुछ में ".join(show) + " आया।") if lang == "hi" else \
             (" Some checks said " + ", others ".join(show) + ".")
    return [s]


def _say_product(f: dict, agreeing_speak: str, obj: str, lang: str) -> list[str]:
    """A shop item that is not a medicine or food: what it is and its name. Nothing about expiry or strength."""
    v = f["value"]
    if f["level"] == "sure":
        if agreeing_speak:
            return [agreeing_speak]
        return [f"यह {obj} है: {v}।" if lang == "hi" else f"This is {_a(obj)}: {v}." ] if obj else [v]
    if f["level"] == "probably":
        return [f"मुझे लगता है यह {v} है, पर मैं पूरी तरह पक्का नहीं हूँ।" if lang == "hi"
                else f"I think it's {v}, but I'm not fully sure."]
    return [f"मैं नाम पक्का नहीं पढ़ पाया। शायद: {v}।" if lang == "hi"
            else f"I couldn't read the name for sure. It might be {v}."]


def _a(noun: str) -> str:
    noun = noun.strip()
    return ("an " if noun[:1].lower() in "aeiou" else "a ") + noun if noun else noun


def which_item(rs: list[dict], lang: str) -> list[str]:
    """Several different things in the photo and no way to tell which one they mean: the items to ask about.
    Only when most readings say so; the list comes from one reading, so it does not name the same thing twice."""
    n = len(rs)
    if sum(1 for r in rs if r.get("main_clear") is False) * 2 <= n:
        return []
    for r in rs:
        items = [clean(i)[:40] for i in (r.get("items") or []) if isinstance(i, str) and clean(i)]
        if r.get("main_clear") is False and len(items) >= 2:
            return items[:3]
    return []


def _ask_which(items: list[str], lang: str) -> str:
    if lang == "hi":
        return f"मुझे {', '.join(items[:-1])} और {items[-1]} दिख रहे हैं। इनमें से किसे पढ़ूँ?"
    return f"I can see {', '.join(items[:-1])} and {items[-1]}. Which one should I read?"


def _say_text(f: dict, agreeing_speak: str, lang: str) -> list[str]:
    if f["status"] != "value":
        return ["मुझे यहाँ कुछ लिखा हुआ साफ़ नहीं दिखा।" if lang == "hi" else "I couldn't see any clear writing here."]
    if f["level"] == "sure":
        return [agreeing_speak or f["value"]]
    if f["level"] == "probably":
        body = agreeing_speak or f["value"]
        return [f"मुझे लगता है: {body} पर मैं पूरी तरह पक्का नहीं हूँ।" if lang == "hi"
                else f"I think it says: {body} But I'm not fully sure."]
    return [f"मैं पक्का नहीं हूँ कि इस पर क्या लिखा है। शायद: {f['value']}।" if lang == "hi"
            else f"I'm not sure what it says. It might be: {f['value']}."]


# ---------------------------------------------------------------- main entry
def decide(readings: list[dict | None], lang: str = "en", mode: str = "read",
           searched: bool = False, today: _dt.date | None = None, prior: list | None = None,
           allow_ask: bool = False) -> dict:
    """Combine N independent readings into one honest answer."""
    today = today or _dt.date.today()
    lang = "hi" if lang == "hi" else "en"
    rs = [r for r in readings if isinstance(r, dict)]
    n = len(rs)
    if not n:
        return {"speak": "माफ़ कीजिए, फ़ोटो समझ नहीं आई। कृपया फिर से कोशिश कीजिए।" if lang == "hi"
                else "Sorry, I couldn't understand the photo. Please try again.",
                "detail": "", "hazard": False, "level": "unsure", "confidence": "low", "agree": "0/0",
                "checks": 0, "kind": "other", "fields": {}, "recheck": [], "photos": 1, "object": ""}

    # Not sure which of several things they mean (and they did not say): ask, politely, instead of guessing.
    if allow_ask and mode != "note":
        items = which_item(rs, lang)
        if items:
            return {"speak": _ask_which(items, lang), "detail": "", "hazard": False, "level": "ask",
                    "confidence": "low", "agree": f"0/{n}", "checks": n, "kind": "", "fields": {}, "recheck": [],
                    "photos": 1, "ask_which": items, "object": ""}

    kinds = [k for k in (str(r.get("kind", "")).lower() for r in rs) if k in KINDS]
    kind = _majority(kinds, "money" if mode == "note" else "other")
    # Medicine and food change what Saathi asks for (strength, expiry, "turn it around"), so most readings must agree
    # that it really is one. An LED pack that 2 of 5 readings called a medicine is read as a product.
    if kind in ("medicine", "food") and kinds.count(kind) * 2 <= n:
        rest = [k for k in kinds if k not in ("medicine", "food")]
        kind = _majority(rest, "product")
    obj = _majority([clean(r.get("object")).lower()[:40] for r in rs if clean(r.get("object"))], "")
    high = kind in HIGH_STAKES
    fields = {f: _field(f, rs, high) for f in KEY_FIELDS[kind]}
    if kind == "product" and fields["name"]["status"] != "value":
        fields = {"text": _field("text", rs, high)}            # no name printed: read its main words instead
    photos = merge_tries(fields, prior) if prior else 1
    valued = [f for f in fields.values() if f["status"] == "value"]
    level = min((f["level"] for f in valued), key=ORDER.get) if valued else "unsure"
    reason = _majority([str(r.get("reason", "")).lower() for r in rs
                        if str(r.get("reason", "")).lower() in REASONS[1:]], "")

    # A reading that agrees with the consensus on every key field: its wording and detail are safe to reuse.
    def agrees(r):
        for f in fields.values():
            raw = clean(r.get(f["field"]))
            if f["status"] == "value":
                if not raw or not same(f["field"], NORM[f["field"]](raw), f["norm"]):
                    return False
            elif raw:
                return False
        return True
    friend = next((r for r in rs if agrees(r)), None)
    friend_speak = clean(friend.get("speak")) if friend else ""
    detail = clean(friend.get("detail")) if friend and level != "unsure" else ""

    hazard = False
    if kind in ("medicine", "food"):
        sentences, hazard, gaps = _say_label_value(kind, fields, lang, high, searched, today)
        if not valued:
            sentences = [("माफ़ कीजिए, मैं इसे इतना साफ़ नहीं पढ़ पाया कि पक्का बता सकूँ।" if lang == "hi"
                          else "I'm sorry, I couldn't read this clearly enough to be sure.")] + \
                        [s for s in sentences if "won't guess" in s or "अंदाज़ा" in s]
    elif kind == "money":
        coin = sum(1 for r in rs if re.search(r"coin|सिक्का", str(r.get("speak", "")) + str(r.get("text", "")), re.I)) * 2 > n
        sentences, gaps = _say_money(fields["value"], lang, coin), level != "sure"
    elif kind == "product" and "name" in fields:
        sentences, gaps = _say_product(fields["name"], friend_speak, obj, lang), level != "sure"
    else:
        sentences, gaps = _say_text(fields["text"], friend_speak, lang), level != "sure"

    if (level != "sure" or gaps) and reason and not searched and not hazard:
        sentences.append(TIP[lang].get(reason, ""))

    own = [f for f in valued if not f.get("carried")] or valued     # a part kept from an earlier photo has no count here
    worst = min(own, key=lambda f: (ORDER[f["level"]], f["agree"])) if valued else None
    return {
        "speak": " ".join(s for s in sentences if s).strip(),
        "detail": detail,
        "hazard": hazard,
        "level": level,
        "confidence": "high" if level == "sure" else "low",
        "agree": f"{worst['agree']}/{n}" if worst else f"0/{n}",
        "checks": n,
        "kind": kind,
        "fields": {k: {"status": f["status"], "value": f["value"], "level": f["level"], "agree": f["agree"]}
                   for k, f in fields.items()},
        "recheck": recheck_parts(kind, fields, searched),
        "photos": photos,
        "object": obj,
    }
