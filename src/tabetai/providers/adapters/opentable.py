"""Read-only OpenTable (opentable.jp) provider via BrowserSession GraphQL persisted queries.

Booking stays on Muse's built-in OpenTable connector or the official web page; this module
never submits, modifies, or cancels reservations.
"""

import json
import re
import urllib.parse

from tabetai.domain.values import utc_now_iso as _utc_now_iso
from tabetai.ports.catalog import SearchQuery, VenueCatalog
from tabetai.providers.transport import browser_http
from tabetai.providers.transport.cooldown import optional

WEB_BASE = "https://www.opentable.jp"
GQL_URL = f"{WEB_BASE}/dapi/fe/gql"
ALLOWED_WEB_HOSTS = {"www.opentable.jp", "opentable.jp", "www.opentable.com", "opentable.com"}
ORIGIN_URL = f"{WEB_BASE}/tokyo-restaurants"

# Persisted query hashes observed from live Chrome DevTools Network on opentable.jp (2026-12-25).
HASH_AUTOCOMPLETE = "fe1d118abd4c227750693027c2414d43014c2493f64f49bcef5a65274ce9c3c3"
HASH_LOCATION_PICKER = "0874f3998d8c3bf2a59575a27850342d1326e071cfd1366957bd1caecb2a2fd8"
HASH_RESTAURANTS_AVAILABILITY = "9d41be178447f0688ceebc509e9e1d8b68c48c02e37a6a5fe313a8231975a4a0"

_AREA_CENTERS = {
    "tokyo": (35.6719, 139.7650),
    "ginza": (35.6719, 139.7650),
    "shinjuku": (35.6909, 139.7003),
    "shibuya": (35.6580, 139.7016),
    "roppongi": (35.6628, 139.7314),
    "osaka": (34.6937, 135.5023),
    "kyoto": (35.0116, 135.7681),
    "fukuoka": (33.5902, 130.4017),
    "nagoya": (35.1709, 136.8815),
    "sapporo": (43.0618, 141.3545),
    "yokohama": (35.4437, 139.6380),
}
_PRIVILEGED_ACCESS = [
    "UberOneDiningProgram",
    "VisaDiningProgram",
    "VisaEventsProgram",
    "ChaseDiningProgram",
    "VIP",
]
_SLUG_RE = re.compile(r"/(?:[a-z]{2}(?:-[A-Z]{2})?/)?r/([\w-]+)")
_PROFILE_RE = re.compile(r"/restaurant/profile/(\d+)")
_RID_RE = re.compile(r"^\d{3,10}$")


def restaurant_id(value: str | None) -> str | None:
    """Extract an OpenTable restaurant id or slug from a URL or bare id."""
    if not value:
        return None
    raw = str(value).strip()
    if _RID_RE.match(raw):
        return raw
    if raw.startswith(("http://", "https://")):
        parts = urllib.parse.urlsplit(raw)
        if parts.scheme != "https" or parts.hostname not in ALLOWED_WEB_HOSTS or parts.username is not None:
            return None
        match = _SLUG_RE.search(parts.path) or _PROFILE_RE.search(parts.path)
        if match:
            return match.group(1)
        qs = urllib.parse.parse_qs(parts.query)
        rid = (qs.get("rid") or [None])[0]
        return rid if rid and _RID_RE.match(rid) else None
    return raw if re.match(r"^[\w-]{3,80}$", raw) else None


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS OpenTable restaurant URL."""
    rid = restaurant_id(value)
    if not rid:
        return None
    if _RID_RE.match(rid):
        return f"{WEB_BASE}/restaurant/profile/{rid}"
    return f"{WEB_BASE}/r/{rid}"


def _area_center(area: str | None) -> tuple[float, float]:
    if not area:
        return _AREA_CENTERS["tokyo"]
    low = area.strip().lower()
    for key, coords in _AREA_CENTERS.items():
        if key in low:
            return coords
    for ja, key in (
        ("東京", "tokyo"), ("銀座", "ginza"), ("新宿", "shinjuku"), ("渋谷", "shibuya"),
        ("六本木", "roppongi"), ("大阪", "osaka"), ("京都", "kyoto"), ("福岡", "fukuoka"),
        ("博多", "fukuoka"), ("名古屋", "nagoya"), ("札幌", "sapporo"), ("横浜", "yokohama"),
    ):
        if ja in area:
            return _AREA_CENTERS[key]
    return _AREA_CENTERS["tokyo"]


def _gql_query(operation: str, sha256_hash: str, variables: dict, *, cacheable: bool = True) -> dict:
    """Execute a persisted GraphQL query inside the shared Chrome BrowserSession."""
    url = f"{GQL_URL}?optype=query&opname={urllib.parse.quote(operation)}"
    body = json.dumps({
        "operationName": operation,
        "variables": variables,
        "extensions": {"persistedQuery": {"version": 1, "sha256Hash": sha256_hash}},
    })
    headers = {"content-type": "application/json", "accept": "application/json"}
    raw = browser_http.get_session().fetch_text(
        ORIGIN_URL,
        url,
        method="POST",
        headers=headers,
        body=body,
        cacheable=cacheable,
    )
    return json.loads(raw)


def _parse_autocomplete_restaurants(payload: dict) -> list[dict]:
    """Normalize OpenTable `Autocomplete` results into Tabetai venue dicts."""
    items = (((payload or {}).get("data") or {}).get("autocomplete") or {}).get("autocompleteResults") or []
    rows: list[dict] = []
    for item in items:
        if not isinstance(item, dict) or item.get("type") != "Restaurant":
            continue
        rid = str(item.get("id") or "").strip()
        if not rid:
            continue
        url = booking_link(rid)
        rows.append({
            "provider": "opentable",
            "id": rid,
            "provider_id": f"opentable:{rid}",
            "name": item.get("name"),
            "url": url,
            "booking_url": url,
            "area": item.get("neighborhoodName") or item.get("macroName") or item.get("metroName"),
            "country": item.get("country"),
            "metro_id": item.get("metroId"),
            "latitude": item.get("latitude"),
            "longitude": item.get("longitude"),
        })
    return rows


def _parse_availability_slots(payload: dict, rid: str) -> list[dict]:
    """Extract available time slots for one restaurant from `RestaurantsAvailability`."""
    data = (payload or {}).get("data") or {}
    restaurants = data.get("availability") or data.get("restaurants") or []
    if isinstance(restaurants, dict):
        restaurants = [restaurants]
    slots: list[dict] = []
    for row in restaurants:
        if not isinstance(row, dict):
            continue
        row_id = str(row.get("restaurantId") or row.get("rid") or "")
        if row_id and row_id != str(rid):
            continue
        for day in row.get("availabilityDays") or []:
            for slot in (day.get("slots") if isinstance(day, dict) else []) or []:
                if not isinstance(slot, dict):
                    continue
                if slot.get("isAvailable") is False:
                    continue
                dt = slot.get("dateTime") or slot.get("time")
                if dt:
                    slots.append({"time": str(dt).partition("T")[2][:5] or str(dt), "type": slot.get("type"), "points": slot.get("points")})
    return slots


def _availability_variables(restaurant_ids: list[int], date: str, time: str, people: int) -> dict:
    return {
        "onlyPop": False,
        "forwardDays": 0,
        "requireTimes": False,
        "requireTypes": [],
        "privilegedAccess": list(_PRIVILEGED_ACCESS),
        "includeGuestTagAccessRules": False,
        "includeAvailableSpaces": False,
        "includeMetaSearchListingSlots": False,
        "includeSlotTypes": False,
        "restaurantIds": restaurant_ids,
        "date": date,
        "time": time,
        "partySize": int(people),
        "databaseRegion": "AP",
    }


class OpenTableCatalog(VenueCatalog):
    """Read-only OpenTable catalog implementing Tabetai's VenueCatalog contract."""

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    def search(self, query: SearchQuery) -> list[dict]:
        lat, lng = _area_center(query.area)
        term = (query.keyword or query.area or "").strip()
        payload = _gql_query(
            "Autocomplete",
            HASH_AUTOCOMPLETE,
            {"term": term, "latitude": lat, "longitude": lng, "useNewVersion": True},
        )
        rows = _parse_autocomplete_restaurants(payload)
        if query.limit:
            rows = rows[: query.limit]
        return rows

    def detail(self, url: str, locale: str = "tw") -> dict:
        rid = restaurant_id(url)
        if not rid:
            raise ValueError(f"Unsupported OpenTable URL: {url}")
        target = booking_link(rid, locale)
        return {
            "provider": "opentable",
            "id": rid,
            "provider_id": f"opentable:{rid}",
            "name": None,
            "url": target,
            "booking_url": target,
            "form_url": target,
        }

    def enrich(
        self,
        venue: dict,
        locale: str = "tw",
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict:
        return {**self.detail(venue.get("url") or venue.get("booking_url") or "", locale), **venue}

    def gallery(self, venue: dict, locale: str = "tw", *, categories=(1, 3, 4)) -> dict:
        target = booking_link(venue.get("url") or venue.get("booking_url") or "", locale)
        return {"provider": "opentable", "url": target, "photos": [], "count": 0}

    def availability_slots(self, url: str, date: str, people: int = 2, locale: str = "tw", time: str = "18:00") -> list[dict]:
        rid = restaurant_id(url)
        if not rid or not _RID_RE.match(rid):
            return []
        vars_ = _availability_variables([int(rid)], date, time, people)
        payload, ok = optional(
            lambda: _gql_query("RestaurantsAvailability", HASH_RESTAURANTS_AVAILABILITY, vars_, cacheable=False),
            None,
        )
        if not ok or not isinstance(payload, dict):
            return []
        return _parse_availability_slots(payload, rid)


def create_catalog() -> OpenTableCatalog:
    return OpenTableCatalog()


def booking_check(args) -> dict:
    """Pre-check OpenTable availability via BrowserSession GraphQL; booking uses Muse connector or web."""
    locale = getattr(args, "locale", "tw")
    rid = restaurant_id(getattr(args, "url", None))
    if not rid:
        raise ValueError("A valid OpenTable restaurant URL or id is required.")
    target = booking_link(rid, locale)
    date = getattr(args, "date", None)
    time_ = getattr(args, "time", None) or "18:00"
    people = getattr(args, "people", 2) or 2
    slots = create_catalog().availability_slots(target, date, people, locale=locale, time=time_) if date else []
    return {
        "provider": "opentable",
        "id": rid,
        "provider_id": f"opentable:{rid}",
        "date": date,
        "time": getattr(args, "time", None),
        "people": people,
        "booking_url": target,
        "form_url": target,
        "slots": slots,
        "status": "ok" if slots else "unsupported",
        "availability_status": "checked" if slots else "connector_recommended",
        "checked_at": _utc_now_iso(),
        "note": (
            "Read-only check via OpenTable GraphQL. For booking/cancellation, use Muse's built-in "
            "OpenTable connector or open booking_url."
        ),
    }
