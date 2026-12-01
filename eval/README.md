# Saathi evaluation (1 December 2026)

A small, reproducible test of the live Saathi app (https://saathi-aalv.onrender.com) with real Gemini answers.

| File | What it is |
|---|---|
| `make_testset.py` | Draws the test photos, so the right answer is known: 8 medicine strips x 4 conditions (clear, glare on the strength, blurred, torn with the expiry missing) = 32 photos, plus 8 glare photos with **unusual** strengths, plus 18 framing photos for the scout. Writes `images/`, `scout/`, `truth.json`. |
| `run_eval.js` | Runs in the browser on the live app. Sends every strip photo twice: Version A (plain AI, one answer) and Version B (Saathi, 5 checks). Sends every framing photo to `/scout`. |
| `raw_*.json` | The answers exactly as returned, copied out of the browser (compact rows). |
| `convert.py` | Raw rows -> `results.json`. |
| `analyze.py` | Scores strength and expiry for each photo as right / held back / wrong, the scout instructions, and response times. Writes `scores.json` and the charts in `figures/`. |

Run: `python make_testset.py`, then `run_eval.js` in the browser, then `python convert.py && python analyze.py`.

Notes:
- Model: Gemini 3.5 Flash-Lite. When it was rate-limited, the server fell back to `gemini-flash-lite-latest` (2 of 40 plain answers, 7 of 40 Saathi answers).
- Rate limits also meant Saathi sometimes got fewer than 5 readings back (mean 4.35; all 5 in 26 of 40 photos).
- One plain-AI request (`u4_glare`) failed three times and was re-run once afterwards.
- After the test we changed one sentence in `app/consensus.py`: an expiry the readings could not make out now gives "I couldn't read the expiry date." instead of "I could see the expiry date, but not clearly enough to read it." (on a torn strip it was not there to see).
