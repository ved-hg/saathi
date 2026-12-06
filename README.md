# Saathi (साथी)

A phone web app for people who are blind or have low vision. Point the camera, tap anywhere, and Saathi says what it is, out loud, in Hindi or English.

**New: Guide + checks.** Press **Guide**, say what you want to read ("my medicine bottle"), and Saathi steers you to it with soft
ticks, gentle words and small vibrations, checks it is the right thing, asks you to turn the bottle to find the expiry date,
and then reads it. For Read and Money, the AI reads the photo **5 times independently** and Saathi only says what the
readings agree on: **sure**, **probably**, or **not sure** (on medicine and money it then refuses to guess).
HAI course project, BITS Pilani.

**Live app:** https://saathi-aalv.onrender.com  ·  Study settings: https://saathi-aalv.onrender.com/#study

<img src="docs/qr.png" alt="QR code to open Saathi on a phone" width="220">

```
saathi/
  app/main.py        FastAPI server: POST /ask, POST /scout, GET /health, serves the web page
  app/prompts.py     All AI rules (Version A and B prompts, check prompt, scout prompt, 25-word cap, language choice)
  app/consensus.py   The checks: compares the independent readings, decides sure / probably / not sure, what to say
  static/            The web page (index.html, app.js, guide.js, style.css, Carlito font)
  tests/             python -m pytest -q tests   and   node tests/guide.test.js
  tools/try_ask.py   Send a photo from your laptop to /ask (for the test checklist)
  render.yaml        One-click deploy to Render (free)
```

## 1. Run it on your laptop

```bash
cd saathi
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env          # then paste your Gemini key into .env
.venv/bin/uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000. The camera works on `localhost`, but **not** if you double-click the HTML file.
No key yet? Run `SAATHI_MOCK=1 .venv/bin/uvicorn app.main:app --port 8000` to try the app with canned answers.

Get a free Gemini key at https://aistudio.google.com/apikey. It goes **only** in `.env` (local) or in Render's settings (online), never in the web page or in git.

## 2. Put it online (free, https, no login for users)

1. Push the `saathi` folder to a GitHub repo (`.env` is git-ignored).
2. On https://render.com: **New → Blueprint** → pick the repo. Render reads `render.yaml`.
3. When asked, paste your key into `GEMINI_API_KEY`.
4. After the build you get `https://saathi-xxxx.onrender.com`. Open it on any phone.

Free Render servers sleep after 15 minutes idle; the first open then takes about 50 seconds. **Open the link a minute before each study session.**

## 3. How to use it

| What | How |
|---|---|
| Take a photo | **Tap** the camera area (every level) |
| Speak to Saathi | **Double tap** the camera area (every level), or press **Speak**; ask (e.g. "Ye kaun si dawai hai?", "find my medicine", "what's in front of me") |
| Change mode | Bottom buttons (Level 1/2), or just ask: "read this", "which note is this", "what's in front of me" |
| Extra detail | **More** (or say "aur batao") |
| Repeat | Say "say that again" / "repeat" / "dobara" |
| Call family | Press and **hold** **Help** for 1 second |
| Reply language | Top-right button: Auto (same as the question) → हिंदी → English |
| **Guide** (Version B) | Press **Guide** (or say "help me find my medicine"). Say or pick what to find. Follow the soft words (a small buzz = closer). Tap any time to read straight away. Press **Stop** to stop |
| Sounds (Version B) | 1 beep = sure. 2 beeps = probably. 1 low long tone = not sure, with a retake tip |

### Vision levels (chosen every time Saathi opens)

Every open starts on **"Choose your level"**: three big bands, **top = Level 1, middle = Level 2, bottom = Level 3**
(the last one used is marked "last time"). One touch picks the level, so it is never carried over by surprise. To
choose by voice instead, tap **Say it** (top right; phones only allow speech after a touch). Saathi then asks
**"How much of your sight have you lost?"** and listens. The answer picks the level straight away:

| Say (English / Hindi) | Level |
|---|---|
| "thirty percent", "level one", "I can see a little" / "तीस प्रतिशत", "लेवल एक", "थोड़ा दिखता है" | 1 · about 30% |
| "eighty percent", "level two", "low vision" / "अस्सी प्रतिशत", "लेवल दो", "बहुत कम दिखता है" | 2 · about 80% |
| "completely blind", "hundred percent", "level three" / "बिल्कुल नहीं दिखता", "सौ प्रतिशत" | 3 · completely blind |

Percentages are how much sight is lost (up to ~50% = Level 1, up to ~90% = Level 2, more = Level 3). If the answer is not
understood three times, Saathi starts Level 3 (it needs no sight). The three bands (top / middle / bottom) can also be
touched at any time. Later: say **"change level"** or **"level two"** (Speak button, or double tap), tap the
**Level** button (Level 1/2), or open `?level=3`. The phone only confirms with one short line (*"Level 3 is ready."*);
the team explains the app in person.

| Level | Screen |
|---|---|
| 1 · about 30% | black text on white, every button at normal size |
| 2 · about 80% | the same black-on-white screen, one step bigger: 36 px answers, buttons about 88–96 px tall |
| 3 · completely blind | **no buttons**: the whole screen is the camera; tap anywhere for a photo |

**Only two gestures, at every level:** **tap** = photo · **double tap** = speak. There are no swipes or multi-finger
gestures to learn; everything else is a sentence: "find my medicine", "where is my note", "say that again", "change
level", "light on", "call my helper". (The strip at the very bottom is separate: press and hold it to call the helper.)

### What is it? (not everything is a medicine)

Saathi first works out what the thing really is, then reads what matters for *that* thing:

- Each of the 5 readings starts by naming the object ("LED bulb pack", "paracetamol strip") before choosing a kind.
  Kinds: medicine, food, money, **product** (bulbs, batteries, chargers, soap, cosmetics...), document, sign, other.
- **Medicine or food needs a clear majority** (3 of 5). An LED pack that 2 of 5 readings called a medicine is read as a
  product: its name and the useful printed facts, never "turn it around for the expiry", never a retry.
- Different brands never count as the same name ("Philips 9W LED" vs "Wipro 9W LED"), and a tie between two answers is
  always "not sure".
- In the Guide, the quick looks also say what the thing is; once two looks agree it is not a medicine or food, Saathi
  stops looking for an expiry date or strength. Asking for "a box" or "a packet" no longer assumes food.
- **Which one?** If most readings cannot tell which of several things you mean (and you did not say), Saathi asks:
  *"I can see a medicine strip and an LED bulb pack. Which one should I read?"* You answer, and it reads that one from
  the same photo. No answer: *"That's okay. Double tap and tell me which one whenever you're ready."*

### The voice

Saathi picks the most natural-sounding voice the phone has for the language (natural / neural / enhanced / Google
voices first; never eSpeak or novelty voices) and speaks a touch lower and calmer than the default (pitch 0.95, rate
0.92), so it is smooth rather than high and chirpy. When something goes wrong it says sorry and offers to try again:
*"Sorry, that took too long. Let's try again, just tap the screen."*

### Screen stays on

While Saathi is open the screen does not dim or lock (Screen Wake Lock), so the camera never stops in the middle of
the Guide. The browser drops the lock whenever Saathi is hidden; it is asked for again when Saathi comes back.
Phones without the feature just behave as before.

### The phone's light

- **Too dark:** before a tap-to-read photo, and during the Guide after 1.6 s of darkness, Saathi switches the phone's
  light on and says so once: *"It's dark, so I've turned on the phone's light."*
- **The light makes a shine** (on a shiny strip or bottle): it goes off again and Saathi asks for a tilt:
  *"The light is making a shine, so I've turned it off. Please tilt it a little."* It is not switched on again by
  itself in that Guide; if it is still dark, Saathi asks the person to move near a light.
- **By voice:** "light on" / "light off" (also "torch", "flash", "batti jalao", "लाइट बंद करो"). If the person switches
  it off, Saathi does not switch it on again by itself.
- Off whenever Saathi is hidden. Phones whose browser cannot control the light (most iPhones) hear
  *"It's a bit dark here. Could we try near a light?"* instead, as before.

### Help strip

A thin strip with no words runs along the very bottom of the screen in every level. **Press and hold it for about a
second** to call the saved helper: the phone ticks while it is held (let go to cancel) and buzzes when the call starts.
If no number is saved yet, Saathi asks for it by voice, reads it back digit by digit and saves it.

### Guiding to the object: sound, vibration and short words

* On the phone, 5 times a second: light, shake, blur, glare.
* About every 0.8 s the AI scout returns the object's box; Saathi turns the offset into **one move at a time**
  (big offsets first, then too close, small offsets, then too far) and says it in a few words: "Move the phone to the
  left." / "A little left." / "A little closer." Words are gentle and not chatty: the same direction is repeated only
  after 3.5 s, and a look taken while a hint is still being spoken only updates the vibration, never the words.
* No constant ticking or buzzing. Vibration has only **three feelings**, so there is nothing to memorise. The voice says
  which way to move; the vibration only says "you really got closer" and "you're there":

| Feeling | Means |
|---|---|
| A small **buzz** (and a soft tick) | That move really brought it closer to the right spot. Nothing when it did not. Stronger the closer it is |
| One **long, strong buzz** | You are there. Hold still. (Then it goes quiet so the phone does not shake the photo.) |
| A tiny **tick** | Your tap or press was felt (photo button, mode change, holding the help strip) |

Android Chrome vibrates. iPhone browsers have no vibration API; on iOS 18+ Saathi falls back to one light tap per
pulse. Whether an answer is sure, probably right or unsure is told by the beeps and the words, not by vibration.

## 3a. The Guide (live help to point the camera)

A blind user cannot see whether the label is in the photo, so Saathi helps them get there **before** it reads anything.

**What the user does**
1. Press **Guide**. Saathi asks: *"What would you like me to help you find?"*
2. Say it ("my medicine bottle", "meri dawai ki patti", "a 500 rupee note", "the sign") or press one of the big buttons.
3. Hold the item in front of you and move **the phone** slowly. Follow the soft words; a small buzz means you got closer.
4. For a bottle, box or strip, Saathi asks you to turn or flip it until it has seen everything it needs (for example the name on one side and the expiry date on another).
5. One clear buzz and a short chime: *"Got it, thank you. Let me check that carefully."* Then the answer with how sure it is.

**What the user hears and feels**

| Cue | Meaning |
|---|---|
| A small buzz and a soft tick (in the left or right ear with earphones) | That move brought it closer |
| Silence | Still looking, or not closer yet: follow the words |
| One long, strong buzz | You are there, hold still |
| Two falling notes | That is not the thing you asked for (*"This looks like a water bottle, not your bottle. If it is the right one, just tap the screen and I'll read it."*) |
| Rising chime | Photo taken, checking now |

Words are short, polite and rare: the same direction at most every 3.5 s, other lines at most every 6 s, and never while you are speaking. Steady ticks are used only when the AI cannot be reached (sounds-only guiding).
Examples: *"Move the phone a little to the left, please."* · *"There's a shine on it. Please tilt it slightly away from the light."* · *"Lovely, just hold it still for a moment."* · *"I can read the name and strength. Now please turn it slowly so I can find the expiry date."*
All lines exist in Hindi too; the language follows what the user said (Hinglish counts as Hindi).

**Talking during the Guide** (press **Speak**): "stop" / "bas" (read what we have, or stop) · "read now" / "abhi padho" · "what is it?" / "kya hai?" · "only the expiry" / "sirf expiry" (changes what it looks for) · a new item ("no, the strip") starts over for that item.

**How it works**

| Layer | How often | Where | Job |
|---|---|---|---|
| Phone checks (`static/guide.js`) | 5 times a second | on the phone, no internet | light, shaking, blur, glare, is there print in the middle |
| Scout (`POST /scout`) | about every 2 s, small 512 px frame | Gemini, minimal thinking | is it there, is it the right thing, where (left/right/up/down), too far/close, which parts are readable, what to do next |
| Checks (`POST /ask`) | once at the end | Gemini, N parallel readings | the answer, with sure / probably / not sure |

The frame that is sent for the final reading is the **exact frame the scout said was readable** (kept only if the phone was steady and sharp at that moment), so the slow AI does not make the photo late. For bottles, up to 3 such frames (different sides) are put side by side into one image.

If the scout cannot be reached (no internet, quota used up), the Guide says so once and continues with **sounds only**: the phone takes the photo by itself when its own checks say the print in the middle is sharp, steady and glare-free.

**Tuning on a real phone:** open the app with `#debug` at the end of the link. During the Guide a line at the top shows light, movement, print, sharpness, glare and the last scout reply. The thresholds are at the top of `static/guide.js`.

## 3b. The checks (Read and Money, Version B)

One AI answer can be confidently wrong, for example a strength or expiry date "read" through glare. So Saathi asks the AI the same question **5 times independently** (in parallel, so it takes about as long as one), and compares the key facts: medicine name, strength, expiry date, note value, or the main words.

| Checks that agree (of 5) | Level | Sound | What Saathi says |
|---|---|---|---|
| 4–5 | Sure | 1 beep | *"Paracetamol 500 mg. Expiry March 2027."* |
| 3 | Probably | 2 beeps | *"Paracetamol, probably 500 mg. Expiry March 2027."* |
| 2 or less | Not sure | 1 low tone | Medicine / money / food: *"I couldn't read the strength clearly, so I won't guess. Some checks said 500 mg, others 650 mg."* + a retake tip |

- If most checks could not see a field, Saathi says so instead of trusting the one or two that "read" it (*"I couldn't see the expiry date."*; after turning a bottle all the way: *"I looked all around, but couldn't find the expiry date."*).
- An expired medicine is a warning: *"Careful. This expired in January 2026."*
- Signs and papers are low stakes: the thresholds are lower and it may say *"I'm not sure what it says. It might be: …"*.
- If some checks fail (busy model, quota), it answers with the ones that came back, if there are at least 3.
- Not sure on a medicine, food or money: see *Not sure? Closer, and read again* below.
- Study settings let you choose 1, 3 or 5 checks. Scene mode ("What's ahead") stays a single fast answer.

### Not sure? Closer, and read again (up to 3 tries)

For a medicine, food packet or money, "not sure" is not the end. Saathi says which part it could not read and guides
the person closer, straight to that part (no "what should I find?" question), then reads again:

1. *"I couldn't read the expiry date clearly. Let's bring it closer, I'll guide you."* This starts the Guide by itself,
   also after a plain tap-to-read photo. On a retry the item must fill more of the picture than usual (0.45 of the
   frame, then 0.6) before a photo is kept, so the small print comes out bigger.
2. Still not sure: *"Still not clear. Let's try once more, a little closer."*
3. After 3 photos in all, it says honestly what it could and could not read, does not guess, and adds
   *"If you need help, hold the bottom strip to call your helper."* Pressing Stop during a retry says the same.

**Two photos agree = sure.** Each try is a different photo, taken seconds apart and from closer, so its mistakes are
not the same as the first photo's (glare moves, focus changes). The phone sends back what the earlier tries read, and
the server combines them (`merge_tries` in `app/consensus.py`):

- A value that comes out on top in two different photos (each at least "probably") is **sure**
  (the label shows *"Sure · checked in 2 photos"*).
- If an earlier photo was probably/sure of a *different* value, the photos disagree: **not sure**, no guess.
- A part read in an earlier photo but cut off in the closer one (for example the name, when the retry zooms in on the
  date) is kept from the earlier photo.
- Only parts that are unclear, unreadable, or not seen yet (when the item has not been turned all around) start a
  retry. A "probably" answer is said as "probably", without a retry. Signs, papers and scenes never retry.

**Quota:** every answer in Read/Money is 5 AI requests, and the Guide adds about one request every second (`SCOUT_LIMIT_PER_MIN`, default 90). The free Gemini tier has per-minute limits. If you see "AI is busy" often, set `CHECKS=3` and/or raise the scout gap (`SCOUT_GAP` at the top of the Guide section in `static/app.js`). The server already moves to the next model when one is busy.

## 3b. Email to the caretaker (Levels 2 and 3)

In Level 2 (about 80%) and Level 3 (completely blind), Saathi emails the caretaker by itself in five situations, then
says *"I've emailed your caretaker."* Level 1 sends nothing.

| # | Situation | Photo attached |
|---|---|---|
| 1 | Still not sure after 3 tries (medicine, food, money) | yes |
| 2 | An expired medicine or food | yes |
| 3 | Help asked for: the help strip held, or "call my helper" | no |
| 4 | They say "email my caretaker" / "send this to my helper" / "सहायक को भेजो" | yes (last photo and what was read) |
| 5 | Saathi failed 3 times within 5 minutes (no internet, AI busy, timeout); with no internet it waits until back online | no |

- **Who gets it:** only the address set on the server (`CARETAKER_EMAIL`). The phone cannot choose the recipient, so the
  public app cannot be used to email anyone else.
- **Limits:** one email per situation every 10 minutes (situation 4: every minute), at most 40 a day.
- **Sending:** Brevo's email API over HTTPS (Render's free plan blocks SMTP). Free plan: 300 emails a day. With a Gmail
  sender, Brevo shows a substitute sender address; ask the caretaker to mark the first email "Not spam".
- **Not an emergency service**, and it only works while Saathi is open.

**Set-up (Render → the saathi service → Environment), never in the code:**

| Variable | Value |
|---|---|
| `BREVO_API_KEY` | the Brevo API key |
| `CARETAKER_EMAIL` | the caretaker's email (comma-separated for more than one) |
| `ALERT_FROM` | optional; default = the first active sender in the Brevo account |

`/health` then shows `"email": "ready"`. Code: `app/alerts.py` (server), `alertCaretaker` in `static/app.js` (phone).

## 3c. Recommended next: helper alerts (not built)

Email (3b) tells the caretaker; the next step is a two-way loop: send the photo to the helper and read their reply
aloud. We did not build this; it is our main recommendation for future work.

- **How:** a Telegram bot. It is free, can send the photo automatically and can receive the helper's reply. The helper
  taps "Start" once on a link from Saathi; the user agrees once ("When I'm not sure, should I send the photo to your
  helper?"). Then: try the fix first → still not sure → photo + what was read is sent (*"It sees Dolo 650; the expiry
  looks like 03/2027 or 08/2027. Please reply with what you see."*) → *"I've sent it to Rahul. I'll read you his
  answer."* → his reply is read aloud → no reply in 2 minutes: *"Hold the bottom strip to call him."*
- **Why not WhatsApp or SMS:** a web page can only open WhatsApp with the message typed in; someone must press Send.
  Sending by itself needs Meta's business API (verification, approved templates, paid per message). Automatic SMS in
  India needs DLT registration of the sender and every template.
- **Limits to keep:** automatic only for medicine, food and money (letters can be private, so ask first); at most once
  per item; always tell the user when it was sent. The helper's link is kept on the phone, so a server restart does
  not lose it.

## 4. Study mode (hidden)

Tap the **Saathi** title **5 times**, or open the link with `#study` at the end (`https://…onrender.com/#study`).

- **Version A**: plain AI. Long answers, no beeps, no confidence, no retake tips.
- **Version B**: Saathi. All the rules, plus the **Guide** button and the **checks** for Read and Money (the Guide button is hidden in Version A).
- **Checks per answer**: 1, 3 or 5 (Version B, Read and Money). 1 check = the AI's own sure/not sure, as before.
- Participant ID, task name, family phone number for Help.
- **Phone check**: shows if the page is https, the camera is on, voice input works, and a Hindi voice is installed, plus buttons to test both voices.
- Every question is saved on the phone (it survives reloads): timestamp, participant, version, task, mode, question, language, answer, detail, confidence, level (sure / probably / unsure), checks_agree (e.g. 4/5), checks, hazard, response time (ms, from tap to answer), model time, model, guided (ready = found everything / searched = turned all around / manual = user tapped / local = sounds-only), guide_time_ms (from Guide to photo), scout_looks, sides_sent, error.
- **Download CSV** opens in Excel (UTF-8, Hindi shows correctly). **Clear log** needs two taps.

Use the same phone for a whole participant; the log is stored in that phone's browser.

## 5. Test checklist

Take the photos on a phone, copy them to `saathi/photos/` (git-ignored), then:

```bash
.venv/bin/python tools/try_ask.py photos/strip_clear.jpg   --mode read
.venv/bin/python tools/try_ask.py photos/strip_blurred.jpg --mode read
.venv/bin/python tools/try_ask.py photos/note_500.jpg      --mode note -q "Which note is this?"
.venv/bin/python tools/try_ask.py photos/note_500.jpg      --mode note -q "ye kaun sa note hai"
.venv/bin/python tools/try_ask.py photos/corridor_step.jpg --mode scene
```

It prints the JSON, total time, and warns if the answer is over 25 words or slower than 4 seconds. Add `--url https://…onrender.com` to test the live server. Then do the same on the phone and check the beeps and voice.

| Test | Expect |
|---|---|
| Clear medicine strip | Name + strength + expiry, `confidence: high`, 1 beep |
| Blurred strip | Says expiry can't be read, `confidence: low`, 2 beeps, one retake tip |
| ₹500 note, asked in English | "This is a 500 rupee note", English |
| Hindi question | Answer in Devanagari |
| Corridor with a step | Starts "Careful. Step…", `hazard: true` |
| Speed | Under ~4 s (see `X-Model-Ms` / `response_time_ms`) |
| Read, glare on strength | `level` probably or unsure, no strength said, retake tip |
| Guide, bottle | Asks what to find, steers with short words and a buzz when closer, asks you to turn it, reads name + expiry, `guided: ready`, `sides_sent` 2 |
| Guide, wrong item (water bottle when you said medicine) | *"This looks like a water bottle…"* + long double buzz |
| Guide, airplane mode after it starts | Says it will guide with sounds, still takes the photo |
| Guide, iPhone | Ticks and voice work; **no vibration** (iPhone browsers do not allow it) |
| CSV | One row per question |

## 6. If something doesn't work

| Problem | Fix |
|---|---|
| "AI key is missing" | Set `GEMINI_API_KEY` in `.env` or in Render → Environment, then restart |
| "AI key was not accepted" | Make a new key at aistudio.google.com. Server keys must **not** have "website restrictions" |
| Camera doesn't open | Use the https link (or localhost), allow camera permission. Without the live camera, tapping opens the phone's own camera app instead |
| No Hindi voice | Android: Settings → System → Languages → Text-to-speech → Google → install Hindi. Check in Study → Phone check |
| Voice questions don't work | Use Chrome on Android. Allow the microphone |
| Slow answers | The server uses `gemini-3.5-flash-lite` first (about 1.5–2.5 s in testing). If Gemini hasn't answered after 3 s it sends a second request in parallel and uses whichever answers first. Check the phone's internet |
| "The AI is busy" | Google's free tier is sometimes overloaded (HTTP 503). The server moves on to the next model in `GEMINI_MODEL` and skips a busy model for 60 s. Tap again |
| Model not found | Models change; set `GEMINI_MODEL` to a current name from https://ai.google.dev/gemini-api/docs/models. The server already tries the next model in the list |

## Tests

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest -q tests      # the checks: dates/mg/values, sure/probably/not sure, Hindi, expired, combining tries
node tests/guide.test.js                 # the phone checks: dark, blur, glare, shaking, print
```

## API

`POST /ask` (multipart form)

| Field | Value |
|---|---|
| `photo` | JPEG, about 1280 px (the app shrinks it) |
| `question` | text, may be empty (then a default question for the mode is used) |
| `mode` | `scene` · `read` · `note` |
| `version` | `A` · `B` |
| `lang` | `auto` · `hi` · `en` |
| `last_lang` | `hi` · `en`, language to use when there is no question |

| `checks` | Version B, Read and Money: number of independent readings (default `CHECKS`, 5) |
| `views` | Guide: how many sides are in the photo (1-3, side by side) |
| `searched` | Guide: `1` if the user turned the item all around |
| `focus` | Guide: what they want read, e.g. `the expiry date` |
| `prior` | Retry after "not sure": JSON list (at most 2) of the earlier tries' `fields`, so two photos can be combined |

Returns `{"speak": "...", "detail": "...", "confidence": "high"|"low", "hazard": true|false, "lang": "hi"|"en", "level": "sure"|"probably"|"unsure"|null, "agree": "4/5", "checks": 5, "kind": "medicine", "fields": {...}, "recheck": ["expiry"], "photos": 1}` (`recheck` = parts that need a closer look; `photos` = how many photos the answer rests on), with headers `X-Model` and `X-Model-Ms`.

`POST /scout` (multipart form): `photo` (small JPEG, about 512 px), `target` (what the user asked for), `focus`, `kind`, `seen` (text read so far), `n`.
Returns `{"found", "object", "match": "yes"|"no"|"unsure", "horizontal": "left"|"center"|"right"|"none", "vertical": "top"|"middle"|"bottom"|"none", "distance": "too_far"|"ok"|"too_close"|"none", "parts": ["name","expiry",...], "text", "next": "none"|"rotate"|"flip"|"tilt"|"light"|"steady"|"unfold"}`.
Has its own rate limit (`SCOUT_LIMIT_PER_MIN`, 45). With `SAATHI_MOCK=1` it plays a fixed script (not found → found on the left → name readable, turn it → expiry readable) so the Guide can be rehearsed without a key.
The server also enforces the rules: in Version B, `speak` is cut to 25 words at a sentence end (the rest moves to `detail`), and hazards always start with "Careful." / "सावधान।".
