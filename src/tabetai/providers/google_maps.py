"""Read the reservation menu of one public Maps place in an isolated browser."""

import re
import time
from urllib.parse import urlencode, urlsplit

from tabetai.domain.venue import names, same_place
from tabetai.providers.transport.browser_http import BrowserSession
from tabetai.providers.transport.cooldown import Cooldown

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


def booking_links(target, area, providers, primary, primary_url):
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
    return seller_links(links, providers, primary, primary_url)


def seller_links(links, providers, primary, primary_url):
    from tabetai.providers.registry import resolve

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
