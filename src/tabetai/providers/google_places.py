"""Find places on Google Maps over plain HTTP: no browser, no key, no sign-in.

Reads the same public answers the Maps page reads. They are not a published API, so a changed
answer gives no place, never a guess. Field numbers are explained in
docs/integrations/google-maps-favorites.md.
"""
import json
import re
from urllib.parse import urlencode

from tabetai.domain.google_place import place_id, place_link
from tabetai.providers.transport.browser_http import fetch_plain
from tabetai.providers.transport.cooldown import Cooldown, refusal
from tabetai.providers.transport.errors import status_error

_HOST = "https://www.google.com"
_FEATURE = re.compile(r"0x0*[1-9a-f][0-9a-f]*:0x[0-9a-f]+", re.I)  # 0x0:... is a short id that lists ignore


def _at(value, *path):
    for step in path:
        if not isinstance(value, list) or step >= len(value):
            return None
        value = value[step]
    return value


def _read(path, fetch, **query):
    cooldown = Cooldown("google_maps")
    if cooldown.remaining():
        raise status_error("", 429, "Google Maps is waiting after a recent request limit", None)
    try:
        text = fetch(f"{_HOST}{path}?{urlencode(query)}", timeout=8)
    except Exception as error:
        if (status := refusal(error)[0]):
            cooldown.start(refusal(error)[1] if status == 429 else None)
        raise
    if not text.startswith(")]}'"):
        raise ValueError("Google Maps answered in an unknown form")
    return json.loads(text[4:])


def _place(record):
    feature, name = _at(record, 10), _at(record, 11)
    lat, lng = _at(record, 9, 2), _at(record, 9, 3)
    if not (isinstance(feature, str) and _FEATURE.fullmatch(feature) and name and lat is not None and lng is not None):
        return None
    pid = place_id(feature)
    # Google sends the id too. Two that differ mean the fields have moved.
    if _at(record, 78) not in (None, pid):
        return None
    rating, reviews = _at(record, 4, 7), _at(record, 4, 8)
    about = [text for n in (0, 1) if isinstance(text := _at(record, 32, n, 1), str)]
    return {
        "name": name, "address": _at(record, 39) or _at(record, 18), "telephone": _at(record, 178, 0, 0),
        "lat": lat, "lng": lng, "feature": feature, "place_id": pid, "url": place_link(name, pid),
        "rating": rating if isinstance(rating, (int, float)) and 1 <= rating <= 5 else None,
        "reviews": reviews if isinstance(reviews, int) and reviews > 0 else None,
        **({"about": about[-1]} if about else {}),
    }


def search(query, near=None, *, fetch=fetch_plain):
    """Places for one search, best first. `near` is {"lat", "lng"}: without it a short name often finds nothing."""
    view = (f"!4m8!1m3!1d2000!2d{near['lng']}!3d{near['lat']}!3m2!1i1024!2i768!4f13.1!7i10!10b1",) if near else ()
    data = _read("/search", fetch, tbm="map", hl="ja", gl="jp", q=query, **({"pb": view[0]} if view else {}))
    return [place for row in _at(data, 0, 1) or [] if (place := _place(_at(row, 14)))]


def highlights(feature, *, fetch=fetch_plain):
    """The few review lines Google shows on a place, with their stars. Writers' names are not kept."""
    data = _read("/maps/preview/place", fetch, authuser=0, hl="ja", gl="jp", pb=f"!1m1!1s{feature}")
    found = []
    for row in _at(data, 6, 31, 1) or []:
        text, stars = _at(row, 1), next((n for n in (_at(row, 8), _at(row, 9)) if n in (1, 2, 3, 4, 5)), None)
        if isinstance(text, str) and text.strip('" '):
            found.append({"rating": stars, "excerpt": text.strip('" ')})
    return found
