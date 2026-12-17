"""Writes the invented sample diary.

Usage: uv run python scripts/make_sample_diary.py data/sample_diary.json
Every number here is invented for demos and tests. Edit this script, not the JSON.
"""
import datetime as dt
import json
import sys

start = dt.date(2026, 11, 30)  # Monday
dates = [start + dt.timedelta(i) for i in range(13) if (start + dt.timedelta(i)).weekday() != 6]
assert len(dates) == 12

bun_normal = iter([12, 14, 15, 13, 16, 14, 12, 15, 14, 13])
puff_normal = iter([(5, "11:30"), (5, "12:15"), (4, None), (5, "11:00"), (5, "12:40"),
                    (5, "11:45"), (4, None), (5, "12:05"), (5, "11:20"), (5, "12:30")])
tea_normal = iter([44, 46, 43, 47, 45, 44, 48, 42, 46, 45])
biscuit_sold = iter([4, 3, 5, 4, 4, 6, 5, 4, 3, 4, 5, 7])

days = []
biscuit_left = 0
for d in dates:
    market = d.weekday() == 5
    lines = []
    if market:
        tea_sold = 66 if d.day == 5 else 68
        lines.append({"item": "tea", "bought": 70, "sold": tea_sold, "left": 70 - tea_sold})
        if d.day == 5:
            lines.append({"item": "bun", "bought": 20, "sold": 19, "left": 1})
        else:
            lines.append({"item": "bun", "bought": 20, "sold": 20, "left": 0, "sold_out_time": "18:30"})
        lines.append({"item": "puff", "bought": 5, "sold": 5, "left": 0,
                      "sold_out_time": "10:30" if d.day == 5 else "10:00"})
    else:
        ts = next(tea_normal)
        gap = 2 if d == dt.date(2026, 12, 2) else 0
        lines.append({"item": "tea", "bought": 50, "sold": ts, "left": 50 - ts - gap})
        bs = next(bun_normal)
        lines.append({"item": "bun", "bought": 20, "sold": bs, "left": 20 - bs})
        ps, t = next(puff_normal)
        line = {"item": "puff", "bought": 5, "sold": ps, "left": 5 - ps}
        if t:
            line["sold_out_time"] = t
        lines.append(line)
    bought = 24 if d.weekday() == 0 else (12 if d == dt.date(2026, 12, 3) else 0)
    opening = biscuit_left
    sold = next(biscuit_sold)
    biscuit_left = opening + bought - sold
    lines.append({"item": "biscuit", "opening": opening, "bought": bought, "sold": sold, "left": biscuit_left})
    days.append({"date": d.isoformat(), "day_type": "market" if market else "normal", "lines": lines})

diary = {
    "invented": True,
    "note": "Invented sample history for demonstration and tests. Not real data from any business.",
    "business": {"name": "Sample tea stall (invented)", "language": "hi"},
    "items": [
        {"name": "tea", "label_hi": "चाय", "label_en": "Tea", "unit_cost": "4.50", "price": "10",
         "perishable": True, "cost_estimated": True, "made_once_a_day": False},
        {"name": "bun", "label_hi": "बन", "label_en": "Bun", "unit_cost": "5", "price": "8",
         "perishable": True, "cost_estimated": False, "made_once_a_day": True},
        {"name": "puff", "label_hi": "पफ़", "label_en": "Puff", "unit_cost": "12", "price": "20",
         "perishable": True, "cost_estimated": False, "made_once_a_day": True},
        {"name": "biscuit", "label_hi": "बिस्कुट पैकेट", "label_en": "Biscuit packet", "unit_cost": "9",
         "price": "10", "perishable": False, "cost_estimated": False, "made_once_a_day": True},
    ],
    "days": days,
}
with open(sys.argv[1], "w", encoding="utf-8") as f:
    json.dump(diary, f, ensure_ascii=False, indent=2)
    f.write("\n")
print(len(days), "days written")
