#!/usr/bin/env python3
"""Stop a page sync from publishing a site that lost its required parts.

Run `python3 tools/check_site.py` after changing or syncing `site/`.
"""
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

MAX_INDEX_BYTES = 500_000
SITE_ORIGIN = "https://tabetai.wayneclub.com"

# Paths the Pages deploy writes before publishing, so they are not in the
# repository: the favicons and social preview (tools/make_favicons.py) and
# the changelog pages (tools/changelog_pages.py).
GENERATED = frozenset(
    ["favicon.ico", "assets/brand/social-preview-v3-1280x640.png"]
    + [f"assets/brand/logo-icon-{size}.png"
       for size in (16, 32, 48, 180, 192, 512)])
GENERATED_DIRS = ("changelog/",)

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
    ("no-JavaScript copy hidden on phones while scripts load",
     r"html\[data-theme\] #introExtra>p\{display:none\}"),
    ("visible keyboard focus", r":focus-visible\{outline:\dpx solid var\(--focus\)"),
    ("info sheet dialog role", r'id="sheet" role="dialog" aria-modal="true"'),
    ("dialog background made inert", r"\.inert=true"),
    ("message box label", r'id="input" aria-label='),
    ("selected state on time slots", r"setAttribute\('aria-pressed'"),
)


def _internal_target(site, page, url):
    """The site-relative path an href/src points at, or None to skip it.

    External links, in-page fragments and the JavaScript template strings
    inside index.html are not files and are skipped. Absolute links to this
    site count as internal.
    """
    if not url or url.startswith(("#", "mailto:", "tel:", "data:", "javascript:")):
        return None
    if any(mark in url for mark in ("'", "+", "{", "}", "$")):
        return None  # a template placeholder, filled in by script
    if url.startswith(SITE_ORIGIN):
        url = url[len(SITE_ORIGIN):] or "/"
    elif "://" in url or url.startswith("//"):
        return None
    path = unquote(urlsplit(url).path)
    if not path:
        return None
    if path.startswith("/"):
        return path.lstrip("/")
    base = page.parent.relative_to(site).as_posix()
    parts = [] if base == "." else base.split("/")
    for part in path.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
        else:
            parts.append(part)
    target = "/".join(parts)
    return target + "/" if path.endswith("/") and target else target


def _exists(site, target):
    if target in GENERATED or target.startswith(GENERATED_DIRS):
        return True
    candidate = site / target
    return candidate.is_file() or (candidate / "index.html").is_file()


def broken_links(site):
    """Internal href/src and preview-image targets that no file answers.

    A page linking to a path nothing serves is a 404 for visitors and
    search engines, so the deploy stops instead of publishing it.
    """
    problems = []
    for page in sorted(site.rglob("*.html")):
        html = page.read_text(encoding="utf-8")
        urls = re.findall(r'(?:href|src)="([^"]*)"', html)
        urls += re.findall(
            r'<meta (?:property="og:image"|name="twitter:image") content="([^"]*)"',
            html)
        for url in urls:
            target = _internal_target(site, page, url)
            if target is not None and not _exists(site, target):
                problems.append(
                    f"{page.relative_to(site)} links to a missing path: {url}")
    return problems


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
            if path.startswith(GENERATED_DIRS):
                continue  # written during the deploy, like the footer links
            page = site / path / "index.html" if not path or path.endswith("/") else site / path
            if not page.is_file():
                problems.append(f"sitemap.xml lists a missing page: /{path}")
    problems += broken_links(site)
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
