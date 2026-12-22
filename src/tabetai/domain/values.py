"""Shared price and media helpers for normalized restaurant records."""
import re


def budget_low(b):
    m = re.search(r"JPY\s*([\d,]+)", b or "")
    return int(m.group(1).replace(",", "")) if m else None


def _photo_key(u):
    """Photo dedup key: size variants of one image share the filename hash
    (e.g. 640x640_rect_<hash> and 150x150_square_<hash>)."""
    m = re.search(r"_([0-9a-f]{16,})\.jpg", u or "")
    return m.group(1) if m else (u or "").rsplit("/", 1)[-1]


def _dedup_photos(urls, exclude=()):
    seen = {_photo_key(u) for u in exclude if u}
    out = []
    for u in urls:
        if u and _photo_key(u) not in seen:
            seen.add(_photo_key(u)); out.append(u)
    return out


def restaurant_photos(info, fallback=None):
    """Ordered, unique photos already present in one restaurant record."""
    return _dedup_photos([info.get("hero_photo_url") or fallback]
                         + (info.get("hero_photo_urls") or [])
                         + (info.get("additional_photo_urls") or [])
                         + (info.get("food_photo_urls") or [])
                         + (info.get("interior_photo_urls") or [])
                         + (info.get("exterior_photo_urls") or []))
