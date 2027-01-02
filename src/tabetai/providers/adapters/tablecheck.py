"""Read-only TableCheck provider: official booking handoff and authorized API queries."""
import html as htmlmod
import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from functools import partial

from tabetai.domain.local_calendar import destination_for
from tabetai.domain.context_evidence import native_locality
from tabetai.domain.awards import labels, latest
from tabetai.domain.course_rules import eligible_plans
from tabetai.domain.cuisines import CUISINES, cuisine_id, japanese_word
from tabetai.domain.ranking import course_meal
from tabetai.domain.seat_sale import days_reader, seat_at, today_in_japan, unlisted_reason
from tabetai.domain.values import clean_html as _clean
from tabetai.domain.values import (
    filter_budget_range,
    large_party_feedback,
    sort_by_low_price,
)
from tabetai.domain.values import utc_now_iso as _utc_now_iso
from tabetai.domain.venue import distance_m
from tabetai.ports.catalog import SearchQuery, VenueCatalog
from tabetai.providers.adapters.tablecheck_terms import terms
from tabetai.providers.geography.places import city_point, locate
from tabetai.providers.geography.tabelog_areas import PREFECTURES, area_path
from tabetai.providers.transport import keepalive, web
from tabetai.providers.transport.cooldown import optional, refusal


WEB_BASE = "https://www.tablecheck.com"
DEFAULT_API_BASE = "https://api.tablecheck.com/v1"
PUBLIC_SEARCH_BASE = "https://search-v4.production.ap-northeast-1.aws.tablecheck.net/search/"
PUBLIC_SEARCH_KEY = "13ca76faf721de2afbfacd33f35adb8c7f37ac569259a76cd15da066739dedb4"
PUBLIC_AVAILABILITY_GRID_URL = "https://production-booking.tablecheck.com/v2/booking/availability_v5/grid"
ALLOWED_WEB_HOSTS = {"www.tablecheck.com", "tablecheck.com"}
_TERMS_CHARS = 1500  # of a shop's own rules; the longest seen are about 900
_JST = timezone(timedelta(hours=9))

# TableCheck searches around a point. These cover a whole prefecture or city from its centre.
_CENTRES = {
    "tokyo": (35.6812, 139.7671), "osaka": (34.6937, 135.5023), "kyoto": (35.0116, 135.7681),
    "nara/A2901/A290101": (34.6812, 135.8199), "kanagawa/A1401": (35.4658, 139.6221),
    "hyogo/A2801": (34.6913, 135.1930), "hiroshima/A3401": (34.3930, 132.4610),
}
_CUISINES = {"washoku": "japanese", "shabu": "shabu_shabu", "dessert": "sweets", "hamburger": "burgers",
             "jingisukan": "mongolian_bbq", "churrasco": "brazilian", "conveyor_sushi": "kaiten_zushi",
             "cocktail_bar": "bar", "coffee": "cafe"}
# Its nearest code for a kind it has none for. Asked for only: a shop filed under it is not named after the kind.
_NEAREST = {"beer_bar": "beer", "kanmi": "japanese_sweets", "whisky_bar": "bar"}
LOCALE_MAP = {
    "tw": "zh-TW",
    "zh-tw": "zh-TW",
    "zh-cn": "zh-CN",
    "cn": "zh-CN",
    "en": "en",
    "ja": "ja",
    "jp": "ja",
    "ko": "ko",
    "kr": "ko",
}
_SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")
_TIME_RE = re.compile(r"\b([01]\d|2[0-3]):[0-5]\d\b")


class UnsupportedLookupError(ValueError):
    """Raised when direct TableCheck API lookup is requested without credentials."""

    def __init__(self, message: str, *, booking_url: str | None = None, slug: str | None = None,
                 reason: str = "credentials_missing"):
        super().__init__(message)
        self.payload = {
            "provider": "tablecheck",
            "status": "unsupported",
            "availability_status": "unsupported",
            "reason": reason,
            "id": slug,
            "provider_id": f"tablecheck:{slug}" if slug else None,
            "booking_url": booking_url,
            "error": message,
        }


class TableCheckAPIError(OSError):
    """Structured error for TableCheck API refusals, throttling, or HTTP failures."""

    def __init__(self, message: str, *, status: int | None = None, retry_after: str | None = None):
        super().__init__(message)
        self.code = status
        self.payload = {
            "provider": "tablecheck",
            "status": status,
            "error": message,
        }
        if status == 429:
            self.payload["reason"] = "rate_limited"
            if retry_after is not None:
                try:
                    self.payload["retry_after_s"] = int(retry_after)
                except ValueError:
                    pass
        elif status in (401, 403):
            self.payload["reason"] = "unauthorized"


def _tc_locale(locale: str | None) -> str:
    return LOCALE_MAP.get((locale or "tw").strip().lower(), "en")


def is_tablecheck_url(url: str | None) -> bool:
    """Return True if the URL points to an official TableCheck web host."""
    if not url:
        return False
    parts = urllib.parse.urlsplit(url.strip())
    return (
        parts.scheme == "https"
        and (parts.hostname or "").lower() in ALLOWED_WEB_HOSTS
        and parts.port in (None, 443)
        and parts.username is None
        and parts.password is None
    )


def shop_slug(url: str | None) -> str | None:
    """Extract and validate a TableCheck shop slug from an official TableCheck URL."""
    if not is_tablecheck_url(url):
        return None
    parts = urllib.parse.urlsplit(url.strip())
    segments = [seg for seg in parts.path.split("/") if seg]
    for idx, seg in enumerate(segments):
        if seg == "shops" and idx + 1 < len(segments):
            candidate = urllib.parse.unquote(segments[idx + 1]).strip()
            if _SLUG_RE.fullmatch(candidate):
                return candidate
            return None
    return None


def canonical_shop_url(url_or_slug: str | None, locale: str = "tw") -> str | None:
    """Return the canonical official TableCheck shop URL."""
    if not url_or_slug:
        return None
    slug = shop_slug(url_or_slug)
    if slug is None and _SLUG_RE.fullmatch(url_or_slug.strip()):
        slug = url_or_slug.strip()
    if not slug:
        return None
    return f"{WEB_BASE}/{_tc_locale(locale)}/shops/{slug}"


def booking_url(
    url_or_slug: str | None,
    locale: str = "tw",
    *,
    date: str | None = None,
    time: str | None = None,
    people: int | None = None,
    menu_item_id: str | None = None,
) -> str | None:
    """Build the official TableCheck Web Booking v1 handoff URL."""
    base = canonical_shop_url(url_or_slug, locale)
    if not base:
        return None
    reserve_url = f"{base}/reserve"
    params = {}
    if date:
        params["start_date"] = date
    if time:
        params["start_time"] = time
    if people is not None:
        params["num_people"] = str(people)
    if menu_item_id:
        params["menu_item_id"] = menu_item_id
    if not params:
        return reserve_url
    return f"{reserve_url}?{urllib.parse.urlencode(params)}"


def _validate_api_base(base_url: str) -> str:
    parts = urllib.parse.urlsplit(base_url.strip())
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
    ):
        raise ValueError("TableCheck API base URL must be an HTTPS URL without embedded credentials.")
    return base_url.rstrip("/")


def _env_api_key() -> str | None:
    for key in ("TABETAI_TABLECHECK_API_KEY", "TABETAI_TABLECHECK_TOKEN"):
        value = (os.environ.get(key) or "").strip()
        if value:
            return value
    return None


def _env_api_base() -> str:
    return (os.environ.get("TABETAI_TABLECHECK_BASE_URL") or DEFAULT_API_BASE).strip()


def _body(resp, most):
    """At most `most` bytes, unpacked. A list of 50 shops is 3 MB plain and 0.15 MB packed."""
    raw = resp.read(most)
    if raw[:2] != b"\x1f\x8b":
        return raw
    return zlib.decompressobj(31).decompress(raw, most)


def _default_request(url: str, headers: dict[str, str], timeout: float) -> dict:
    req = urllib.request.Request(url, headers={**headers, "Accept-Encoding": "gzip"}, method="GET")
    try:
        with web.urlopen(req, timeout, "tablecheck") as resp:
            # A busy area lists every line of every station: 18 MB for 50 shops around Tokyo station, 0.3 MB packed.
            raw = _body(resp, 64 * 1024 * 1024).decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as err:
        err.close()
        retry_after = err.headers.get("Retry-After") if err.headers else None
        status = err.code
        if status == 429:
            raise TableCheckAPIError(
                "TableCheck API rate limit reached; retry after cooldown.",
                status=429,
                retry_after=retry_after,
            ) from err
        if status in (401, 403):
            raise TableCheckAPIError(
                "TableCheck API refused credentials or access.",
                status=status,
            ) from err
        raise TableCheckAPIError(f"TableCheck API HTTP {status}", status=status) from err
    except (urllib.error.URLError, TimeoutError, ValueError) as err:
        raise TableCheckAPIError(f"TableCheck API request failed: {err}") from err


def _default_web_fetch(url: str, headers: dict[str, str] | None = None, timeout: float = 25.0) -> str:
    # A booking page lists the seats left right now, so it is never kept. Its seats are asked for next.
    booking = "/reserve" in url
    if booking:
        keepalive.warm_host("tablecheck", urllib.parse.urlsplit(PUBLIC_AVAILABILITY_GRID_URL).hostname)
    return web.page(url, headers=headers, timeout=timeout, cache=not booking)


def _default_availability_grid(payload: dict, timeout: float = 25.0) -> dict:
    req = urllib.request.Request(  # it lists seats and holds none
        PUBLIC_AVAILABILITY_GRID_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "User-Agent": "restaurant-lookup/1.0",
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "Content-Type": "application/json",
            "Origin": WEB_BASE,
            "Referer": f"{WEB_BASE}/",
        },
        method="POST",
    )
    try:
        with web.urlopen(req, timeout) as resp:
            raw = _body(resp, 2 * 1024 * 1024).decode("utf-8", "replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as err:
        err.close()
        retry_after = err.headers.get("Retry-After") if err.headers else None
        raise TableCheckAPIError(
            f"TableCheck availability grid HTTP {err.code}",
            status=err.code,
            retry_after=retry_after,
        ) from err


def _parse_availability_grid(payload: dict | None, day: str) -> list[str] | None:
    """Extract sorted JST HH:MM available slots from POST /booking/availability_v5/grid.

    Returns ``None`` when the response is not a successful grid payload so callers
    can distinguish a failure from an explicitly empty slot list.
    """
    grid = (payload or {}).get("availability_grid")
    if not isinstance(grid, dict) or grid.get("code") != "success":
        return None
    raw_slots = grid.get("data")
    if not isinstance(raw_slots, list):
        return None
    times: set[str] = set()
    for item in raw_slots:
        if not isinstance(item, dict) or item.get("a") is not True:
            continue
        raw_t = item.get("t")
        if not isinstance(raw_t, str) or not raw_t.strip():
            continue
        try:
            dt = datetime.fromisoformat(raw_t.replace("Z", "+00:00"))
        except ValueError:
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        jst = dt.astimezone(_JST)
        if not day or jst.date().isoformat() == day:
            times.add(jst.strftime("%H:%M"))
    return sorted(times)


def _parse_service_category_ids(page: str) -> list[str]:
    """Extract service_category IDs embedded in a TableCheck v2 /reserve page."""
    m = re.search(r'"service_categories"\s*:\s*(?=\[)', page)
    if not m:
        return []
    try:
        cats, _ = json.JSONDecoder().raw_decode(page, m.end())
    except (ValueError, TypeError):
        return []
    if not isinstance(cats, list):
        return []
    return list(dict.fromkeys(
        str(c["id"]).strip()
        for c in cats
        if isinstance(c, dict) and c.get("id")
    ))


def _page_text(page: str, key: str, locale: str) -> str | None:
    """A text the new booking page keeps in its data, in the user's language when the shop wrote it."""
    for m in re.finditer(rf'"{key}"\s*:\s*(?=\[)', page):
        try:
            entries, _ = json.JSONDecoder().raw_decode(page, m.end())
        except ValueError:
            continue
        if text := _translated(entries, _tc_locale(locale), "ja", "en"):
            return text
    return None


def parse_shop_terms(page: str, locale: str = "tw") -> dict:
    """What the restaurant asks guests to accept before booking. Cancellation fees are often only here."""
    notice = re.search(r'class="reserveform-bookingpolicy-text"[^>]*>(.*?)</div>', page, re.S)
    rules = notice[1] if notice else _page_text(page, "booking_policy_translations", locale)
    policy = _page_text(page, "cancel_policy_translations", locale)

    def plain(text):
        text = re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>\s*", "\n", text or ""))
        lines = (line.strip() for line in htmlmod.unescape(text).splitlines())
        return "\n".join(line for line in lines if line)[:_TERMS_CHARS] or None

    return {"house_rules": plain(rules), "cancel_policy": plain(policy)}


def parse_reserve_menus(page: str, slug: str | None = None, locale: str = "tw") -> list[dict]:
    """Parse courses / menu items from TableCheck /reserve HTML."""
    items: list[dict] = []
    parts = re.split(r'<div[^>]+class=["\']menu-item-data["\']', page)
    for block in parts[1:]:
        id_m = re.search(r'data-id=["\']([^"\']+)["\']', block)
        name_m = re.search(r'data-name=["\']([^"\']+)["\']', block)
        type_m = re.search(r'data-menu-type=["\']([^"\']+)["\']', block)
        pay_m = re.search(r'data-payment-type=["\']([^"\']+)["\']', block)
        if not name_m:
            continue
        name = _clean(name_m.group(1))
        if not name:
            continue
        price_m = re.search(r'class=["\'][^"\']*menu-item-price[^"\']*["\'][^>]*>(.*?)</div>', block, re.S)
        desc_m = re.search(r'class=["\'][^"\']*menu-item-description[^"\']*["\'][^>]*>(.*?)</div>', block, re.S)
        img_m = re.search(r'<img[^>]+class=["\'][^"\']*menu-item-image[^"\']*["\'][^>]+src=["\'](https://[^"\']+)["\']', block[:3000])
        price_str = _clean(price_m.group(1)) if price_m else None
        price_num = None
        if price_str:
            amounts = re.findall(r"\d[\d,]*(?:\.\d+)?",price_str)
            if len(amounts) == 1 and not re.search(r"[~〜～]|from|starting|より|以上|per person",price_str,re.I):
                try:
                    number = float(amounts[0].replace(",", ""))
                    price_num = int(number) if number.is_integer() and not re.search(r"[$€£₩]|\b(?:USD|TWD|KRW|EUR|GBP|AUD|SGD)\b",price_str,re.I) else None
                except (ValueError, OverflowError):
                    pass
        mid = id_m.group(1) if id_m else None
        pay_type = pay_m.group(1) if pay_m else None
        fine = re.search(r'class="[^"]*menu-item-small-block[^"]*"[^>]*>(.*?)</div>\s*(?:</div>|<div|$)', block, re.S)
        rules = terms(block, name)
        items.append({
            "id": mid,
            **rules,
            "name": name,
            "type": type_m.group(1) if type_m else None,
            "payment_type": pay_type,
            "requires_card": bool(pay_type and "required" in pay_type.lower()),
            "meal": rules.get("meal") or course_meal(name),
            "price_jpy": price_num or None,
            "price_text": price_str,
            "summary": _clean(desc_m.group(1)) if desc_m else None,
            "rule": _clean(re.sub(r'<div class="label.*?</div>', "", fine[1], flags=re.S)) or None if fine else None,
            "photo_url": img_m.group(1) if img_m else None,
            "url": booking_url(slug, locale, menu_item_id=mid) if slug else None,
        })
    return items


def parse_reserve_detail(page: str, slug: str, locale: str = "tw") -> dict:
    """Parse shop metadata, menus, and photos from TableCheck /reserve HTML."""
    checked_at = _utc_now_iso()
    name = None
    tm = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
    if tm:
        name = re.sub(r"\s*[-|｜]\s*TableCheck.*$", "", _clean(tm.group(1))).strip() or None
    menus = parse_reserve_menus(page, slug=slug, locale=locale)
    photos: list[str] = []
    for pm in re.findall(r'(?:property|name)=["\']og:image["\'][^>]+content=["\'](https://[^"\']+)["\']', page, re.I):
        if pm not in photos:
            photos.append(pm)
    for item in menus:
        if item.get("photo_url") and item["photo_url"] not in photos:
            photos.append(item["photo_url"])
    return {
        "provider": "tablecheck",
        "id": slug,
        "provider_id": f"tablecheck:{slug}",
        "name": name,
        "url": canonical_shop_url(slug, locale),
        "booking_url": booking_url(slug, locale),
        "cuisine": None,
        "area_genre": None,
        "address": None,
        "telephone": None,
        "hours": None,
        "closed": None,
        "budget": None,
        "budget_lunch": None,
        "budget_dinner": None,
        "rating": None,
        "reviews": None,
        "hero_photo_url": photos[0] if photos else None,
        "hero_photo_urls": photos[:8],
        "courses": menus,
        "course_count": len(menus),
        "menu_status": "unavailable",
        "menu_scope": "courses_only",
        "available_times": [],  # the page lists when the shop takes bookings, which is not a free seat
        "online_booking": True,
        "checked_at": checked_at,
        "_directory_only": True,
    }


def _resolve_coords(area: str | None) -> tuple[tuple[float, float], dict]:
    """The point to search around, and what that covers compared with the request."""
    path = area_path(area)
    if path in _CENTRES:
        return _CENTRES[path], {"name": area.strip(), "wider_than_asked": False}
    place = locate(area)
    capital = None if place else city_point(area)
    if capital:
        return capital, {"name": PREFECTURES[path][0], "wider_than_asked": False}
    if not place or not place.point:
        raise UnsupportedLookupError(
            f"TableCheck has no position for {area!r}; ask for a city or station." if area
            else "TableCheck search needs an area.", reason="no_area")
    return place.point, {"name": place.near or place.name, "wider_than_asked": bool(place.near)}


def _honours(awards, checked_at):
    """The list gives every past edition, from Michelin and Tabelog. Most places have no such field."""
    if not isinstance(awards, list):
        return None
    found = []
    for item in awards:
        if not isinstance(item, dict):
            continue
        source, name, year = item.get("provider"), item.get("award"), item.get("year")
        if source == "michelin":
            found.append(("michelin", name, year))
        elif source == "tabelog" and name == "the_tabelog_award":
            found.append(("tabelog_award", item.get("distinction"), year))
        elif source == "tabelog" and name == "tabelog_top_100":
            found.append(("hyakumeiten", None, year))
    return latest(found, int(checked_at[:4]))


def _normalize_search_v4_hit(fields: dict, *, locale: str, checked_at: str) -> dict:
    slug = str(fields.get("slug") or "").strip()
    tc_loc = _tc_locale(locale)
    names = fields.get("names") if isinstance(fields.get("names"), dict) else {}
    name = (
        names.get(tc_loc)
        or names.get("en")
        or names.get("ja")
        or fields.get("name")
        or slug
    )
    area = fields.get("area") or {}
    area_name = area.get("names", {}).get(tc_loc) if isinstance(area, dict) and isinstance(area.get("names"), dict) else (area.get("name") if isinstance(area, dict) else None)
    cuisines = fields.get("cuisines") or []
    cuisine_str = _cuisine_words(cuisines) if isinstance(cuisines, list) else None
    area_genre = " / ".join(p for p in (area_name, cuisine_str) if p)
    lunch_avg = fields.get("budget_lunch_avg")
    dinner_avg = fields.get("budget_dinner_avg")
    loc = fields.get("location") if isinstance(fields.get("location"), dict) else None
    texts = fields.get("headlines") if isinstance(fields.get("headlines"), dict) else {}
    station = fields.get("nearest_station") if isinstance(fields.get("nearest_station"), dict) else {}
    near, walk = (station.get("names") or {}).get("ja"), distance_m(loc, station.get("location"))
    address = (fields.get("address") or {}).get("ja") if isinstance(fields.get("address"), dict) else None
    seats = [o.get("key") for o in fields.get("seating_options") or [] if isinstance(o, dict)]
    photos = _photo_list([fields.get("image"), *(fields.get("photos") or [])], 8)
    honours = _honours(fields.get("awards"), checked_at)
    return {
        "honours": honours,
        **({"award": " · ".join(labels(honours))} if honours else {}),
        "provider": "tablecheck",
        "id": slug,
        "provider_id": f"tablecheck:{slug}" if slug else None,
        "name": name,
        "name_ja": names.get("ja"),
        "url": canonical_shop_url(slug, locale),
        "booking_url": booking_url(slug, locale),
        "area_genre": area_genre or None,
        "rating": None,
        "reviews": None,
        "budget_lunch": f"JPY {int(lunch_avg):,}" if lunch_avg else None,
        "budget_dinner": f"JPY {int(dinner_avg):,}" if dinner_avg else None,
        "budget_lunch_low": int(lunch_avg) if lunch_avg else None,
        "available_times": [],
        "online_booking": True,
        "geo": loc,
        "address": "".join(p.strip() for p in address.split(",")) if address else None,
        "access": near and near.removesuffix("駅") + "駅" + (f" {round(walk)}m" if walk is not None else ""),
        "description": texts.get(tc_loc) or texts.get("ja") or texts.get("en"),
        "remarks": _tag_words([*(fields.get("features") or []), *seats]),
        "checked_at": checked_at,
        "hero_photo_url": photos[0] if photos else None,
        "hero_photo_urls": photos,
    }


def _extract_times(raw_slots) -> list[str]:
    """Normalize slot timestamps or time strings into sorted HH:MM values."""
    times: set[str] = set()
    if not isinstance(raw_slots, list):
        return []
    for item in raw_slots:
        if isinstance(item, str):
            m = _TIME_RE.search(item)
            if m:
                times.add(m.group(0))
        elif isinstance(item, dict):
            if item.get("available") is False or item.get("is_available") is False:
                continue
            for key in ("start_time", "time", "at", "slot"):
                val = item.get(key)
                if isinstance(val, str):
                    m = _TIME_RE.search(val)
                    if m:
                        times.add(m.group(0))
                        break
    return sorted(times)


def _format_area_genre(shop: dict) -> str:
    parts = []
    area = shop.get("area") or shop.get("city") or shop.get("prefecture")
    if isinstance(area, dict):
        area = area.get("name")
    if isinstance(area, str) and area.strip():
        parts.append(area.strip())
    cuisines = shop.get("cuisines") or shop.get("genres") or shop.get("cuisine")
    if isinstance(cuisines, str) and cuisines.strip():
        parts.append(cuisines.strip())
    elif isinstance(cuisines, list):
        names = [c.get("name") if isinstance(c, dict) else str(c) for c in cuisines if c]
        names = [n.strip() for n in names if isinstance(n, str) and n.strip()]
        if names:
            parts.append(" / ".join(names))
    return " / ".join(parts)


def _format_budget(low, high, average=None) -> str | None:
    if low and high:
        if int(low) == int(high):
            return f"JPY {int(low):,}"
        return f"JPY {int(low):,} - JPY {int(high):,}"
    if average:
        return f"JPY {int(average):,}"
    if low:
        return f"JPY {int(low):,}+"
    return f"≤JPY {int(high):,}" if high else None


def _normalize_shop(
    shop: dict,
    *,
    locale: str = "tw",
    checked_at: str,
    date: str | None = None,
    time: str | None = None,
    people: int | None = None,
) -> dict:
    slug = str(shop.get("slug") or shop.get("id") or "").strip()
    if not slug:
        slug = shop_slug(shop.get("url") or "") or ""
    web_url = shop.get("url") if is_tablecheck_url(shop.get("url")) else canonical_shop_url(slug, locale)
    handoff = booking_url(slug or web_url, locale, date=date, time=time, people=people)
    slots = _extract_times(shop.get("slots") or shop.get("available_times") or [])
    lunch_low = shop.get("budget_lunch_low")
    if lunch_low is None and isinstance(shop.get("lunch_budget"), dict):
        lunch_low = shop.get("lunch_budget", {}).get("min")
    lunch_high = shop.get("budget_lunch_high")
    if lunch_high is None and isinstance(shop.get("lunch_budget"), dict):
        lunch_high = shop.get("lunch_budget", {}).get("max")
    dinner_low = shop.get("budget_dinner_low")
    if dinner_low is None and isinstance(shop.get("dinner_budget"), dict):
        dinner_low = shop.get("dinner_budget", {}).get("min")
    dinner_high = shop.get("budget_dinner_high")
    if dinner_high is None and isinstance(shop.get("dinner_budget"), dict):
        dinner_high = shop.get("dinner_budget", {}).get("max")

    # Never synthesize missing ratings/reviews as 0 (see docs/integrations/tablecheck.md).
    rating = shop.get("rating")
    reviews = shop.get("reviews")
    photos = [p for p in (shop.get("photos") or shop.get("photo_urls") or []) if isinstance(p, str) and p]
    if not photos and isinstance(shop.get("image_url"), str) and shop.get("image_url"):
        photos = [shop["image_url"]]

    return {
        "provider": "tablecheck",
        "id": slug,
        "provider_id": f"tablecheck:{slug}" if slug else None,
        "name": shop.get("name"),
        "url": web_url,
        "booking_url": handoff,
        "area_genre": _format_area_genre(shop),
        "rating": float(rating) if rating is not None else None,
        "reviews": int(reviews) if reviews is not None else None,
        "budget_lunch": shop.get("budget_lunch") or _format_budget(lunch_low, lunch_high),
        "budget_dinner": shop.get("budget_dinner") or _format_budget(dinner_low, dinner_high),
        "budget_lunch_low": int(lunch_low) if lunch_low is not None else None,
        "available_times": slots,
        "online_booking": True if handoff else None,
        "preliminary": True,
        "checked_at": checked_at,
        "hero_photo_url": photos[0] if photos else None,
        "hero_photo_urls": photos[:8],
    }


def _normalize_detail(shop: dict, *, locale: str, checked_at: str) -> dict:
    base = _normalize_shop(shop, locale=locale, checked_at=checked_at)
    geo = shop.get("geo") or {}
    if not geo and shop.get("latitude") is not None and shop.get("longitude") is not None:
        geo = {"lat": shop["latitude"], "lng": shop["longitude"]}
    courses = shop.get("courses") if isinstance(shop.get("courses"), list) else []
    return {
        **base,
        "cuisine": shop.get("cuisine") or base["area_genre"] or None,
        "address": shop.get("address"),
        "telephone": shop.get("telephone") or shop.get("phone"),
        "hours": shop.get("hours") or shop.get("opening_hours"),
        "closed": shop.get("closed"),
        "budget": base["budget_dinner"] or base["budget_lunch"],
        "access": shop.get("access"),
        "reservation_policy": shop.get("reservation_policy"),
        "seats": shop.get("seats"),
        "geo": geo or None,
        "courses": courses,
        "course_count": len(courses) if "courses" in shop else None,
        "menu_status": "unavailable",
        "menu_scope": "courses_only",
        "reviews_recent": [],
        "_directory_only": True,
    }


def _pick_translation(translations, locale: str, default=None):
    """Resolve a ``[{translation, locale}]`` list to the requested locale."""
    want = _tc_locale(locale)
    if isinstance(translations, list):
        by = {}
        for item in translations:
            if isinstance(item, dict) and item.get("translation"):
                by[str(item.get("locale") or "")] = item["translation"]
        for key in (want, "en", "ja"):
            if by.get(key):
                return by[key]
        if by:
            return next(iter(by.values()))
    return default


def _num(value):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _v2_name(shop: dict, locale: str) -> str | None:
    name = _pick_translation(shop.get("name_translations"), locale)
    if name:
        return name
    raw = shop.get("name")
    if isinstance(raw, list):
        raw = next((n for n in raw if isinstance(n, str) and n.strip()), None)
    return raw if isinstance(raw, str) and raw.strip() else None


def _v2_cuisines(shop: dict) -> str | None:
    cz = shop.get("cuisines") or shop.get("cuisines_name")
    if isinstance(cz, list):
        names = [str(c).strip() for c in cz if c]
        return " / ".join(n for n in names if n) or None
    if isinstance(cz, str):
        return cz.strip() or None
    return None


def _v2_photos(shop: dict) -> list[str]:
    photos: list[str] = []
    for img in shop.get("images") or []:
        url = None
        if isinstance(img, dict):
            url = img.get("original") or img.get("large") or img.get("thumbnail")
        elif isinstance(img, str):
            url = img
        if isinstance(url, str) and url.startswith("https://") and url not in photos:
            photos.append(url)
    for key in ("search_image", "topic2_image", "topic1_image"):
        url = shop.get(key)
        if isinstance(url, str) and url.startswith("https://") and url not in photos:
            photos.append(url)
    return photos[:8]


def _v2_address(shop: dict) -> str | None:
    addr = shop.get("alt_address")
    if isinstance(addr, dict):
        parts = [addr.get("region"), addr.get("city"), addr.get("street"), addr.get("street2")]
        joined = " ".join(str(p).strip() for p in parts if p and str(p).strip())
        return joined or None
    if isinstance(shop.get("address"), str):
        return shop["address"].strip() or None
    return None


def _normalize_detail_v2(shop: dict, *, slug: str, locale: str, checked_at: str) -> dict:
    """Normalize a real ``GET /v2/shops/{slug}`` shop object (web session API)."""
    name = _v2_name(shop, locale)
    web_url = shop.get("url") if is_tablecheck_url(shop.get("url")) else canonical_shop_url(slug, locale)
    handoff = booking_url(slug or web_url, locale)
    cuisine = _v2_cuisines(shop)
    address = _v2_address(shop)
    alt = shop.get("alt_address") if isinstance(shop.get("alt_address"), dict) else {}
    locations = []
    if shop.get("slug") == slug:
        for field in ("address", "alt_address"):
            item = shop.get(field)
            if isinstance(item, dict):
                locality = native_locality("tablecheck", slug, "shop." + field, city=item.get("city"),
                                           region=item.get("region"), country=item.get("countryCode") or item.get("country"))
                locations.extend(locality.get("_branch_locality", ()))
    region = alt.get("region")
    area_genre = " / ".join(p for p in (region, cuisine) if p)
    lunch_low = _num(shop.get("budget_lunch_min"))
    lunch_avg = _num(shop.get("budget_lunch_avg"))
    lunch = _format_budget(lunch_low, _num(shop.get("budget_lunch_max")), lunch_avg)
    dinner = _format_budget(_num(shop.get("budget_dinner_min")), _num(shop.get("budget_dinner_max")),
                            _num(shop.get("budget_dinner_avg")))
    photos = _v2_photos(shop)
    geo = None
    gc = shop.get("geocode")
    if isinstance(gc, dict) and gc.get("lat") is not None and gc.get("lon") is not None:
        geo = {"lat": gc["lat"], "lng": gc["lon"]}
    access = None
    stations = shop.get("stations")
    if isinstance(stations, list) and stations:
        first = stations[0]
        access = (first.get("name") or first.get("station_name")) if isinstance(first, dict) else (
            first if isinstance(first, str) else None)
    return {
        "provider": "tablecheck",
        "id": slug,
        "provider_id": f"tablecheck:{slug}" if slug else None,
        "name": name,
        "url": web_url,
        "booking_url": handoff,
        "area_genre": area_genre,
        "cuisine": cuisine or area_genre or None,
        # TableCheck does not expose star ratings/review counts here; never synthesize them.
        "rating": None,
        "reviews": None,
        "budget_lunch": lunch,
        "budget_dinner": dinner,
        "budget_lunch_low": lunch_low or lunch_avg,
        "budget": dinner or lunch,
        "available_times": [],
        "online_booking": True if handoff else None,
        "preliminary": True,
        "checked_at": checked_at,
        "hero_photo_url": photos[0] if photos else None,
        "hero_photo_urls": photos,
        "address": address,
        **({"_branch_locality": locations} if locations else {}),
        "telephone": shop.get("phone") or shop.get("phone_natl"),
        "hours": None,
        "closed": None,
        "access": access,
        "reservation_policy": _pick_translation(shop.get("request_policy_translations"), locale),
        "seats": None,
        "geo": geo,
        "courses": [],
        "course_count": None,
        "reviews_recent": [],
        "tags": shop.get("tags") or [],
        "_directory_only": True,
    }


# TableCheck's own codes in the words the cards and checks know.
_CUISINE_WORDS = {"kaiseki": "懐石料理", "vegetarian": "ベジタリアン", "french": "フレンチ", "modern_french": "フレンチ",
                  "japanese_sweets": "甘味処"}
_TAG_WORDS = {"private": "個室", "private_room": "個室", "quiet": "静か", "dates": "デート", "business": "接待",
              "kids": "お子様可", "groups": "団体", "birthday": "誕生日", "smoking": "喫煙可", "non_smoking": "禁煙",
              "counter": "カウンター"}
_CODE_IDS = {code: cuisine for cuisine, code in _CUISINES.items() if code not in CUISINES}


def _cuisine_words(codes) -> str | None:
    words = []
    for code in codes or []:
        key = str(code).strip().lower().replace("-", "_")
        known = _CODE_IDS.get(key, key)
        words.append(_CUISINE_WORDS.get(key) or (japanese_word(known) if known in CUISINES else key.replace("_", " ")))
    return " / ".join(dict.fromkeys(w for w in words if w)) or None


def _tag_words(tags) -> str | None:
    keys = (str(t).lower().replace("-", "_") for t in tags or [])
    return "、".join(dict.fromkeys(_TAG_WORDS[k] for k in keys if k in _TAG_WORDS)) or None


def _translated(entries, *locales) -> str | None:
    """The first of `locales` that has text. Unlike a name, a text in any other language is no use."""
    found = {e.get("locale"): e.get("translation") for e in entries or [] if isinstance(e, dict)}
    return next((htmlmod.unescape(found[k]).strip() for k in locales if (found.get(k) or "").strip()), None)


def _card_photo(url: str | None) -> str | None:
    """The photo in the size the site itself shows. Full files are up to 400 KB, too much for five in a card."""
    cdn = re.match(r"https://cdn(\d)\.tablecheck\.com/", url or "")
    if not cdn:
        return url
    return (f"https://{int(cdn.group(1)) % 4 + 1}.image.cdn.tablecheck.com/unsafe/full-fit-in/720x420/smart/"
            f"filters:format(webp)/{urllib.parse.quote(url, safe='')}")


def _photo_list(urls, most: int) -> list[str]:
    """One size of each photo: the same one is listed under several addresses."""
    found: dict[str, str] = {}
    for url in urls:
        if isinstance(url, str) and url.startswith("https://"):
            image = re.search(r"/images/([^/]+)/images/", url)
            found.setdefault(image.group(1) if image else url, _card_photo(url))
    return list(found.values())[:most]


def shop_page_url(slug: str, locale: str = "tw") -> str:
    return f"{WEB_BASE}/{_tc_locale(locale)}/{urllib.parse.quote(slug, safe='')}"


def _page_state(page: str) -> dict:
    """The page's own data by kind: venue, gallery, menuItems."""
    start = re.search(r'__REACT_QUERY_STATE__\s*=\s*(?=\{)', page)
    if not start:
        return {}
    try:
        state, _ = json.JSONDecoder().raw_decode(page, start.end())
        return {q["queryKey"][0]: (q.get("state") or {}).get("data") or {} for q in state["queries"]}
    except (ValueError, KeyError, TypeError, IndexError):
        return {}


def _page_course(item: dict, slug: str, locale: str) -> dict | None:
    name = _translated(item.get("name_translations"), "ja", _tc_locale(locale), "en")
    if not name or item.get("is_hidden") or item.get("is_active") is False:
        return None
    try:
        if datetime.fromisoformat(item["max_time_cutoff_at"]) < datetime.now(timezone.utc):
            return None  # the last day it could be booked has passed
    except (KeyError, TypeError, ValueError):
        pass
    meals = item.get("meals") or []
    dishes = item.get("description_translations")
    images = item.get("image_urls") or {}
    raw_price = item.get("price")
    currency = item.get("price_currency") or item.get("currency")
    currency = currency if isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency) else None
    price_jpy = None
    if type(raw_price) in (str, int, float) and currency in (None, "JPY"):
        try:
            amount = float(raw_price)
            if amount.is_integer() and amount > 0:
                price_jpy = int(amount)
        except (ValueError, OverflowError):
            pass
    return {
        "id": item.get("id"),
        "name": name,
        "type": item.get("menu_type"),
        "payment_type": item.get("payment_type"),
        "requires_card": "required" in str(item.get("payment_type") or ""),
        "meal": meals[0] if len(meals) == 1 and meals[0] in ("lunch", "dinner") else None if meals else course_meal(name),
        "price_jpy": price_jpy,
        "price_text": " ".join(str(v) for v in (raw_price, currency) if v is not None) if raw_price is not None else None,
        **({"currency": currency} if currency else {}),
        "name_original": _translated(item.get("name_translations"), "ja"),
        "summary": _translated(dishes, _tc_locale(locale), "ja", "en"),
        "summary_original": _translated(dishes, "ja"),
        "rule": _translated(item.get("fine_print_translations"), _tc_locale(locale), "ja", "en"),
        "photo_url": _card_photo(images.get("md") or images.get("lg")),
        "url": booking_url(slug, locale, menu_item_id=item.get("id")),
    }


def parse_shop_page(page: str, slug: str, locale: str = "tw", *, photos: int = 8) -> dict | None:
    """Everything the public shop page says, or None when it carries no data."""
    state = _page_state(page)
    shop = next(iter((state.get("venue") or {}).get("shops") or []), None)
    if not isinstance(shop, dict):
        return None
    info = _normalize_detail_v2({**shop, "url": None}, slug=slug, locale=locale, checked_at=_utc_now_iso())
    address = shop.get("address") if isinstance(shop.get("address"), dict) else {}
    street = "".join((address.get(k) or "").strip() for k in ("region", "city", "street"))
    station = next(iter(shop.get("stations") or []), None) or {}
    near = _translated(station.get("name_translations"), "ja")
    cuisine = _cuisine_words(shop.get("cuisines"))
    gallery = [image for part in (state.get("gallery") or {}).get("pages") or [] for image in part.get("images") or []]
    pictures = _photo_list([shop.get("search_image"), *(i.get("large") or i.get("original") or i.get("thumbnail") for i in gallery)], photos)
    listed = [c for item in (state.get("menuItems") or {}).get("menu_items") or []
              if (c := _page_course(item, slug, locale))]
    # The same course is entered once per season or seat type.
    courses = list({(c["name"], c["price_text"], c["meal"], c["summary"], c["summary_original"], c["rule"], c["payment_type"]): c
                    for c in reversed(listed)}.values())[::-1]
    info.update({
        "name": _translated(shop.get("name_translations"), "ja") or info["name"],
        "venue_alias": _translated(shop.get("name_translations"), "en"),  # other sellers may list only this one
        "address": " ".join(p for p in (street, (address.get("street2") or "").strip()) if p) or info["address"],
        "telephone": shop.get("phone_natl") or shop.get("phone"),
        "access": near and near.removesuffix("駅") + "駅"
                  + (f" {round(station['distance'])}m" if station.get("distance") else ""),
        "cuisine": cuisine,
        "area_genre": " / ".join(p for p in (address.get("city"), cuisine) if p) or None,
        "description": _translated(shop.get("content_body_translations"), _tc_locale(locale), "ja", "en"),
        "remarks": _tag_words(shop.get("tags")),
        "hero_photo_url": pictures[0] if pictures else None,
        "hero_photo_urls": pictures,
        "courses": courses,
        "course_count": len(courses),
        "menu_status": "unavailable",
        "menu_scope": "courses_only",
    })
    return info


WALK_M = 1200  # the public search has a radius of 5 km, which mixes districts


class TableCheckCatalog:
    """Read-only TableCheck adapter implementing VenueCatalog.

    Two authenticated backends are supported:

    * ``api_key`` — a partner/bearer key against the configurable API base
      (``_env_api_base``), used by :meth:`search`, :meth:`detail` and
      :meth:`availability_slots`.
    * ``session`` — a :class:`~tabetai.providers.accounts.tablecheck_session.TableCheckSession`
      (a signed-in diner web session with auto-refresh). It powers :meth:`detail`
      against the real ``GET /v2/shops/{slug}`` endpoint. TableCheck's search and
      per-day availability come from a separate public search service, so those
      stay unsupported in session-only mode (use ``detail`` or the official URL).
    """

    accepts_preferences = True
    search_matches_names = True  # its lists print 人形町今半 as Ningyocho Imahan

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 25.0,
        request_fn=None,
        session=None,
        web_fetch_fn=None,
        grid_fn=None,
        use_public_web: bool | None = None,
        search_key: str | None = None,
    ):
        self.area_searched = None  # set by a public search
        self._seatings, self._seatings_lock = {}, threading.Lock()
        self._session = session
        self._api_key = (api_key if api_key is not None else _env_api_key()) or None
        self._base_url = _validate_api_base(base_url if base_url is not None else _env_api_base())
        self._timeout = timeout
        self._request = request_fn or _default_request
        self._web_fetch = web_fetch_fn or _default_web_fetch
        self._grid = grid_fn if grid_fn is not None else (None if web_fetch_fn is not None else _default_availability_grid)
        self._use_public_web = (session is None) if use_public_web is None else bool(use_public_web)
        self._search_key = search_key or os.environ.get("TABETAI_TABLECHECK_SEARCH_KEY") or PUBLIC_SEARCH_KEY

    @property
    def supports_direct_lookup(self) -> bool:
        return bool(self._api_key or self._session or self._use_public_web)

    @property
    def supports_search(self) -> bool:
        """Directory search via partner API key or public search-v4 service."""
        return bool(self._api_key or self._use_public_web)

    @staticmethod
    def linked_url(url: str) -> str | None:
        """Maps can link directly to /<slug>/reserve without the shops prefix."""
        slug = shop_slug(url)
        if not slug and is_tablecheck_url(url):
            match = re.fullmatch(r"/([^/]+)/reserve/?", urllib.parse.urlsplit(url).path)
            slug = match[1] if match else None
        return canonical_shop_url(slug)

    @staticmethod
    def restaurant_id(url: str) -> str | None:
        return shop_slug(url)

    @staticmethod
    def booking_link(
        url: str,
        locale: str = "tw",
        *,
        date: str | None = None,
        time: str | None = None,
        people: int | None = None,
    ) -> str | None:
        return booking_url(url, locale, date=date, time=time, people=people)

    def _get(self, path: str, params: dict | None = None, *, locale: str = "tw") -> dict:
        if not self._api_key:
            raise UnsupportedLookupError(
                "TableCheck direct lookup requires authorized API credentials (TABETAI_TABLECHECK_API_KEY)."
            )
        clean_params = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        query_str = urllib.parse.urlencode(clean_params)
        url = f"{self._base_url}{path}" + (f"?{query_str}" if query_str else "")
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
            "Accept-Language": _tc_locale(locale),
        }
        return self._request(url, headers, self._timeout)

    def venue_candidates(self, target, query):
        from tabetai.domain.venue import related_names

        geo = target.get("geo")
        if (
            self._api_key
            or not self._use_public_web
            or not (isinstance(geo, dict) and all(geo.get(k) is not None for k in ("lat", "lng")))
        ):
            return self.search(query)
        rows = self._public_search(replace(query, keyword=None, limit=50), centre=geo)
        return [row for row in rows if related_names(target, row)][: query.limit]

    def _public_search(self, query: SearchQuery, *, centre=None) -> list[dict]:
        checked_at = _utc_now_iso()
        if centre:
            lat, lng = centre["lat"], centre["lng"]
        else:
            (lat, lng), self.area_searched = _resolve_coords(query.area)
        kw = (query.keyword or "").strip().lower()
        params = {
            "queryProfile": "venue-search",
            "scope": "radius",
            "lat": lat,
            "lng": lng,
            "radius_km": 10 if kw else 5,
            "party_size": int(query.people or 2),
            "cuisine": {**_CUISINES, **_NEAREST}.get(cuisine_id(query.genre), cuisine_id(query.genre)) or "any",
            "sort": "distance",
            "hits": 50 if kw else max(20, min(int(query.limit or 10) * 4, 50)),
            "offset": max(0, int(query.start_page or 1) - 1) * int(query.limit or 10),
        }
        url = f"{PUBLIC_SEARCH_BASE}?{urllib.parse.urlencode(params)}"
        payload = self._request(
            url,
            {
                "x-api-key": self._search_key,
                "Origin": WEB_BASE,
                "Referer": f"{WEB_BASE}/",
                "Accept": "application/json",
            },
            self._timeout,
        )
        children = ((payload or {}).get("root") or {}).get("children") or []
        rows: list[dict] = []
        kw = (query.keyword or "").strip().lower()
        for child in children:
            fields = child.get("fields") if isinstance(child, dict) else None
            if not isinstance(fields, dict) or not fields.get("slug"):
                continue
            row = _normalize_search_v4_hit(fields, locale=query.locale, checked_at=checked_at)
            if kw:
                hay = " ".join([
                    str(row.get("name") or ""),
                    str(row.get("id") or ""),
                    str(row.get("area_genre") or ""),
                    " ".join(map(str, fields.get("cuisines") or [])),
                    json.dumps(fields.get("names") or {}, ensure_ascii=False),
                ]).lower()
                if kw not in hay:
                    continue
            rows.append(row)
        if query.max_lunch_budget is not None:
            rows = [
                r for r in rows
                if r.get("budget_lunch_low") is None or r["budget_lunch_low"] <= query.max_lunch_budget
            ]
        rows = filter_budget_range(rows, budget_min=query.budget_min, budget_max=query.budget_max, meal=query.meal)
        if query.sort == "low_price":
            rows = sort_by_low_price(rows)
        rows = rows[: query.limit]
        if query.vacancy_date:
            people = int(query.people or 2)
            for row in rows[:5]:
                row["available_times"], _ = optional(
                    lambda: self.availability_slots(row, query.vacancy_date, people, query.locale), [])
        return rows

    def listing(self, query: SearchQuery) -> list[dict]:
        """One request for a combined search: places in the asked area, under their original names."""
        rows = self.search(replace(query, vacancy_date=None, vacancy_time=None, limit=50))
        if (area_path(query.area) or "").count("/") == 2:  # a station or district, not a whole city
            centre = dict(zip(("lat", "lng"), _resolve_coords(query.area)[0]))
            rows = [r for r in rows if (away := distance_m(r.get("geo"), centre)) is not None and away <= WALK_M]
        return [{**r, "name": r.get("name_ja") or r["name"]} for r in rows][:query.limit]

    def search(self, query: SearchQuery) -> list[dict]:
        if self._session is not None and not self._api_key and not self._use_public_web:
            raise UnsupportedLookupError(
                "TableCheck search uses the public search service, not the diner web session; "
                "use detail with an official shop URL, or configure a partner API key."
            )
        if not self._api_key and self._use_public_web:
            return self._public_search(query)
        checked_at = _utc_now_iso()
        if query.vacancy_date:
            params = {
                "start_date": query.vacancy_date,
                "start_time": query.vacancy_time,
                "num_people": query.people or 2,
                "area": query.area,
                "query": query.keyword,
                "cuisine": query.genre,
                "page": query.start_page,
                "per_page": query.limit,
                "locale": _tc_locale(query.locale),
            }
            payload = self._get("/availability", params, locale=query.locale)
        else:
            params = {
                "area": query.area,
                "query": query.keyword,
                "cuisine": query.genre,
                "page": query.start_page,
                "per_page": query.limit,
                "locale": _tc_locale(query.locale),
            }
            payload = self._get("/shops", params, locale=query.locale)

        raw_shops = payload.get("shops") or payload.get("results") or payload.get("data") or []
        rows = [
            _normalize_shop(
                shop,
                locale=query.locale,
                checked_at=checked_at,
                date=query.vacancy_date,
                time=query.vacancy_time,
                people=query.people,
            )
            for shop in raw_shops
            if isinstance(shop, dict)
        ]
        if query.max_lunch_budget is not None:
            rows = [
                r for r in rows
                if r.get("budget_lunch_low") is None or r["budget_lunch_low"] <= query.max_lunch_budget
            ]
        return rows[: query.limit]

    def detail(self, url: str, locale: str = "tw") -> dict:
        slug = shop_slug(url)
        if not slug:
            raise ValueError("detail needs an official TableCheck shop URL")
        if self._session is not None:
            checked_at = _utc_now_iso()
            payload = self._session.shop(slug, locale=locale)
            shops = payload.get("shops") if isinstance(payload, dict) else None
            shop = shops[0] if isinstance(shops, list) and shops else (
                payload.get("shop") if isinstance(payload, dict) and isinstance(payload.get("shop"), dict)
                else (payload if isinstance(payload, dict) else None))
            if not isinstance(shop, dict) or not (shop.get("slug") or shop.get("name")):
                raise ValueError("TableCheck shop details were not found")
            return _normalize_detail_v2({"slug": slug, **shop}, slug=slug, locale=locale, checked_at=checked_at)
        if not self._api_key:
            if self._use_public_web:
                info = parse_shop_page(self._web_fetch(shop_page_url(slug, locale), timeout=self._timeout), slug, locale)
                if info:
                    return info
                page = self._web_fetch(booking_url(slug, locale), timeout=self._timeout)
                return parse_reserve_detail(page, slug, locale=locale)
            raise UnsupportedLookupError(
                "TableCheck direct lookup requires authorized API credentials (TABETAI_TABLECHECK_API_KEY).",
                booking_url=booking_url(slug, locale),
                slug=slug,
            )
        checked_at = _utc_now_iso()
        payload = self._get(
            f"/shops/{urllib.parse.quote(slug, safe='')}",
            {"locale": _tc_locale(locale)},
            locale=locale,
        )
        shop = payload.get("shop") if isinstance(payload.get("shop"), dict) else payload
        if not isinstance(shop, dict) or not (shop.get("slug") or shop.get("name")):
            raise ValueError("TableCheck shop details were not found")
        shop = {"slug": slug, **shop}
        return _normalize_detail(shop, locale=locale, checked_at=checked_at)

    def identity(self, row: dict, locale: str = "tw") -> dict:
        """The list has no phone. The shop page does, which can prove a similar name."""
        return self.detail(row["url"], locale)

    def courses(self, venue: dict, locale: str = "tw") -> list[dict]:
        slug = venue.get("id") or shop_slug(venue.get("url") or "")
        if not slug or not self._use_public_web:
            return []
        return self.detail(canonical_shop_url(slug, locale), locale)["courses"]

    def menus(self, venue: dict, locale: str = "tw", info: dict | None = None) -> dict:
        items = (info or {}).get("courses") if info is not None and "courses" in info else self.courses(venue, locale)
        return {"courses": items or [], "menu_status": "unavailable", "menu_scope": "courses_only"}

    @staticmethod
    def discovery_filters(query: SearchQuery) -> dict:
        return {"area": query.area, "keyword": query.keyword, "genre": query.genre}

    @staticmethod
    def http_stats() -> dict:
        return {}

    def enrich_for_ranking(self, venue: dict, locale: str) -> dict:
        return self.detail(venue["url"], locale)

    def enrich_shortlist(
        self,
        venue: dict,
        locale: str,
        *,
        on_photos=None,
        detail: dict | None = None,
        defer_courses: bool = False,
    ) -> dict:
        info = self.detail(venue["url"], locale) if detail is None else dict(detail)
        if on_photos:
            on_photos(info.get("hero_photo_urls") or [])
        return info

    def _fetch_grid_slots(
        self,
        slug: str,
        day: str,
        people: int | None,
        *,
        time: str | None = None,
        menu_item_id: str | None = None,
        service_category_ids: list[str] | None = None,
    ) -> list[str] | None:
        if not self._grid or not slug or not day:
            return None
        probes = [time] if (time and re.fullmatch(r"\d{2}:\d{2}", time)) else ["12:00", "19:00"]
        orders = (
            [{"menu_item_id": menu_item_id, "qty": int(people or 2), "is_group_order": True}]
            if menu_item_id else []
        )
        found: set[str] = set()
        any_ok = False
        for probe in probes:
            body: dict = {
                "shop_id": slug,
                "start_at": f"{day}T{probe}:00+09:00",
                "pax_adult": int(people or 2),
                "pax_senior": 0,
                "pax_child": 0,
                "pax_baby": 0,
                "orders": orders,
            }
            if service_category_ids:
                body["service_category_ids"] = service_category_ids
            try:
                payload = self._grid(body, timeout=self._timeout)
            except (OSError, ValueError, RuntimeError) as error:
                if refusal(error)[0]:
                    raise
                continue
            parsed = _parse_availability_grid(payload, day)
            if parsed is not None:
                any_ok = True
                found.update(parsed)
        return sorted(found) if any_ok else None

    def seat_state(self, venue: dict, day: str, people, locale: str, time: str | None = None) -> str | None:
        """`open`, why there is no seat, or None when unclear."""
        slug = venue.get("id") or shop_slug(venue.get("url") or "")
        # A shop with several kinds of seating answers "none" to a question that does not name them.
        times_on = self._times_on(slug, people, time=time, service_category_ids=self._seating_ids(slug, day, people, locale))
        today = today_in_japan()
        with days_reader(day, today) as each:
            return seat_at(day, time, times_on, today=today, each=each)

    def _seating_ids(self, slug, day, people, locale):
        """The shop's kinds of seating. They are the same for every day and party, so its page is read once."""
        with self._seatings_lock:
            shop = self._seatings.setdefault(slug, {"reading": threading.Lock()})
        with shop["reading"]:
            if "ids" not in shop:
                url = booking_url(slug, locale, date=day, people=people or 2)
                shop["ids"] = _parse_service_category_ids(self._web_fetch(url, timeout=self._timeout))
            return shop["ids"]

    def _times_on(self, slug, people, **asked):
        """Reads the times of a day. A day that was not read is an error, never an empty one."""
        def read(day):
            times = self._fetch_grid_slots(slug, day, people, **asked)
            if times is None:
                raise OSError("TableCheck did not answer")
            return times
        return read

    def availability_slots(self, venue: dict, day: str, people: int | None, locale: str = "tw", *, time: str | None = None) -> list[str]:
        slug = venue.get("id") or shop_slug(venue.get("url") or "")
        if not slug:
            raise ValueError("availability_slots needs a TableCheck shop slug or URL")
        if not self._api_key and self._use_public_web:
            url = booking_url(slug, locale, date=day, people=people or 2)
            grid_slots = self._fetch_grid_slots(
                slug, day, people or 2, time=time,
                service_category_ids=self._seating_ids(slug, day, people, locale),
            )
            if grid_slots:
                return grid_slots
            raise UnsupportedLookupError("This TableCheck page does not list its times; check them on booking_url.",
                                         booking_url=url, slug=slug, reason="times_not_shown")
        if self._session is not None and not self._api_key:
            raise UnsupportedLookupError(
                "TableCheck per-day availability is not available via the diner web session here; "
                "confirm live slots on the official booking page."
            )
        payload = self._get(
            f"/shops/{urllib.parse.quote(slug, safe='')}/availability",
            {
                "start_date": day,
                "num_people": people or 2,
                "locale": _tc_locale(locale),
            },
            locale=locale,
        )
        raw_slots = payload.get("slots") or payload.get("available_times") or []
        if not raw_slots and isinstance(payload.get("shop"), dict):
            raw_slots = payload["shop"].get("slots") or []
        return _extract_times(raw_slots)

    def seat_reads(self, venue, days, sizes, time=None):
        """One read for each day and size. A day without a time near the hour is asked for lunch and dinner too."""
        slug = venue.get("id") or shop_slug(venue.get("url") or "")
        kinds = self._seating_ids(slug, days[0], sizes[0], "en")

        def read(day, size):
            times = self._times_on(slug, size, time=time, service_category_ids=kinds)(day)
            if time and not times:
                times = self._times_on(slug, size, service_category_ids=kinds)(day)
            return {(day, size): dict.fromkeys(times)}
        cells = [(days[0], size) for size in sizes] + [(day, size) for size in sizes[:6] for day in days[1:7]]
        return [partial(read, *cell) for cell in cells[:36]]

    def enrich(
        self,
        venue: dict,
        locale: str,
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict:
        info = self.detail(venue["url"], locale)
        if not include_gallery:
            info["hero_photo_urls"] = info.get("hero_photo_urls", [])[:1]
        return info

    def gallery(self, venue: dict, locale: str, *, categories=(1, 3, 4)) -> dict:
        slug = venue.get("id") or shop_slug(venue.get("url") or "")
        info = None
        if self._use_public_web and not self._api_key and self._session is None and slug:
            page = self._web_fetch(shop_page_url(slug, locale), timeout=self._timeout)
            info = parse_shop_page(page, slug, locale, photos=40)
        info = info or self.detail(venue["url"], locale)
        return {"url": info["url"], "photos": info.get("hero_photo_urls") or []}


def create_catalog(**kwargs) -> VenueCatalog:
    return TableCheckCatalog(**kwargs)


def search(args, *, catalog: TableCheckCatalog | None = None) -> dict:
    """CLI-compatible search entrypoint returning structured unsupported status when unconfigured."""
    cat = catalog or TableCheckCatalog()
    query = SearchQuery.from_args(args)
    if not cat.supports_search:
        session_note = (
            " A diner web session (TABETAI_TABLECHECK_WEB_TOKEN / _EMAIL+_PASSWORD) powers `detail` "
            "on an official shop URL, but not directory search."
            if getattr(cat, "_session", None) else ""
        )
        return {
            "provider": "tablecheck",
            "status": "unsupported",
            "availability_status": "unsupported",
            "reason": "credentials_missing",
            "results": [],
            "note": "TableCheck directory search requires an authorized partner API key "
                    "(TABETAI_TABLECHECK_API_KEY). Offer an official TableCheck shop URL when known." + session_note,
        }
    try:
        rows = cat.search(query)
    except UnsupportedLookupError as error:
        if error.payload["reason"] != "no_area":
            raise
        return {**error.payload, "results": [], "note": str(error)}
    return {
        **({"area_searched": cat.area_searched} if cat.area_searched else {}),
        "provider": "tablecheck",
        "status": "ok",
        "availability_status": "checked" if query.vacancy_date else "not_checked",
        "preliminary": True,
        "kept": len(rows),
        "results": rows,
        "note": "TableCheck availability uses a near-real-time cache; reconfirm slots, fees, "
                "and cancellation terms on the official booking page.",
    }


def detail(args, *, catalog: TableCheckCatalog | None = None) -> dict:
    """CLI-compatible detail entrypoint preserving official handoff even without credentials."""
    cat = catalog or TableCheckCatalog()
    url = getattr(args, "url", None)
    locale = getattr(args, "locale", "tw")
    slug = shop_slug(url)
    if not slug:
        raise ValueError("detail needs an official TableCheck shop URL")
    if not cat.supports_direct_lookup:
        return {
            "provider": "tablecheck",
            "status": "unsupported",
            "availability_status": "unsupported",
            "reason": "credentials_missing",
            "id": slug,
            "provider_id": f"tablecheck:{slug}",
            "url": canonical_shop_url(slug, locale),
            "booking_url": booking_url(slug, locale),
            "name": None,
            "rating": None,
            "reviews": None,
            "online_booking": True,
            "note": "Direct TableCheck lookup is unsupported without authorized API credentials; "
                    "use booking_url for the official reservation page.",
        }
    return cat.detail(url, locale)


def booking_check(args, *, catalog: TableCheckCatalog | None = None) -> dict:
    """Pre-check TableCheck guest booking slots, menu items, and card requirements (never submits)."""
    cat = catalog or TableCheckCatalog()
    url = getattr(args, "url", None)
    slug = getattr(args, "id", None) or shop_slug(url)
    if not slug:
        raise ValueError("booking-check needs --url or --id for TableCheck")
    locale = getattr(args, "locale", "tw")
    people = getattr(args, "people", 2) or 2
    wanted = getattr(args, "time", None)
    plan_id = getattr(args, "plan_id", None)
    reserve_url = booking_url(slug, locale, date=args.date, people=people, menu_item_id=plan_id)
    page = cat._web_fetch(reserve_url, timeout=cat._timeout)
    # The older booking page lists every time the shop takes bookings, free or not. Only the grid knows the seats.
    asked = {"time": wanted, "menu_item_id": plan_id, "service_category_ids": _parse_service_category_ids(page)}
    grid_slots = cat._fetch_grid_slots(slug, args.date, people, **asked)
    times, reason = grid_slots or [], None
    if grid_slots == []:
        # An empty answer alone may be a full day, a closed one or one not on sale. The days around tell.
        times_on = cat._times_on(slug, people, **asked)
        today = today_in_japan()
        with days_reader(args.date, today) as each:
            reason, _ = optional(lambda: unlisted_reason(args.date, lambda near: bool(times_on(near)), today=today, each=each), None)
    shown = bool(times) or reason == "sold_out"
    not_open = reason == "not_open_yet"
    raw_menus = parse_reserve_menus(page, slug=slug, locale=locale)
    menus = eligible_plans(raw_menus, args.date, wanted, people, market=destination_for(args))
    slots = [
        {
            "time": t,
            "form_url": booking_url(
                slug, locale, date=args.date, time=t, people=people, menu_item_id=plan_id
            ),
        }
        for t in times
    ]
    matched = next((s for s in slots if s["time"] == wanted), None) if wanted else None
    requires_card = any(m.get("requires_card") for m in menus)
    terms_said = parse_shop_terms(page, locale)
    feedback = large_party_feedback(people, slots)
    return {
        "provider": "tablecheck",
        "id": slug,
        "date": args.date,
        "time": wanted,
        "people": people,
        "plan_id": plan_id,
        "slots": slots,
        "slot_available": bool(matched) if wanted and shown else None,
        **({"availability_status": "not_open_yet" if not_open else "unavailable"} if not_open or reason == "sold_out" else {}),
        **({"reason": reason} if reason == "no_seats_around" else {}),
        "times_status": "shown" if shown else "times_not_shown",
        **({"times_source": "availability_v5_grid"} if times else {}),
        **({"large_party": feedback} if feedback else {}),
        "form_url": (matched or {}).get("form_url")
        or booking_url(slug, locale, date=args.date, time=wanted, people=people, menu_item_id=plan_id),
        "guest_booking": True,
        "account_required": False,
        "form": {
            "plans": menus,
            "raw_plan_count": len(raw_menus),
            "requires_card": requires_card,
            **terms_said,  # a plan's own `rule` comes before these
            "login_required": False,
            "guest_booking_supported": True,
            "guest_fields": ["first_name", "last_name", "email", "phone"],
            "manage_booking": {
                "change_supported": True,
                "cancel_supported": True,
                "entry": "confirmation_email_link",
                "login_required": False,
                "note": "Use the reservation link in the TableCheck confirmation email to view, change, or cancel.",
            },
        },
        "note": "Pre-check only: nothing was booked. TableCheck supports guest booking at form_url (card may be required for certain courses).",
    }
