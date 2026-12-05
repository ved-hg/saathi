"""Caretaker emails: what they say, who gets them, and the limits (dry run, nothing is sent)."""
import asyncio
import datetime as dt
import os

from app import alerts


def setup_function(_):
    os.environ.update(CARETAKER_EMAIL="carer@example.com", ALERT_DRY_RUN="1")
    os.environ.pop("BREVO_API_KEY", None)
    alerts.SENT.clear(); alerts._last.clear(); alerts._day.clear()


def send(kind, said="", level=3, photo=None, who="1.2.3.4"):
    return asyncio.run(alerts.send(None, kind, said, level, photo, who))


def test_email_says_what_happened_in_plain_english():
    when = dt.datetime(2026, 12, 6, 16, 10, tzinfo=dt.timezone.utc)
    subject, text, html = alerts.build("unsure", "It's Dolo 650. I couldn't read the expiry date clearly.", 3, when, True)
    assert subject == "Saathi: Saathi could not read something clearly"
    assert "tried 3 times" in text and 'What Saathi said: "It\'s Dolo 650.' in text
    assert "6 Dec 2026, 9:40 PM (India time)" in text and "Level 3 (completely blind)" in text
    assert "photo Saathi used is attached" in text and "not an emergency service" in text
    assert "<p>" in html and "&quot;" in html or "&#x27;" in html


def test_five_situations_are_sent_with_photo_only_where_it_helps():
    for kind in ("unsure", "expired", "help", "asked", "errors"):
        assert send(kind, "x", photo=b"jpegdata") == (200, {"ok": True})
    photos = {m["kind"]: m["photo"] for m in alerts.SENT}
    assert photos == {"unsure": 8, "expired": 8, "help": 0, "asked": 8, "errors": 0}
    assert all(m["to"] == ["carer@example.com"] for m in alerts.SENT)


def test_only_levels_2_and_3():
    assert send("help", level=1)[0] == 403 and send("help", level=0)[0] == 403
    assert send("help", level=2)[0] == 200


def test_once_per_situation_per_10_minutes_and_a_daily_cap():
    assert send("unsure")[0] == 200
    assert send("unsure") == (429, {"ok": False, "error": "too_soon"})
    assert send("unsure", who="5.6.7.8")[0] == 200            # another phone
    assert send("expired")[0] == 200                           # another situation
    alerts._last.clear()
    alerts._day[dt.date.today().isoformat()] = alerts.DAILY_CAP
    assert send("help") == (429, {"ok": False, "error": "daily_limit"})


def test_not_set_up_and_unknown():
    os.environ.pop("CARETAKER_EMAIL")
    assert send("help") == (503, {"ok": False, "error": "not_set_up"})
    os.environ.update(CARETAKER_EMAIL="carer@example.com", ALERT_DRY_RUN="0")
    assert send("help") == (503, {"ok": False, "error": "not_set_up"})   # no Brevo key
    assert send("party")[0] == 400
    assert not alerts.SENT


def test_recipient_only_from_the_server_and_well_formed():
    os.environ["CARETAKER_EMAIL"] = "a@x.com, not-an-email , b@y.org"
    assert alerts.recipients() == ["a@x.com", "b@y.org"]
