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


def privacy_links(site, home):
    """Guard localized document routes and the generated homepage's links."""
    problems = []
    languages = {}
    for page in (site / "about").rglob("index.html"):
        about = page.read_text(encoding="utf-8")
        suffix = page.parent.relative_to(site / "about").as_posix()
        suffix = "" if suffix == "." else suffix + "/"
        path = f"/privacy/{suffix or 'zh-tw/'}"
        lang = re.search(r'<html lang="([^"]+)">', about)
        if lang:
            languages[lang[1]] = path
        if f'href="{path}"' not in about:
            problems.append(f"{page.relative_to(site)} lost: privacy link {path}")
    translations = site / "assets/i18n.js"
    js = translations.read_text(encoding="utf-8") if translations.is_file() else ""
    expected = set(languages.values())
    # The footer is stored in JS strings; it is intentionally outside the
    # generic HTML link checker. Validate both entry points independently.
    hrefs = set(re.findall(r'href=\\"(/privacy/[^"\\]*)\\" data-privacy', js))
    hashes = set(re.findall(r'"privacyHref":\s*"([^"]+)"', js))
    if not expected or expected != hrefs or expected != hashes:
        problems.append("assets/i18n.js lost: localized privacy links")
    if 'id="privacy"' not in home or 'href="/privacy/"' not in home:
        problems.append("index.html lost: privacy link without JavaScript")

    gateway = site / "privacy/index.html"
    entry = gateway.read_text(encoding="utf-8") if gateway.is_file() else ""
    if ('<script src="/assets/locale.js" data-privacy-gateway></script>' not in entry
            or f'<link rel="canonical" href="{SITE_ORIGIN}/privacy/zh-tw/">' not in entry
            or '<article class="privacy-document">' not in entry):
        problems.append("/privacy/ lost: locale gateway with static fallback")
    if '<script src="/assets/locale.js"></script>' not in home or not (site / "assets/locale.js").is_file():
        problems.append("index.html lost: shared locale detector")
    if any(marker in entry for marker in ('class="lang-dd"', 'class="privacy-languages"')):
        problems.append("/privacy/ contains a language selector")
    sitemap = site / "sitemap.xml"
    listing = sitemap.read_text(encoding="utf-8") if sitemap.is_file() else ""
    if f'<loc>{SITE_ORIGIN}/privacy/</loc>' in listing:
        problems.append("sitemap.xml lists the non-canonical privacy gateway")
    for lang, path in languages.items():
        target = site / path.lstrip("/") / "index.html"
        if not target.is_file():
            problems.append(f"missing privacy page: {path}")
            continue
        html = target.read_text(encoding="utf-8")
        if any(marker in html for marker in ('data-privacy-gateway', 'class="lang-dd"', 'class="privacy-languages"')):
            problems.append(f"{path} contains privacy locale controls")
        canonical = SITE_ORIGIN + path
        if f'<html lang="{lang}">' not in html or f'<link rel="canonical" href="{canonical}">' not in html:
            problems.append(f"{path} lost: localized canonical URL")
        if (f'<meta property="og:url" content="{canonical}">' not in html
                or f'<loc>{canonical}</loc>' not in listing):
            problems.append(f"{path} lost: privacy URL metadata")
        for locale, alternate in {**languages, "x-default": languages.get("en")}.items():
            if alternate and f'<link rel="alternate" hreflang="{locale}" href="{SITE_ORIGIN}{alternate}">' not in html:
                problems.append(f"{path} lost: hreflang {locale}")
        if not re.search(r'<article class="privacy-document">.*?<h1>.+?</h1>.*?<h2>.+?</h2>', html, re.S):
            problems.append(f"{path} lost: static privacy policy")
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
    problems += privacy_links(site, html)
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
