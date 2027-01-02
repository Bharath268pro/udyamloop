# UdyamiSaathi (repository name: UdyamLoop)

**Direction:** a learning and business-practice platform for rural women with an idea or a product of any kind. The course covers food and textile businesses first. The daily advice pages and the sample data were built first for tea and snack stalls and have not been widened yet; open-ended simulations and the business assistant are not built.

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
| Mobile pages (`/today`): tomorrow's card, enter a day, read-back, accept / change / not tomorrow / no | `app/main.py`, `app/templates/` | implemented, tested, checked by hand at phone size |
| Stored cards and the owner's answers | `app/records.py` | implemented, tested |
| Outcome check: days after an accepted plan against comparable days before, and how often the plan was kept | `app/outcome.py` | implemented, tested, checked by hand at phone size |
| Correct a saved day; the old figures are kept in a `Correction` record | `app/records.py`, `app/capture.py`, `/days` | implemented, tested, checked by hand at phone size |
| Products: add, edit, retire and restore items; new prices count from the next day entered | `app/products.py`, `/products` | implemented, tested, checked by hand at phone size |
| Sign-up, sign-in and sign-out; scrypt-hashed passwords; only a hash of the session token is stored; each owner sees only their own business | `app/auth.py` | implemented, tested, checked by hand at phone size |
| Welcome, sign-in and sign-up pages and the diagnostic test in Hindi or English | `app/i18n.py`, `app/templates/public.html`, `data/course/diagnostic.json` | implemented, tested; **Hindi is AI-drafted, awaiting team review**; other pages are still in English |
| Dashboard, calendar, progress, library, settings and certificates; study minutes, streaks, badges and a daily business challenge | `app/journey.py`, `app/templates/`, `app/static/`, `data/course/challenges.json` | implemented, tested, checked in the browser at phone and desktop size; every figure comes from stored activity; **the schedule is a suggestion, not a stored timetable; the mentor shows course tips, not live AI; fonts load from Google Fonts** |
| Library: 31 free videos, courses, books and papers beyond the course, matched to modules; today's market for the owner's materials and the dollar rate | `app/market.py`, `data/course/resources.json`, `scripts/check_links.py` | implemented, tested; links checked 31 Dec 2026; **market prices come from the public view of Agmarknet's website, which is not a documented service and may change; dollar rate from the European Central Bank through frankfurter.dev** |
| The Entrepreneurship Academy: plan for 15 modules; Module 1 complete (6 lessons, 2 sourced case studies, tasks, portfolio page, 25 assessment questions) with a multi-stage simulation at 3 difficulty levels | `app/academy.py`, `app/simlab.py`, `data/academy/`, `/academy` | Module 1 implemented, tested, in English; **modules 2 to 15 show their plan only; no AI role-play, AI marking or recorded video yet; content awaiting team review** |
| Placement test after sign-up: four stage questions set the level (1 beginner, 2 intermediate, 3 advanced); business and vision questions set the examples; six money and stock questions can lower the recommended course by one | `app/learning.py`, `app/personalize.py`, `/diagnostic`, `/level`, `/business` | implemented, tested; **thresholds are our own judgement, not validated with owners** |
| Diagnostic test scored per skill; skill record the owner can correct | `app/learning.py`, `data/course/diagnostic.json` | implemented, tested; **questions are AI-drafted, awaiting team review** |
| Course: 14 modules in 3 levels, in Hindi and English, with read-aloud (browser speech). Each module has learning outcomes, five sections, a professional worksheet filled with the owner's figures, key terms and a task. Teaching text is the same for everyone; examples, tasks and tests use the owner's product, prices and dream | `data/course/level1.json` to `level3.json`, `sectors.json`, `app/personalize.py` | implemented, tested; **AI-drafted, awaiting team and Hindi review; registration, GST, loan and export facts checked by web search in December 2026** |
| Test at the end of each module: 6 questions about the owner's business; code computes every numeric answer; 5 of 6 to pass; wrong answers are explained; the next module opens after a pass | `app/personalize.py`, `app/simulation.py`, `/learn/{module}/test` | implemented, tested |
| Optional AI wording of the examples: Claude may reword them around her vision when a key is set; any number not calculated by code is blocked and the fixed wording shown | `app/writer.py` | **written and tested against a stand-in client only; not yet run against the real API** |
| Missing prices or costs are replaced by typical figures for that kind of business, and the page says so | `app/personalize.py` | implemented, tested; **typical figures are invented** |
| Download all my data (JSON, no password or tokens); delete my account and every record, with password and a tick; a test fails if a new owner table is not covered | `app/account.py`, `/me/export`, `/me/delete`, Settings page | implemented, tested |
| Invite code so only the team can sign up to a shared demo | `UDYAMLOOP_INVITE_CODE` | implemented, tested, in Hindi and English |
| Accessibility checks on 19 pages: language, one main heading, labelled fields, named buttons, no zoom block | `tests/test_accessibility.py` | implemented, tested; **not yet tried on a real low-cost phone or with a screen reader** |
| Deployment image and guide | `Dockerfile`, `DEPLOY.md` | written, **not yet built or deployed** |
| Smoke test: 10 real Claude calls with measured tokens and estimated cost | `scripts/smoke_writer.py` | written; **not run** (needs `ANTHROPIC_API_KEY`) |

### Adding a sector

Add the sector and its kinds of business to `data/course/sectors.json`, then add its wording wherever a module text is keyed by sector (search the level files for `"textile":`). The tests render every module for every kind and fail if anything is missing.

## Setup

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/). Exact versions are pinned in `uv.lock`.

```
uv sync
uv run pytest
uv run uvicorn app.main:create_app --factory --port 8765
```

Then open http://127.0.0.1:8765 in a browser, choose Hindi or English, and sign up; tick the sample stall option to start with invented history. Accounts and records are kept in `udyamloop.db`; delete it to start again. This is a local prototype with no login: do not put it on the internet as it is.

On Windows, if `uv` is not on your PATH, use `py -3.12 -m uv` in place of `uv`.

Later, for the app: keep keys in a `.env` file that git never commits. Optional: `ANTHROPIC_API_KEY` (with it, lesson examples are rewritten by Claude in the owner's language; without it, the fixed wording is shown). Later: `SARVAM_API_KEY`. Optional: `ANTHROPIC_MODEL` (default `claude-opus-5-5`), `DATABASE_URL` (default `sqlite:///udyamloop.db`), `UDYAMLOOP_LIVE_MARKET` (default `1`; set `0` to never read market prices online), `UDYAMLOOP_SECURE_COOKIES` (default `0`; set `1` when served over HTTPS).

## Data

All sample data is invented and labelled as such. Do not commit real business or personal data.
