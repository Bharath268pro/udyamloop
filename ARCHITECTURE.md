# UdyamLoop prototype architecture

Status: **proposed** (D20, 2026-12-16). Implemented and tested so far: calculations (`app/calc.py`), the sample diary (`app/sample.py`), the first four tables (`app/records.py`), demand ranges (`app/forecast.py`), the purchase-quantity rule (`app/recommend.py`), typed entry (`app/models.py`, `app/capture.py`), the advice card in fixed wording (`app/cards.py`), the mobile pages (`app/main.py`, `app/templates/`), the outcome check (`app/outcome.py`), correcting a saved day, and the products pages (`app/products.py`). Typed entry uses a rule-based stand-in model, which is not generative AI; its results are tested for wiring only. The day type (normal, market, holiday) is always the owner's answer, never a model guess. Items that keep take yesterday's closing stock as opening stock; spoiling items open at zero. Everything else below is proposed. Modules start as single files and become packages when they grow.

Generative AI handles speech, extraction and explanation. Ordinary code handles every amount, range and choice of action. A number checker stops any message whose figures do not match a calculated value.

```mermaid
flowchart TD
    phone["Owner's phone<br/>mobile web pages (FastAPI, Jinja2, HTMX)"]
    stt["Speech to text<br/>Sarvam, Hindi and English"]:::ai
    extract["Entry extraction<br/>LLM, fixed JSON fields"]:::ai
    readback["Read-back<br/>owner confirms or corrects"]
    records[("Records (SQLite)<br/>items, costs, daily entries,<br/>skill evidence, choices, outcomes")]
    calc["Calculation<br/>margins, leftover value"]
    demand["Demand range<br/>comparable past days"]
    rules["Recommendation rules<br/>one finding, costed action"]
    skill["Skill level<br/>scenarios and choices"]
    explain["Explanation and lesson<br/>LLM, owner's words"]:::ai
    checker["Number checker<br/>blocks unmatched amounts"]

    phone -->|voice or text| stt --> extract --> readback --> records
    records --> calc --> demand --> rules --> explain
    records --> skill --> explain
    explain --> checker -->|checked card and lesson| phone
    phone -->|accept, change or reject| records

    classDef ai fill:#e3eefc,stroke:#2f6fd6,stroke-width:2px;
```

## Modules (`app/`)

| Package | Responsibility | GenAI? |
|---|---|---|
| `web/` | FastAPI routes, Jinja2 + HTMX templates, small JS for recording audio | No |
| `capture/` | Speech to text; text to a structured day entry (strict JSON schema); read-back | Yes |
| `models/` | One `ModelClient` interface; hosted Claude implementation; stand-in model for tests; Gemma (stretch) | Yes |
| `records/` | SQLModel tables and queries | No |
| `calc/` | Revenue, direct cost, margin, leftover value. Pure functions | No |
| `forecast/` | Demand range from comparable days; refuses below 7 days; flags sold-out days | No |
| `recommend/` | Two rules: purchase quantity, item margin. Each returns one finding and a costed action | No |
| `capability/` | Scenario bank; per-skill state: not yet seen, practising, shown, with evidence | No |
| `explain/` | Writes the card, a 2-minute lesson and a practice question at the owner's level | Yes |
| `checker/` | Extracts every number from generated text and matches it to calculated values; regenerate once, then template | No |
| `outcome/` | Compares days after an action with comparable days before it | No |

## Pages (implemented)

Server-rendered HTML forms, no JavaScript, large text and buttons. `GET /` shows one card for tomorrow; the owner picks whether tomorrow is a normal or market day. `GET/POST /entry` checks a typed day and shows the read-back; `POST /entry/confirm` checks the text again and saves; `POST /choice` recomputes the card on the server before storing the answer, so nothing the browser sends back is trusted. The card wording is fixed English (`template-v1`) until the language model and a Hindi reviewer are in place.

Sprint 1 pages: `GET /days` lists saved days; `GET /days/{day}/edit` loads a day into the entry form in correction mode, and the confirmed correction replaces the day while `Correction(business_id, day, old_day_type, old_lines_json, corrected_at)` keeps the old figures. A correction that would break the next day's opening count for an item that keeps is refused. `/products` adds, edits, retires and restores items; retired items cannot be entered and get no card. The home page shows what happened after the latest started plan: comparable days after it against comparable days before, "too early to judge" under 3 days, and a reminder that other changes also move sales.

Dashboard update (24 Dec 2026): `GET /` is the learner dashboard and tomorrow's card moved to `GET /today`. `StudyDay(owner_id, day, minutes)` counts at most one minute per real minute, reported by an open and visible page; `ChallengeAnswer(owner_id, day)` keeps the first answer of the day. `app/journey.py` works out streaks, badges, progress and the suggested week from these.

Course update (24 Dec 2026, replaces the course parts of the sprint notes below): `BusinessProfile` keeps what the owner makes, her optional price, cost and weekly sales, and her dream; `Placement` keeps her level. `app/personalize.py` fills `{slots}` in `data/course/level*.json` from that profile and calculates every number. The recommended level and the first module of lower levels are open; each next module opens after a pass.

Sprint 2 (D22): every page except the welcome page (`/` when signed out), `/signup` and `/login` needs a signed-in owner and reads only that owner's business. `Owner(business_id, name, email, password_hash, language, consented_at)` with scrypt hashes; `LoginSession(owner_id, token_hash, expires_at)` stores only a SHA-256 of the cookie token (HttpOnly, SameSite=Lax, 14 days). `/diagnostic` scores six questions per skill into `SkillEvidence(owner_id, skill, state, source, detail)`, states not yet shown / practising / shown; `/skills` lets the owner correct a state, kept as new evidence. `/learn` recommends a level and first lesson from the skill record; a lesson opens after the one before is read, or at once when its skill is already shown; `ModuleProgress(owner_id, module_id, status)` never moves backwards. Course content is data in `data/course/`, marked draft until the team reviews it. Lectures read aloud with the browser's speech synthesis; nothing is sent to a server for that. Prototype limits: no password reset by email, no rate limiting.

Sprint 3: `app/simulation.py` turns the owner's records into facts (items ranked by what they earn in a usual normal day, a recent day) and builds four questions per lesson, each tagged with a topic; code computes the right answer and the wrong options. `TestAttempt` stores the questions as shown and the result; an attempt is graded once. Passing (3 of 4) marks the lesson passed, adds `module_test` evidence and opens the next lesson; failing lists the weak topics and links back to the lesson. `app/writer.py` writes the lesson example: fixed wording by default; with `ANTHROPIC_API_KEY`, Claude Opus 5.5 (`claude-opus-5-5`, effort low, server-side fallbacks on) rewrites it in the owner's language; the number checker allows only numbers the code calculated, else the fixed wording is shown. Every model call is stored in `GeneratedText` with input, settings, output and the check result, and repeated requests are served from it.

## Data model (first cut)

Implemented (money in whole paise; each line keeps that day's cost and price):

- `Business(id, name, language, is_sample, created_at)`
- `Item(id, business_id, name, label_hi, label_en, unit_cost_paise, price_paise, perishable, cost_estimated, made_once_a_day, active)`. Onboarding must ask, per item, whether it is bought or made once a day or made as needed.
- `DayEntry(id, business_id, day, day_type, source, confirmed_at)`, one per business per day
- `ItemLine(entry_id, item_id, opening, bought, sold, left, sold_out_time, unit_cost_paise, price_paise)`; the database itself refuses negative counts and overselling

Planned:

- `SkillEvidence(id, business_id, skill, state, source, note, created_at)`
- `Recommendation(id, business_id, date, kind, item_id, finding_json, action_json, model_revision)`
- `Choice(recommendation_id, decision, reason, decided_at)` (accept, change, postpone, reject)
- `Outcome(recommendation_id, baseline_json, after_json, computed_at)`

Implemented for the card: `Recommendation(business_id, for_day, day_type, item, kind, current_qty, suggested_qty, card_text, figures_json, template, created_at)`, one per business per day, storing the card exactly as shown; and `Choice(recommendation_id, decision, chosen_qty, reason, decided_at)` with decision accept, change, postpone or reject.

Every generated message is stored with model id, settings, input and output, so runs can be reproduced.

## Recommendation rules

1. **Purchase quantity** (implemented; only for items bought or made once a day and thrown away at closing. Items marked "made as needed", such as tea brewed in rounds, are skipped, because running short of them is not a lost sale). Target share = (price − cost) ÷ price. For a ₹5 bun sold at ₹8: 3 ÷ 8 = 0.375. The suggestion is the smallest past sale that at least 37.5% of comparable days did not exceed. It is checked by replaying past days at the current and suggested quantity. Outcomes:
   - *buy less* when the replay gains at least ₹5 a day (threshold is an assumption);
   - *try more*, a costed one-step trial, when the item ran out on half or more of the days, since sales then hide demand;
   - *keep*, *need more days* (under 7 comparable days) or *not applicable* (item keeps, or no margin).
   On the invented diary: buns 20 → 13 (replay ₹10.40 → ₹37.40 a day), puffs a trial of 6 instead of 5 (worst case ₹12 lost, best case ₹8 gained), tea skipped as made as needed. The card shows the largest "buy less" gain first.
2. **Item margin.** A high-volume, thin-margin item gets its per-piece and per-day earnings, and the effect of a price change on both. Never a price cut without its cash effect.

## Models and services

| Role | Choice | Status |
|---|---|---|
| Extraction and explanation | Claude Opus 5.5 (`claude-opus-5-5`), Anthropic Python SDK, structured outputs, prompt caching | Proposed; cost per loop to be measured |
| Open-model comparison | Gemma 4 E4B (Apache 2.0) | Stretch |
| Speech to text | Sarvam speech-to-text | Accuracy and price to verify |
| Speech output | Browser speech synthesis; Sarvam text-to-speech if needed | To test on a low-cost phone |

## Privacy and safety

- Consent on first use; minimum data; no Aadhaar or bank details.
- Owner can view, correct, export and delete. Audio deleted after confirmation.
- Tells the owner what leaves the phone (speech and text go to the hosted services above).
- No autonomous purchases, loans or payments. Owner accepts, changes or rejects every action.
- No real business data in this repository. Sample data is invented and labelled.
