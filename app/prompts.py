"""Prompt building and answer clean-up for Saathi.

All AI rules live here, on the server, so every phone gets the same behaviour
and the study conditions (Version A / Version B) cannot drift apart.
"""
import re

MODES = ("scene", "read", "note")

# Default question when the user only taps (no voice question).
MODE_QUESTION = {
    "scene": {"en": "What is in front of me?", "hi": "मेरे सामने क्या है?"},
    "read": {"en": "Read this for me.", "hi": "इसे पढ़कर बताइए।"},
    "note": {"en": "Which currency note is this?", "hi": "यह कौन सा नोट है?"},
}

MODE_RULES = {
    "scene": (
        "Describe what is in front of the camera for someone who is walking. "
        "FIRST mention anything that could cause harm or block the path (step up or down, stairs, edge, "
        "pole, open drain or pothole, vehicle, wet floor, low branch, a person very close), with a rough "
        "distance in metres and a direction (ahead, left, right). Then the 1-2 most useful things "
        "(door, counter, chair, sign). Never say a path is safe or clear unless the whole path is plainly visible."
    ),
    "read": (
        "First work out what the item really is (look at its shape, packaging and printed words), then read what "
        "matters for THAT item. A medicine (tablets, capsules, syrup, drops, ointment, injection): the medicine name, "
        "the strength (mg / ml) and the expiry date (EXP). Food or drink: the name and the expiry / best-before date. "
        "Any other product (a bulb, battery, charger, soap, cosmetic, cleaning product, stationery, toy...): its name "
        "and the 1-2 most useful printed facts (for example 9 W, 500 ml, size) - never talk about expiry or dosage for "
        "these. A sign, letter, book or paper: its main message. Many things are NOT medicines: never call something a "
        "medicine unless it clearly is one. If a key field is cut off, blurred, glared or missing, say exactly which "
        "and do NOT guess it. Do not give medical advice, dosing advice or opinions: only read what is printed."
    ),
    "note": (
        "Identify the Indian currency note (Rs 10, 20, 50, 100, 200, 500) or coin and say its value. Use the "
        "printed number, colour and size together. If the note is folded so the number is hidden, two notes "
        "overlap, it is too dark or blurred, or it could be a different denomination, do NOT guess: set "
        "confidence to low and say how to show the note (for example: unfold it, show one note at a time, "
        "hold it flat with the number side up)."
    ),
}

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
# Common Hinglish words (Hindi typed or heard in Latin script).
HINGLISH = re.compile(
    r"\b(kya|kyaa|hai|hain|kaun|kaunsa|kaun\s?si|konsa|kitne|kitna|batao|bataiye|bata|padho|padhiye|padh|"
    r"mera|mere|meri|saamne|samne|aage|yeh|ye|wo|woh|dawai|dawa|davai|rupaye|rupay|paisa|paise|"
    r"kahan|kidhar|dekho|dekhiye|isme|iska|iski|likha|raasta|rasta|sa|si|ka|ki|ko)\b",
    re.I,
)
ENGLISH = re.compile(
    r"\b(what|which|who|is|are|the|this|that|read|me|my|in|front|of|how|much|tell|medicine|money|ahead|it)\b",
    re.I,
)


def is_hindi(text: str) -> bool:
    return bool(text and DEVANAGARI.search(text))


def detect_lang(question: str, ui_lang: str, last_lang: str) -> str:
    """Decide the reply language: 'hi' or 'en'."""
    if ui_lang in ("hi", "en"):
        return ui_lang
    q = (question or "").strip()
    if q:
        if is_hindi(q):
            return "hi"
        # Hinglish in Latin script ("ye kaun si dawai hai") -> Hindi; plain English -> English.
        return "hi" if len(HINGLISH.findall(q)) > len(ENGLISH.findall(q)) else "en"
    # No spoken question: keep the language the user used last time.
    return last_lang if last_lang in ("hi", "en") else "en"


def default_question(mode: str, lang: str) -> str:
    return MODE_QUESTION[mode]["hi" if lang == "hi" else "en"]


def build_prompt(mode: str, question: str, lang: str, version: str) -> str:
    lang_rule = (
        "Reply ONLY in Hindi, written in Devanagari script, with simple everyday words. "
        "Numbers, mg and dates may stay as digits."
        if lang == "hi"
        else "Reply ONLY in simple English."
    )
    shared = (
        "You are the voice of an assistive camera app for a person who is blind or has low vision, in India. "
        "You are looking at ONE photo they just took with their phone.\n"
        f'User\'s question: "{question}"\n'
        f"Task: {MODE_RULES[mode]}\n"
        f"Language: {lang_rule}\n"
    )
    if version == "A":
        # Baseline: a plain, helpful AI. No length limit, no confidence, no retake tips.
        return shared + (
            "Answer helpfully and fully, like a general AI assistant: describe everything you see that may be relevant, "
            "in several complete sentences. Put the whole answer in \"speak\" and leave \"detail\" empty.\n"
            'Return ONLY a JSON object: {"speak": "<your full answer>", "detail": "", '
            '"confidence": "high", "hazard": false, "lang": "en" or "hi"}'
        )
    return shared + (
        "Rules you must follow:\n"
        '1. "speak" is read aloud. It must be AT MOST 25 words, short and plain.\n'
        '2. Danger always first. If there is any hazard, set "hazard": true and start "speak" with '
        '"Careful." (English) or "सावधान।" (Hindi), then the hazard with distance and direction.\n'
        '3. Never guess. Set "confidence": "high" only if you can clearly see everything you state. '
        "Set it to \"low\" if the photo is blurred, dark, glared, cut off, too far, or you are partly guessing.\n"
        "4. When confidence is low: do not state the uncertain part. Say exactly what you could not see, then "
        "give ONE concrete retake tip (for example: move the phone closer, move it to the left, tilt it up, "
        "turn the strip over, add more light, hold it still).\n"
        "5. No medical advice. Only read what is printed.\n"
        '6. "detail" holds extra information the user may ask for with the More button (max 45 words). '
        'Never put safety information only in "detail".\n'
        'Return ONLY this JSON object: {"speak": "...", "detail": "...", "confidence": "high" or "low", '
        '"hazard": true or false, "lang": "hi" or "en"}'
    )


RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "speak": {"type": "STRING"},
        "detail": {"type": "STRING"},
        "confidence": {"type": "STRING", "enum": ["high", "low"]},
        "hazard": {"type": "BOOLEAN"},
        "lang": {"type": "STRING", "enum": ["hi", "en"]},
    },
    "required": ["speak", "detail", "confidence", "hazard", "lang"],
}


def _words(text: str) -> list[str]:
    return text.split()


def _cap_words(speak: str, limit: int = 25) -> tuple[str, str]:
    """Keep whole sentences up to `limit` words; return (kept, overflow)."""
    if len(_words(speak)) <= limit:
        return speak, ""
    parts = re.split(r"(?<=[.!?।])\s+", speak.strip())
    kept, count = [], 0
    for p in parts:
        n = len(_words(p))
        if count + n > limit:
            break
        kept.append(p)
        count += n
    if not kept:  # first sentence alone is too long: hard cut
        w = _words(speak)
        return " ".join(w[:limit]), " ".join(w[limit:])
    rest = " ".join(parts[len(kept):])
    return " ".join(kept), rest


def clean_answer(raw: dict | None, version: str, lang: str) -> dict:
    """Make sure the reply always matches the contract the app expects."""
    raw = raw or {}
    speak = str(raw.get("speak") or "").strip()
    detail = str(raw.get("detail") or "").strip()
    hazard = raw.get("hazard") in (True, "true", "True", 1)
    conf = "high" if str(raw.get("confidence", "")).lower() == "high" else "low"

    if not speak:
        speak = (
            "माफ़ कीजिए, फ़ोटो समझ नहीं आई। फ़ोन थोड़ा दूर पकड़कर फिर से फ़ोटो लीजिए।"
            if lang == "hi"
            else "Sorry, I could not understand the photo. Hold the phone steady and try again."
        )
        conf, hazard = "low", False

    if version == "B":
        if hazard and not re.match(r"^\s*(careful|caution|warning|सावधान)", speak, re.I):
            speak = ("सावधान। " if is_hindi(speak) else "Careful. ") + speak
        speak, overflow = _cap_words(speak, 25)
        if overflow:
            detail = (overflow + " " + detail).strip()
    else:
        # Version A: plain AI. One full answer (no "More" split), no confidence signal shown.
        detail = ""  # baseline has no "More" layer; the full answer is in speak
        conf = "high"

    out_lang = "hi" if is_hindi(speak) else "en"
    return {"speak": speak, "detail": detail, "confidence": conf, "hazard": bool(hazard), "lang": out_lang}


# ---------------------------------------------------------------- 5 checks (Read and Money, Version B)
CHECK_FIELDS = ("name", "strength", "expiry", "value", "text")
CHECK_REASONS = ("none", "glare", "blur", "cut_off", "dark", "small_print", "folded", "other")


def build_check_prompt(mode: str, question: str, lang: str, views: int = 1, focus: str = "") -> str:
    """One of the independent readings. The server compares the fields of several of these."""
    lang_rule = ("Hindi, written in Devanagari script, simple everyday words (numbers, mg and dates may stay as digits)"
                 if lang == "hi" else "simple English")
    views_note = (f"The image shows {views} views of the SAME item side by side (for example different sides of a bottle). "
                  "Combine what you can read from all the views.\n" if views and views > 1 else "")
    focus_note = f"They especially want: {focus}.\n" if focus else ""
    return (
        "You are the eyes of an assistive camera app for a person who is blind or has low vision, in India.\n"
        f'User\'s question: "{question}"\n'
        f"Task: {MODE_RULES[mode]}\n{views_note}{focus_note}"
        "Read ONLY what is printed and clearly visible. Never guess, complete or invent text that is hidden, "
        "blurred, glared or cut off: leave that field empty and list it in \"unclear\".\n"
        "Return ONLY this JSON object, filling it in this order (decide what the thing is before anything else):\n"
        "{\n"
        '  "object": what the main item is, 1-5 English words, e.g. "LED bulb pack", "paracetamol strip", '
        '"biscuit packet", "500 rupee note", "electricity bill",\n'
        '  "main_clear": true if it is clear which item they mean (only one item, or their question names it, or one item '
        'clearly fills the photo); false only if two or more different items are equally likely,\n'
        f'  "items": if main_clear is false, the 2-3 different items they might mean, 1-4 words each, in {lang_rule}; else [],\n'
        '  "kind": "medicine" ONLY for an actual medicine (tablets, capsules, syrup, drops, ointment, injection - usually '
        'with a drug name, mg/ml, batch and EXP); "food" for something to eat or drink; "money" for a currency note or '
        'coin; "product" for any other packaged or shop item (bulbs, batteries, electronics, soap, cosmetics, '
        'cleaning products, stationery, toys...); "document" for a letter, bill, book or form; "sign" for a sign or '
        'board; "other" for anything else. If unsure between medicine and something else, do NOT choose medicine,\n'
        '  "name": the medicine or product name exactly as printed, "" if not visible,\n'
        '  "strength": for a medicine only, the strength exactly as printed, e.g. "500 mg" or "5 ml"; else "",\n'
        '  "expiry": for a medicine or food only, the expiry / use-before date exactly as printed, e.g. "03/2027"; '
        'else "",\n'
        '  "value": for a currency note or coin, its value in rupees as digits, e.g. "500"; else "",\n'
        '  "text": the most important printed words, at most 20 words, "" if none,\n'
        '  "unclear": list of fields that ARE on the item but you could not read with certainty '
        '(any of "name", "strength", "expiry", "value", "text"),\n'
        '  "reason": the main problem if anything was unclear: "none", "glare", "blur", "cut_off", "dark", '
        '"small_print", "folded" or "other",\n'
        f'  "speak": a short answer to the question in {lang_rule}, at most 25 words, stating only what you can see; '
        'for anything that is not a medicine or food, say what it is and what it says, nothing about expiry,\n'
        f'  "detail": other useful printed details in {lang_rule}, at most 40 words, "" if none\n'
        "}"
    )


CHECK_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "object": {"type": "STRING"},
        "main_clear": {"type": "BOOLEAN"},
        "items": {"type": "ARRAY", "items": {"type": "STRING"}},
        "kind": {"type": "STRING", "enum": ["medicine", "money", "food", "product", "document", "sign", "other"]},
        "name": {"type": "STRING"},
        "strength": {"type": "STRING"},
        "expiry": {"type": "STRING"},
        "value": {"type": "STRING"},
        "text": {"type": "STRING"},
        "unclear": {"type": "ARRAY", "items": {"type": "STRING", "enum": list(CHECK_FIELDS)}},
        "reason": {"type": "STRING", "enum": list(CHECK_REASONS)},
        "speak": {"type": "STRING"},
        "detail": {"type": "STRING"},
    },
    "required": ["object", "main_clear", "items", "kind", "name", "strength", "expiry", "value", "text", "unclear",
                 "reason", "speak", "detail"],
    # Gemini writes the fields in this order: deciding what the thing IS comes before calling it a medicine.
    "propertyOrdering": ["object", "main_clear", "items", "kind", "name", "strength", "expiry", "value", "text",
                         "unclear", "reason", "speak", "detail"],
}


# ---------------------------------------------------------------- scout (live guidance)
SCOUT_NEXT = ("none", "rotate", "flip", "tilt", "light", "steady", "unfold")


def build_scout_prompt(target: str, focus: str, seen: str = "") -> str:
    """Fast look at one small live frame: is the thing there, where, and what can be read yet."""
    target = (target or "something to read").replace('"', "'")[:120]
    focus = (focus or "the important printed text").replace('"', "'")[:160]
    seen_note = f'Text already read from other sides: "{seen[:300]}".\n' if seen else ""
    return (
        "You help a blind person aim their phone camera. This is one live, low-resolution camera frame.\n"
        f'They are looking for: "{target}". They want to read: {focus}.\n{seen_note}'
        "Reply ONLY with JSON:\n"
        '"found": true if that thing, or something that could be it, is at least partly in the frame.\n'
        '"object": the main object in the frame, 1-4 English words ("nothing clear" if none).\n'
        '"kind": what that object really is: "medicine" ONLY for an actual medicine (tablets, capsules, syrup, drops, '
        'ointment); "food" for something to eat or drink; "money"; "product" for any other packaged or shop item '
        '(bulb, battery, charger, soap, cosmetic...); "document"; "sign"; "other". Not sure between medicine and '
        'something else: not medicine.\n'
        '"match": "yes" if the object is the kind of thing they want, "no" if it is clearly something else, else "unsure".\n'
        '"horizontal": where the object\'s centre is: "left" (left third of the frame), "center", "right" (right third), or "none".\n'
        '"vertical": "top" (top third), "middle", "bottom", or "none".\n'
        '"box": the box around that object (or its printed label) as [ymin, xmin, ymax, xmax] on a 0-1000 scale, '
        'where [0, 0] is the top-left of the frame; [] if not found.\n'
        '"distance": "too_far" if the object is small in the frame or its print is too small to read; "too_close" if it is '
        'cut off on two or more sides or too close to be sharp; "ok" otherwise; "none" if not found.\n'
        '"parts": which of "name", "strength", "expiry", "value", "text" are clearly readable in THIS frame ([] if none).\n'
        '"text": up to 12 words you can clearly read right now, exactly as printed ("" if none).\n'
        f'"next": the one most useful next step to read {focus}: "none" (it is fine as it is), "rotate" (turn a bottle or '
        'box to show another side), "flip" (show the other side of a strip, note, packet or paper), "tilt" (glare or shine), '
        '"light" (too dark), "steady" (blurred from movement), "unfold" (folded note or paper).\n'
        "Never invent text you cannot see."
    )


SCOUT_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "found": {"type": "BOOLEAN"},
        "object": {"type": "STRING"},
        "kind": {"type": "STRING", "enum": ["medicine", "food", "money", "product", "document", "sign", "other"]},
        "match": {"type": "STRING", "enum": ["yes", "no", "unsure"]},
        "horizontal": {"type": "STRING", "enum": ["left", "center", "right", "none"]},
        "vertical": {"type": "STRING", "enum": ["top", "middle", "bottom", "none"]},
        "box": {"type": "ARRAY", "items": {"type": "INTEGER"}},
        "distance": {"type": "STRING", "enum": ["too_far", "ok", "too_close", "none"]},
        "parts": {"type": "ARRAY", "items": {"type": "STRING", "enum": list(CHECK_FIELDS)}},
        "text": {"type": "STRING"},
        "next": {"type": "STRING", "enum": list(SCOUT_NEXT)},
    },
    "required": ["found", "object", "match", "horizontal", "vertical", "distance", "parts", "text", "next"],
}


def _clean_box(b) -> list:
    """[ymin, xmin, ymax, xmax] on 0-1000, or [] if it is missing or makes no sense."""
    try:
        v = [max(0, min(1000, int(round(float(x))))) for x in b]
    except (TypeError, ValueError):
        return []
    if len(v) != 4 or v[2] - v[0] < 10 or v[3] - v[1] < 10:
        return []
    return v


def clean_scout(raw: dict | None) -> dict:
    """Make the scout reply safe for the phone: every field present, only known values."""
    raw = raw or {}

    def pick(key, allowed, default):
        v = str(raw.get(key, "")).strip().lower()
        return v if v in allowed else default

    found = raw.get("found") in (True, "true", "True", 1)
    parts = raw.get("parts") if isinstance(raw.get("parts"), list) else []
    out = {
        "found": found,
        "object": str(raw.get("object") or "").strip()[:40] or ("nothing clear" if not found else "something"),
        "kind": pick("kind", ("medicine", "food", "money", "product", "document", "sign", "other"), ""),
        "match": pick("match", ("yes", "no", "unsure"), "unsure"),
        "horizontal": pick("horizontal", ("left", "center", "right", "none"), "none" if not found else "center"),
        "vertical": pick("vertical", ("top", "middle", "bottom", "none"), "none" if not found else "middle"),
        "distance": pick("distance", ("too_far", "ok", "too_close", "none"), "none" if not found else "ok"),
        "parts": [p for p in dict.fromkeys(str(p).lower() for p in parts) if p in CHECK_FIELDS],
        "text": " ".join(str(raw.get("text") or "").split()[:16])[:120],
        "next": pick("next", SCOUT_NEXT, "none"),
        "box": _clean_box(raw.get("box")) if found else [],
    }
    if not found:
        out.update(match="unsure", parts=[], text="", kind="")
    return out
