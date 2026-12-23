# UdyamLoop

A GenAI companion that helps owners of tea and snack stalls make one better decision each day, and learn why, in Hindi or English. Built for GHCI 27 Hackathon, Problem Statement 1 (Founder's Edge).

**Status:** prototype in progress. See [ARCHITECTURE.md](ARCHITECTURE.md) and [ROUND2_PLAN.md](ROUND2_PLAN.md).

| Part | File | Status |
|---|---|---|
| Calculations (revenue, margin, leftovers, unrecorded stock) | `app/calc.py` | implemented, tested |
| Invented sample diary and its checks | `data/sample_diary.json`, `app/sample.py`, `scripts/make_sample_diary.py` | implemented, tested |
| Database tables: business, items, confirmed days, item lines | `app/records.py` | implemented, tested |
| Demand range from comparable days (refuses below 7 days; counts days an item ran out) | `app/forecast.py` | implemented, tested |
| "How many to buy" rule: buy less, costed trial of buying more, keep | `app/recommend.py` | implemented, tested |
| Typed entry: stand-in parser (rule-based, English, **not generative AI**), checks, read-back, confirm | `app/models.py`, `app/capture.py` | implemented, tested with stand-in only |
| Advice card in fixed English wording; a test checks every number on it comes from the calculations | `app/cards.py` | implemented, tested |
| Mobile pages: tomorrow's card, enter a day, read-back, accept / change / not tomorrow / no | `app/main.py`, `app/templates/` | implemented, tested, checked by hand at phone size |
| Stored cards and the owner's answers | `app/records.py` | implemented, tested |
| Outcome check: days after an accepted plan against comparable days before, and how often the plan was kept | `app/outcome.py` | implemented, tested, checked by hand at phone size |
| Correct a saved day; the old figures are kept in a `Correction` record | `app/records.py`, `app/capture.py`, `/days` | implemented, tested, checked by hand at phone size |
| Products: add, edit, retire and restore items; new prices count from the next day entered | `app/products.py`, `/products` | implemented, tested, checked by hand at phone size |
| Sign-up, sign-in and sign-out; scrypt-hashed passwords; only a hash of the session token is stored; each owner sees only their own business | `app/auth.py` | implemented, tested, checked by hand at phone size |
| Diagnostic test scored per skill; skill record the owner can correct | `app/learning.py`, `data/course/diagnostic.json` | implemented, tested; **questions are AI-drafted, awaiting team review** |
| Course recommendation and Level 1 lectures with read-aloud (browser speech); Levels 2 and 3 listed only | `app/learning.py`, `data/course/course.json` | implemented, tested; **lectures are AI-drafted in English, awaiting team review; Hindi not written** |
| Simulation test after each lesson, built from the owner's own items and days; code computes every answer; 3 of 4 to pass; a fail lists the topics to brush up on; the next lesson opens only after a pass | `app/simulation.py`, `/learn/{module}/test` | implemented, tested, checked by hand at phone size |
| Personalized lesson example: fixed wording from the owner's numbers; Claude may rewrite it in the owner's language when a key is set; any number not calculated by code is blocked and the fixed wording shown | `app/writer.py` | fixed wording: implemented, tested. **Claude call: written and tested against a stand-in client only; not yet run against the real API (no key on this machine)** |
| Owners with too few recorded days learn from the sample stall's numbers, and the page says so | `app/simulation.py` | implemented, tested |

## Setup

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/). Exact versions are pinned in `uv.lock`.

```
uv sync
uv run pytest
uv run uvicorn app.main:create_app --factory --port 8765
```

Then open http://127.0.0.1:8765/signup in a browser and create an account; tick the sample stall option to start with invented history. Accounts and records are kept in `udyamloop.db`; delete it to start again. This is a local prototype with no login: do not put it on the internet as it is.

On Windows, if `uv` is not on your PATH, use `py -3.12 -m uv` in place of `uv`.

Later, for the app: keep keys in a `.env` file that git never commits. Optional: `ANTHROPIC_API_KEY` (with it, lesson examples are rewritten by Claude in the owner's language; without it, the fixed wording is shown). Later: `SARVAM_API_KEY`. Optional: `ANTHROPIC_MODEL` (default `claude-opus-5-5`), `DATABASE_URL` (default `sqlite:///udyamloop.db`), `UDYAMLOOP_SECURE_COOKIES` (default `0`; set `1` when served over HTTPS).

## Data

All sample data is invented and labelled as such. Do not commit real business or personal data.
