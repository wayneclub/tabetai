#!/usr/bin/env python3
"""Stop a page sync from publishing a site that lost its required parts.

Run `python3 tools/check_site.py` after changing or syncing `site/`.
"""
import json
import re
import sys
from pathlib import Path

MAX_INDEX_BYTES = 500_000

# (what must stay, pattern in site/index.html)
REQUIRED = (
    ("Google Analytics tag", r"gtag\('config', 'G-NLDEVXNTPS'\)"),
    ("Google Analytics loader", r"googletagmanager\.com/gtag/js\?id=G-NLDEVXNTPS"),
    ("Bing verification tag",
     r'<meta name="msvalidate\.01" content="B81D55300DAF7234DD95255ABBA7E7D5">'),
    ("canonical URL", r'<link rel="canonical" href="https://tabetai\.wayneclub\.com/">'),
    ("structured data", r'<script type="application/ld\+json">'),
    ("deferred card data", r"function loadCards\("),
    ("image file list", r"window\.__TABETAI_IMGS__=\["),
    ("reduced work behind the intro", r"body\.intro-playing "),
    ("visible keyboard focus", r":focus-visible\{outline:\dpx solid var\(--focus\)"),
    ("info sheet dialog role", r'id="sheet" role="dialog" aria-modal="true"'),
    ("dialog background made inert", r"\.inert=true"),
    ("message box label", r'id="input" aria-label='),
    ("selected state on time slots", r"setAttribute\('aria-pressed'"),
)


def check(site):
    """Return a list of problems; an empty list means the site may be published."""
    site = Path(site)
    index = site / "index.html"
    if not index.is_file():
        return ["index.html is missing"]
    html = index.read_text(encoding="utf-8")
    problems = [f"index.html lost: {name}" for name, pattern in REQUIRED
                if not re.search(pattern, html)]

    size = len(html.encode("utf-8"))
    if size > MAX_INDEX_BYTES:
        problems.append(f"index.html is {size:,} bytes (limit {MAX_INDEX_BYTES:,}); "
                        "keep card data in assets/cards.js")
    if re.search(r"data:image/(?:png|jpe?g|webp|gif);base64,", html):
        problems.append("index.html embeds base64 images; save them under assets/")

    listed = re.search(r"window\.__TABETAI_IMGS__=(\[.*?\]);", html)
    files = json.loads(listed.group(1)) if listed else []
    files += ["assets/cards.js", "robots.txt", "sitemap.xml", "llms.txt", "CNAME"]
    problems += [f"missing file: {name}" for name in files if not (site / name).is_file()]

    sitemap = site / "sitemap.xml"
    if sitemap.is_file():
        for path in re.findall(r"<loc>https://tabetai\.wayneclub\.com/([^<]*)</loc>",
                               sitemap.read_text(encoding="utf-8")):
            page = site / path / "index.html" if not path or path.endswith("/") else site / path
            if not page.is_file():
                problems.append(f"sitemap.xml lists a missing page: /{path}")
    return problems


def main():
    site = sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "site"
    problems = check(site)
    for problem in problems:
        print(f"::error::{problem}")
    if problems:
        print("Not published. Reapply your change to the current site/ files instead of "
              "replacing them; see site/README.md, \"Syncing the page\".")
        return 1
    print("Site check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
