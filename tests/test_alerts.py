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


class _Resp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body
        self.text = str(body)

    def json(self):
        return self._body


class _FakeBrevo:
    """Stands in for Brevo: answers the sender lookup and the send with the given replies."""
    def __init__(self, senders, sent=(201, {"messageId": "x"})):
        self.senders, self.sent, self.calls = senders, sent, []

    async def get(self, url, headers=None):
        self.calls.append(("GET", url)); return _Resp(*self.senders)

    async def post(self, url, json=None, headers=None):
        self.calls.append(("POST", url)); return _Resp(*self.sent)


def _live():
    os.environ.pop("ALERT_DRY_RUN", None); os.environ.pop("ALERT_FROM", None)
    os.environ["BREVO_API_KEY"] = "test-key"
    alerts._sender.clear(); alerts._state.update(status="", reason="", at=0.0)


def test_key_that_cannot_list_senders_sends_as_the_caretaker():
    _live()                                   # a Brevo key restricted to "Transactional email": /senders -> 403
    http = _FakeBrevo((403, {"code": "permission_denied", "message": "Key not authorized for this endpoint"}))
    assert asyncio.run(alerts.send(http, "asked", "It's Dolo 650.", 3, b"jpg", "9.9.9.9")) == (200, {"ok": True})
    assert ("POST", alerts.BREVO_SEND) in http.calls and alerts._sender["email"] == "carer@example.com"
    assert asyncio.run(alerts.check(http)) == {"email": "ready"}


def test_brevo_refusal_is_explained_and_not_counted():
    _live()
    http = _FakeBrevo((403, {"message": "no"}), sent=(400, {"code": "invalid_parameter", "message": "sender is not valid"}))
    st, body = asyncio.run(alerts.send(http, "asked", "", 3, b"jpg", "9.9.9.9"))
    assert (st, body["error"]) == (502, "send_failed")
    assert not alerts._last and sum(alerts._day.values()) == 0          # a retry is not "too soon"
    assert "sender is not valid" in alerts._state["reason"] and "test-key" not in alerts._state["reason"]
    os.environ["CARETAKER_EMAIL"] = ""                                   # nobody to fall back to: explained on /health
    http = _FakeBrevo((403, {"message": "unrecognised IP address 1.2.3.4"}))
    os.environ["CARETAKER_EMAIL"] = "carer@example.com"
    alerts._sender.clear(); alerts._state["at"] = 0.0
    http.senders = (500, {"message": "Brevo is down"})
    chk = asyncio.run(alerts.check(http))
    assert chk["email"] == "blocked" and "500" in chk["email_problem"] and "Brevo is down" in chk["email_problem"]


def test_once_brevo_is_fixed_the_email_goes():
    _live()
    http = _FakeBrevo((200, {"senders": [{"email": "team@example.com", "active": True}]}))
    assert asyncio.run(alerts.check(http, force=True)) == {"email": "ready"}
    assert asyncio.run(alerts.send(http, "asked", "It's Dolo 650.", 3, b"jpg", "9.9.9.9")) == (200, {"ok": True})
    assert ("POST", alerts.BREVO_SEND) in http.calls
