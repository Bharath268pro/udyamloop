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
| Margin rule, outcome check, speech, language model, number checker, pages | not started | proposed |

## Setup

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/). Exact versions are pinned in `uv.lock`.

```
uv sync
uv run pytest
```

On Windows, if `uv` is not on your PATH, use `py -3.12 -m uv` in place of `uv`.

Later, for the app: copy `.env.example` to `.env`, fill in your own keys, and never commit `.env`.

## Data

All sample data is invented and labelled as such. Do not commit real business or personal data.
