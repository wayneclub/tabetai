"""Read the reservation menu of one public Maps place in an isolated browser."""

import re
import time
from urllib.parse import unquote, urlencode, urlsplit

from tabetai.domain.market_directory import OPENTABLE_HOSTS
from tabetai.domain.venue import names, same_place
from tabetai.providers.clients import google_places
from tabetai.providers.transport.browser_http import BrowserSession
from tabetai.providers.transport.web import page as fetch_plain
from tabetai.providers.transport.cooldown import Cooldown

_BOOKING_DOMAINS = (
    "tabelog.com",
    "tablecheck.com",
    "restaurant.ikyu.com",
    "www.hotpepper.jp",
    "omakase.in",
    *sorted(OPENTABLE_HOSTS),
    "resy.com",
    "www.resy.com",
    "www.exploretock.com",
    "inline.app",
    "www.inline.app",
)
_URL_RE = re.compile(r"https://[^\s\"'<>\\]+")

_PLACE = """(() => {
 const field = s => document.querySelector('[data-item-id^="'+s+'"]')?.innerText;
 const blocked = location.pathname.startsWith('/sorry/') || !!document.querySelector('#captcha-form');
 if (blocked) return {blocked:true};
 if (location.hostname !== 'www.google.com' || !location.pathname.startsWith('/maps/place/')) return null;
 const entry = [...document.querySelectorAll('[data-item-id]')].find(e=>e.innerText.includes('席を予約'));
 return {name:document.querySelector('h1')?.innerText, address:field('address'),
         telephone:field('phone:'), path:location.pathname, direct:entry?.href?.split('?')[0],
         menu:entry?.tagName==='BUTTON'};
})()"""
_OPEN = """[...document.querySelectorAll('button[data-item-id]')]
.find(e=>e.innerText.includes('席を予約'))?.click()"""
_LINKS = """[...document.links].filter(e=>e.innerText.trim()===new URL(e.href,location.href).hostname
 || new URL(e.href,location.href).hostname.endsWith('.'+e.innerText.trim()))
 .map(e=>e.href.split('?')[0])"""


def query_for(target, area):
    label = next(iter(names(target)), None)
    if not label:
        return None
    return " ".join(filter(None, [label, area or target.get("address")]))


def extract_booking_links(raw):
    """Extract unique clean HTTPS booking partner links from a Maps ``preview/place`` body."""
    if not isinstance(raw, str) or not raw:
        return []
    found = []
    seen = set()
    for candidate in _URL_RE.findall(raw):
        cleaned = unquote(candidate).split("?", 1)[0].split("#", 1)[0]
        try:
            parts = urlsplit(cleaned)
        except ValueError:
            continue
        if parts.scheme != "https" or parts.hostname not in _BOOKING_DOMAINS or parts.username is not None:
            continue
        if cleaned not in seen:
            seen.add(cleaned)
            found.append(cleaned)
    return found


def lookup_http(target, area, *, lang="ja", country="jp", fetch=None):
    """Read reservation partner links from Google Maps ``preview/place`` over plain HTTP."""
    query = query_for(target, area)
    if not query:
        return "no_name", []
    reader = fetch or fetch_plain
    geo = target.get("geo") if isinstance(target.get("geo"), dict) else None
    near = {"lat": geo["lat"], "lng": geo["lng"]} if geo and geo.get("lat") is not None and geo.get("lng") is not None else None
    hits = google_places.search(query, near=near, lang=lang, country=country, fetch=reader)
    if not hits:
        return "unresolved", []
    verified = next((h for h in hits if same_place(target, h) is True), None)
    if not verified:
        return "unverified", []
    feature = verified.get("feature") or google_places.feature_id(verified.get("place_id"))
    if not feature or not google_places._FEATURE.fullmatch(str(feature)):
        return "unresolved", []
    url = "https://www.google.com/maps/preview/place?" + urlencode({
        "authuser": 0,
        "hl": lang,
        "gl": country,
        "pb": google_places._place_pb(feature),
    })
    raw = reader(url, cache=False)
    links = extract_booking_links(raw)
    if not links:
        return "no_menu", []
    return "links", links


def lookup(target, area):
    query = query_for(target, area)
    if not query:
        return "no_name", []
    session = BrowserSession(timeout=8)

    def view(script):
        return session._call("Runtime.evaluate", {"expression": script, "returnByValue": True})["result"].get(
            "value"
        )

    try:
        session._ensure_started()
        session._call(
            "Emulation.setDeviceMetricsOverride",
            dict(width=1220, height=900, deviceScaleFactor=1, mobile=False),
        )
        session._call(
            "Page.navigate",
            {"url": "https://www.google.com/maps/search/?" + urlencode(dict(api=1, hl="ja", query=query))},
        )
        deadline = time.monotonic() + 7
        ready = None
        while time.monotonic() < deadline:
            time.sleep(0.25)
            place = view(_PLACE) or {}
            if place.get("blocked"):
                return "blocked", []
            if not place.get("name") or not place.get("address"):
                continue
            ready = ready or time.monotonic()
            if place.get("menu") or place.get("direct") or time.monotonic() - ready > 1:
                break
        else:
            return "unresolved", []
        coords = re.search(r"!3d([-\d.]+)!4d([-\d.]+)", place["path"])
        if coords:
            place["geo"] = dict(zip(("lat", "lng"), coords.groups()))
        if same_place(target, place) is not True:
            return "unverified", []
        if place.get("direct"):
            return "links", [place["direct"]]
        if not place.get("menu"):
            return "no_menu", []
        view(_OPEN)
        for _ in range(10):
            time.sleep(0.2)
            links = view(_LINKS)
            if links:
                return "links", links
        return "empty_menu", []
    finally:
        session.close()


def booking_links(target, area, providers, primary, primary_url, *, resolve):
    """Return at most one verified-domain candidate per seller. Never follow redirects."""
    cooldown = Cooldown("google_maps")
    if cooldown.remaining():
        return "paused", {}
    status, links = lookup(target, area)
    if status == "blocked":
        cooldown.start()
        return "blocked", {}
    if not links:
        return status, {}
    return seller_links(links, providers, primary, primary_url, resolve=resolve)


def seller_links(links, providers, primary, primary_url, *, resolve):
    """Keep links whose seller `resolve(url=...)` knows. The caller supplies the registry lookup."""
    primary_seen = False
    unknown = False
    candidates = {}
    for link in links:
        try:
            parts = urlsplit(link)
            provider = resolve(url=link)
            if parts.hostname not in provider.profile.hosts or provider.name not in providers:
                unknown = True
                continue
            if (
                parts.scheme != "https"
                or parts.username is not None
                or parts.port is not None
                or "\\" in link
                or ".." in parts.path
                or "%" in parts.path
            ):
                continue
            cat = providers[provider.name][0]
            clean = parts._replace(query="", fragment="").geturl()
            normalize = getattr(cat, "linked_url", None)
            url = normalize(clean) if normalize else clean
            if not url:
                continue
            rid = cat.restaurant_id(url)
            if not rid:
                continue
            if provider.name == primary:
                primary_seen = True
                if rid != cat.restaurant_id(primary_url):
                    return "primary_conflict", {}
                continue
            candidates.setdefault(provider.name, {})[rid] = url
        except (ValueError, AttributeError):
            continue
    urls = {k: next(iter(v.values())) for k, v in candidates.items() if len(v) == 1}
    if urls:
        return "links", urls
    if candidates:
        return "ambiguous", {}
    if unknown:
        return "unsupported_links", {}
    return ("primary_only" if primary_seen else "invalid_links"), {}
