"""Check that every library link still opens. Run now and then:  uv run python scripts/check_links.py"""

import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

COURSE = Path(__file__).resolve().parent.parent / "data" / "course"


def check(item: dict) -> tuple[str, str]:
    url = item["url"]
    if "youtube.com/watch" in url:  # a removed video's page still answers, so ask for its details
        url = f"https://www.youtube.com/oembed?format=json&url={url}"
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=25) as r:
            return "ok", item["url"]
    except Exception as exc:
        return str(exc)[:60], item["url"]


if __name__ == "__main__":
    items = [x for f in ("resources.json", "library.json") for x in json.loads((COURSE / f).read_text(encoding="utf-8"))]
    for path in sorted((COURSE.parent / "academy").glob("module*.json")):
        m = json.loads(path.read_text(encoding="utf-8"))
        items += m["resources"] + [{"url": u} for c in m["cases"] for _, u in c["sources"]]
    with ThreadPoolExecutor(8) as pool:
        bad = [r for r in pool.map(check, items) if r[0] != "ok"]
    for reason, url in bad:
        print(f"{reason}: {url}")
    print(f"{len(items) - len(bad)} of {len(items)} links open")
    sys.exit(bool(bad))
