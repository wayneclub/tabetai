"""Read public Naver Place restaurant facts over plain HTTP GraphQL.

Signed-out pages are enough: POST ``https://api.place.naver.com/graphql`` with
``Content-Type: application/json`` answers restaurant search, detail, visitor
reviews and photos. No login cookie is required. ``Accept-Language`` translates
shop names, categories, addresses and menus. Visitor review bodies stay in the
language they were written in.
"""

from __future__ import annotations

import gzip
import json
import re
import threading
import time
import urllib.request
from typing import Any, Callable
from urllib.parse import quote, urlsplit

from tabetai.providers.clients.korean_query import cuisine_query, place_query, search_text
from tabetai.providers.clients.listing import count as parse_count, photo, place_id, rating as parse_rating
from tabetai.providers.transport.disk_cache import DiskCache
from tabetai.providers.transport.reading import reader, reject_html, send

WEB_BASE = "https://m.place.naver.com"
GQL_URL = "https://api.place.naver.com/graphql"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024
_HOSTS = frozenset({
    "m.place.naver.com",
    "pcmap.place.naver.com",
    "place.naver.com",
    "nmap.place.naver.com",
})
_MAP_HOSTS = frozenset({"map.naver.com", "m.map.naver.com"})
_PHOTO_HOSTS = frozenset({
    "ldb-phinf.pstatic.net",
    "pup-review-phinf.pstatic.net",
    "naverbooking-phinf.pstatic.net",
    "blogfiles.pstatic.net",
})
_ID_RE = re.compile(r"^\d{6,}$")
_PATH_ID_RE = re.compile(r"/(?:restaurant|place|entry/place)/(\d{6,})(?:/|$)", re.I)
_LIST_TTL_S = 3600.0
_REVIEWS_TTL_S = 12 * 3600.0
_DETAIL_TTL_S = 900.0  # it says whether the place is open now
_answers = DiskCache("naver-gql")

_GATHER_S = 0.03  # the shortlist's page reads start within 0.03 s of each other
_GATHER_MOST = 15  # operations in one POST; five places with reviews and gallery
_GATHER_LOCK = threading.Lock()
_GATHERING: dict[str, _Gathering] = {}

_ACCEPT_LANGUAGE = {
    "tw": "zh-TW,zh;q=0.9",
    "cn": "zh-CN,zh;q=0.9",
    "en": "en-US,en;q=0.9",
    "kr": "ko-KR,ko;q=0.9",
    "th": "th-TH,th;q=0.9",
    "ja": "ja-JP,ja;q=0.9",
    "jp": "ja-JP,ja;q=0.9",
}

_SORTS = {
    "reviews": "reviewCount",
    "review_count": "reviewCount",
    "popular": "reviewCount",
    "distance": "distance",
}

LIST_QUERY = """query getRestaurants($input: PlaceListInput) {
  restaurants: placeList(input: $input) {
    businesses {
      total
      items {
        id name category visitorReviewScore visitorReviewCount blogCafeReviewCount
        imageUrl imageUrls x y roadAddress address phone virtualPhone microReview
        naverBookingBusinessId listBadges { key text }
        visitorReviews { id review reviewId }
      }
    }
  }
}"""

DETAIL_QUERY = """query getDetail($id: String!, $deviceType: String) {
  business: placeDetail(input: { id: $id, isNx: false, deviceType: $deviceType }) {
    base { id name category roadAddress address phone virtualPhone coordinate { x y } }
    visitorReviewStats { review { avgRating totalCount } }
    images { totalImages images { origin } }
    placeMenus { items { name price { displayText } description images { url } } }
    description
    newBusinessHours {
      name businessStatusDescription { status description }
      businessHours { day description businessHours { start end } breakHours { start end } }
    }
  }
}"""

BOOKING_QUERY = """query getDetail($id: String!, $deviceType: String) {
  business: placeDetail(input: { id: $id, isNx: false, deviceType: $deviceType }) { base { id } naverBooking { bookingBusinessId } }
}"""

NAME_QUERY = """query getDetail($id: String!, $deviceType: String) {
  business: placeDetail(input: { id: $id, isNx: false, deviceType: $deviceType }) { base { id name roadAddress address } }
}"""

REVIEWS_QUERY = """query getVisitorReviews($input: VisitorReviewsInput) {
  visitorReviews(input: $input) {
    total
    items {
      id reviewId rating body language translatedText created visited nickname cursor
      author { nickname }
      media { type thumbnail }
    }
  }
}"""

PHOTOS_QUERY = """query getVisitorReviewPhotosInVisitorReviewTab($input: VisitorReviewPhotosInput) {
  visitorReviewPhotos(input: $input) { viewId originalUrl photoType }
}"""


def is_naver_host(host: str | None) -> bool:
    return bool(host) and host.lower() in _HOSTS


def restaurant_id(value: str | None) -> str | None:
    """Return the numeric Naver Place id from a URL, path, or bare id."""
    return place_id(value, bare=_ID_RE.fullmatch, path=_PATH_ID_RE.search,
                    owns=lambda host: host in _HOSTS or host in _MAP_HOSTS)


def restaurant_url(restaurant: str | None) -> str | None:
    """Return the canonical HTTPS Naver Place restaurant URL."""
    ident = restaurant_id(restaurant)
    return f"{WEB_BASE}/restaurant/{ident}/home" if ident else None


def accept_language(locale: str | None) -> str:
    return _ACCEPT_LANGUAGE.get((locale or "tw").strip().lower(), "zh-TW,zh;q=0.9")


def sort_key(sort: str | None) -> str | None:
    return _SORTS.get((sort or "").strip().lower())


def card_photo(url: str) -> str:
    """Naver's own smaller copy. An original is often too large for a card."""
    if not (urlsplit(url).hostname or "").endswith("-phinf.pstatic.net"):
        return url
    return "https://search.pstatic.net/common/?type=w560_sharpen&src=" + quote(url, safe="")


def photo_url(url: Any) -> str | None:
    return photo(url, _PHOTO_HOSTS.__contains__)


def _cache_ttl(operations: list[str]) -> float:
    """A batch is kept as long as its shortest-lived part."""
    return min({"getRestaurants": _LIST_TTL_S, "getDetail": _DETAIL_TTL_S}.get(name, _REVIEWS_TTL_S) for name in operations)


_default_open = reader("naver", _MAX_BODY)


def _decode(raw: bytes, *, url: str = "", record_refusal: bool = False) -> Any:
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
        if len(raw) > _MAX_BODY:
            raise ValueError(f"Naver Place response exceeded {_MAX_BODY} bytes")
    reject_html(raw, url or GQL_URL, "Naver Place", provider="naver", record_refusal=record_refusal)
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("Naver Place GraphQL returned an unreadable payload") from error


def _block_data(block: Any, operation: str) -> dict[str, Any]:
    if not isinstance(block, dict):
        raise ValueError("Naver Place GraphQL returned an unexpected payload")
    if block.get("errors"):
        raise ValueError(f"Naver Place GraphQL rejected {operation}")
    data = block.get("data")
    if not isinstance(data, dict):
        raise ValueError(f"Naver Place GraphQL returned no data for {operation}")
    return data


def _post(
    payload: list[dict[str, Any]],
    *,
    locale: str,
    timeout: float,
    opener: Callable | None,
) -> Any:
    request = urllib.request.Request(
        GQL_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Accept": "*/*",
            "Accept-Language": accept_language(locale),
            "Content-Type": "application/json",
            "Origin": WEB_BASE,
            "Referer": f"{WEB_BASE}/",
            "User-Agent": _USER_AGENT,
        },
        method="POST",
    )
    return _decode(send(request, timeout, opener or _default_open, "Naver Place", _MAX_BODY),
                   url=request.full_url, record_refusal=opener is None)


class _Gathering:
    """Reads that start together and leave in one POST."""

    def __init__(self) -> None:
        self.payload: list[dict[str, Any]] = []
        self.answered = threading.Event()
        self.blocks: list[Any] | None = None  # None: the shared answer was unusable
        self.error: OSError | None = None


def _post_together(payload: list[dict[str, Any]], *, locale: str, timeout: float) -> Any:
    """Join the reads of other threads that start within a moment, so that five places cost one request."""
    with _GATHER_LOCK:
        shared = _GATHERING.get(locale)
        leads = shared is None or len(shared.payload) + len(payload) > _GATHER_MOST
        if leads:
            shared = _GATHERING[locale] = _Gathering()
        first = len(shared.payload)
        shared.payload.extend(payload)
    if leads:
        time.sleep(_GATHER_S)
        with _GATHER_LOCK:
            if _GATHERING.get(locale) is shared:
                del _GATHERING[locale]
        try:
            answer = _post(shared.payload, locale=locale, timeout=timeout, opener=None)
            if isinstance(answer, list) and len(answer) == len(shared.payload):
                shared.blocks = answer
        except OSError as error:
            shared.error = error
        except ValueError:
            pass
        finally:
            shared.answered.set()
    else:
        shared.answered.wait()
    if shared.error is not None:
        raise shared.error
    if shared.blocks is None:
        if len(shared.payload) == len(payload):
            raise ValueError("Naver Place GraphQL returned an unexpected payload")
        return _post(payload, locale=locale, timeout=timeout, opener=None)  # one bad place spoils a shared answer
    return shared.blocks[first:first + len(payload)]


def gql(
    operation: str,
    query: str,
    variables: dict[str, Any],
    *,
    locale: str = "tw",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """POST one Naver Place GraphQL operation and return its ``data`` object."""
    return gql_many([(operation, query, variables)], locale=locale, timeout=timeout, opener=opener)[0]


def gql_many(
    operations: list[tuple[str, str, dict[str, Any]]],
    *,
    locale: str = "tw",
    timeout: float = 20.0,
    opener: Callable | None = None,
    together: bool = False,
) -> list[dict[str, Any]]:
    """POST one or more GraphQL operations. A cached answer skips the network.

    `together` lets reads of other threads share the POST. Each caller still gets and keeps its own answer.
    """
    if not operations:
        return []
    payload = [{"operationName": name, "variables": variables, "query": query} for name, query, variables in operations]
    names = [name for name, _, _ in operations]
    key = json.dumps({"locale": locale, "payload": payload}, ensure_ascii=False, sort_keys=True)
    if opener is None:
        cached = _answers.read_json(key)
        if isinstance(cached, list) and len(cached) == len(operations) and all(isinstance(row, dict) for row in cached):
            return cached
    if together and opener is None:
        parsed = _post_together(payload, locale=locale, timeout=timeout)
    else:
        parsed = _post(payload, locale=locale, timeout=timeout, opener=opener)
    blocks = parsed if isinstance(parsed, list) else [parsed]
    if len(blocks) != len(operations):
        raise ValueError("Naver Place GraphQL returned an unexpected payload")
    data = [_block_data(block, name) for block, name in zip(blocks, names)]
    if opener is None:
        _answers.write_json(key, data, _cache_ttl(names))
    return data


def list_restaurants(
    query: str,
    *,
    start: int = 1,
    display: int = 20,
    locale: str = "tw",
    sort: str | None = None,
    opening: bool = False,
    opener: Callable | None = None,
) -> dict[str, Any]:
    data = gql(
        "getRestaurants",
        LIST_QUERY,
        {"input": _list_input(query, start, display, sort, opening)},
        locale=locale,
        opener=opener,
    )
    return _list_block(data)


def _list_input(
    query: str, start: int, display: int, sort: str | None, opening: bool
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "query": query,
        "start": max(1, int(start)),
        "display": max(1, int(display)),
        "deviceType": "mobile",
    }
    if sort:
        payload["sortingOrder"] = sort
    if opening:
        payload["filterOpening"] = "true"
    return payload


def _list_block(data: dict[str, Any]) -> dict[str, Any]:
    businesses = ((data.get("restaurants") or {}).get("businesses") or {})
    items = businesses.get("items") if isinstance(businesses.get("items"), list) else []
    return {
        "total": businesses.get("total") if isinstance(businesses.get("total"), int) else len(items),
        "items": [row for row in items if isinstance(row, dict)],
    }


def list_restaurant_pages(
    query: str,
    *,
    starts: list[int],
    display: int = 20,
    locale: str = "tw",
    sort: str | None = None,
    opening: bool = False,
    opener: Callable | None = None,
) -> list[dict[str, Any]]:
    """Read several search pages in one GraphQL POST. A rejected batch falls back to one page each."""
    starts = [max(1, int(start)) for start in starts] or [1]
    operations = [
        ("getRestaurants", LIST_QUERY, {"input": _list_input(query, start, display, sort, opening)})
        for start in starts
    ]
    try:
        blocks = gql_many(operations, locale=locale, opener=opener)
    except ValueError:
        if len(starts) == 1:
            raise
        return [
            list_restaurants(
                query, start=start, display=display, locale=locale, sort=sort, opening=opening, opener=opener
            )
            for start in starts
        ]
    return [_list_block(block) for block in blocks]


def restaurant(ident: str, *, locale: str = "tw", opener: Callable | None = None) -> dict[str, Any]:
    data = gql(
        "getDetail",
        DETAIL_QUERY,
        {"id": ident, "deviceType": "mobile"},
        locale=locale,
        opener=opener,
    )
    business = data.get("business")
    if not isinstance(business, dict):
        raise ValueError("Naver Place detail payload is missing")
    return business


def local_identity(ident: str, *, opener: Callable | None = None) -> dict:
    """The name on the door. A page read in another language gives a translation, which nobody else lists."""
    data = gql_many([("getDetail", NAME_QUERY, {"id": ident, "deviceType": "mobile"})], locale="kr", opener=opener, together=True)[0]
    return (data.get("business") or {}).get("base") or {}


def booking_business(ident: str, *, opener: Callable | None = None) -> str | None:
    """The number of a place on Naver Booking, or None when it takes no bookings there."""
    data = gql("getDetail", BOOKING_QUERY, {"id": ident, "deviceType": "mobile"}, locale="kr", opener=opener)
    if not isinstance(data.get("business"), dict):
        raise ValueError("Naver Place detail payload is missing")
    found = str((data["business"].get("naverBooking") or {}).get("bookingBusinessId") or "")
    return found if found.isdigit() else None


def restaurants(idents: list[str], *, locale: str = "tw", opener: Callable | None = None) -> dict[str, dict[str, Any]]:
    """Read several place pages in one POST, by id. A page that cannot be read is left out."""
    try:
        blocks = gql_many([("getDetail", DETAIL_QUERY, {"id": ident, "deviceType": "mobile"}) for ident in idents],
                          locale=locale, opener=opener)
    except ValueError:
        if len(idents) < 2:
            return {}
        # One bad page spoils the whole answer. A refusal is an OSError and does not come here.
        half = len(idents) // 2
        return {**restaurants(idents[:half], locale=locale, opener=opener),
                **restaurants(idents[half:], locale=locale, opener=opener)}
    return {ident: data["business"] for ident, data in zip(idents, blocks) if isinstance(data.get("business"), dict)}


def _review_payload(ident: str, size: int, after: str | None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "businessId": ident,
        "businessType": "restaurant",
        "item": "0",
        "size": max(1, int(size)),
        "includeContent": True,
    }
    if after:
        payload["after"] = after
    return payload


def _review_block(data: dict[str, Any]) -> dict[str, Any]:
    block = data.get("visitorReviews") if isinstance(data.get("visitorReviews"), dict) else {}
    items = block.get("items") if isinstance(block.get("items"), list) else []
    return {
        "total": block.get("total") if isinstance(block.get("total"), int) else len(items),
        "items": [row for row in items if isinstance(row, dict)],
    }


def place_page(
    ident: str,
    *,
    size: int = 10,
    locale: str = "tw",
    opener: Callable | None = None,
    gallery: bool = False,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Read detail, visitor reviews, and optionally the gallery in one GraphQL POST."""
    operations = [
        ("getDetail", DETAIL_QUERY, {"id": ident, "deviceType": "mobile"}),
        ("getVisitorReviews", REVIEWS_QUERY, {"input": _review_payload(ident, size, None)}),
    ]
    if gallery:
        operations.append((
            "getVisitorReviewPhotosInVisitorReviewTab",
            PHOTOS_QUERY,
            {"input": {"businessId": ident, "businessType": "restaurant", "type": "FLAT"}},
        ))
    try:
        blocks = gql_many(operations, locale=locale, opener=opener, together=True)
    except ValueError:
        business = restaurant(ident, locale=locale, opener=opener)
        review_block = reviews(ident, size=size, locale=locale, opener=opener)
        photos_block = photos(ident, locale=locale, opener=opener) if gallery else []
        return business, review_block, photos_block
    business = blocks[0].get("business")
    if not isinstance(business, dict):
        raise ValueError("Naver Place detail payload is missing")
    gallery_rows = []
    if gallery:
        rows = blocks[2].get("visitorReviewPhotos")
        gallery_rows = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    return business, _review_block(blocks[1]), gallery_rows


def reviews(
    ident: str,
    *,
    size: int = 10,
    after: str | None = None,
    locale: str = "tw",
    opener: Callable | None = None,
) -> dict[str, Any]:
    data = gql(
        "getVisitorReviews",
        REVIEWS_QUERY,
        {"input": _review_payload(ident, size, after)},
        locale=locale,
        opener=opener,
    )
    return _review_block(data)


def photos(ident: str, *, locale: str = "tw", opener: Callable | None = None) -> list[dict[str, Any]]:
    data = gql(
        "getVisitorReviewPhotosInVisitorReviewTab",
        PHOTOS_QUERY,
        {"input": {"businessId": ident, "businessType": "restaurant", "type": "FLAT"}},
        locale=locale,
        opener=opener,
    )
    rows = data.get("visitorReviewPhotos")
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
