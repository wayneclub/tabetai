"""Read-only Naver Place adapter backed by signed-out GraphQL.

This adapter exposes Naver Place through Tabetai's ``VenueCatalog`` interface so
``--provider naver`` and Naver Place restaurant URLs resolve through
``providers.registry``. It never submits, edits, or cancels bookings.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Any

from tabetai.domain.context_evidence import native_menu_title
from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.domain.market_food import search_word
from tabetai.providers.geography.profile_locality import naver_base
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import day_times, list_workflow
from tabetai.providers.clients import naver as client
from tabetai.providers.clients import naver_booking
from tabetai.providers.clients.listing import point
from tabetai.providers.menu_evidence import verify_shortlist
from tabetai.providers.transport.cooldown import optional

_TAG_RE = re.compile(r"<[^>]+>")
_PAGE = 20
_KOREA = timezone(timedelta(hours=9))
_AHEAD = timedelta(days=180)  # restaurants open one to three months
_THEMES = {"約會": "데이트", "约会": "데이트", "date night": "데이트", "デート": "데이트",
           "一人用餐": "혼밥", "獨食": "혼밥", "独食": "혼밥", "solo dining": "혼밥", "一人飯": "혼밥"}


def restaurant_id(value: str | None) -> str | None:
    """Return the Naver Place id extracted from ``value``."""
    return client.restaurant_id(value)


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS Naver Place restaurant URL."""
    return client.restaurant_url(value)


def _plain(text: Any) -> str | None:
    if not isinstance(text, str):
        return None
    cleaned = _TAG_RE.sub("", text).strip()
    return cleaned or None


def _geo(row: dict[str, Any]) -> dict[str, float] | None:
    spot = row.get("coordinate") if isinstance(row.get("coordinate"), dict) else row
    return point(spot.get("y"), spot.get("x"))


def _first_text(row: dict[str, Any], *keys: str) -> str | None:
    return next((row[key].strip() for key in keys if isinstance(row.get(key), str) and row[key].strip()), None)


def _cover(row: dict[str, Any]) -> str | None:
    return next(filter(None, map(client.photo_url, [row.get("imageUrl"), *(row.get("imageUrls") or [])])), None)


def _snippet(row: dict[str, Any]) -> list[dict[str, Any]]:
    snippets = []
    for item in row.get("visitorReviews") or []:
        if not isinstance(item, dict):
            continue
        excerpt = _plain(item.get("review") or item.get("body"))
        if excerpt:
            snippets.append({
                "id": item.get("reviewId") or item.get("id"),
                "rating": client.parse_rating(item.get("rating")),
                "excerpt": excerpt,
                "language": item.get("language") or "ko",
            })
    return snippets


_TRENDS = {"POS_WEEKLY_POPULAR", "WEEKLY_SURGE_RESERVATION", "LOCAL_TOP_RESERVATION"}


def _signals(row):
    result = {}
    business = str(row.get("naverBookingBusinessId") or "")
    if re.fullmatch(r"[1-9][0-9]{0,14}", business):
        result["naver_booking_url"] = f"https://booking.naver.com/booking/6/bizes/{business}"
    badges = [dict(key=b["key"], text=b["text"]) for b in row.get("listBadges") or []
              if isinstance(b, dict) and b.get("key") in _TRENDS and isinstance(b.get("text"), str)]
    if badges:
        result["naver_badges"] = badges
    return result


def _normalize_row(row: dict[str, Any], area: str | None = None) -> dict[str, Any]:
    ident = str(row.get("id") or "")
    category = row["category"] if isinstance(row.get("category"), str) and row.get("category") else None
    return {
        "provider": "naver",
        "provider_id": f"naver:{ident}" if ident else None,
        "id": ident or None,
        "name": row.get("name"),
        "url": client.restaurant_url(ident),
        "rating": client.parse_rating(row.get("visitorReviewScore") or row.get("avgRating")),
        "reviews": client.parse_count(row.get("visitorReviewCount") or row.get("totalCount")),
        "categories": [category] if category else [],
        "cuisine": category,
        "area_genre": f"{area} / {category}" if area and category else (category or area),
        "address": _first_text(row, "roadAddress", "address", "fullAddress"),
        "telephone": _first_text(row, "phone", "virtualPhone"),
        "geo": _geo(row),
        "photo_url": _cover(row),
        "reviews_recent": _snippet(row),
        "micro_review": _plain(row.get("microReview")),
        **_signals(row),
    }


def _normalize_review(node: dict[str, Any]) -> dict[str, Any]:
    author = node.get("author") if isinstance(node.get("author"), dict) else {}
    photos = []
    for item in node.get("media") or []:
        if isinstance(item, dict):
            url = client.photo_url(item.get("originalUrl")) or client.photo_url(item.get("thumbnail"))
            if url:
                photos.append(url)
    excerpt = _plain(node.get("translatedText") or node.get("body"))
    return {
        "id": node.get("reviewId") or node.get("id"),
        "rating": client.parse_rating(node.get("rating")),
        "author": author.get("nickname") or node.get("nickname"),
        "created_at": node.get("created") or node.get("visited"),
        "excerpt": excerpt,
        "language": node.get("language") or "ko",
        "photos": photos,
        "photo": photos[0] if photos else None,
    }


_DAYS = {name: day for day, names in {
    "Mon": ("周一", "월", "mon"), "Tue": ("周二", "화", "tue"), "Wed": ("周三", "수", "wed"), "Thu": ("周四", "목", "thu"),
    "Fri": ("周五", "금", "fri"), "Sat": ("周六", "토", "sat"), "Sun": ("周日", "일", "sun")}.items() for name in names}


_WEEKLY = re.compile(r"每周|每週|매주|every week|weekly|毎週", re.I)  # a closing day of every week, not a holiday


_EVERY_DAY = ("매일", "每天", "每日", "毎日", "daily", "everyday", "every day")
_KOREA = timezone(timedelta(hours=9))


def _minutes(clock: str) -> int:
    return int(clock[:2]) * 60 + int(clock[3:5])


def _spans(row: dict[str, Any]) -> list[tuple[str, str]]:
    """The open times of one day with the breaks taken out."""
    span, parts = row.get("businessHours") or {}, []
    start, end = span.get("start"), span.get("end")
    if not start or not end:
        return []
    for pause in sorted(row.get("breakHours") or [], key=lambda x: x.get("start") or ""):
        if pause.get("start") and pause.get("end"):
            parts.append((start, pause["start"]))
            start = pause["end"]
    return [*parts, (start, end)]


def _date_of(row: dict[str, Any], index: int, first: str, today: date) -> date | None:
    """The date of a row: the one in its label, else its place in a list that starts today."""
    if stated := re.search(r"\((\d{1,2})/(\d{1,2})\)", str(row.get("day") or "")):
        for ahead in range(-1, 8):
            day = today + timedelta(days=ahead)
            if (day.month, day.day) == (int(stated[1]), int(stated[2])):
                return day
        return None
    return today + timedelta(days=index) if first == f"{today:%a}" else None  # an answer kept from yesterday has no dates


def _week_hours(business: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    """`hours` of a whole week, or `some_hours` when a holiday hides what is usual on its weekday, and `dated_hours`."""
    today = today or datetime.now(_KOREA).date()
    lists = [item.get("businessHours") for item in business.get("newBusinessHours") or [] if isinstance(item, dict)]
    rows = next((x for x in lists if isinstance(x, list) and x), [])
    write = lambda spans: ", ".join(f"{a}-{b}" for a, b in spans) or "closed"  # noqa: E731
    names = list(dict.fromkeys(_DAYS.values()))
    if len(rows) == 1 and str(rows[0].get("day") or "").lower() in _EVERY_DAY:
        spans = _spans(rows[0])
        return {"hours": " / ".join(f"{day} {write(spans)}" for day in names)} if spans else {}
    week, special, dated, first = {}, {}, {}, ""
    for index, row in enumerate(rows):
        label = str(row.get("day") or "").lower()
        day = _DAYS.get(label[:3]) or _DAYS.get(label[:2]) or _DAYS.get(label[:1])
        if not day:
            return {}
        first = first or day
        if (spans := _spans(row)) and sum((_minutes(b) - _minutes(a)) % 1440 or 1440 for a, b in spans) < 30:
            special[day] = []  # 00:00-00:05 only fills a field that the shop had to fill
            continue
        if not row.get("description") or _WEEKLY.search(str(row["description"])):
            week[day] = _spans(row)
            continue
        special[day] = _spans(row)
        if when := _date_of(row, index, first, today):
            opens = [[a := _minutes(start), b if (b := _minutes(end)) > a else b + 1440] for start, end in special[day]]
            dated[when.isoformat()] = {"status": "special", "intervals": opens} if opens else {"status": "closed"}
    if len(rows) != 7 or len({*week, *special}) != 7 or not any(week.values()):
        return {}
    # A holiday tells the usual hours of its weekday only when it is open as on an ordinary day.
    week.update({day: spans for day, spans in special.items() if spans and spans in week.values()})
    text = " / ".join(f"{day} {write(week[day])}" for day in names if day in week)
    return {"hours" if len(week) == 7 else "some_hours": text, **({"dated_hours": dated} if dated else {})}


def _small_cover(row: dict[str, Any]) -> dict[str, Any]:
    """An original is often over the size a card may load, and a list row has no other photo."""
    return {**row, "photo_url": client.card_photo(row["photo_url"])} if row.get("photo_url") else row


def _detail_row(business: dict[str, Any]) -> dict[str, Any]:
    base = business.get("base") if isinstance(business.get("base"), dict) else {}
    stats = ((business.get("visitorReviewStats") or {}).get("review") or {})
    row = _normalize_row({
        **base,
        "visitorReviewScore": stats.get("avgRating"),
        "visitorReviewCount": stats.get("totalCount"),
        "imageUrl": ((((business.get("images") or {}).get("images") or [{}])[0] or {}).get("origin")),
    })
    week, hours = _week_hours(business), []
    for item in business.get("newBusinessHours") or []:
        if not isinstance(item, dict):
            continue
        status = item.get("businessStatusDescription") if isinstance(item.get("businessStatusDescription"), dict) else {}
        text = " ".join(part for part in (item.get("name"), status.get("status"), status.get("description")) if part)
        if text:
            hours.append(text)
    menus, dish_photos = [], []
    for item in ((business.get("placeMenus") or {}).get("items") or []):
        if isinstance(item, dict) and item.get("name"):
            displayed = (item.get("price") or {}).get("displayText") if isinstance(item.get("price"), dict) else None
            row_item = {"name": item.get("name"), "price": displayed, "description": item.get("description")}
            if isinstance(displayed, str) and displayed.strip():
                row_item["price_text"] = displayed
                if any(marker in displayed for marker in ("₩", "원", "KRW")):
                    row_item["currency"] = "KRW"
            if isinstance(item.get("description"), str) and item["description"].strip():
                row_item["desc"] = item["description"]
            # Per-item media is dish imagery; it is not a menu-board asset.
            if str(item.get("name")).strip():
                row_item["source"] = "official_menu"
                row_item.update(native_menu_title("naver", row.get("id"), "business.placeMenus.items", item.get("name")))
                menus.append(row_item)
            if isinstance(displayed,str) and any(char.isdigit() for char in displayed):  # a line without a price is often a notice
                dish_photos.append(next((url for image in item.get("images") or [] if isinstance(image, dict)
                                         and (url := client.photo_url(image.get("url")))), None))
    photos = []
    for item in ((business.get("images") or {}).get("images") or []):
        url = client.photo_url(item.get("origin") if isinstance(item, dict) else None)
        if url:
            photos.append(url)
    row.update({
        "description": business.get("description"),
        "hours": None if week else " / ".join(hours) or None,  # what holds now, when no table is given
        **week,
        "dishes": menus,
        "menu": menus,
        "menu_status": "loaded" if menus else "unavailable",
        "menu_scope": "provider_menu" if menus else "unavailable",
        "photos": photos,
        "dish_photos": [url for url in dish_photos if url],
        "photo_url": photos[0] if photos else row.get("photo_url"),
    })
    return row


def _photo_urls(detail: dict[str, Any], gallery: list[dict[str, Any]], reviews: list[dict[str, Any]]) -> list[str]:
    photos: list[str] = []

    def add(url: Any) -> None:
        cleaned = client.photo_url(url)
        if cleaned and cleaned not in photos:
            photos.append(cleaned)

    for url in detail.get("photos") or []:
        add(url)
    add(detail.get("photo_url"))
    for item in gallery:
        add(item.get("originalUrl"))
    for item in reviews:
        add(item.get("photo"))
        for url in item.get("photos") or []:
            add(url)
    return photos


def _times_for(items, days, people, day, now):
    """The times this party can book, whether a table is taken, and what kept it from the other slots (None: a table is
    left, for a party of unknown size)."""
    now = now.strftime("%Y-%m-%d %H:%M")
    times, taken, limits = set(), False, []
    for item, slot in ((item, slot) for item, found in zip(items, days) for slot in found or ()):
        if not slot["on_sale"] or f"{day} {slot['time']}" <= now:
            continue
        # A party takes one whole table, or as many places as it has people. The page counts them the same way.
        limit = item if item["by_table"] else {key: slot[key] or item[key] for key in ("least", "most")}
        needed = (slot["least"] or 1) if item["by_table"] else people
        if item["by_table"] and not item["most"]:
            if slot["left"] > 0:
                limits.append(None)
            else:
                taken = True
        elif people < (limit["least"] or 1):
            limits.append("party_too_small")
        elif people > (limit["most"] or people):
            limits.append("party_too_large")
        elif slot["left"] >= needed:
            times.add(slot["time"])
        else:
            taken = True
    return times, taken, limits


class NaverCatalog(day_times.KnownLimits):
    """Read-only ``VenueCatalog`` implementation for Naver Place."""

    def __init__(self, *, opener=None):
        self._opener = opener

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    def listing(self, query: SearchQuery):
        """Use the native sign and road address for comparison with other Korean sources."""
        from dataclasses import replace
        return self.search(replace(query, locale="kr", pages=1))

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        area = (query.area or "").strip()
        if not area:
            return []
        words = (query.keyword or " ".join(query.dish) or search_word(query.genre, "KR") or "").strip()
        theme = _THEMES.get(words.casefold())
        text = client.search_text(area, theme + " 맛집" if theme else words or None)
        by_rating = list_workflow.order(query) in list_workflow.BY_RATING
        pages = max(1, int(query.pages or 1))
        if query.min_rating is not None or by_rating:
            pages = max(pages, 3)
        first = max(1, int(query.start_page or 1))
        asked = dict(display=_PAGE, locale=query.locale, sort=client.sort_key(query.sort), opener=self._opener)
        starts = [1 + (page - 1) * _PAGE for page in range(first, first + pages)]
        # Every page comes in one POST, so all are read before the first row is judged.
        listed = [client.list_restaurants(text, start=starts[0], **asked)] if pages == 1 else (
            client.list_restaurant_pages(text, starts=starts, **asked))
        rows = list_workflow.ranked(list_workflow.collect(
            query, [text], lambda _, page: listed[page - first].get("items") or [],
            lambda item: {**_small_cover(_normalize_row(item, area)), **list_workflow.genre_mark(query)},
            page_size=_PAGE, pages=len(listed)), query)
        if list_workflow.order(query) == "trending":
            # Stable partition of the fetched list, never an ordinal Naver ranking.
            rows.sort(key=lambda row: not any(b["key"].startswith(("POS_WEEKLY", "WEEKLY_"))
                                              for b in row.get("naver_badges", [])))
        return rows[:list_workflow.limit(query)]

    def context_directory_page(self, query):
        # search() widens to multiple pages for rating sorts; evaluate the
        # original threshold locally instead of changing the provider budget.
        from dataclasses import replace
        return self.search(replace(query, sort=None, min_rating=None, pages=1))

    def context_lead_detail(self, row, locale):
        ident = client.restaurant_id(row["url"])
        if not ident or str(row.get("id")) != ident:
            return {}
        # One detail read in the source language. The localized list still
        # supplies the display name; no second address lookup is needed.
        business = client.restaurant(ident, locale="kr", opener=self._opener)
        info = _detail_row(business)
        info.update(naver_base(ident, business.get("base"), row.get("address")))
        return info

    def verify_search_menu(self, query, rows):
        def read_all(idents):
            pages = client.restaurants(idents, locale=query.locale, opener=self._opener)
            return {ident: {"menu": (page.get("placeMenus") or {}).get("items") or []} for ident, page in pages.items()
                    if str((page.get("base") or {}).get("id")) == str(ident)}

        verify_shortlist(query, rows, "naver", read_all=read_all)

    def detail(self, url: str, locale: str = "tw", *, max_review_pages: int = 1, per_page: int = 10) -> dict[str, Any]:
        ident = client.restaurant_id(url)
        if not ident:
            raise ValueError("Naver Place detail needs a restaurant URL or place id")
        business, batch, _ = client.place_page(
            ident, size=per_page, locale=locale, opener=self._opener)
        info = _detail_row(business)
        reviews: list[dict[str, Any]] = []
        items = batch.get("items") or []
        originals = list(items)
        reviews.extend(_normalize_review(row) for row in items)
        after = items[-1].get("cursor") if items else None
        for _ in range(max(0, int(max_review_pages) - 1)):
            if len(items) < per_page or not after:
                break
            batch = client.reviews(ident, size=per_page, after=after, locale=locale, opener=self._opener)
            items = batch.get("items") or []
            originals.extend(items)
            reviews.extend(_normalize_review(row) for row in items)
            after = items[-1].get("cursor") if items else None
        records = [dict(id=r.get("reviewId") or r.get("id"), text=r.get("body")) for r in originals]
        if audit := audit_reviews(records):
            info["review_integrity"] = {"naver": audit}
        info["reviews_recent"] = reviews
        return info

    def menu_detail(self, url: str, locale: str = "tw") -> dict:
        ident = client.restaurant_id(url)
        if not ident:
            raise ValueError("Naver Place detail needs a restaurant URL or place id")
        return _detail_row(client.restaurant(ident, locale=locale, opener=self._opener))

    def enrich(
        self,
        venue: dict[str, Any],
        locale: str = "tw",
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict[str, Any]:
        target = str(list_workflow.target_of(venue, "url", "id"))
        info = self.detail(target, locale, max_review_pages=1, per_page=10)
        return list_workflow.with_gallery(self, info, locale, include_gallery)

    def enrich_shortlist(self, venue: dict[str, Any], locale: str = "tw", *, on_photos=None, **_) -> dict[str, Any]:
        """The place page and what guests wrote. The full gallery has too many pages to read for a candidate."""
        target = str(venue.get("url") or venue.get("id") or "")
        with ThreadPoolExecutor(max_workers=1) as pool:
            named = pool.submit(optional, lambda: client.local_identity(client.restaurant_id(target), opener=self._opener), None) if locale != "kr" else None
            info = self.detail(target, locale)
            if named and not named.exception() and (local := named.result()[0]):
                if (name := local.get("name")) and name != info.get("name"):
                    info.update(name_ko=name, venue_alias=name)
                if address := _first_text(local, "roadAddress", "address"):
                    if info.get("address") and info["address"] != address:
                        info["address_display"] = info["address"]
                    info["address"] = address
        photos = list_workflow.shop_photos(info) or [u for u in [info.get("photo_url") or venue.get("photo_url")] if u]
        info["hero_photo_urls"] = [client.card_photo(url) for url in photos]
        info["hero_photo_url"] = next(iter(info["hero_photo_urls"]), None)  # else the original of the list row leads
        if on_photos:
            on_photos(info["hero_photo_urls"])
        return info

    enrich_for_ranking = enrich_shortlist

    def menus(self, venue: dict[str, Any], locale: str = "tw", info: dict | None = None) -> dict[str, Any]:
        known = info if isinstance(info, dict) and "dishes" in info else self.detail(str(list_workflow.target_of(venue, "url", "id")), locale)
        dishes = known.get("dishes") or []
        return {"menu": dishes, "menu_status": known.get("menu_status") or ("loaded" if dishes else "unavailable"),
                "menu_scope": known.get("menu_scope") or ("provider_menu" if dishes else "unavailable")}

    def gallery(self, venue: dict[str, Any], locale: str = "tw", *, categories=(1, 3, 4)) -> dict[str, Any]:
        ident = client.restaurant_id(str(list_workflow.target_of(venue, "url", "id")))
        if not ident:
            raise ValueError("Naver Place gallery needs a restaurant URL or place id")
        if venue.get("photos") and venue.get("reviews_recent"):
            detail = venue
            gallery = client.photos(ident, locale=locale, opener=self._opener)
            reviews = venue.get("reviews_recent")
        else:
            business, batch, gallery = client.place_page(
                ident, size=20, locale=locale, opener=self._opener, gallery=True)
            detail = venue if venue.get("photos") else _detail_row(business)
            reviews = venue.get("reviews_recent") or [
                _normalize_review(row) for row in batch.get("items") or []
            ]
        photos = _photo_urls(detail, gallery, reviews)
        return {
            "provider": "naver",
            "id": ident,
            "url": client.restaurant_url(ident),
            "photos": photos,
            "count": len(photos),
        }

    search_shows_times = False
    days_probed = 1  # each day is a request for every kind of table

    def day_times(self, venue: dict[str, Any], day: str, people: int) -> tuple[list[str], str | None]:
        """Start times on sale for this party size, or why there are none. A failed read raises."""
        return self.day_answer(venue, day, people)[:2]

    def day_answer(self, venue: dict[str, Any], day: str, people: int) -> tuple[list[str], str | None, str | None]:
        """`day_times`, and the last day on sale when this day comes after it."""
        ident = client.restaurant_id(str(list_workflow.target_of(venue, "url", "id")))
        if not ident:
            return [], None, None
        business = client.booking_business(ident, opener=self._opener)
        items = naver_booking.table_items(business, opener=self._opener) if business else []
        if not items:
            return [], "no_online_booking", None
        most = [item["most"] for item in items]
        self.keep_limits(ident, min(item["least"] or 1 for item in items), max(most) if all(most) else None)

        def times_of(item):
            try:
                return naver_booking.day_schedule(business, item["id"], day, opener=self._opener)
            except ValueError:
                return None  # Naver answers one kind of table with a server error while it sells the others

        with ThreadPoolExecutor(max_workers=4) as pool:
            days = list(pool.map(times_of, items))
            # The page takes no other party for this kind of table, whatever its times are.
            sizes = [None if found is not None else "party_too_small" if people < (item["least"] or 1)
                     else "party_too_large" if people > (item["most"] or people) else None for item, found in zip(items, days)]
            days = [[] if size else found for size, found in zip(sizes, days)]
            unread = days.count(None)
            if unread == len(items):
                raise ValueError("Naver Booking gave no times for this day")
            days = [found or [] for found in days]
            today = datetime.now(_KOREA)
            if not unread and not any(sizes) and not any(slot["on_sale"] for found in days for slot in found):
                first, last = today.strftime("%Y-%m-%d"), max(day, (today + _AHEAD).strftime("%Y-%m-%d"))
                opened = max((max(found, default="") for found in pool.map(
                    lambda item: naver_booking.days_on_sale(business, item["id"], first, last, opener=self._opener), items)), default="")
                return [], ("not_open_yet" if day > opened else "no_booking_day") if opened else None, opened if day > opened else None
        times, taken, limits = _times_for(items, days, people, day, today)
        limits += [size for size in sizes if size]
        if times or None in limits or unread:
            return sorted(times), None, None
        return [], "sold_out" if taken else limits[0] if len(set(limits)) == 1 else None, None

    def seat_reads(self, venue, days, sizes, time=None):
        """One read: each kind of table answers for all days at once, with the parties it takes."""
        def read():
            ident = client.restaurant_id(str(list_workflow.target_of(venue, "url", "id")))
            business = client.booking_business(ident, opener=self._opener)
            items = naver_booking.table_items(business, opener=self._opener) if business else []
            if not items:
                return {}
            with ThreadPoolExecutor(max_workers=4) as pool:
                told = list(pool.map(lambda item: optional(lambda: naver_booking.schedule(
                    business, item["id"], days[0], days[-1], opener=self._opener), None)[0], items))
            found, now = {}, datetime.now(_KOREA)
            for day in days:
                slots = [None if by_day is None else by_day.get(day, []) for by_day in told]
                for size in sizes:
                    times, _, limits = _times_for(items, slots, size, day, now)
                    if times or not (None in limits or None in slots):  # an unread kind may still have a table
                        found[day, size] = dict.fromkeys(sorted(times))
            return found
        return [read]

    def seats(self, page: dict[str, Any], day: str, people: int, clock: str) -> list[str]:
        return self.seats_answer(page, day, people, clock)[0]

    def seats_answer(self, page: dict[str, Any], day: str, people: int, clock: str) -> tuple[list[str], str | None]:
        return self.day_times(page, day, people)[:2]

    def availability_slots(self, venue: dict[str, Any], date: str, people: int = 2, locale: str = "tw") -> list[str]:
        return self.day_times(venue, date, people or 2)[0]


def booking_check(args, *, catalog: NaverCatalog | None = None) -> dict[str, Any]:
    return day_times.booking_check(args, catalog or NaverCatalog(), "naver")


def create_catalog() -> NaverCatalog:
    """Factory called by ``providers.registry``."""
    return NaverCatalog()
