"""Read-only Ikyu (restaurant.ikyu.com) provider: search, detail, courses/plans, and availability."""
import html as htmlmod
import json
import re
import urllib.parse
from contextlib import nullcontext
from dataclasses import replace
from datetime import date, timedelta

from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.domain.cuisines import CUISINES, cuisine_id, japanese_word
from tabetai.domain.food_hours import closing_day
from tabetai.domain.seat_sale import days_reader, may_not_be_on_sale, seat_at, today_in_japan, unlisted_reason
from tabetai.domain.values import clean_html as _clean
from tabetai.domain.values import join_address, large_party_feedback
from tabetai.domain.values import utc_now_iso as _utc_now_iso
from tabetai.ports.catalog import SearchQuery, VenueCatalog
from tabetai.providers.geography.places import city_point, locate
from tabetai.providers.geography.tabelog_areas import area_path
from tabetai.providers.transport import browser_http
from tabetai.providers.transport.cooldown import optional
from tabetai.providers.transport.errors import status_error

BASE = "https://restaurant.ikyu.com"
ALLOWED_HOSTS = {"restaurant.ikyu.com"}
GRAPHQL_URL = f"{BASE}/api/v2/graphql"
_ID_RE = re.compile(r"^/(\d{4,})(?:/|$)")

_GQL_SEARCH_PLANS = (
    "\n    query ReservableItemsSearchPlans($restaurantId: RestaurantId!, $searchInput: SearchInput!) {\n"
    "  restaurant(restaurantId: $restaurantId) {\n"
    "    restaurantId\n"
    "    name\n"
    "    ...RestaurantWebdenAnnotation\n"
    "    ...PlanRestaurantAllowDiscountOnReservation\n"
    "    searchPlans(input: $searchInput) {\n"
    "      seatOnlyPlans {\n"
    "        ...RestaurantSearchSeatOnlyPlan\n"
    "      }\n"
    "      courses {\n"
    "        ...RestaurantSearchCourse\n"
    "      }\n"
    "    }\n"
    "  }\n"
    "}\n"
    "    fragment CancelPolicyPolicies on CancelPolicyStructured {\n"
    "  policies {\n"
    "    __typename\n"
    "    appliesToVisitorDecrement\n"
    "    charge {\n"
    "      __typename\n"
    "      ... on CancelPolicyChargeRate {\n"
    "        rate\n"
    "      }\n"
    "      ... on CancelPolicyChargeFee {\n"
    "        fee\n"
    "      }\n"
    "    }\n"
    "    ... on CancelPolicyItemDaysBefore {\n"
    "      days\n"
    "      time\n"
    "    }\n"
    "  }\n"
    "}\n"
    "fragment PlanCancelPolicy on Plan {\n"
    "  cancelPolicy: cancelPolicy3 {\n"
    "    __typename\n"
    "    ... on CancelPolicyStructured {\n"
    "      cancelPolicyId\n"
    "      version\n"
    "      note\n"
    "      ...CancelPolicyPolicies\n"
    "    }\n"
    "    ... on CancelPolicyText {\n"
    "      text\n"
    "    }\n"
    "  }\n"
    "}\n"
    "fragment ReservableSeat on Seat {\n"
    "  seatId\n"
    "  seatTypeLabel\n"
    "  seatTypeDescription\n"
    "  description\n"
    "  smokingAllowed\n"
    "  attributes\n"
    "  charge {\n"
    "    __typename\n"
    "    ... on SeatChargePerTable {\n"
    "      price\n"
    "    }\n"
    "    ... on SeatChargePerPerson {\n"
    "      price\n"
    "    }\n"
    "  }\n"
    "  childUse\n"
    "  mealPeriod\n"
    "  image {\n"
    "    url\n"
    "    name\n"
    "  }\n"
    "  displayOrder\n"
    "  capacityRange {\n"
    "    lower\n"
    "    upper\n"
    "  }\n"
    "  connecting\n"
    "  ...SeatForSort\n"
    "}\n"
    "fragment SharePlanFragment on Plan {\n"
    "  planId\n"
    "  additionalContents\n"
    "  restrictions\n"
    "  course {\n"
    "    name\n"
    "  }\n"
    "  restaurant {\n"
    "    restaurantId\n"
    "    name\n"
    "  }\n"
    "}\n"
    "fragment RestaurantWebdenAnnotation on Restaurant {\n"
    "  webdenStartTime\n"
    "}\n"
    "fragment CourseSelectionInfo on Course {\n"
    "  courseId\n"
    "  name\n"
    "  type {\n"
    "    __typename\n"
    "  }\n"
    "  menuText\n"
    "  restaurant {\n"
    "    name\n"
    "  }\n"
    "  images {\n"
    "    url\n"
    "    name\n"
    "  }\n"
    "}\n"
    "fragment RestaurantSearchCourse on SearchedCourse {\n"
    "  course {\n"
    "    ...CourseSelectionInfo\n"
    "  }\n"
    "  plans {\n"
    "    seats {\n"
    "      ...ReservableSeat\n"
    "    }\n"
    "    plan {\n"
    "      ...PlanSelectionInfo\n"
    "      ...PlanAttributes\n"
    "    }\n"
    "    quote {\n"
    "      ...PlanQuote\n"
    "    }\n"
    "  }\n"
    "}\n"
    "fragment PlanQuote on PriceQuote {\n"
    "  amount\n"
    "  baseAmount\n"
    "  varied\n"
    "  discountRatePercent\n"
    "  lastMinutePromotionLabel\n"
    "  pointRatePercent\n"
    "  fixedPoints\n"
    "  hasPointUp\n"
    "}\n"
    "fragment RestaurantSearchSeatOnlyPlan on SearchedPlan {\n"
    "  plan {\n"
    "    ...PlanSelectionInfo\n"
    "    ...PlanAttributes\n"
    "  }\n"
    "  quote {\n"
    "    fixedPoints\n"
    "    hasPointUp\n"
    "  }\n"
    "  seats {\n"
    "    ...ReservableSeat\n"
    "  }\n"
    "}\n"
    "fragment PlanAttributes on Plan {\n"
    "  attributes\n"
    "  mealPeriod\n"
    "  freeFlow3hours: isInSpecial(specialId: \"100426\")\n"
    "  christmas: isInSpecial(specialId: \"101793\")\n"
    "  tags(tagIds: [\"3533\"]) {\n"
    "    tagId\n"
    "    name\n"
    "    type\n"
    "  }\n"
    "}\n"
    "fragment PlanRestaurantAllowDiscountOnReservation on Restaurant {\n"
    "  pointAvailable\n"
    "}\n"
    "fragment PlanSelectionInfo on Plan {\n"
    "  planId\n"
    "  additionalContents\n"
    "  restrictions\n"
    "  description\n"
    "  mealPeriod\n"
    "  timesale {\n"
    "    reservablePeriod {\n"
    "      from\n"
    "      to\n"
    "    }\n"
    "    visibleLabel\n"
    "  }\n"
    "  price\n"
    "  childMenus {\n"
    "    ...PlanDetailChildMenuItem\n"
    "  }\n"
    "  optionMenus {\n"
    "    ...PlanDetailOptionItem\n"
    "  }\n"
    "  course {\n"
    "    name\n"
    "  }\n"
    "  listPrice\n"
    "  ...PlanListPriceItem\n"
    "  isRequestReservation\n"
    "  reservationType {\n"
    "    __typename\n"
    "    ... on PlanReservationTypeRequest {\n"
    "      expiresAfterMinutes\n"
    "    }\n"
    "  }\n"
    "  isCancelGuard\n"
    "  memberLimitType\n"
    "  ...PlanCancelPolicy\n"
    "  notes\n"
    "  attributes\n"
    "  ...SharePlanFragment\n"
    "  isSeatOnly\n"
    "  capacityRange {\n"
    "    upper\n"
    "    lower\n"
    "  }\n"
    "}\n"
    "fragment PlanListPriceItem on Plan {\n"
    "  listPrice\n"
    "  listPriceIsReference\n"
    "  listPriceComponents {\n"
    "    food\n"
    "    drink\n"
    "    cake\n"
    "    bouquet\n"
    "    present\n"
    "    charge\n"
    "    others\n"
    "  }\n"
    "}\n"
    "fragment PlanDetailChildMenuItem on ChildMenu {\n"
    "  childMenuId\n"
    "  name\n"
    "  price\n"
    "  closeDays\n"
    "  visitingPeriodFrom\n"
    "  visitingPeriodTo\n"
    "  image {\n"
    "    url\n"
    "    name\n"
    "    category\n"
    "  }\n"
    "  description\n"
    "  __typename\n"
    "}\n"
    "fragment PlanDetailOptionItem on OptionMenu {\n"
    "  optionMenuId\n"
    "  name\n"
    "  price\n"
    "  closeDays\n"
    "  visitingPeriodFrom\n"
    "  visitingPeriodTo\n"
    "  description\n"
    "  image {\n"
    "    url\n"
    "    name\n"
    "  }\n"
    "  __typename\n"
    "}\n"
    "fragment SeatForSort on Seat {\n"
    "  seatTypeLabel\n"
    "  charge {\n"
    "    __typename\n"
    "  }\n"
    "  image {\n"
    "    url\n"
    "  }\n"
    "  attributes\n"
    "  seatTypeDescription\n"
    "  description\n"
    "  displayOrder\n"
    "}"
)

_GQL_GET_TIMES = (
    "\n    query GetTimes($restaurantId: RestaurantId!, $input: ReservableTimesInput!) {\n"
    "  restaurant(restaurantId: $restaurantId) {\n"
    "    reservableTimes(input: $input)\n"
    "  }\n"
    "}\n    "
)

_GQL_GET_CALENDAR = """
query GetCalendar($restaurantId: RestaurantId!, $input: ReservableCalendarInput!) {
  restaurant(restaurantId: $restaurantId) {
    reservableCalendar(input: $input) {
      mealPeriod
      dates {
        calendarDate {
          date
          holiday
          dayOfWeek
        }
        reservable
        hasClosedInventory
        reservableVisitorsCount
      }
    }
  }
}
""".strip()


class UnsupportedLookupError(ValueError):
    """Retained for backward compatibility when direct lookup is explicitly disabled."""

    def __init__(self, message: str, *, booking_url: str | None = None, venue_id: str | None = None):
        super().__init__(message)
        self.payload = {
            "provider": "ikyu",
            "status": "unsupported",
            "availability_status": "unsupported",
            "reason": "no_public_api",
            "id": venue_id,
            "provider_id": f"ikyu:{venue_id}" if venue_id else None,
            "booking_url": booking_url,
            "error": message,
        }


def fetch(url: str, locale: str = "tw") -> str:
    """Fetch a public Ikyu page via headless transport."""
    sess = browser_http.get_session(headless=True)
    vid = ikyu_id(url)
    with browser_http.ikyu_shop_page(vid) if vid else nullcontext():
        return sess.navigate_html(url, wait_ms=3500)


def fetch_graphql(query: str, variables: dict, *, restaurant_id: str | None = None) -> dict:
    """Execute a read-only GraphQL query against restaurant.ikyu.com/api/v2/graphql."""
    origin_url = canonical_url(restaurant_id) if restaurant_id else f"{BASE}/"
    sess = browser_http.get_session(headless=True)
    status, text = sess.fetch_text(
        origin_url,
        GRAPHQL_URL,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        body=json.dumps({"query": query, "variables": variables}),
    )
    if status >= 400:
        raise status_error(GRAPHQL_URL, status, "Ikyu GraphQL failed")
    return json.loads(text) if text.strip() else {}


def fetch_suggestions(query_text: str) -> dict:
    """Fetch Ikyu keyword suggestions JSON from /api/v2/t/suggestions."""
    sess = browser_http.get_session(headless=True)
    url = f"{BASE}/api/v2/t/suggestions?{urllib.parse.urlencode({'q': query_text})}"
    status, text = sess.fetch_text(f"{BASE}/search", url, headers={"Accept": "application/json"})
    if status >= 400:
        raise status_error(url, status, "Ikyu suggestions failed")
    return json.loads(text) if text.strip() else {}


def fetch_restaurants(input_data: dict, *, start: int = 0, end: int = 20) -> dict:
    """Fetch Ikyu filtered restaurant list JSON from /api/v2/restaurants."""
    sess = browser_http.get_session(headless=True)
    qs = urllib.parse.urlencode({
        "from": start,
        "to": end,
        "input": json.dumps(input_data, ensure_ascii=False),
    })
    url = f"{BASE}/api/v2/restaurants?{qs}"
    status, text = sess.fetch_text(f"{BASE}/search", url, headers={"Accept": "application/json"})
    if status >= 400:
        raise status_error(url, status, "Ikyu restaurants failed")
    return json.loads(text) if text.strip() else {}


def fetch_route_data(restaurant_id: str) -> str:
    """Fetch structured React Router route data (detail + reviews) instead of full HTML."""
    sess = browser_http.get_session(headless=True)
    route = urllib.parse.quote("routes/$restaurantId,routes/$restaurantId.reviews", safe=",")
    url = f"{BASE}/{restaurant_id}/reviews.data?_routes={route}"
    with browser_http.ikyu_shop_page(restaurant_id):
        status, text = sess.fetch_text(
            canonical_url(restaurant_id),
            url,
            headers={"Accept": "*/*"},
        )
    if status >= 400:
        raise status_error(url, status, "Ikyu route data failed")
    return text


def is_ikyu_url(url: str | None) -> bool:
    """Return True if the URL points to restaurant.ikyu.com over HTTPS."""
    if not url:
        return False
    parts = urllib.parse.urlsplit(url.strip())
    return (
        parts.scheme == "https"
        and (parts.hostname or "").lower() in ALLOWED_HOSTS
        and parts.port in (None, 443)
        and parts.username is None
        and parts.password is None
    )


def ikyu_id(url: str | None) -> str | None:
    """Extract the numeric restaurant ID from an official restaurant.ikyu.com URL."""
    if not is_ikyu_url(url):
        return None
    parts = urllib.parse.urlsplit(url.strip())
    m = _ID_RE.match(parts.path)
    return m.group(1) if m else None


def canonical_url(url_or_id: str | None) -> str | None:
    """Return the canonical official restaurant.ikyu.com URL."""
    if not url_or_id:
        return None
    raw = url_or_id.strip()
    vid = ikyu_id(raw) if "://" in raw else (raw if re.fullmatch(r"\d{4,}", raw) else None)
    if not vid:
        return None
    return f"{BASE}/{vid}/"


def booking_url(
    url_or_id: str | None,
    locale: str = "tw",
    *,
    date: str | None = None,
    time: str | None = None,
    people: int | None = None,
) -> str | None:
    """Build the official Ikyu restaurant/plan handoff URL."""
    base = canonical_url(url_or_id)
    if not base:
        return None
    params = {}
    if date:
        params["visit_date"] = date
    if time:
        params["visit_time"] = time
    if people is not None:
        params["num_guests"] = str(people)
    if not params:
        return base
    return f"{base}?{urllib.parse.urlencode(params)}"


def _format_address(addr) -> str | None:
    if isinstance(addr, str):
        return _clean(addr) or None
    if isinstance(addr, dict):
        return join_address(*map(addr.get, ("addressRegion", "addressLocality", "streetAddress")))
    return None


def _without_hotel_link(text):
    """A hotel restaurant's name and address end in a link to the hotel: ホテルの宿泊予約はこちら."""
    kept = re.sub(r"(?:の宿泊予約|内レストラン)はこちら$", "", text)
    if kept == text:
        return text
    words = kept.split(" ")
    for i in range(1, len(words)):  # the longest hotel name already said, not just its city
        before, hotel = " ".join(words[:i]), " ".join(words[i:])
        if len(hotel) >= 5 and hotel in before:
            return before
    return kept


def _extract_photos(data: dict, page: str, vid: str | None = None) -> list[str]:
    photos: list[str] = []
    seen_bases: set[str] = set()

    def _add(raw_url: object) -> None:
        if not isinstance(raw_url, str):
            return
        url = htmlmod.unescape(raw_url).strip()
        if not url.startswith("https://"):
            return
        base = url.split("?", 1)[0]
        if base in seen_bases:
            return
        seen_bases.add(base)
        photos.append(url)

    img = data.get("image")
    if isinstance(img, str):
        _add(img)
    elif isinstance(img, list):
        for item in img:
            _add(item.get("url") if isinstance(item, dict) else item)
    elif isinstance(img, dict):
        _add(img.get("url"))

    for m in re.findall(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', page, re.I):
        _add(m)

    if vid:
        pattern = rf'https://restaurant\.img-ikyu\.com/rsDatas/[^"\'\s<>]*?/r{re.escape(vid)}/[^"\'\s<>]*?\.(?:jpg|jpeg|webp|png)'
        for m in re.findall(pattern, page, re.I):
            _add(m)
    if not photos:
        for m in re.findall(r'https://restaurant\.img-ikyu\.com/rsDatas/[^"\'\s<>]+?\.(?:jpg|jpeg|webp|png)', page, re.I):
            _add(m)
    return photos[:8]


def parse_detail(page: str, url: str, locale: str = "tw") -> dict:
    """Parse public restaurant.ikyu.com HTML + JSON-LD Restaurant metadata."""
    vid = ikyu_id(url)
    canon = canonical_url(vid or url) or url
    info: dict = {
        "provider": "ikyu",
        "id": vid,
        "provider_id": f"ikyu:{vid}" if vid else None,
        "url": canon,
        "booking_url": booking_url(vid or canon, locale),
        "name": None,
        "cuisine": None,
        "price_range": None,
        "budget": None,
        "telephone": None,
        "address": None,
        "geo": None,
        "rating": None,
        "reviews": None,
        "hero_photo_url": None,
        "hero_photo_urls": [],
        "courses": [],
        "seat_only_plans": [],
        "online_booking": True,
        "checked_at": _utc_now_iso(),
        "_directory_only": True,
    }

    # Structured data may append a phonetic reading to the actual shop name.
    heading = re.search(r"""<h1\b[^>]*\bitemprop=["']name["'][^>]*>(.*?)</h1>""", page, re.I | re.S)
    if heading and (label := _clean(heading[1])):
        info["name_ja"] = label

    for m in re.finditer(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            data = json.loads(m.group(1))
        except Exception:
            continue
        if isinstance(data, list):
            data = next(
                (d for d in data if isinstance(d, dict) and d.get("@type") in ("Restaurant", "LocalBusiness")),
                None,
            )
        if not isinstance(data, dict) or data.get("@type") not in ("Restaurant", "LocalBusiness"):
            continue
        info["name"] = _clean(data.get("name")) or None
        cuisine = data.get("servesCuisine")
        if isinstance(cuisine, list):
            cuisine = " / ".join(str(c).strip() for c in cuisine if c)
        info["cuisine"] = _clean(cuisine) if isinstance(cuisine, str) else None
        info["price_range"] = _clean(data.get("priceRange")) or None
        info["budget"] = info["price_range"]
        info["telephone"] = _clean(data.get("telephone")) or None
        info["address"] = _format_address(data.get("address"))
        agg = data.get("aggregateRating") or {}
        if isinstance(agg, dict):
            if agg.get("ratingValue") is not None:
                try:
                    info["rating"] = float(agg["ratingValue"])
                except (TypeError, ValueError):
                    pass
            if agg.get("ratingCount") is not None:
                try:
                    info["reviews"] = int(str(agg["ratingCount"]).replace(",", ""))
                except (TypeError, ValueError):
                    pass
        geo = data.get("geo") or {}
        if isinstance(geo, dict) and geo.get("latitude") is not None and geo.get("longitude") is not None:
            info["geo"] = {"lat": geo["latitude"], "lng": geo["longitude"]}
        photos = _extract_photos(data, page, vid)
        info["hero_photo_urls"] = photos
        info["hero_photo_url"] = photos[0] if photos else None
        break

    if not info["hero_photo_urls"]:
        photos = _extract_photos({}, page, vid)
        info["hero_photo_urls"] = photos
        info["hero_photo_url"] = photos[0] if photos else None

    if info["rating"] is None or info["reviews"] is None:
        m_rate = re.search(r"([0-5]\.\d{1,2})\s*[-ー－]\s*[^(<]{1,20}\((\d[\d,]*)件\)", _clean(page))
        if m_rate:
            if info["rating"] is None:
                info["rating"] = float(m_rate.group(1))
            if info["reviews"] is None:
                info["reviews"] = int(m_rate.group(2).replace(",", ""))
        elif vid:
            m_link = re.search(rf'href=["\']/{re.escape(vid)}/reviews/?["\'][^>]*>(.*?)</a>', page, re.S | re.I)
            if m_link:
                text = _clean(m_link.group(1))
                rm = re.search(r"([0-5]\.\d{1,2})", text)
                cm = re.search(r"(\d[\d,]*)\s*件", text)
                if info["rating"] is None and rm:
                    info["rating"] = float(rm.group(1))
                if info["reviews"] is None and cm:
                    info["reviews"] = int(cm.group(1).replace(",", ""))

    sections: dict[str, str] = {}
    for sm in re.finditer(r"<h3[^>]*>([^<]+)</h3>\s*<div[^>]*>(.*?)</section>", page, re.S | re.I):
        k, v = _clean(sm.group(1)), _clean(sm.group(2))
        if k and v and k not in sections:
            sections[k] = v

    if not info["name"] and sections.get("名前"):
        info["name"] = _without_hotel_link(sections["名前"])
    if not info["address"] and sections.get("住所"):
        info["address"] = _without_hotel_link(sections["住所"])
    if not info["telephone"] and sections.get("電話番号"):
        pm = re.search(r"0\d{1,4}-\d{1,4}-\d{3,4}", sections["電話番号"])
        info["telephone"] = pm.group(0) if pm else sections["電話番号"]
    if not info["price_range"]:
        pr_m = re.search(r'itemProp=["\']priceRange["\'][^>]+content=["\']([^"\']+)["\']', page, re.I)
        if pr_m:
            info["price_range"] = _clean(pr_m.group(1)) or None
            info["budget"] = info["price_range"]
    if not info["cuisine"]:
        cu_m = re.search(r'itemProp=["\']servesCuisine["\'][^>]*>(.*?)</', page, re.S | re.I)
        if cu_m:
            info["cuisine"] = _clean(cu_m.group(1)) or None
    if not info["geo"]:
        lat_m = re.search(r'itemProp=["\']latitude["\'][^>]+content=["\']([^"\']+)["\']', page, re.I)
        lng_m = re.search(r'itemProp=["\']longitude["\'][^>]+content=["\']([^"\']+)["\']', page, re.I)
        if lat_m and lng_m:
            try:
                info["geo"] = {"lat": float(lat_m.group(1)), "lng": float(lng_m.group(1))}
            except ValueError:
                pass
    if sections.get("アクセス"):
        info["access"] = sections["アクセス"]
    if sections.get("営業時間"):
        info["hours"] = sections["営業時間"]
    if sections.get("定休日"):
        info["closed"] = sections["定休日"]
    if sections.get("お支払い"):
        info["payment_methods"] = sections["お支払い"]
    if sections.get("サービス料・チャージ"):
        info["service_charge_note"] = sections["サービス料・チャージ"]
    if sections.get("座席"):
        info["seats"] = sections["座席"]
        if "個室" in sections["座席"]:
            info["private_room"] = sections["座席"]
    if sections.get("喫煙可否"):
        info["non_smoking"] = sections["喫煙可否"]
    if sections.get("お子様の同伴"):
        info["children"] = sections["お子様の同伴"]
    if sections.get("ドレスコード・服装") and sections["ドレスコード・服装"] != "なし":
        info["dress_code"] = sections["ドレスコード・服装"]
    if sections.get("キャンセル料"):
        info["cancel_policy"] = sections["キャンセル料"]
    if sections.get("店舗注意事項"):
        info["house_rules"] = [sections["店舗注意事項"]]

    if not info["name"]:
        title_m = re.search(r"<title>(.*?)</title>", page, re.S | re.I)
        if title_m:
            title = _clean(title_m.group(1))
            title = re.sub(r"\s*[-|｜]\s*一休\.comレストラン.*$", "", title).strip()
            info["name"] = title or None

    return info


def _decode_turbo_stream(raw):
    """Decode React Router single-fetch turbo-stream JSON array into Python objects."""
    if not isinstance(raw, list) or not raw:
        return None
    memo: dict[int, object] = {}

    def dec(val):
        if isinstance(val, int):
            if val < 0:
                return None if val in (-5, -7) else val
            if val >= len(raw):
                return None
            if val in memo:
                return memo[val]
            item = raw[val]
            if isinstance(item, dict):
                out: dict = {}
                memo[val] = out
                for k, v in item.items():
                    key = dec(int(k[1:])) if len(k) > 1 and k[0] == "_" and k[1:].isdigit() else k
                    if isinstance(key, str):
                        out[key] = dec(v)
                return out
            if isinstance(item, list):
                out_list: list = []
                memo[val] = out_list
                for x in item:
                    out_list.append(dec(x))
                return out_list
            memo[val] = item
            return item
        return val

    return dec(0)


_GATE_WALK = re.compile(r"「?([^\s「」（()）]{0,10}口)」?(?:改札)?\s*(?:より|から)?\s*徒歩\s*約?\s*(\d+)\s*分")


def _station_access(line, station, note):
    """One way in, with the 線 and 駅 that the site adds itself: JR 名古屋駅（広小路口）徒歩4分."""
    station = re.sub(r"[（(][^）)]*[）)]$", "", station).removesuffix("駅") + "駅"
    if line and not re.search(r"(?:線|JR|ＪＲ|新幹線|鉄道|メトロ|バス)$", line):
        line += "線"
    if gate := _GATE_WALK.fullmatch(note):
        name = "" if gate[1] in ("口", "出口") else f"（{gate[1]}）"
        return f"{line} {station}{name}徒歩{int(gate[2])}分".strip()
    return " ".join(part for part in (line, station, note) if part)


def _format_accesses(accesses) -> str | None:
    """One line for each station. Driving directions stay only when no station is given."""
    if not isinstance(accesses, list):
        return None
    parts, stations = [], []
    for item in accesses:
        if not isinstance(item, dict):
            continue
        segs = [
            _clean(item.get("line")),
            _clean(item.get("station")),
            _clean(item.get("note")),
        ]
        if segs[1] and not re.search(r"[\s「」、。]", segs[1]):
            stations.append(_station_access(*segs))
        elif line := " ".join(s for s in segs if s):
            parts.append(line)
    return "\n".join(stations or parts) or None


def _parse_route_menu(menus, *, source_url=None) -> list[dict]:
    """Extract a-la-carte dishes from routes/$restaurantId menus.aLaCarte."""
    if not isinstance(menus, dict):
        return []
    alacarte = menus.get("aLaCarte")
    sections = alacarte.get("sections") if isinstance(alacarte, dict) else None
    if not isinstance(sections, list):
        return []
    items: list[dict] = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        category = _clean(section.get("title")) or None
        for entry in section.get("items") or []:
            if not isinstance(entry, dict) or not (name := _clean(entry.get("name"))):
                continue
            raw_price = entry.get("price")
            price = None
            # Only a single known amount populates the numeric JPY column.
            if type(raw_price) is int and raw_price >= 0:
                price = raw_price
            elif isinstance(raw_price, str):
                match = re.fullmatch(r"\s*(?:[¥￥]\s*)?([\d,]+)\s*(?:円)?\s*",raw_price)
                if match:
                    price = int(match[1].replace(",", ""))
            item = {"name": name, "price_jpy": price}
            if price is not None:
                item["currency"] = "JPY"
            if isinstance(raw_price, str) and raw_price.strip():
                item["price_text"] = raw_price.strip()
            elif price is not None:
                item["price_text"] = f"{price:,}円"
            if desc := _clean(entry.get("description")):
                item["desc"] = desc
            if category:
                item.update(category=category, section=category)
            if source_url:
                item["source_url"] = source_url
            # Identical repeated references are one row, but different sections
            # or notes must survive even if the names and amounts match.
            if item not in items:
                items.append(item)
    return items


def _parse_route_reviews(decoded: dict, *, limit: int = 20) -> list[dict]:
    """Extract recent structured reviews from routes/$restaurantId.reviews."""
    route = decoded.get("routes/$restaurantId.reviews")
    data = route.get("data") if isinstance(route, dict) else None
    queries = ((data.get("dehydratedState") or {}).get("queries") or []) if isinstance(data, dict) else []
    reviews: list[dict] = []
    for query in queries:
        if not isinstance(query, dict):
            continue
        qkey = query.get("queryKey")
        if not (isinstance(qkey, list) and qkey and qkey[0] == "reviews"):
            continue
        edges = (
            (((query.get("state") or {}).get("data") or {}).get("restaurant") or {})
            .get("reviews2", {})
            .get("edges")
            or []
        )
        for edge in edges:
            node = edge.get("node") if isinstance(edge, dict) else None
            if not isinstance(node, dict):
                continue
            excerpt = _clean(node.get("userComment"))
            if not excerpt:
                continue
            rating_obj = node.get("rating") if isinstance(node.get("rating"), dict) else {}
            rating_val = rating_obj.get("totalValue")
            try:
                score = float(rating_val) if rating_val is not None else None
            except (TypeError, ValueError):
                score = None
            item = {
                "rating": score,
                "excerpt": excerpt,
                "visit": _clean(node.get("userPostDate")) or None,
                "title": _clean(node.get("planName")) or None,
            }
            meal = str(node.get("mealPeriod") or "").lower()
            if meal in ("lunch", "dinner"):
                item["meal"] = meal
            if node.get("memberHash"):
                item["author"] = node["memberHash"]
            reviews.append(item)
            if len(reviews) >= limit:
                return reviews
    return reviews


def _charge_note(service, table) -> str | None:
    """The two charges, worded as the public page words them."""
    stated = (("サービス料", _clean(service)), ("チャージ", _clean(table)))
    return " ".join(f"{label}：{text}" for label, text in stated if text) or None


def parse_route_data(text: str, url: str, locale: str = "tw") -> dict | None:
    """Parse structured routes/$restaurantId turbo-stream data into the detail schema."""
    vid = ikyu_id(url)
    if not vid or not (text or "").strip():
        return None
    try:
        decoded = _decode_turbo_stream(json.loads(text))
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(decoded, dict):
        return None
    route = decoded.get("routes/$restaurantId")
    data = route.get("data") if isinstance(route, dict) else None
    rest = data.get("restaurant") if isinstance(data, dict) else None
    if not isinstance(rest, dict) or not _clean(rest.get("name")):
        return None

    canon = canonical_url(vid)
    name = _clean(rest.get("name"))
    genre_obj = rest.get("genre") if isinstance(rest.get("genre"), dict) else {}
    cuisine = _clean(genre_obj.get("displayName")) or None
    lunch_r = rest.get("lunchReferencePriceRange") if isinstance(rest.get("lunchReferencePriceRange"), dict) else None
    dinner_r = rest.get("dinnerReferencePriceRange") if isinstance(rest.get("dinnerReferencePriceRange"), dict) else None
    price_parts = [p for p in (_fmt_price_range(lunch_r), _fmt_price_range(dinner_r)) if p]
    price_range = " / ".join(price_parts) or None

    geo = None
    lat, lng = rest.get("latitude"), rest.get("longitude")
    if lat is not None and lng is not None:
        try:
            geo = {"lat": float(lat), "lng": float(lng)}
        except (TypeError, ValueError):
            geo = None

    rating_obj = rest.get("rating") if isinstance(rest.get("rating"), dict) else {}
    rating_val = rating_obj.get("totalValue")
    rating_cnt = rating_obj.get("totalCount")
    try:
        rating = float(rating_val) if rating_val is not None and rating_cnt else None
    except (TypeError, ValueError):
        rating = None
    try:
        reviews = int(rating_cnt) if rating_cnt else None
    except (TypeError, ValueError):
        reviews = None

    photos = []
    seen_photos = set()
    for img in rest.get("images") or []:
        u = img.get("url") if isinstance(img, dict) else None
        if isinstance(u, str) and u.startswith("https://") and u not in seen_photos:
            seen_photos.add(u)
            photos.append(u)

    info: dict = {
        "provider": "ikyu",
        "id": vid,
        "provider_id": f"ikyu:{vid}",
        "url": canon,
        "booking_url": booking_url(vid, locale),
        "name": name,
        "name_ja": name,
        "cuisine": cuisine,
        "price_range": price_range,
        "budget": price_range,
        "telephone": _clean(rest.get("phoneNumber")) or None,
        "address": re.sub(r"^(.{2,3}[都道府県])\1", r"\1", _clean(rest.get("fullAddress") or rest.get("address")) or "") or None,
        "geo": geo,
        "rating": rating,
        "reviews": reviews,
        "hero_photo_url": photos[0] if photos else None,
        "hero_photo_urls": photos,
        "courses": [],
        "seat_only_plans": [],
        "online_booking": True,
        "checked_at": _utc_now_iso(),
        "_directory_only": True,
    }
    if access := _format_accesses(rest.get("accesses")):
        info["access"] = access
    if hours := _clean(rest.get("openingHoursText")):
        info["hours"] = hours
    if closed := _clean(rest.get("regularHolidayText")):
        info["closed"] = closed

    payment_bits = [_clean(rest.get("paymentMethodText"))]
    card = rest.get("cardPaymentForDisplay")
    if isinstance(card, dict) and card.get("note"):
        payment_bits.append(_clean(card.get("note")))
    qr = rest.get("qrCodePaymentAvailability")
    if isinstance(qr, dict) and isinstance(qr.get("availableQrCodePayments"), list):
        qr_names = [_clean(x) for x in qr["availableQrCodePayments"] if _clean(x)]
        if qr_names:
            payment_bits.append(" / ".join(qr_names))
    if payment := " / ".join(b for b in payment_bits if b):
        info["payment_methods"] = payment

    if svc := _charge_note(rest.get("serviceFeeText"), rest.get("tableChargeText")):
        info["service_charge_note"] = svc

    if seats := _clean(rest.get("seatsText")):
        info["seats"] = seats
        if "個室" in seats:
            info["private_room"] = seats

    smoking = rest.get("smoking")
    if isinstance(smoking, dict):
        policy = _clean(smoking.get("policy"))
        note = _clean(smoking.get("note"))
        if policy or note:
            label = {"NOT_ALLOWED": "禁煙", "ALLOWED": "喫煙可"}.get(policy, policy)
            info["non_smoking"] = f"{label} ({note})" if label and note else (label or note)

    child = rest.get("childAvailability")
    if isinstance(child, dict):
        child_note = _clean(child.get("note"))
        age_limit = _clean(child.get("ageLimit"))
        if child_note:
            info["children"] = child_note
        elif age_limit == "NO_LIMIT":
            info["children"] = "年齢制限なし"
        elif age_limit:
            info["children"] = age_limit

    dress = _clean(rest.get("dressCodeText"))
    if dress and dress != "なし":
        info["dress_code"] = dress

    if cp := _format_cancel_policy(rest.get("cancelPolicy")):
        info["cancel_policy"] = cp

    if notes := _clean(rest.get("notes")):
        info["house_rules"] = [notes]

    if recent := _parse_route_reviews(decoded):
        records = [dict(author_id=r.get("author"), text=r.get("excerpt")) for r in recent]
        if audit := audit_reviews(records):
            info["review_integrity"] = {"ikyu": audit}
        info["reviews_recent"] = [{k: v for k, v in x.items() if k != "author"} for x in recent[:5]]
        info["reviews_read"] = recent  # the twenty newest, whole: the page brings them anyway

    if menu_items := _parse_route_menu(rest.get("menus"), source_url=canon):
        info.update(menu=menu_items, menu_status="loaded", menu_scope="listed_items", menu_url=canon)
    else:
        info.update(menu_status="unavailable", menu_scope="courses_only")

    return info


def _format_cancel_policy(cp) -> str | None:
    if not isinstance(cp, dict):
        return None
    if cp.get("text"):
        return _clean(cp["text"]) or None
    policies = cp.get("policies") or []
    parts: list[str] = []
    for p in policies:
        if not isinstance(p, dict):
            continue
        days = p.get("days")
        tm = p.get("time")
        ch = p.get("charge") or {}
        if ch.get("rate") is not None:
            charge_s = f"{ch['rate']}%"
        elif ch.get("fee") is not None:
            charge_s = f"{ch['fee']}円"
        else:
            continue
        when = f"{days}日前{tm or ''}".strip() if days is not None else (
            "連絡なし" if p.get("__typename") == "CancelPolicyItemNoShow" else "当日")
        parts.append(f"{when}: {charge_s}")
    if note := _clean(cp.get("note") or ""):  # it explains the fees and does not replace them
        parts.append(note)
    return " / ".join(parts) if parts else None


def parse_plans(payload: dict, restaurant_id: str) -> dict:
    """Normalize GraphQL ReservableItemsSearchPlans response into courses and seat_only_plans."""
    rest = ((payload or {}).get("data") or {}).get("restaurant") or {}
    sp = rest.get("searchPlans") or {}
    courses: list[dict] = []
    for item in sp.get("courses") or []:
        if not isinstance(item, dict):
            continue
        course = item.get("course") or {}
        plans = item.get("plans") or []
        first_plan = (plans[0].get("plan") or {}) if plans and isinstance(plans[0], dict) else (item.get("plan") or {})
        cid = str(course.get("courseId") or first_plan.get("planId") or "").strip() or None
        pid = str(first_plan.get("planId") or "").strip() or None
        ids = [str((p.get("plan") or {}).get("planId") or "") for p in plans if isinstance(p, dict)]
        amount = first_plan.get("price")
        if amount is None and isinstance(item.get("price"), dict):
            amount = item["price"].get("amount")
        price_str = f"{amount:,}円" if isinstance(amount, (int, float)) else None
        courses.append({
            "course_id": cid,
            "plan_id": pid,
            **({"plan_ids": ids} if len(ids) > 1 else {}),
            "name": _clean(course.get("name") or first_plan.get("name")) or None,
            "description": _clean(course.get("menuText") or first_plan.get("description")) or None,
            "meal_period": first_plan.get("mealPeriod"),
            "price": price_str,
            "price_num": amount,
            "price_jpy": amount,
            "meal": str(first_plan.get("mealPeriod") or "").lower() or None,
            "cancel_policy": _format_cancel_policy(first_plan.get("cancelPolicy")),
            "request_reservation": bool(first_plan.get("isRequestReservation")),
            "url": f"{BASE}/{restaurant_id}/plans/{pid}/" if pid and restaurant_id else canonical_url(restaurant_id),
        })
    seat_only: list[dict] = []
    for item in sp.get("seatOnlyPlans") or []:
        if not isinstance(item, dict):
            continue
        plan = item.get("plan") or {}
        pid = str(plan.get("planId") or "").strip() or None
        seat_only.append({
            "plan_id": pid,
            "seat_only": True,
            "name": _clean(plan.get("name")) or "席のみ予約",
            "description": _clean(plan.get("description")) or None,
            "meal_period": plan.get("mealPeriod"),
            "cancel_policy": _format_cancel_policy(plan.get("cancelPolicy")),
            "request_reservation": bool(plan.get("isRequestReservation")),
            "url": f"{BASE}/{restaurant_id}/plans/{pid}/" if pid and restaurant_id else canonical_url(restaurant_id),
        })
    return {"courses": courses, "seat_only_plans": seat_only}


def _listed_plans(plans, restaurant_id: str) -> dict | None:
    """The plans a list row holds: the same ones and prices as the plan query, without the dishes.

    One course is sold as several plans. Each meal keeps its lowest price."""
    if not isinstance(plans, list):
        return None
    courses, seat_only = {}, []
    for item in plans:
        plan = (item.get("plan") if isinstance(item, dict) else None) or {}
        pid, meal = str(plan.get("planId") or "").strip(), plan.get("mealPeriod")
        if not pid:
            continue
        name, amount = _clean((plan.get("course") or {}).get("name")), (item.get("quote") or {}).get("amount")
        shared = {
            "plan_id": pid,
            "meal_period": meal,
            "request_reservation": bool(plan.get("isRequestReservation")),
            "url": f"{BASE}/{restaurant_id}/plans/{pid}/",
        }
        if plan.get("isSeatOnly"):
            seat_only.append({**shared, "seat_only": True, "name": "席のみ予約"})
        elif name and isinstance(amount, (int, float)):
            course = {**shared, "name": name, "price": f"{amount:,}円", "price_num": amount, "price_jpy": amount,
                      "meal": str(meal or "").lower() or None}
            kept = courses.get((name, meal))
            ids = [*(kept or {}).get("ids", ()), pid]
            best = course if not kept or amount < kept["course"]["price_jpy"] else kept["course"]
            courses[name, meal] = {"course": best, "ids": ids}
    return {
        "courses": [{**c["course"], **({"plan_ids": c["ids"]} if len(c["ids"]) > 1 else {})} for c in courses.values()],
        "seat_only_plans": seat_only,
    }


def parse_search(page: str, *, limit: int = 10, locale: str = "tw") -> list[dict]:
    """Parse restaurant cards from rendered restaurant.ikyu.com/search HTML."""
    checked_at = _utc_now_iso()
    rows: list[dict] = []
    seen: set[str] = set()

    # Anchor on /<id>/reviews links which reliably carry rating + review count inside each card
    for m in re.finditer(
        r'href=["\']/(\d{4,})/reviews["\'][^>]*>(.*?)</a>',
        page,
        re.S | re.I,
    ):
        vid = m.group(1)
        if vid in seen:
            continue
        seen.add(vid)
        ctx_start = max(0, m.start() - 12000)
        ctx_end = min(len(page), m.end() + 1500)
        block = page[ctx_start:ctx_end]

        rating = None
        reviews = None
        rev_text = _clean(m.group(2))
        rm = re.search(r"(\d\.\d+)", rev_text)
        if rm:
            rating = float(rm.group(1))
        cm = re.search(r"[（(]\s*(\d[\d,]*)\s*件\s*[）)]", rev_text)
        if cm:
            reviews = int(cm.group(1).replace(",", ""))

        name = None
        nm_meta = re.search(r'<meta[^>]+itemprop=["\']name["\'][^>]+content=["\']([^"\']+)["\']', block, re.I)
        if nm_meta:
            name = _clean(nm_meta.group(1))
        if not name:
            for nm in re.finditer(
                rf'<a[^>]+href=["\']/{vid}/?(?:\?[^"\']*)?["\'][^>]*>(.*?)</a>',
                page,
                re.S | re.I,
            ):
                cand = _clean(nm.group(1))
                if cand and "口コミ" not in cand and "アクセス" not in cand and not cand.isdigit() and len(cand) >= 2:
                    name = cand
                    break

        pr_meta = re.search(r'<meta[^>]+itemprop=["\']priceRange["\'][^>]+content=["\']([^"\']+)["\']', block, re.I)
        price_range = _clean(pr_meta.group(1)) if pr_meta else None

        photos: list[str] = []
        for pm in re.findall(r'src=["\'](https://[^"\']+\.(?:jpg|jpeg|webp|png)[^"\']*)["\']', block, re.I):
            if "ikyu" in pm or "cdn" in pm:
                if pm not in photos:
                    photos.append(pm)

        canon = canonical_url(vid)
        rows.append({
            "provider": "ikyu",
            "id": vid,
            "provider_id": f"ikyu:{vid}",
            "name": name or f"Ikyu #{vid}",
            "url": canon,
            "booking_url": booking_url(vid, locale),
            "area_genre": None,
            "rating": rating,
            "reviews": reviews,
            "budget_lunch": None,
            "budget_dinner": price_range,
            "budget_lunch_low": None,
            "available_times": [],
            "online_booking": True,
            "checked_at": checked_at,
            "hero_photo_url": photos[0] if photos else None,
            "hero_photo_urls": photos[:5],
        })
        if len(rows) >= limit:
            break
    return rows


_IKYU_SCENES = {
    "anniversary": ["93"],
    "business": ["129"],
}
_IKYU_SORTS = {
    "rating": "REVIEW",
    "low_price": "LOW_PRICE",
    "distance": "DISTANCE",
    "recommend": "RECOMMEND",
}


def _fmt_price_range(r: dict | None) -> str | None:
    if not isinstance(r, dict):
        return None
    lo, hi = r.get("lower"), r.get("upper")
    if lo is not None and hi is not None:
        return f"{lo:,}円〜{hi:,}円"
    if lo is not None:
        return f"{lo:,}円〜"
    if hi is not None:
        return f"〜{hi:,}円"
    return None


# Ikyu's own numbers for "serves this dish", as in https://restaurant.ikyu.com/keyword/genre/. The list
# API ignores free text. Each number must open a page there: https://restaurant.ikyu.com/keyword/38-カニ/.
_GENRE_FEATURES = {
    "izakaya": 1, "ramen": 2, "yakiniku": 3, "cafe": 4, "sushi": 7, "yakitori": 8, "chinese": 9, "italian": 11,
    "soba": 13, "washoku": 14, "unagi": 16, "udon": 18, "okonomiyaki": 23, "curry": 25, "dessert": 27,
    "tonkatsu": 31, "steak": 32, "tempura": 35, "seafood": 36, "crab": 38, "nabe": 41, "korean": 42,
    "teppanyaki": 43, "motsunabe": 44, "hamburg_steak": 47, "gyoza": 52, "shabu": 54, "sukiyaki": 60,
    "gyutan": 65, "kushiage": 68, "hamburger": 72, "jingisukan": 74, "bistro": 79,
    "churrasco": 104, "buffet": 3032,
    "oden": 33, "fugu": 595, "oyster": 296, "kaiseki": 91, "kappo": 62, "kaisendon": 78, "kamameshi": 196,
    "kushiyaki": 281, "horumon": 636, "mizutaki": 168, "okinawan": 163, "obanzai": 142, "kyoto_cuisine": 527, "tofu": 429,
    "takoyaki": 63, "teishoku": 70, "yoshoku": 49, "omurice": 86, "french": 34, "spanish": 144, "pasta": 37,
    "pizza": 39, "german": 583, "russian": 530, "hawaiian": 590, "mexican": 231, "taiwanese": 137, "sichuan": 275,
    "cantonese": 1127, "shanghai": 1962, "beijing": 2009, "dimsum": 171, "thai": 112, "vietnamese": 181, "indian": 297,
    "indonesian": 874, "singaporean": 877, "turkish": 560, "creative": 289, "cake": 17, "pancakes": 76, "bakery": 28,
    "afternoon_tea": 15, "karaage": 69, "sashimi": 138, "beer_garden": 1013,
}


# Words Ikyu prints for a cuisine besides those in CUISINES.
_LABELS = {
    "italian": ("イタリア",), "chinese": ("中国", "四川", "広東", "北京", "上海", "台湾", "飲茶", "点心"),
    "seafood": ("シーフード", "魚料理", "オイスター"), "sukiyaki": ("すきやき", "すき焼"), "buffet": ("ブッフェ",),
    "teppanyaki": ("鉄板",), "kushiage": ("串かつ", "串揚"), "nabe": ("しゃぶ", "すき焼", "すきやき", "水炊"),
    "unagi": ("鰻",), "korean": ("韓国",), "bistro": ("ブラッスリー",),
    "afternoon_tea": ("ラウンジ", "カフェ", "ティー"), "pasta": ("イタリア",), "pizza": ("イタリア",), "omurice": ("洋食",),
    "french": ("フランス",), "sashimi": ("海鮮", "魚料理"),
    "cafe": ("ラウンジ", "アフタヌーンティー"), "dessert": ("カフェ", "ケーキ", "パティスリー", "デザート"),
}
_BROAD = re.compile(r"居酒屋|郷土料理|九州料理")
_ENOUGH = 5  # restaurants of the cuisine itself; fewer are filled up with places that also serve it


def _of_cuisine(rows: list[dict], genre: str | None, *, serves: bool) -> list[dict]:
    """The rows that are restaurants of this cuisine.

    `serves`: Ikyu says each row serves the dish, which is also true of a Chinese place with a crab course.
    So a row must name the cuisine. Izakaya and regional places only fill up a short list."""
    if not genre:
        return rows
    key = cuisine_id(genre)
    words = [w.lower() for w in (*CUISINES.get(key, (genre,)), *_LABELS.get(key, ()))]

    def label(row):
        return f"{row['name']} {row.get('area_genre') or ''}".lower()

    named = [row for row in rows if any(word in label(row) for word in words)]
    if not serves:
        return named
    broad = [row for row in rows if row not in named and _BROAD.search(label(row))]
    # Ikyu serves the dish there and the label names it in Ikyu's own words: イタリア料理 for pizza.
    sure = [row if _BROAD.search(row.get("area_genre") or "") else {**row, "word_listed": True} for row in named]
    return [{**row, "genre_listed": True} for row in sure + broad[: max(0, _ENOUGH - len(named))]]


def _point(area):
    place = locate(area) if area else None
    return place.point if place else city_point(area) if area else None


def _build_restaurants_input(query: SearchQuery) -> dict:
    """Build strict SearchRestaurants input payload for /api/v2/restaurants."""
    feature = _GENRE_FEATURES.get(cuisine_id(query.genre))
    inp: dict = {
        "childUses": ["PRE_SCHOOLERS"] if query.kid_friendly else [],
        "drinkTagIds": [],
        "excludeRestaurantIds": [],
        "foodTagIds": [],
        "genreCodes": [],
        "genreFeatureIds": [str(feature)] if feature else [],
        "genreTagIds": [],
        "includeRestaurantIds": [],
        "isLastMinutePromotion": False,
        "isPointUp": False,
        "isTimesale": False,
        "minimumAreaCodes": [],
        "sceneFeatureIds": _IKYU_SCENES.get(query.scene, []) if query.scene else [],
        "sceneTagIds": [],
        "seatTypes": [
            *(["PRIVATE_ROOM", "SEMI_PRIVATE_ROOM"] if query.private_room else []),
            *(["COUNTER"] if query.counter else []),
        ],
        "smallAreaCodes": [],
    }
    point = _point(query.area)
    if point:
        inp["coordinate"] = {"latitude": point[0], "longitude": point[1]}
        inp["radius"] = 3
    kw_parts = [t for t in (query.keyword, None if feature else japanese_word(query.genre)) if t]
    if kw_parts:
        inp["keyword"] = " ".join(kw_parts)
        inp["keywordSearchMode"] = "FREE"
    if query.non_smoking is not None:
        inp["smokingAllowed"] = not query.non_smoking
    if query.ayce_food:
        inp["buffet"] = True
    if query.ayce_drink:
        inp["freeFlow"] = True
    if query.card_accepted:
        inp["cardPaymentAvailable"] = True
    if query.budget_min is not None:
        inp["lowerBoundPrice"] = int(query.budget_min)
    bmax = query.budget_max if query.budget_max is not None else query.max_lunch_budget
    if bmax is not None:
        inp["upperBoundPrice"] = int(bmax)
    if query.vacancy_date:
        inp["visitDate"] = query.vacancy_date
        if query.people:
            inp["visitorsCount"] = int(query.people)
    if query.sort and query.sort in _IKYU_SORTS:
        inp["sortOrder"] = _IKYU_SORTS[query.sort]
    return inp


def _normalize_restaurant_edge(edge: dict, query: SearchQuery, checked_at: str) -> dict | None:
    node = edge.get("node") if isinstance(edge, dict) else None
    if not isinstance(node, dict):
        return None
    vid = str(node.get("restaurantId") or "").strip()
    name = _clean(node.get("name"))
    if not vid or not name:
        return None
    canon = canonical_url(vid)
    area = (node.get("area") or {}).get("displayName")
    genre = (node.get("genre") or {}).get("displayName")
    rating_obj = node.get("rating") or {}
    count = rating_obj.get("totalCount")
    score = rating_obj.get("totalValue")
    lunch_r = node.get("lunchReferencePriceRange") or {}
    dinner_r = node.get("dinnerReferencePriceRange") or {}
    photos = [
        img["url"] for img in (node.get("images") or [])
        if isinstance(img, dict) and isinstance(img.get("url"), str) and img["url"].startswith("https://")
    ][:5]
    return {
        "provider": "ikyu",
        "id": vid,
        "provider_id": f"ikyu:{vid}",
        "name": name,
        "url": canon,
        "booking_url": booking_url(vid, query.locale, date=query.vacancy_date, time=query.vacancy_time, people=query.people),
        "area_genre": " / ".join(p for p in (area, genre) if p) or None,
        "rating": float(score) if score and count else None,
        "reviews": int(count) if count else None,
        "budget_lunch": _fmt_price_range(lunch_r),
        "budget_dinner": _fmt_price_range(dinner_r),
        "budget_lunch_low": lunch_r.get("lower") if isinstance(lunch_r, dict) else None,
        "telephone": node.get("phoneNumber"),
        "available_times": [],
        "online_booking": True,
        "checked_at": checked_at,
        "hero_photo_url": photos[0] if photos else None,
        "hero_photo_urls": photos,
        "_desc": _clean(node.get("description")),
        "_plans": _listed_plans(edge.get("plans"), vid),
    }


class IkyuCatalog:
    """Read-only Ikyu adapter implementing VenueCatalog."""

    names_anywhere = True  # a name is searched in all of Japan, whatever the area

    accepts_preferences = True

    supports_direct_lookup = True

    menus_apart = True  # plans live in a separate GraphQL call; skip it for dropped read-ahead guesses

    def __init__(self, fetch_fn=None, graphql_fn=None, suggestions_fn=None, restaurants_fn=None, route_data_fn=None):
        self._custom_fetch = fetch_fn is not None
        self._fetch = fetch_fn or fetch
        self._graphql = graphql_fn or (None if self._custom_fetch else fetch_graphql)
        self._suggestions = suggestions_fn or (None if self._custom_fetch else fetch_suggestions)
        self._restaurants = restaurants_fn or (None if self._custom_fetch else fetch_restaurants)
        self._route_data = route_data_fn or (None if self._custom_fetch or graphql_fn else fetch_route_data)

    @staticmethod
    def restaurant_id(url: str) -> str | None:
        return ikyu_id(url)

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

    def _fetch_plans(self, vid: str, *, day=None, clock=None, people=None) -> dict:
        """Every plan, or only those Ikyu sells for this visit: a plan names no period of its own."""
        if not self._graphql:
            return {"courses": [], "seat_only_plans": []}
        return parse_plans(self._plans_payload(vid, day=day, clock=clock, people=people), vid)

    def why_unsold(self, vid: str, people) -> str | None:
        """Why this party can book no day at all here, or None when it can."""
        payload = self._plans_payload(vid, people=people)
        if any(parse_plans(payload, vid).values()):
            return None
        data = payload.get("data")
        if payload.get("errors") or not isinstance(data, dict) or "restaurant" not in data:
            raise OSError("Ikyu did not answer")
        if data["restaurant"] is None:
            return "shop_not_listed"
        return "party_size_not_sold" if any(self._fetch_plans(vid).values()) else "online_booking_closed"

    def closes_on(self, vid: str, day: str, locale: str = "tw") -> bool:
        """Whether the shop's own page lists this day as a closing day."""
        page = parse_route_data(self._route_data(vid), canonical_url(vid), locale) if self._route_data else None
        return closing_day((page or {}).get("closed"), day)

    def _plans_payload(self, vid: str, *, day=None, clock=None, people=None) -> dict:
        return self._graphql(
            _GQL_SEARCH_PLANS,
            {"restaurantId": vid, "searchInput": {
                **({"visitDate": day} if day else {}),
                **({"visitTime": clock} if day and clock else {}),
                **({"visitorsCount": int(people)} if people else {}),
            }},
            restaurant_id=vid,
        ) or {}

    def listing(self, query: SearchQuery) -> list[dict]:
        """Use local directory listings when available. Suggestions lack area evidence."""
        query = replace(query, vacancy_date=None, vacancy_time=None)
        if not self._restaurants or not _point(query.area):
            return self.search(query)
        params = _build_restaurants_input(query)
        if (area_path(query.area) or "").count("/") == 2:  # a station or district, not a whole city
            params["radius"] = 1
        params.setdefault("sortOrder", _IKYU_SORTS["rating"])  # the default order differs from request to request
        listed = bool(params["genreFeatureIds"])
        response = self._restaurants(params, start=0, end=20)
        checked = _utc_now_iso()
        rows = []
        for edge in ((response or {}).get("searchRestaurants") or {}).get("edges") or []:
            row = _normalize_restaurant_edge(edge, query, checked)
            if row:
                row.pop("_desc", None)
                rows.append(row)
        return _of_cuisine(rows, query.genre, serves=listed)[:query.limit]

    def _suggested_rows(self, term, query, limit):
        rows = []
        payload = self._suggestions(term)
        checked_at = _utc_now_iso()
        for item in (payload or {}).get("restaurants") or []:
            if not isinstance(item, dict):
                continue
            vid = str(item.get("restaurantId") or "").strip()
            name = _clean(item.get("name"))
            if not vid or not name:
                continue
            canon = canonical_url(vid)
            rows.append({
                "provider": "ikyu",
                "id": vid,
                "provider_id": f"ikyu:{vid}",
                "name": name,
                "url": canon,
                "booking_url": booking_url(vid, query.locale, date=query.vacancy_date, time=query.vacancy_time, people=query.people),
                "area_genre": None,
                "rating": None,
                "reviews": None,
                "budget_lunch": None,
                "budget_dinner": None,
                "budget_lunch_low": None,
                "available_times": [],
                "online_booking": True,
                "checked_at": checked_at,
                "hero_photo_url": None,
                "hero_photo_urls": [],
            })
            if len(rows) >= limit:
                break
        return rows

    def venue_candidates(self, target, query):
        # Suggestions accept a name, not concatenated district + translated name.
        from tabetai.domain.venue import names, related_names

        rows = {}
        for term in names(target)[:2]:
            if not term:
                continue
            candidates = (
                self._suggested_rows(term, query, query.limit)
                if self._suggestions
                else self.search(replace(query, area=None, keyword=term))
            )
            for row in candidates:
                if related_names(target, row):
                    rows[row["url"]] = row
            if rows:
                break
        return list(rows.values())[:query.limit]

    def identity(self, row: dict, locale: str = "tw") -> dict:
        """Identity and reusable facts from the restaurant page alone, to prove a match."""
        canon = canonical_url(row["url"])
        page = parse_detail(self._fetch(canon, locale), canon, locale)
        return page

    def search(self, query: SearchQuery) -> list[dict]:
        terms = [t for t in (query.area, query.keyword, japanese_word(query.genre)) if t]
        limit = max(1, int(query.limit or 10))
        rows: list[dict] = []
        has_filters = any((
            query.budget_min is not None,
            query.budget_max is not None,
            query.max_lunch_budget is not None,
            query.private_room,
            query.non_smoking is not None,
            query.counter,
            query.kid_friendly,
            query.ayce_food,
            query.ayce_drink,
            query.card_accepted,
            query.scene is not None,
            query.sort is not None,
            (query.start_page or 1) > 1,
        ))
        if has_filters and self._restaurants and (_point(query.area) or not query.area):
            inp = _build_restaurants_input(query)
            page_no = max(1, int(query.start_page or 1))
            payload = self._restaurants(inp, start=(page_no - 1) * 20, end=page_no * 20)
            checked_at = _utc_now_iso()
            kw = (query.keyword or "").strip().lower()
            for edge in ((payload or {}).get("searchRestaurants") or {}).get("edges") or []:
                row = _normalize_restaurant_edge(edge, query, checked_at)
                if not row:
                    continue
                hay = f"{row['name']} {row.get('area_genre') or ''} {row.get('_desc') or ''}".lower()
                if kw and kw not in hay:
                    continue
                row.pop("_desc", None)
                row.pop("_plans", None)  # only `listing` rows go on to a page read
                rows.append(row)
            rows = _of_cuisine(rows, query.genre, serves=bool(inp["genreFeatureIds"]))[:limit]
        if not rows and not has_filters and terms and self._suggestions:
            rows = self._suggested_rows(" ".join(terms), query, limit)
        if not rows:
            params: dict[str, str] = {}
            if terms:
                params["kw"] = " ".join(terms)
            if query.people:
                params["pu"] = str(query.people)
            if query.vacancy_date:
                params["dt"] = query.vacancy_date
            qs = urllib.parse.urlencode(params)
            url = f"{BASE}/search?{qs}" if qs else f"{BASE}/search"
            page = self._fetch(url, query.locale)
            rows = parse_search(page, limit=limit, locale=query.locale)
        if query.vacancy_date and self._graphql:
            people = int(query.people or 2)
            for row in rows[:5]:
                row["available_times"], _ = optional(
                    lambda: self.availability_slots(row, query.vacancy_date, people, query.locale), [])
        return rows

    def _detail_page(self, url: str, locale: str = "tw") -> tuple[str, dict]:
        vid = ikyu_id(url)
        if not vid:
            raise ValueError("detail needs an official restaurant.ikyu.com restaurant URL")
        canon = canonical_url(vid)
        if self._route_data:
            raw, read = optional(lambda: self._route_data(vid), "")
            if read and (parsed := parse_route_data(raw, canon, locale)):
                return vid, parsed
        page = self._fetch(canon, locale)
        return vid, parse_detail(page, canon, locale)

    review_list = 20, 1  # reviews on a page, and the most pages worth a request
    reviews_on_page = True

    def review_pages(self, venue: dict) -> int:
        """Asked only for a match found from another platform. An Ikyu place has them on its own page."""
        return 1 if self._route_data else 0

    def reviews_on(self, venue: dict, locale: str, page: int) -> list[dict]:
        return self._detail_page(venue["url"], locale)[1].get("reviews_read") or []

    def detail(self, url: str, locale: str = "tw") -> dict:
        vid, info = self._detail_page(url, locale)
        return self._detail_plans(vid, info)

    def _detail_plans(self, vid, info):
        plans, read = optional(lambda: self._fetch_plans(vid), {"courses": [], "seat_only_plans": []})
        if not read:
            info["read_failed"] = ["courses"]
        info["courses"] = plans["courses"]
        info["seat_only_plans"] = plans["seat_only_plans"]
        info["course_count"] = len(plans["courses"])
        return info

    def menu_detail(self, url: str, locale: str = "tw") -> dict:
        """Read public a-la-carte rows without an unrelated reservation-plan query.

        Only the route's positively loaded native menu takes this fast path.
        An absent/unverified menu retains the normal plans-only fallback,
        including course links and its existing unavailable menu status.
        """
        vid, info = self._detail_page(url, locale)
        if info.get("menu") and info.get("menu_status") == "loaded" and info.get("menu_scope") == "listed_items":
            # The route parser initializes these empty placeholders; an
            # omitted reservation-plan read is not evidence of no plans.
            return {**{key: value for key, value in info.items()
                       if key not in ("courses", "seat_only_plans", "course_count")},
                    "_selected_alacarte_read": True}
        return self._detail_plans(vid, info)

    def courses(self, venue: dict, locale: str = "tw") -> list[dict]:
        vid = venue.get("id") or ikyu_id(venue.get("url"))
        if not vid:
            return []
        return self._fetch_plans(vid)["courses"]

    def menus(self, venue: dict, locale: str = "tw", info: dict | None = None) -> dict:
        vid = venue.get("id") or ikyu_id(venue.get("url"))
        if not vid:
            return {"courses": [], "seat_only_plans": [], "menus": [], "_courses_deferred": False}
        plans, read = optional(lambda: self._fetch_plans(vid), {"courses": [], "seat_only_plans": []})
        out = {
            **plans,
            "menus": plans["courses"],  # legacy booking course field, not dish inventory
            "course_count": len(plans["courses"]),
            "_courses_deferred": False,
            "_menus_deferred": False,
        }
        # The restaurant route already carries public a-la-carte rows. Keep
        # them in the standard menu group, independently of reservation plans.
        if info is None and self._route_data:
            detail, _ = optional(lambda: self._detail_page(canonical_url(vid), locale)[1], {})
        else:
            detail = info or {}
        if detail.get("menu"):
            out.update(menu=detail["menu"], menu_status=detail.get("menu_status", "loaded"),
                       menu_scope="listed_items", menu_url=detail.get("menu_url") or canonical_url(vid))
        else:
            out.update(menu_status="unavailable", menu_scope="courses_only")
        if not read:
            out["read_failed"] = ["courses"]
        return out

    def selected_menu(self, venue: dict, locale: str = "tw", info: dict | None = None) -> dict:
        """Reuse the exact native route, or the existing plans-only result."""
        if (info and info.get("_selected_alacarte_read") is True and info.get("menu")
                and info.get("menu_status") == "loaded" and info.get("menu_scope") == "listed_items"):
            return {key: info[key] for key in ("menu", "menu_url", "menu_status", "menu_scope") if key in info}
        if info is not None and "course_count" in info and "courses" in info:
            result = {key: info[key] for key in ("menu", "menu_url", "menu_status", "menu_scope", "courses", "seat_only_plans", "course_count") if key in info}
            result.setdefault("menu_status", "loaded" if result.get("menu") else "unavailable")
            result.setdefault("menu_scope", "listed_items" if result.get("menu") else "courses_only")
            return result
        return self.menus(venue,locale,info)

    @staticmethod
    def discovery_filters(query: SearchQuery) -> dict:
        return {"area": query.area, "keyword": query.keyword, "genre": query.genre}

    @staticmethod
    def http_stats() -> dict:
        return {}

    def order_shop_reads(self, rows):
        """Mixed Ikyu shop pages take the curl lock in this list's order."""
        browser_http.order_ikyu_shop_reads(ikyu_id(row.get("url")) for row in rows)

    def finish_shop_read(self, row):
        """Unblock later mixed shops when this page will not be fetched."""
        browser_http.finish_ikyu_shop_read(ikyu_id(row.get("url")))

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
        if detail is None:
            _, info = self._detail_page(venue["url"], locale)
            listed = venue.get("_plans") or {}
            info["courses"] = listed.get("courses", [])
            info["seat_only_plans"] = listed.get("seat_only_plans", [])
            info["course_count"] = len(info["courses"])
            info["_courses_deferred"] = not info["courses"]  # `menus` returns them, with their dishes
            info["_menus_deferred"] = True
        else:
            info = dict(detail)
        if on_photos:
            on_photos(info.get("hero_photo_urls") or [])
        return info

    def availability_slots(self, venue: dict, day: str, people, locale: str = "tw") -> list[str]:
        vid = venue.get("id") or ikyu_id(venue.get("url"))
        if not vid or not self._graphql:
            return []
        payload = self._graphql(
            _GQL_GET_TIMES,
            {"restaurantId": str(vid), "input": {"visitorsCount": int(people or 2), "visitDate": day}},
            restaurant_id=str(vid),
        )
        times = (((payload or {}).get("data") or {}).get("restaurant") or {}).get("reservableTimes") or []
        return [str(t) for t in times if isinstance(t, str)]

    def seat_state(self, venue: dict, day: str, people, locale: str, time: str | None = None) -> str | None:
        """`open`, why there is no seat, or None when unclear. Its calendar cannot be read, so other days tell."""
        times = self.availability_slots(venue, day, people, locale)
        vid = venue.get("id") or ikyu_id(venue.get("url"))
        if not times and self._graphql:
            closed, _ = optional(lambda: self.why_unsold(vid, people), None)
            if closed:
                return closed
        today = today_in_japan()
        with days_reader(day, today) as each:
            return seat_at(day, time, lambda near: times if near == day else self.availability_slots(venue, near, people, locale),
                           today=today, each=each)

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
        info = self.detail(venue["url"], locale)
        return {"url": info["url"], "photos": info.get("hero_photo_urls") or []}


def create_catalog(**kwargs) -> VenueCatalog:
    return IkyuCatalog(**kwargs)


def booking_check(args, *, catalog: IkyuCatalog | None = None) -> dict:
    """Pre-check Ikyu slots, courses/seat-only plans, and cancel policies (never submits)."""
    cat = catalog or IkyuCatalog()
    url = getattr(args, "url", None)
    vid = getattr(args, "id", None) or ikyu_id(url)
    if not vid:
        raise ValueError("booking-check needs --url or --id for Ikyu")
    locale = getattr(args, "locale", "tw")
    people = getattr(args, "people", 2) or 2
    wanted = getattr(args, "time", None)
    plan_id = getattr(args, "plan_id", None)
    times = cat.availability_slots({"id": vid}, args.date, people, locale)
    # A full time sells no plan. The day's list still tells what the open times offer.
    clock = wanted if wanted in times else None
    unlisted = not times and bool(cat._graphql)
    plans, plans_read = optional(lambda: cat._fetch_plans(vid, day=args.date, clock=clock, people=people),
                                 {"courses": [], "seat_only_plans": []})
    slots = [
        {
            "time": t,
            "form_url": (
                f"{BASE}/{vid}/plans/{plan_id}/?visit_date={args.date}&visit_time={urllib.parse.quote(t)}&num_guests={people}"
                if plan_id else booking_url(vid, locale, date=args.date, time=t, people=people)
            ),
        }
        for t in times
    ]
    matched = next((s for s in slots if s["time"] == wanted), None) if wanted else None
    form_url = (
        f"{BASE}/{vid}/plans/{plan_id}/?visit_date={args.date}&visit_time={urllib.parse.quote(wanted or '')}&num_guests={people}"
        if plan_id
        else (matched["form_url"] if matched else booking_url(vid, locale, date=args.date, time=wanted, people=people))
    )
    sold = {str(i) for p in (*plans["courses"], *plans["seat_only_plans"]) for i in (p["plan_id"], *p.get("plan_ids", ()))}
    # The times are the restaurant's, so a chosen plan needs its own proof that it is sold then.
    unsold = bool(plan_id and plans_read and cat._graphql and str(plan_id) not in sold)
    if unsold:
        slots, matched = [], None
    offered = [*plans["courses"], *plans["seat_only_plans"]]
    if plan_id:
        offered = [p for p in offered if str(p["plan_id"]) == str(plan_id)]
    policies = {p.get("cancel_policy") for p in offered}  # plans differ, so only one shared by all is the answer
    feedback = large_party_feedback(people, slots)
    nearby: list[dict] = []
    known = {}  # days already read, which are not asked again
    # Requests to Ikyu are spaced out, so each step below is skipped once the answer is known.
    closed = optional(lambda: cat.why_unsold(vid, people), None)[0] if unlisted and not any(plans.values()) else None
    if wanted and not matched and not unsold and not closed and cat._graphql:
        cands = [(date.fromisoformat(args.date) + timedelta(days=offset)).isoformat() for offset in range(1, 4)]
        with days_reader(args.date, today_in_japan()) as each:
            answers = list(each(lambda d: optional(lambda: cat.availability_slots({"id": vid}, d, people, locale), []), cands))
        for cand, (cand_slots, ok) in zip(cands, answers):
            if ok:
                known[cand] = bool(cand_slots)
            if ok and cand_slots:
                nearby.append({"date": cand, "available": True, "slots": cand_slots})
    available = False if unsold else bool(matched) if wanted else None
    status, reason = None, "plan_not_sold" if unsold else None
    if closed:
        available, status, reason = None, "unsupported", closed
    elif unlisted and optional(lambda: cat.closes_on(vid, args.date, locale), False)[0]:
        available, status, reason = False if wanted else None, "unavailable", "closing_day"
    elif unlisted and not nearby:
        today = today_in_japan()

        def has_seats(near):
            if near not in known:
                known[near] = bool(cat.availability_slots({"id": vid}, near, people, locale))
            return known[near]
        with days_reader(args.date, today) as each:
            listed, _ = optional(lambda: unlisted_reason(args.date, has_seats, today=today, each=each), None)
        if listed == "not_open_yet":
            available, status, reason = None, listed, None
        elif listed != "sold_out":
            reason = listed or reason
            if may_not_be_on_sale(args.date, today):
                available, status = None, "not_checked"
    return {
        "provider": "ikyu",
        "id": vid,
        "date": args.date,
        "time": wanted,
        "people": people,
        "plan_id": plan_id,
        "slots": slots,
        "slot_available": available,
        **({"availability_status": status} if status else {}),
        **({"reason": reason} if reason else {}),
        **({"large_party": feedback} if feedback else {}),
        **({"nearby_dates": nearby} if nearby else {}),
        **({"course_required": True} if slots and not plan_id and plans["courses"] and not plans["seat_only_plans"]
           else {}),
        "form_url": form_url,
        **({} if plans_read else {"read_failed": ["courses"]}),
        "form": {
            "plans": plans["courses"] + plans["seat_only_plans"],
            "seat_only_offered": bool(plans["seat_only_plans"]),
            "cancel_policy": policies.pop() if len(policies) == 1 else None,
            "login_required": True,
            "guest_booking_supported": False,
            "manage_booking": {
                "change_supported": True,
                "cancel_supported": True,
                "url": f"{BASE}/me/reservations",
                "login_required": True,
                "note": "Log in to Ikyu at /me/reservations to view, change, or cancel.",
            },
        },
        "note": "Pre-check only: nothing was booked. Log in inside Muse browser at form_url to submit.",
    }
