"""Smoke test: 10 real Claude calls for personalized lesson examples, with measured tokens and cost.

This spends money. It runs only with ANTHROPIC_API_KEY set and --yes given.
Usage:  uv run python scripts/smoke_writer.py --yes
Results go to eval_runs/ (not committed).

Cost uses the listed Claude Opus 5.5 price, $4 per million input tokens and $20 per million
output tokens (as listed on 2026-11-03; check the current price page). It is an estimate
from measured token counts, not an invoice.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import learning, personalize  # noqa: E402
from app.cards import numbers_in  # noqa: E402
from app.records import BusinessProfile  # noqa: E402
from app.writer import ClaudeWriter, check_numbers  # noqa: E402

PRICE_IN, PRICE_OUT = Decimal("4") / 1_000_000, Decimal("20") / 1_000_000  # US$ per token, listed price

# Invented sample businesses, for testing only.
PICKLE = dict(kind="preserves", product="Mango pickle", price_paise=15000, cost_paise=9000, weekly=20)
KURTI = dict(kind="stitched", product="Cotton kurti", price_paise=45000, cost_paise=28000, weekly=6)
CASES = [(biz, mod, lang) for biz, mod in ((PICKLE, "l1-margin"), (PICKLE, "l1-stock"), (KURTI, "l1-margin"),
                                           (KURTI, "l1-product"), (PICKLE, "l1-records")) for lang in ("en", "hi")]


def profile(biz: dict) -> BusinessProfile:
    unit = personalize.sectors()["kinds"][biz["kind"]]["unit"]
    return BusinessProfile(owner_id=0, unit=unit, dream="shop", **biz)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--yes", action="store_true", help="confirm that real, billed API calls may be made")
    args = ap.parse_args()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set; nothing was sent.")
        return 2
    if not args.yes:
        print(f"This makes {len(CASES)} billed calls. Run again with --yes to go ahead.")
        return 2
    writer = ClaudeWriter()
    rows, tin, tout = [], 0, 0
    for biz, module_id, lang in CASES:
        p = profile(biz)
        shown = personalize.lesson(learning.module(module_id)[1], p, lang)
        fixed = "\n\n".join(sec["example"] for sec in shown["sections"])
        allowed = {n: n for n in numbers_in(fixed)}
        started = time.monotonic()
        try:
            text = writer.write(facts=personalize.model_facts(p, lang), fixed=fixed, language=lang)
            error = None
        except Exception as exc:  # report every failure; do not retry
            text, error = "", f"{type(exc).__name__}: {exc}"
        u = writer.last_usage
        i, o = (getattr(u, "input_tokens", 0) or 0, getattr(u, "output_tokens", 0) or 0) if u else (0, 0)
        tin, tout = tin + i, tout + o
        blocked = check_numbers(text, allowed) if text else []
        rows.append({"business": biz["product"], "module": module_id, "language": lang,
                     "seconds": round(time.monotonic() - started, 2), "input_tokens": i, "output_tokens": o,
                     "blocked_numbers": blocked, "error": error, "text": text})
        print(f"{biz['product']:13} {module_id:11} {lang}  in={i:5} out={o:5}  blocked={blocked or '-'}  {error or ''}")
    cost = tin * PRICE_IN + tout * PRICE_OUT
    passed = sum(1 for r in rows if r["text"] and not r["blocked_numbers"])
    summary = {"model": writer.model, "settings": writer.settings(), "calls": len(rows), "passed_check": passed,
               "input_tokens": tin, "output_tokens": tout, "estimated_cost_usd": str(cost.quantize(Decimal("0.0001"))),
               "per_call_usd": str((cost / len(rows)).quantize(Decimal("0.0001"))),
               "price_note": "listed price as of 2026-11-03; verify before quoting"}
    print(json.dumps(summary, indent=2))
    out = Path("eval_runs") / f"smoke_writer_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"saved {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
