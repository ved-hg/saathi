"""Email the caretaker when Saathi sees a problem (Levels 2 and 3, sent automatically by the phone).

Set only on the server (Render -> Environment), never in the code or on the phone:
  BREVO_API_KEY    the Brevo key (brevo.com -> SMTP & API -> API keys)
  CARETAKER_EMAIL  who receives the emails (comma-separated for more than one)
  ALERT_FROM       optional sender address; default: the first active sender in the Brevo account (a key that may
                   only send emails cannot list senders: then the first CARETAKER_EMAIL is used as the sender)
  ALERT_DRY_RUN=1  tests: build the email but do not send it (kept in SENT)

The phone cannot choose the recipient, so the public app cannot be used to email anyone else, and every situation
is rate-limited (plus a daily cap), so a stuck loop cannot flood the caretaker's inbox or the free Brevo quota.
"""
from __future__ import annotations

import base64
import datetime as dt
import html
import logging
import os
import re
import time

log = logging.getLogger("saathi.alerts")

BREVO_SEND = "https://api.brevo.com/v3/smtp/email"
BREVO_SENDERS = "https://api.brevo.com/v3/senders"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30), "IST")   # India has no daylight saving

# The five situations. gap = at most one email per situation per phone in this many seconds.
SITUATIONS = {
    "unsure":  {"gap": 600, "photo": True,
                "subject": "Saathi could not read something clearly",
                "what": "Saathi tried 3 times but could not read an important part (for example a medicine's expiry date "
                        "or strength) clearly, so it did not guess."},
    "expired": {"gap": 600, "photo": True,
                "subject": "Saathi found an expired item",
                "what": "Saathi read a medicine or food item that has expired."},
    "help":    {"gap": 300, "photo": False,
                "subject": "Help was asked for in Saathi",
                "what": "They pressed and held the help strip (or asked Saathi to call you)."},
    "asked":   {"gap": 60, "photo": True,
                "subject": "A photo from Saathi",
                "what": "They asked Saathi to send you this photo and what it read."},
    "errors":  {"gap": 600, "photo": False,
                "subject": "Saathi is having trouble working",
                "what": "Saathi failed several times in a few minutes (no internet, the AI was busy, or it timed out), "
                        "so they may not be able to use it right now."},
}
LEVELS = {2: "Level 2 (about 80% of sight lost)", 3: "Level 3 (completely blind)"}
DAILY_CAP = 40
MAX_PHOTO = 3 * 1024 * 1024
EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")

SENT: list[dict] = []                 # dry-run record (tests)
_last: dict[tuple[str, str], float] = {}
_day: dict[str, int] = {}
_sender: dict[str, str] = {}


def _env(name: str) -> str:
    return os.getenv(name, "").strip()


def recipients() -> list[str]:
    return [e.strip() for e in _env("CARETAKER_EMAIL").split(",") if EMAIL_RE.match(e.strip())]


def dry_run() -> bool:
    return _env("ALERT_DRY_RUN") == "1"


def ready() -> bool:
    """Is email set up? (Shown in /health without revealing anything.)"""
    return bool(recipients()) and (dry_run() or bool(_env("BREVO_API_KEY")))


def build(kind: str, said: str, level: int, when: dt.datetime, has_photo: bool) -> tuple[str, str, str]:
    """Subject, plain text and HTML of the email, in simple English for the caretaker."""
    sit = SITUATIONS[kind]
    stamp = when.astimezone(IST).strftime("%d %b %Y, %I:%M %p").replace(" 0", " ").lstrip("0") + " (India time)"
    said = re.sub(r"\s+", " ", said or "").strip()[:600]
    lines = [
        "Hello,",
        "",
        "This is an automatic message from Saathi, the reading app.",
        "",
        sit["what"],
        "",
    ]
    if said:
        lines += [f'What Saathi said: "{said}"', ""]
    lines += [f"Time: {stamp}", f"Setting: {LEVELS.get(level, 'Level ' + str(level))}"]
    if has_photo:
        lines.append("The photo Saathi used is attached.")
    lines += ["", "You may want to give them a call.", "",
              "Saathi (sent automatically; this is not an emergency service)"]
    text = "\n".join(lines)
    body = "".join(f"<p>{html.escape(block).replace(chr(10), '<br>')}</p>" for block in text.split("\n\n"))
    return "Saathi: " + sit["subject"], text, f"<div style=\"font-family:Arial,sans-serif;font-size:15px\">{body}</div>"


def _allowed(kind: str, who: str, now: float) -> str:
    """'' if this email may go now, else why not."""
    if now - _last.get((who, kind), 0.0) < SITUATIONS[kind]["gap"]:
        return "too_soon"
    today = dt.date.today().isoformat()
    if _day.get(today, 0) >= DAILY_CAP:
        return "daily_limit"
    return ""


# What the last talk with Brevo said: "" = not checked yet, "ready", or the reason it failed (shown on /health).
_state = {"status": "", "reason": "", "at": 0.0}


def _brevo_reason(r) -> str:
    """Brevo's own words for a refusal, short (never contains the key)."""
    try:
        j = r.json()
        msg = str(j.get("message") or j.get("code") or "")
    except Exception:
        msg = r.text or ""
    return re.sub(r"\s+", " ", msg).strip()[:240]


async def _from_address(http, key: str) -> str:
    """The sender: ALERT_FROM, else the first active sender in the Brevo account (found once, then remembered)."""
    if _env("ALERT_FROM"):
        return _env("ALERT_FROM")
    if _sender.get("email"):
        return _sender["email"]
    try:
        r = await http.get(BREVO_SENDERS, headers={"api-key": key, "accept": "application/json"})
    except Exception as e:
        _state.update(status="error", reason="could not reach Brevo (" + type(e).__name__ + ")", at=time.time())
        log.warning("brevo: could not reach Brevo: %s", type(e).__name__)
        return ""
    if r.status_code == 200:
        for s in r.json().get("senders", []):
            if s.get("active") and s.get("email"):
                _sender["email"] = s["email"]
                _state.update(status="ready", reason="", at=time.time())
                return s["email"]
        _state.update(status="error", reason="no verified sender in Brevo (Settings > Senders)", at=time.time())
        log.warning("brevo: the account has no active (verified) sender")
        return ""
    why = _brevo_reason(r)
    if r.status_code in (401, 403) and recipients():
        # A key restricted to "Transactional email" may send but not list senders. The caretaker's own address is
        # usually the account's verified sender, so send as that; if Brevo refuses the email, its reason is logged.
        guess = recipients()[0]
        _sender["email"] = guess
        _state.update(status="ready", reason="", at=time.time())
        log.info("brevo: this key cannot list senders (%s), so sending as the caretaker address", r.status_code)
        return guess
    _state.update(status="error", reason="Brevo said %s: %s" % (r.status_code, why), at=time.time())
    log.warning("brevo: sender lookup refused (status %s): %s", r.status_code, why)
    return ""


async def check(http, force: bool = False) -> dict:
    """Ask Brevo once whether emails can go out (at start-up, and from /health at most once a minute while broken)."""
    key = _env("BREVO_API_KEY")
    if not recipients() or not (key or dry_run()):
        return {"email": "off"}
    if dry_run():
        return {"email": "ready"}
    stale = time.time() - _state["at"] > 60
    if force or (_state["status"] != "ready" and stale):
        _sender.pop("email", None)
        sender = await _from_address(http, key)
        if sender:
            log.info("brevo: ready, sending as %s", sender)
    if _state["status"] == "ready":
        return {"email": "ready"}
    return {"email": "blocked" if _state["status"] == "error" else "unchecked", "email_problem": _state["reason"]}


async def send(http, kind: str, said: str, level: int, photo: bytes | None, who: str) -> tuple[int, dict]:
    """Send one situation email. Returns (HTTP status for the phone, small JSON body)."""
    if kind not in SITUATIONS:
        return 400, {"ok": False, "error": "unknown_situation"}
    if level not in LEVELS:
        return 403, {"ok": False, "error": "level"}           # Levels 2 and 3 only
    to = recipients()
    key = _env("BREVO_API_KEY")
    if not to or not (key or dry_run()):
        return 503, {"ok": False, "error": "not_set_up"}
    now = time.time()
    why = _allowed(kind, who, now)
    if why:
        return 429, {"ok": False, "error": why}
    if not SITUATIONS[kind]["photo"] or (photo is not None and len(photo) > MAX_PHOTO):
        photo = None
    subject, text, html_body = build(kind, said, level, dt.datetime.now(dt.timezone.utc), bool(photo))
    _last[(who, kind)] = now
    today = dt.date.today().isoformat()
    _day[today] = _day.get(today, 0) + 1

    if dry_run():
        SENT.append({"kind": kind, "to": to, "subject": subject, "text": text, "photo": len(photo or b"")})
        return 200, {"ok": True}
    sender = await _from_address(http, key)
    if not sender:                                          # not counted: the phone may try again once it is fixed
        _last.pop((who, kind), None)
        _day[today] = max(0, _day.get(today, 1) - 1)
        return 503, {"ok": False, "error": "no_sender"}
    payload = {"sender": {"name": "Saathi", "email": sender}, "to": [{"email": e} for e in to],
               "subject": subject, "textContent": text, "htmlContent": html_body}
    if photo:
        payload["attachment"] = [{"name": "saathi-photo.jpg", "content": base64.b64encode(photo).decode()}]
    try:
        r = await http.post(BREVO_SEND, json=payload,
                            headers={"api-key": key, "accept": "application/json", "content-type": "application/json"})
    except Exception as e:                                  # network trouble: let the phone try again later
        _last.pop((who, kind), None)
        log.warning("brevo send failed: %s", type(e).__name__)
        return 502, {"ok": False, "error": "send_failed"}
    if r.status_code in (200, 201, 202):
        _state.update(status="ready", reason="", at=time.time())
        return 200, {"ok": True}
    _last.pop((who, kind), None)
    _day[today] = max(0, _day.get(today, 1) - 1)
    _sender.pop("email", None)                              # look the sender up again next time
    why = _brevo_reason(r)
    _state.update(status="error", reason="Brevo refused the email (%s): %s" % (r.status_code, why), at=time.time())
    log.warning("brevo send refused: %s %s", r.status_code, why)
    return 502, {"ok": False, "error": "send_failed"}
