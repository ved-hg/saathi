"""Saathi backend: one endpoint, POST /ask (photo + question + mode -> short spoken answer).

The AI key lives here (environment variable), never in the web page.
Run locally:  uvicorn app.main:app --reload --port 8000
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import alerts
from .consensus import decide
from .prompts import (MODES, build_prompt, clean_answer, default_question, detect_lang, RESPONSE_SCHEMA,
                      build_check_prompt, CHECK_SCHEMA, build_scout_prompt, SCOUT_SCHEMA, clean_scout)

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

GEMINI_KEY = os.getenv("GEMINI_API_KEY", "").strip()
# Comma-separated list, tried in order (next one is used if a model is missing, busy or rate limited).
# Flash-Lite first: in testing it answered in ~1-2.5 s, while full Flash models were often overloaded (503) or slow.
GEMINI_MODELS = [m.strip() for m in os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite,gemini-flash-lite-latest,gemini-3.8-flash").split(",") if m.strip()]
HEDGE_AFTER = float(os.getenv("AI_HEDGE_AFTER", "3"))               # no answer after 3 s -> also ask in parallel
MAX_PARALLEL = 3
TOTAL_TIMEOUT = float(os.getenv("AI_TOTAL_TIMEOUT", "15"))          # the phone gives up at 20 s
COOLDOWN = 60.0                                                      # skip a model for 60 s after it was busy/slow
GEMINI_THINKING = os.getenv("GEMINI_THINKING", "low").strip().lower()  # low | medium | high | off
OPENAI_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
MOCK = os.getenv("SAATHI_MOCK", "").strip() in ("1", "true", "yes")
RATE_PER_MIN = int(os.getenv("RATE_LIMIT_PER_MIN", "30"))
# 5 checks (Version B, Read and Money): ask N times independently and compare the key facts.
CHECKS = max(1, min(7, int(os.getenv("CHECKS", "5"))))
CHECK_TEMPERATURE = float(os.getenv("CHECK_TEMPERATURE", "0.8"))    # some variety, so the checks are independent
CHECK_WAIT = float(os.getenv("CHECK_WAIT", "7"))                     # after this, answer with the checks that are back (>= 3)
# Scout: one quick look at a small live frame every ~2 s while guiding.
SCOUT_MODELS = [m.strip() for m in os.getenv("SCOUT_MODEL", ",".join(GEMINI_MODELS)).split(",") if m.strip()]
SCOUT_THINKING = os.getenv("SCOUT_THINKING", "minimal").strip().lower()
SCOUT_TIMEOUT = float(os.getenv("SCOUT_TIMEOUT", "6"))
SCOUT_PER_MIN = int(os.getenv("SCOUT_LIMIT_PER_MIN", "90"))   # the Guide looks about every 0.8 s
ALLOWED_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]
MAX_IMAGE_BYTES = 8 * 1024 * 1024

log = logging.getLogger("saathi")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


class AIError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http = httpx.AsyncClient(timeout=httpx.Timeout(25.0, connect=8.0))
    provider = "mock" if MOCK else "gemini" if GEMINI_KEY else "openai" if OPENAI_KEY else "NONE (set GEMINI_API_KEY)"
    log.info("Saathi backend ready. provider=%s models=%s", provider, GEMINI_MODELS if GEMINI_KEY else OPENAI_MODEL)
    app.state.email_check = asyncio.create_task(_email_check(app.state.http))   # logs Brevo's answer once at start
    yield
    await app.state.http.aclose()


app = FastAPI(title="Saathi", lifespan=lifespan, docs_url=None, redoc_url=None)
if ALLOWED_ORIGINS:  # only needed if the web page is hosted on a different domain than this server
    app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["POST", "GET"], allow_headers=["*"],
                       expose_headers=["X-Model", "X-Model-Ms"])

# ---------------------------------------------------------------- rate limit (protects the free AI quota)
_hits: dict[str, deque] = defaultdict(deque)


def _client_ip(req: Request) -> str:
    fwd = req.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() if fwd else (req.client.host if req.client else "?")


def _rate_limited(ip: str, bucket: str = "ask", limit: int | None = None) -> bool:
    now, q = time.monotonic(), _hits[bucket + "|" + ip]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= (RATE_PER_MIN if limit is None else limit):
        return True
    q.append(now)
    return False


# ---------------------------------------------------------------- AI providers
def _parse_json(text: str) -> dict | None:
    if not text:
        return None
    s, e = text.find("{"), text.rfind("}")
    if s < 0 or e <= s:
        return None
    try:
        return json.loads(text[s:e + 1])
    except json.JSONDecodeError:
        return None


_cooldown: dict[str, float] = {}


async def _gemini_once(http: httpx.AsyncClient, model: str, bodies: list[dict], deadline: float) -> tuple[dict | None, str]:
    """One request to one model. Retries once with plain settings if the model rejects an option (400)."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    for i, body in enumerate(bodies):
        left = max(1.0, deadline - time.monotonic())
        try:
            r = await http.post(url, headers={"x-goog-api-key": GEMINI_KEY}, json=body, timeout=httpx.Timeout(left, connect=5.0))
        except httpx.TimeoutException:
            raise AIError("timeout", f"{model} timed out")
        except httpx.HTTPError as exc:
            raise AIError("ai_unavailable", f"{model} network error: {type(exc).__name__}")
        if r.status_code == 200:
            data = r.json()
            parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            return _parse_json(text), model
        msg = r.text[:300]
        if r.status_code in (401, 403) or (r.status_code == 400 and "API key" in msg):
            raise AIError("bad_key", "The Gemini API key was rejected or is restricted.")
        if r.status_code == 400 and i == 0:
            log.info("gemini %s rejected options, retrying plain: %s", model, msg[:120].replace("\n", " "))
            continue
        log.warning("gemini %s -> HTTP %s: %s", model, r.status_code, msg[:120].replace("\n", " "))
        if r.status_code in (404, 429, 500, 503):
            _cooldown[model] = time.monotonic() + (3600 if r.status_code == 404 else COOLDOWN)
        raise AIError("rate_limited" if r.status_code == 429 else "ai_unavailable", f"{model} HTTP {r.status_code}")
    raise AIError("ai_unavailable", f"{model} rejected the request")


def _gemini_bodies(prompt: str, jpeg: bytes, schema: dict, temperature: float, max_tokens: int, thinking: str) -> list[dict]:
    """Request bodies: first with schema + thinking level, then a plain one in case the model rejects an option."""
    image_part = {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(jpeg).decode()}}
    full_cfg = {"temperature": temperature, "maxOutputTokens": max_tokens,
                "responseMimeType": "application/json", "responseSchema": schema}
    if thinking != "off":
        full_cfg["thinkingConfig"] = {"thinkingLevel": thinking}
    simple_cfg = {"temperature": temperature, "maxOutputTokens": max_tokens, "responseMimeType": "application/json"}
    contents = [{"role": "user", "parts": [{"text": prompt}, image_part]}]
    return [{"contents": contents, "generationConfig": full_cfg}, {"contents": contents, "generationConfig": simple_cfg}]


def _model_queue(models: list[str]) -> list[str]:
    now = time.monotonic()
    ready = [m for m in models if _cooldown.get(m, 0) <= now]
    return ready + [m for m in models if _cooldown.get(m, 0) > now]


async def gemini_many(http: httpx.AsyncClient, prompt: str, jpeg: bytes, n: int) -> tuple[list[dict], str]:
    """The 5 checks: n independent readings in parallel. Each failed reading is retried once on the next model.
    After CHECK_WAIT seconds we answer with the readings that are back, if there are at least 3."""
    bodies = _gemini_bodies(prompt, jpeg, CHECK_SCHEMA, CHECK_TEMPERATURE, 1024, GEMINI_THINKING)
    started = time.monotonic()
    deadline, soft = started + TOTAL_TIMEOUT, started + CHECK_WAIT

    async def one(i: int) -> tuple[dict | None, str]:
        queue = _model_queue(GEMINI_MODELS)
        last: AIError = AIError("ai_unavailable", "No Gemini model answered.")
        for model in queue[:2]:
            if time.monotonic() >= deadline:
                break
            try:
                return await _gemini_once(http, model, bodies, deadline)
            except AIError as exc:
                if exc.code == "bad_key":
                    raise
                last = exc
        raise last

    pending = {asyncio.create_task(one(i)) for i in range(n)}
    results: list[dict] = []
    used, last_err = "", None
    try:
        while pending:
            wait_until = soft if len(results) >= min(3, n) else deadline
            left = wait_until - time.monotonic()
            if left <= 0:
                break
            done, pending = await asyncio.wait(pending, timeout=left, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                exc = t.exception()
                if exc is not None:
                    if isinstance(exc, AIError) and exc.code == "bad_key":
                        raise exc
                    last_err = exc
                    continue
                raw, model = t.result()
                if isinstance(raw, dict):
                    results.append(raw)
                    used = model
    finally:
        for t in pending:
            t.cancel()
    if not results:
        if isinstance(last_err, AIError):
            raise last_err
        raise AIError("timeout", "The AI took too long.")
    log.info("checks: %d of %d readings back in %.1fs", len(results), n, time.monotonic() - started)
    return results, used


async def gemini_quick(http: httpx.AsyncClient, prompt: str, jpeg: bytes) -> tuple[dict | None, str]:
    """Scout: one fast call (small image, minimal thinking), one retry on the next model."""
    bodies = _gemini_bodies(prompt, jpeg, SCOUT_SCHEMA, 0.1, 400, SCOUT_THINKING)
    deadline = time.monotonic() + SCOUT_TIMEOUT
    last: AIError = AIError("ai_unavailable", "No Gemini model answered.")
    for model in _model_queue(SCOUT_MODELS)[:2]:
        if time.monotonic() >= deadline:
            break
        try:
            return await _gemini_once(http, model, bodies, deadline)
        except AIError as exc:
            if exc.code == "bad_key":
                raise
            last = exc
    raise last


async def ask_gemini(http: httpx.AsyncClient, prompt: str, jpeg: bytes, version: str) -> tuple[dict | None, str]:
    """Hedged call: if no answer after HEDGE_AFTER seconds, start a second request in parallel and
    use whichever answers first. This keeps answers fast when the free API has a slow moment."""
    bodies = _gemini_bodies(prompt, jpeg, RESPONSE_SCHEMA, 0.2, 2048 if version == "A" else 1024, GEMINI_THINKING)

    now = time.monotonic()
    deadline = now + TOTAL_TIMEOUT
    # Models that recently failed (busy / missing) go to the back of the queue.
    ready = [m for m in GEMINI_MODELS if _cooldown.get(m, 0) <= now]
    cooling = [m for m in GEMINI_MODELS if _cooldown.get(m, 0) > now]
    queue = ready + ready + cooling  # a slow model may be asked twice (its second request is often fast)
    pending: dict[asyncio.Task, str] = {}
    last = AIError("ai_unavailable", "No Gemini model answered.")

    def launch():
        m = queue.pop(0)
        pending[asyncio.create_task(_gemini_once(http, m, bodies, deadline))] = m

    try:
        launch()
        while pending:
            left = deadline - time.monotonic()
            if left <= 0:
                raise AIError("timeout", "The AI took too long.")
            done, _ = await asyncio.wait(pending.keys(), timeout=min(HEDGE_AFTER, left), return_when=asyncio.FIRST_COMPLETED)
            if not done:
                if queue and len(pending) < MAX_PARALLEL:
                    log.info("gemini slow (%s), hedging with %s", ", ".join(pending.values()), queue[0])
                    launch()
                continue
            for t in done:
                model = pending.pop(t)
                exc = t.exception()
                if exc is None:
                    return t.result()
                if isinstance(exc, AIError) and exc.code == "bad_key":
                    raise exc
                log.warning("gemini attempt failed: %s", exc)
                last = exc if isinstance(exc, AIError) else AIError("ai_unavailable", str(exc))
            if not pending and queue:
                launch()
        raise last
    finally:
        for t in pending:
            t.cancel()


async def ask_openai(http: httpx.AsyncClient, prompt: str, jpeg: bytes, version: str,
                     temperature: float = 0.2) -> tuple[dict | None, str]:
    data_url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    body = {
        "model": OPENAI_MODEL,
        "temperature": temperature,
        "max_tokens": 800 if version == "A" else 300,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": data_url, "detail": "auto"}},
        ]}],
    }
    try:
        r = await http.post("https://api.openai.com/v1/chat/completions",
                            headers={"Authorization": f"Bearer {OPENAI_KEY}"}, json=body)
    except httpx.HTTPError as exc:
        raise AIError("ai_unavailable", f"Network error reaching OpenAI: {exc}")
    if r.status_code in (401, 403):
        raise AIError("bad_key", "The OpenAI API key was rejected.")
    if r.status_code == 429:
        raise AIError("rate_limited", "OpenAI rate limit.")
    if r.status_code != 200:
        raise AIError("ai_unavailable", f"OpenAI HTTP {r.status_code}: {r.text[:200]}")
    text = r.json()["choices"][0]["message"]["content"]
    return _parse_json(text), OPENAI_MODEL


async def openai_many(http: httpx.AsyncClient, prompt: str, jpeg: bytes, n: int) -> tuple[list[dict], str]:
    got = await asyncio.gather(*[ask_openai(http, prompt, jpeg, "B", CHECK_TEMPERATURE) for _ in range(n)],
                               return_exceptions=True)
    results = [g[0] for g in got if isinstance(g, tuple) and isinstance(g[0], dict)]
    if not results:
        err = next((g for g in got if isinstance(g, AIError)), None)
        raise err or AIError("ai_unavailable", "OpenAI did not answer.")
    return results, OPENAI_MODEL


def mock_answer(mode: str, lang: str, version: str, question: str) -> dict:
    """Canned answers so the app can be demoed / tested without an AI key (SAATHI_MOCK=1)."""
    unsure = "blur" in question.lower() or "धुंध" in question
    hi = lang == "hi"
    if unsure:
        return {"speak": "मैं एक्सपायरी तारीख नहीं पढ़ पाया। फ़ोन पट्टी के और पास लाइए।" if hi else
                "I could not read the expiry date. Move the phone closer to the strip.",
                "detail": "", "confidence": "low", "hazard": False, "lang": lang}
    table = {
        "scene": ("सावधान। 2 मीटर आगे सीढ़ी नीचे है। दाईं ओर दरवाज़ा है।", "Careful. Step down 2 metres ahead. Door on your right.",
                  "A corridor with tiled floor. A notice board on the left wall.", True),
        "read": ("पैरासिटामोल 500 mg। एक्सपायरी मार्च 2027।", "Paracetamol 500 mg. Expiry March 2027.",
                 "Strip of 10 tablets. Batch number B2241. Made by an Indian company.", False),
        "note": ("यह 500 रुपये का नोट है।", "This is a 500 rupee note.", "Stone-grey colour, Red Fort on the back.", False),
    }
    s_hi, s_en, detail, hazard = table[mode]
    if version == "A":
        s_en = s_en + " " + detail + " Let me know if you would like more information about anything else in the picture."
        detail = ""
    return {"speak": s_hi if hi else s_en, "detail": detail, "confidence": "high", "hazard": hazard, "lang": lang}


def mock_readings(mode: str, lang: str, question: str, n: int) -> list[dict]:
    """Canned independent readings for the 5 checks (SAATHI_MOCK=1). A question containing 'blur' gives
    readings that disagree, so the 'not sure' path can be demoed too."""
    unsure = "blur" in question.lower() or "धुंध" in question
    hi = lang == "hi"

    def r(**kw):
        base = {"kind": "medicine", "name": "Paracetamol", "strength": "500 mg", "expiry": "03/2027", "value": "",
                "text": "Paracetamol Tablets IP 500 mg", "unclear": [], "reason": "none",
                "speak": "पैरासिटामोल 500 mg। एक्सपायरी मार्च 2027।" if hi else "Paracetamol 500 mg. Expiry March 2027.",
                "detail": "10 गोलियों का पत्ता। बैच B2241।" if hi else "Strip of 10 tablets. Batch B2241."}
        base.update(kw)
        return base
    if mode == "note":
        note = lambda v: r(kind="money", name="", strength="", expiry="", value=v, text=f"{v} Reserve Bank of India",
                           speak=f"यह {v} रुपये का नोट है।" if hi else f"This is a {v} rupee note.", detail="")
        seq = [note("500"), note("200"), note("500"), note("200"), note("")] if unsure else [note("500")] * 5
    elif unsure:
        seq = [r(strength="500 mg", reason="glare"), r(strength="650 mg", reason="glare"),
               r(expiry="", unclear=["expiry"], reason="glare"), r(strength="650 mg", expiry=""),
               r(strength="250 mg", reason="glare")]
    else:
        seq = [r(), r(strength="500mg"), r(expiry="MAR 2027"), r(), r(name="PARACETAMOL IP")]
    return [seq[i % len(seq)] for i in range(n)]


def mock_scout(target: str, n: int, kind: str) -> dict:
    """Scripted scout replies (SAATHI_MOCK=1) so the guidance can be rehearsed without a key:
    not found -> found on the left, too far -> centred (name readable) -> other side (expiry readable)."""
    money = kind == "note"
    obj = "500 rupee note" if money else "medicine bottle" if kind == "bottle" else "medicine strip"
    steps = [
        {"found": False, "object": "nothing clear", "match": "unsure", "horizontal": "none", "vertical": "none",
         "distance": "none", "parts": [], "text": "", "next": "none", "box": []},
        {"found": True, "object": obj, "match": "yes", "horizontal": "left", "vertical": "middle",
         "distance": "too_far", "parts": [], "text": "", "next": "none", "box": [420, 60, 560, 230]},
        {"found": True, "object": obj, "match": "yes", "horizontal": "center", "vertical": "middle", "distance": "ok",
         "parts": ["value"] if money else ["name", "strength"], "text": "500" if money else "Paracetamol 500 mg",
         "next": "none" if money else "rotate", "box": [250, 220, 760, 790]},
        {"found": True, "object": obj, "match": "yes", "horizontal": "center", "vertical": "middle", "distance": "ok",
         "parts": ["value"] if money else ["expiry"], "text": "500" if money else "EXP 03/2027", "next": "none",
         "box": [250, 220, 760, 790]},
    ]
    return steps[min(max(n, 0), len(steps) - 1)]


# ---------------------------------------------------------------- routes
async def _email_check(http):
    try:
        st = await alerts.check(http, force=True)
        log.info("email check at start: %s", st)
    except Exception as exc:                      # never let this stop the server
        log.warning("email check failed: %s", type(exc).__name__)


@app.get("/health")
async def health(request: Request):
    provider = "mock" if MOCK else "gemini" if GEMINI_KEY else "openai" if OPENAI_KEY else None
    model = GEMINI_MODELS[0] if provider == "gemini" else OPENAI_MODEL if provider == "openai" else provider
    try:
        email = await alerts.check(request.app.state.http)   # "ready", "off", or "blocked" + Brevo's reason
    except Exception:
        email = {"email": "ready" if alerts.ready() else "off"}
    return {"ok": provider is not None, "provider": provider, "model": model, "checks": CHECKS, **email}


@app.post("/alert")
async def alert(
    request: Request,
    kind: str = Form(""),          # unsure | expired | help | asked | errors
    said: str = Form(""),          # what Saathi said (goes into the email)
    level: int = Form(0),          # 2 or 3: emails are only for these levels
    photo: UploadFile = File(None),
):
    """Email the caretaker (CARETAKER_EMAIL on the server) about one of five situations. See app/alerts.py."""
    jpeg = None
    if photo is not None:
        try:
            jpeg = await photo.read()
        except Exception:
            jpeg = None
    status, body = await alerts.send(request.app.state.http, kind.strip().lower(), said, level, jpeg or None,
                                     _client_ip(request))
    log.info("alert kind=%s level=%s -> %s %s", kind, level, status, body.get("error", "ok"))
    return JSONResponse(body, status_code=status)


@app.post("/ask")
async def ask(
    request: Request,
    photo: UploadFile = File(...),
    question: str = Form(""),
    mode: str = Form("scene"),
    version: str = Form("B"),
    lang: str = Form("auto"),
    last_lang: str = Form("en"),
    checks: int = Form(0),        # Version B, Read and Money: independent readings to compare (0 = server default)
    views: int = Form(1),         # guided mode: the photo may show up to 3 sides of the item side by side
    searched: int = Form(0),      # guided mode: 1 = the user turned the item all around
    focus: str = Form(""),        # guided mode: what they want read, e.g. "the expiry date"
    prior: str = Form(""),        # a retry after "not sure": JSON list of the earlier tries' fields (other photos)
    noask: int = Form(0),         # 1 = do not ask "which one?" (they already chose, or the Guide knows the target)
):
    if _rate_limited(_client_ip(request)):
        return JSONResponse({"error": "rate_limited", "message": "Too many requests, wait a moment."}, status_code=429)
    mode = mode if mode in MODES else "scene"
    version = "A" if version.upper() == "A" else "B"
    jpeg = await photo.read()
    if not jpeg:
        return JSONResponse({"error": "no_photo", "message": "No photo received."}, status_code=400)
    if len(jpeg) > MAX_IMAGE_BYTES:
        return JSONResponse({"error": "too_big", "message": "Photo is too large."}, status_code=413)

    question = question.strip()[:300]
    reply_lang = detect_lang(question, lang, last_lang)
    q = question or default_question(mode, reply_lang)
    use_checks = version == "B" and mode in ("read", "note")
    n = max(1, min(7, checks or CHECKS)) if use_checks else 1
    views = max(1, min(3, views))
    focus = focus.strip()[:160]

    t0 = time.perf_counter()
    model = "mock"
    http = request.app.state.http
    try:
        if use_checks:
            prompt = build_check_prompt(mode, q, reply_lang, views, focus)
            if MOCK:
                readings = mock_readings(mode, reply_lang, q, n)
            elif GEMINI_KEY:
                try:
                    readings, model = await gemini_many(http, prompt, jpeg, n)
                except AIError as exc:
                    if not OPENAI_KEY or exc.code == "bad_key":
                        raise
                    log.warning("gemini checks failed (%s), falling back to OpenAI", exc.code)
                    readings, model = await openai_many(http, prompt, jpeg, n)
            elif OPENAI_KEY:
                readings, model = await openai_many(http, prompt, jpeg, n)
            else:
                raise AIError("no_key", "Server has no AI key. Set GEMINI_API_KEY.")
        else:
            prompt = build_prompt(mode, q, reply_lang, version)
            if MOCK:
                raw = mock_answer(mode, reply_lang, version, q)
            elif GEMINI_KEY:
                try:
                    raw, model = await ask_gemini(http, prompt, jpeg, version)
                except AIError as exc:
                    if not OPENAI_KEY or exc.code == "bad_key":
                        raise
                    log.warning("gemini failed (%s), falling back to OpenAI", exc.code)
                    raw, model = await ask_openai(http, prompt, jpeg, version)
            elif OPENAI_KEY:
                raw, model = await ask_openai(http, prompt, jpeg, version)
            else:
                raise AIError("no_key", "Server has no AI key. Set GEMINI_API_KEY.")
    except AIError as exc:
        log.error("ask failed: %s %s", exc.code, exc)
        status = {"rate_limited": 429, "no_key": 503, "bad_key": 502, "timeout": 504}.get(exc.code, 502)
        return JSONResponse({"error": exc.code, "message": str(exc)}, status_code=status)

    ms = round((time.perf_counter() - t0) * 1000)
    if use_checks:
        result = decide(readings, reply_lang, mode=mode, searched=bool(searched), prior=_parse_prior(prior),
                        allow_ask=not noask and not views_n_gt1(views) and not prior)
        answer = clean_answer({"speak": result["speak"], "detail": result["detail"], "confidence": result["confidence"],
                               "hazard": result["hazard"]}, version, reply_lang)
        answer.update({k: result[k] for k in ("level", "agree", "checks", "kind", "fields", "recheck", "photos", "object")})
        if result.get("ask_which"):
            answer["ask_which"] = result["ask_which"]
    else:
        answer = clean_answer(raw, version, reply_lang)
        answer.update(level=("sure" if answer["confidence"] == "high" else "unsure") if version == "B" else None,
                      agree="", checks=1, kind="", fields={}, recheck=[], photos=1, object="")
    log.info("ask mode=%s ver=%s lang=%s level=%s agree=%s hazard=%s model=%s %dms img=%dKB views=%d",
             mode, version, answer["lang"], answer["level"], answer["agree"], answer["hazard"], model, ms,
             len(jpeg) // 1024, views)
    return JSONResponse(answer, headers={"X-Model": model, "X-Model-Ms": str(ms), "Cache-Control": "no-store"})


def views_n_gt1(views) -> bool:
    try:
        return int(views or 1) > 1
    except (TypeError, ValueError):
        return False


def _parse_prior(raw: str) -> list:
    """The phone sends back what earlier tries read (at most 2). Anything odd is ignored."""
    if not raw or len(raw) > 4000:
        return []
    try:
        val = json.loads(raw)
    except ValueError:
        return []
    return [p for p in val if isinstance(p, dict)][-2:] if isinstance(val, list) else []


@app.post("/scout")
async def scout(
    request: Request,
    photo: UploadFile = File(...),
    target: str = Form(""),       # what the user said they are looking for, e.g. "my medicine bottle"
    focus: str = Form(""),        # what they want read, e.g. "the medicine name, strength and expiry date"
    kind: str = Form(""),         # strip | bottle | packet | note | sign | paper | medicine | other (from the phone)
    seen: str = Form(""),         # text already read from other sides
    n: int = Form(0),             # how many scout calls this guided session has made (mock mode uses it)
):
    """Live guidance: one quick look at a small frame. Is the thing there, is it the right thing, where, readable yet?"""
    if _rate_limited(_client_ip(request), "scout", SCOUT_PER_MIN):
        return JSONResponse({"error": "rate_limited", "message": "Too many scout requests."}, status_code=429)
    jpeg = await photo.read()
    if not jpeg:
        return JSONResponse({"error": "no_photo", "message": "No photo received."}, status_code=400)
    if len(jpeg) > 2 * 1024 * 1024:
        return JSONResponse({"error": "too_big", "message": "Scout frame is too large."}, status_code=413)

    prompt = build_scout_prompt(target.strip(), focus.strip(), seen.strip())
    t0 = time.perf_counter()
    model = "mock"
    try:
        if MOCK:
            raw = mock_scout(target, n, kind)
        elif GEMINI_KEY:
            raw, model = await gemini_quick(request.app.state.http, prompt, jpeg)
        elif OPENAI_KEY:
            raw, model = await ask_openai(request.app.state.http, prompt, jpeg, "B", 0.1)
        else:
            raise AIError("no_key", "Server has no AI key. Set GEMINI_API_KEY.")
    except AIError as exc:
        status = {"rate_limited": 429, "no_key": 503, "bad_key": 502, "timeout": 504}.get(exc.code, 502)
        return JSONResponse({"error": exc.code, "message": str(exc)}, status_code=status)
    ms = round((time.perf_counter() - t0) * 1000)
    out = clean_scout(raw)
    log.info("scout n=%s kind=%s found=%s match=%s pos=%s/%s dist=%s parts=%s next=%s %dms",
             n, kind, out["found"], out["match"], out["horizontal"], out["vertical"], out["distance"],
             ",".join(out["parts"]), out["next"], ms)
    return JSONResponse(out, headers={"X-Model": model, "X-Model-Ms": str(ms), "Cache-Control": "no-store"})


# ---------------------------------------------------------------- web page (same origin = no CORS, one https link)
STATIC = ROOT / "static"


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/", StaticFiles(directory=STATIC), name="static")
