"""Unit tests for the 5 checks. Run: python -m pytest -q tests"""
import datetime as dt

from app.consensus import decide, norm_expiry, norm_strength, norm_value, norm_name, same

TODAY = dt.date(2026, 11, 30)


def med(name="Paracetamol", strength="500 mg", expiry="03/2027", **kw):
    r = {"kind": "medicine", "name": name, "strength": strength, "expiry": expiry, "value": "", "text": "",
         "unclear": [], "reason": "none", "speak": f"{name} {strength}.", "detail": "Strip of 10 tablets."}
    r.update(kw)
    return r


def test_normalisers():
    assert norm_expiry("EXP 03/2027") == norm_expiry("MAR 2027") == norm_expiry("March-27") == "2027-03"
    assert norm_expiry("15.03.2027") == norm_expiry("2027-03") == "2027-03"
    assert norm_expiry("Use before 2028") == "2028"
    assert norm_strength("500mg") == norm_strength("500 MG") == norm_strength("500 milligrams") == "500mg"
    assert norm_strength("500 mg") != norm_strength("650 mg")
    assert norm_value("₹500") == norm_value("500 rupees") == norm_value("five hundred") == "500"
    assert same("name", norm_name("Dolo 650 Tablets"), norm_name("DOLO"))
    assert same("name", norm_name("Paracetamol IP"), norm_name("paracetamol"))
    assert not same("name", norm_name("Paracetamol"), norm_name("Amlodipine"))


def test_all_agree_is_sure():
    r = decide([med() for _ in range(5)], "en", today=TODAY)
    assert r["level"] == "sure" and r["confidence"] == "high" and r["agree"] == "5/5"
    assert r["speak"] == "Paracetamol 500 mg. Expiry March 2027."
    assert r["detail"] == "Strip of 10 tablets."
    assert not r["hazard"]


def test_formatting_differences_still_agree():
    rs = [med(), med(strength="500mg"), med(expiry="MAR 2027"), med(name="PARACETAMOL IP"), med()]
    r = decide(rs, "en", today=TODAY)
    assert r["level"] == "sure", r


def test_three_of_five_is_probably():
    rs = [med(), med(), med(), med(strength="650 mg"), med(strength="650 mg")]
    r = decide(rs, "en", today=TODAY)
    assert r["level"] == "probably" and r["agree"] == "3/5"
    assert "probably 500 mg" in r["speak"]


def test_disagreement_on_medicine_refuses_to_guess():
    rs = [med(strength="500 mg"), med(strength="650 mg"), med(strength="250 mg"), med(strength="500 mg"), med(strength="650 mg")]
    r = decide(rs, "en", today=TODAY)
    assert r["level"] == "unsure" and r["confidence"] == "low"
    assert "won't guess" in r["speak"] and "500 mg" in r["speak"] and "650 mg" in r["speak"]
    assert r["detail"] == ""  # no detail from a reading we can't trust


def test_hidden_expiry_is_reported_not_invented():
    # 3 checks could not see it, 2 'read' a date: do not say the date.
    rs = [med(expiry=""), med(expiry=""), med(expiry="", unclear=["expiry"]), med(expiry="08/2027"), med(expiry="03/2027")]
    r = decide(rs, "en", today=TODAY)
    assert "2027" not in r["speak"].split("Expiry")[0] or "Expiry" not in r["speak"]
    assert "expiry date" in r["speak"]
    assert r["fields"]["expiry"]["status"] in ("missing", "unreadable")


def test_searched_all_around():
    rs = [med(expiry="") for _ in range(5)]
    r = decide(rs, "en", searched=True, today=TODAY)
    assert "looked all around" in r["speak"]


def test_expired_medicine_is_a_warning():
    r = decide([med(expiry="01/2026") for _ in range(5)], "en", today=TODAY)
    assert r["hazard"] and r["speak"].startswith("Careful. This expired in January 2026.")


def test_hindi_output():
    r = decide([med() for _ in range(5)], "hi", today=TODAY)
    assert r["speak"] == "Paracetamol 500 mg। एक्सपायरी मार्च 2027।"
    rs = [med(strength="500 mg"), med(strength="650 mg"), med(strength="250 mg"), med(), med(strength="650 mg")]
    assert "अंदाज़ा नहीं" in decide(rs, "hi", today=TODAY)["speak"]


def money(v, **kw):
    r = {"kind": "money", "name": "", "strength": "", "expiry": "", "value": v, "text": "", "unclear": [],
         "reason": "none", "speak": f"This is a {v} rupee note.", "detail": ""}
    r.update(kw)
    return r


def test_money():
    assert decide([money("500")] * 5, "en", mode="note")["speak"] == "This is a 500 rupee note."
    r = decide([money("500"), money("200"), money("500"), money("200"), money("")], "en", mode="note")
    assert r["level"] == "unsure" and "won't guess" in r["speak"]
    assert decide([money("500")] * 5, "hi", mode="note")["speak"] == "यह 500 रुपये का नोट है।"


def test_sign_text_uses_agreeing_wording():
    def sign(t, s):
        return {"kind": "sign", "text": t, "speak": s, "unclear": [], "reason": "none"}
    rs = [sign("Platform 2 Exit", "The sign says Platform 2, Exit."), sign("PLATFORM 2 EXIT", "It says Platform 2 Exit."),
          sign("Platform 2 Exit ->", "Platform 2 Exit."), sign("Platform 2", "Platform 2."), sign("Exit Platform 2", "Exit, platform 2.")]
    r = decide(rs, "en")
    assert r["level"] == "sure" and "Platform 2" in r["speak"]


def test_single_check_uses_self_report():
    assert decide([med()], "en", today=TODAY)["level"] == "sure"
    assert decide([med(unclear=["strength"])], "en", today=TODAY)["level"] == "unsure"


def test_empty_and_broken_readings():
    assert decide([], "en")["level"] == "unsure"
    assert decide([None, None], "en")["checks"] == 0
    r = decide([med(), None, med(), med()], "en", today=TODAY)
    assert r["checks"] == 3 and r["level"] == "sure"


# ---------------------------------------------------------------- tries: not sure -> closer photo -> combine
def test_not_sure_asks_for_a_closer_look_at_the_unclear_part():
    rs = [med(expiry="03/2027"), med(expiry="08/2027"), med(expiry="03/2027"), med(expiry="09/2027"), med(expiry="")]
    r = decide(rs, "en", today=TODAY)
    assert r["fields"]["expiry"]["level"] == "unsure" and r["level"] == "unsure"
    assert r["recheck"] == ["expiry"] and r["photos"] == 1


def test_missing_part_is_rechecked_only_if_not_searched():
    rs = [med(expiry="") for _ in range(5)]
    assert decide(rs, "en", today=TODAY)["recheck"] == ["expiry"]
    assert decide(rs, "en", today=TODAY, searched=True)["recheck"] == []


def test_sure_answer_needs_no_recheck_and_signs_never_do():
    assert decide([med() for _ in range(5)], "en", today=TODAY)["recheck"] == []
    sign = {"kind": "sign", "text": "", "unclear": ["text"], "speak": ""}
    assert decide([dict(sign) for _ in range(5)], "en", today=TODAY)["recheck"] == []


def test_two_photos_agree_makes_probably_sure():
    first = {"name": {"value": "Paracetamol", "level": "sure"}, "strength": {"value": "500 mg", "level": "sure"},
             "expiry": {"value": "MAR 2027", "level": "probably"}}
    rs = [med(), med(), med(), med(expiry="08/2027"), med(expiry="")]       # 3 of 5: probably 03/2027
    alone = decide(rs, "en", today=TODAY)
    assert alone["fields"]["expiry"]["level"] == "probably"
    both = decide(rs, "en", today=TODAY, prior=[first])
    assert both["fields"]["expiry"]["level"] == "sure" and both["level"] == "sure" and both["photos"] == 2
    assert both["speak"] == "Paracetamol 500 mg. Expiry March 2027." and both["recheck"] == []


def test_two_photos_disagree_is_not_sure():
    first = {"expiry": {"value": "08/2027", "level": "probably"}}
    rs = [med(), med(), med(), med(expiry="08/2027"), med(expiry="")]       # probably 03/2027 now
    r = decide(rs, "en", today=TODAY, prior=[first])
    assert r["fields"]["expiry"]["level"] == "unsure" and r["level"] == "unsure"
    assert "won't guess" in r["speak"] and "August 2027" in r["speak"] and r["recheck"] == ["expiry"]


def test_a_weak_earlier_photo_does_not_count():
    first = {"expiry": {"value": "03/2027", "level": "unsure"}}
    rs = [med(), med(), med(), med(expiry="08/2027"), med(expiry="")]
    assert decide(rs, "en", today=TODAY, prior=[first])["fields"]["expiry"]["level"] == "probably"


def test_part_read_earlier_is_kept_when_the_closer_photo_cuts_it_off():
    first = {"name": {"value": "Dolo", "level": "sure"}, "strength": {"value": "650 mg", "level": "sure"},
             "expiry": {"value": "", "level": None}}
    close = [med(name="", strength="", expiry="03/2027") for _ in range(5)]   # close-up of the date only
    r = decide(close, "en", today=TODAY, prior=[first])
    assert r["level"] == "sure" and r["recheck"] == [] and r["photos"] == 2
    assert r["speak"] == "Dolo 650 mg. Expiry March 2027."
    assert r["agree"] == "5/5"                     # the count comes from this photo's own readings


def test_broken_prior_is_ignored():
    rs = [med() for _ in range(5)]
    for bad in ([None], ["x"], [{"expiry": "03/2027"}], [{"expiry": {"value": "", "level": "sure"}}]):
        r = decide(rs, "en", today=TODAY, prior=bad)
        assert r["level"] == "sure" and r["photos"] == 1


# ---------------------------------------------------------------- what the thing is: not everything is a medicine
def led(**kw):
    r = {"object": "LED bulb pack", "main_clear": True, "items": [], "kind": "product", "name": "Philips 9W LED",
         "strength": "", "expiry": "", "value": "", "text": "Philips LED bulb 9 W cool daylight", "unclear": [],
         "reason": "none", "speak": "This is a Philips 9 watt LED bulb pack.", "detail": ""}
    r.update(kw)
    return r


def test_led_pack_is_read_as_a_product_never_asked_for_expiry():
    r = decide([led() for _ in range(5)], "en", today=TODAY)
    assert r["kind"] == "product" and r["level"] == "sure" and r["recheck"] == []
    assert r["speak"] == "This is a Philips 9 watt LED bulb pack."
    assert "expiry" not in r["speak"].lower() and "turn" not in r["speak"].lower()


def test_two_of_five_saying_medicine_is_not_enough():
    rs = [led(), led(), led(), led(kind="medicine"), led(kind="medicine")]
    assert decide(rs, "en", today=TODAY)["kind"] == "product"
    rs = [led(kind="medicine"), led(kind="medicine"), led(), led(kind="other"), led(kind="food")]
    r = decide(rs, "en", today=TODAY)                     # medicine is the most common, but not most of the 5
    assert r["kind"] != "medicine" and r["recheck"] == [] and "expiry" not in r["speak"].lower()


def test_a_real_medicine_still_needs_its_expiry():
    rs = [med(), med(), med(), med(kind="product"), med(kind="other")]
    r = decide(rs, "en", today=TODAY)
    assert r["kind"] == "medicine" and "Expiry March 2027" in r["speak"]


def test_product_without_a_printed_name_reads_its_words():
    rs = [led(name="", speak="An LED bulb pack. It says cool daylight 9 W.") for _ in range(5)]
    r = decide(rs, "en", today=TODAY)
    assert r["kind"] == "product" and r["level"] == "sure" and "fields" in r and "text" in r["fields"]


def test_product_names_that_differ_are_not_sure():
    rs = [led(), led(), led(), led(name="Wipro 9W LED", speak="Wipro LED."), led(name="")]
    r = decide(rs, "en", today=TODAY)          # not a medicine: 3 of 5 is enough
    assert r["level"] == "sure" and r["speak"] == "This is a Philips 9 watt LED bulb pack."
    rs = [led(), led(), led(name="Wipro 9W LED", speak="Wipro LED."), led(name="Wipro 9W LED", speak="Wipro."), led(name="")]
    r = decide(rs, "en", today=TODAY)
    assert r["level"] == "unsure" and "might be" in r["speak"] and r["recheck"] == []


# ---------------------------------------------------------------- which one do you mean?
def two(**kw):
    return led(**dict({"main_clear": False, "items": ["a medicine strip", "an LED bulb pack"]}, **kw))


def test_asks_which_item_when_most_readings_cannot_tell():
    rs = [two(), two(), two(), led(), led()]
    r = decide(rs, "en", today=TODAY, allow_ask=True)
    assert r["level"] == "ask" and r["ask_which"] == ["a medicine strip", "an LED bulb pack"]
    assert r["speak"] == "I can see a medicine strip and an LED bulb pack. Which one should I read?"
    h = decide([two(items=["दवा का पत्ता", "एलईडी बल्ब का डिब्बा"]) for _ in range(5)], "hi", today=TODAY, allow_ask=True)
    assert h["speak"] == "मुझे दवा का पत्ता और एलईडी बल्ब का डिब्बा दिख रहे हैं। इनमें से किसे पढ़ूँ?"


def test_does_not_ask_when_not_allowed_or_most_readings_are_clear():
    rs = [two(), two(), two(), led(), led()]
    assert decide(rs, "en", today=TODAY)["level"] != "ask"                       # they already chose / the Guide knows
    assert decide([two(), two(), led(), led(), led()], "en", today=TODAY, allow_ask=True)["level"] != "ask"
    assert decide([two(items=["a box"]) for _ in range(5)], "en", today=TODAY, allow_ask=True)["level"] != "ask"
    assert decide([two() for _ in range(5)], "en", mode="note", today=TODAY, allow_ask=True)["level"] != "ask"
