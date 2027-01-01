"""Read-only Taiwan inline.app adapter exposing search, detail, gallery, and availability reads."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any

from tabetai.domain.spend import normalize_price
from tabetai.domain.market_food import search_word
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import day_times, list_workflow
from tabetai.providers.clients import inline as client
from tabetai.providers.transport.cooldown import optional


_CITY_CODES = (
    ("new taipei", "newTaipeiCity"),
    ("taipei", "taipeiCity"),
    ("台北", "taipeiCity"),
    ("臺北", "taipeiCity"),
    ("新北", "newTaipeiCity"),
    ("taichung", "taichungCity"),
    ("台中", "taichungCity"),
    ("臺中", "taichungCity"),
    ("tainan", "tainanCity"),
    ("台南", "tainanCity"),
    ("臺南", "tainanCity"),
    ("kaohsiung", "kaohsiungCity"),
    ("高雄", "kaohsiungCity"),
    ("taoyuan", "taoyuanCity"),
    ("桃園", "taoyuanCity"),
    ("hsinchu", "hsinchuCity"),
    ("新竹", "hsinchuCity"),
    ("keelung", "keelungCity"),
    ("基隆", "keelungCity"),
    ("yilan", "yilanCounty"),
    ("宜蘭", "yilanCounty"),
)


# The search answer names cuisines by code, in every language.
_CUISINES = {
    "japanese": "日本料理", "chinese": "中式料理", "taiwanese": "台灣菜", "european": "歐式料理", "american": "美式料理",
    "korean": "韓式料理", "southeastAsian": "東南亞料理", "fusion": "創意料理", "any": "",
    "sichuanCuisine": "四川料理", "cantonese": "粵菜", "hakkaCuisine": "客家菜", "mongolianCuisine": "蒙古料理",
    "italianCuisine": "義式料理", "frenchCuisine": "法式料理", "britishCuisine": "英式料理", "russianCuisine": "俄式料理",
    "spanishCuisine": "西班牙料理", "thaiStyleCuisine": "泰式料理", "kantoCuisine": "關東料理", "kansaiCuisine": "關西料理",
    "kyushuCuisine": "九州料理", "hokkaidoCuisine": "北海道料理",
}


def _cuisines(codes) -> list[str]:
    """Cuisine names for codes. An unknown code is split into words: "germanCuisine" reads "German Cuisine"."""
    names = []
    for code in codes or ():
        if isinstance(code, str) and (code := code.strip()):
            plain = re.fullmatch(r"[a-z]+(?:[A-Z][a-z]+)*", code)
            names.append(_CUISINES.get(code, re.sub(r"(?<=[a-z])(?=[A-Z])", " ", code[0].upper() + code[1:]) if plain else code))
    return list(dict.fromkeys(filter(None, names)))


def _city_code(area: str | None) -> str | None:
    if not area:
        return None
    low = area.strip().lower()
    # New Taipei must take precedence over the shorter Taipei match.
    for token, code in _CITY_CODES:
        if token in low:
            return code
    return None


def _price_bounds(price_range: dict[str, Any] | None) -> tuple[int | None, int | None]:
    if not isinstance(price_range, dict):
        return None, None
    def _num(node: Any) -> int | None:
        if not isinstance(node, dict) or node.get("units") is None:
            return None
        try:
            value = float(str(node["units"]).strip())
            return int(value) if value > 0 and value.is_integer() else None
        except ValueError:
            return None
    return _num(price_range.get("startPrice")), _num(price_range.get("endPrice"))


def _format_price_range(price_range: dict[str, Any] | None) -> str | None:
    if not isinstance(price_range, dict):
        return None
    start = price_range.get("startPrice") or {}
    end = price_range.get("endPrice") or {}
    lo = str(start.get("units")).strip() if start.get("units") is not None else ""
    hi = str(end.get("units")).strip() if end.get("units") is not None else ""
    currency = start.get("currencyCode") or end.get("currencyCode") or ""
    if lo and hi:
        text = f"{lo}-{hi}"
    else:
        text = f"{lo}+" if lo else f"≤{hi}" if hi else ""
    if not text:
        return None
    return f"{currency} {text}".strip() if currency else text


def _price_text(band: Any) -> str | None:
    """"NT$800–1,600" from the two ends that inline gives, "NT$2,000+" from a lower end alone."""
    ends = [band.get(key) or {} for key in ("startPrice", "endPrice")] if isinstance(band, dict) else [{}, {}]
    low, high = (int(units) if str(units := end.get("units")).isdigit() else None for end in ends)
    if low is None and high is None:
        return None
    code = ends[0].get("currencyCode") or ends[1].get("currencyCode") or ""
    sign = {"TWD": "NT$", "HKD": "HK$", "SGD": "S$", "JPY": "¥"}.get(code, f"{code} ".lstrip())
    if low is None:
        return f"≤{sign}{high:,}"
    return f"{sign}{low:,}–{high:,}" if high is not None else f"{sign}{low:,}+"


def _by_shop(url: Any) -> bool:
    """inline adds photos from Google Maps to the restaurant's own, and does not say which of those a guest took."""
    from tabetai.domain.values import eligible_photo
    return eligible_photo(url) and ".googleusercontent.com/" not in url


def _card_size(url: str) -> str:
    """The same photo at 640 px. The addresses inline sends are of files up to 4800 px."""
    return f"{url.split('?')[0]}?w=640" if url.startswith("https://inline.imgix.net/") else url


def _normalize_reviews(reviews: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in reviews or []:
        if not isinstance(item, dict):
            continue
        text = (item.get("text") or "").strip()
        if not text:
            continue
        out.append(
            {
                "rating": item.get("rating"),
                "excerpt": text,
                "author": item.get("author"),
                "published_at": item.get("publishTime"),
            }
        )
    return out


def _gallery_photos(galleries: Any) -> list[str]:
    rows = [item for item in galleries or [] if isinstance(item, dict)]
    rows.sort(key=lambda item: item.get("sorting") if isinstance(item.get("sorting"), int) else 9999)
    photos: list[str] = []
    for item in rows:
        url = client.photo_url(item.get("url"))
        if url and url not in photos:
            photos.append(url)
    return photos


def _menu_groups(menus: Any) -> list[dict[str, Any]]:
    """Keep every dining-schedule menu book: default, time-limited, then weekly."""
    if not isinstance(menus, dict):
        return []
    groups: list[dict[str, Any]] = []

    def add(kind: str, name: str, node: Any, *, day: str | None = None) -> None:
        if not isinstance(node, dict):
            return
        photos = _gallery_photos(node.get("galleries"))
        if not photos:
            return
        groups.append({
            "type": kind,
            "name": name,
            **({"day": day} if day is not None else {}),
            "start": node.get("start") if isinstance(node.get("start"), str) else None,
            "end": node.get("end") if isinstance(node.get("end"), str) else None,
            "photos": photos,
        })

    default = menus.get("default")
    if isinstance(default, dict):
        for slot, node in default.items():
            add("default", str(slot), node)
    timed = menus.get("time_limit")
    if isinstance(timed, dict):
        for day, slots in timed.items():
            if isinstance(slots, dict):
                for slot, node in slots.items():
                    add("time_limit", f"{day} {slot}".strip(), node, day=str(day))
    weekly = menus.get("repeat_weekly")
    if isinstance(weekly, dict):
        for day in ("week_mon", "week_tue", "week_wed", "week_thu", "week_fri", "week_sat", "week_sun"):
            slots = weekly.get(day)
            if isinstance(slots, dict):
                for slot, node in slots.items():
                    add("repeat_weekly", f"{day} {slot}".strip(), node, day=day)
        for day, slots in weekly.items():
            if day in ("week_mon", "week_tue", "week_wed", "week_thu", "week_fri", "week_sat", "week_sun"):
                continue
            if isinstance(slots, dict):
                for slot, node in slots.items():
                    add("repeat_weekly", f"{day} {slot}".strip(), node, day=str(day))
    return groups


def _photos_from_groups(groups: list[dict[str, Any]]) -> list[str]:
    photos: list[str] = []
    for group in groups:
        for url in group.get("photos") or []:
            if url not in photos:
                photos.append(url)
    return photos


def _photos_from_menu_rows(rows: Any) -> list[str]:
    return _gallery_photos(rows)


_MENU_DATA = ("menus", "menu", "menu_photos", "menu_scope", "menu_status", "_menu_failed",
              "menu_assets_partial", "menu_asset_schedule", "menu_asset_sources",
              "menu_checked_at", "menu_current_assets", "menu_current_checked_at")


def _schedule_by_photo(groups: list[dict[str, Any]]) -> dict[str, list[dict]]:
    """Keep the source's day keys and slots, without deciding when they apply."""
    schedule = {}
    for group in groups:
        record = {key: group[key] for key in ("type", "name", "day", "start", "end") if key in group}
        for photo in group.get("photos") or []:
            entries = schedule.setdefault(photo, [])
            if record not in entries:
                entries.append(record)
    return schedule


def _with_current_group(groups: list[dict], current: list[str]) -> list[dict]:
    before = _photos_from_groups(groups)
    if any(url not in before for url in current):
        return [*groups, {"type": "current", "name": "current", "start": None,
                          "end": None, "photos": current}]
    return groups


def _menu_fields(
    *,
    groups: list[dict[str, Any]] | None = None,
    photos: list[str] | None = None,
    failed: bool = False,
    partial: bool = False,
    branch_url: str | None = None,
    current: list[str] | None = None,
    checked: datetime | None = None,
) -> dict[str, Any]:
    books = groups or []
    menu_photos = photos if photos is not None else _photos_from_groups(books)
    loaded = bool(menu_photos)
    return {
        "menus": books,
        "menu": [],
        "menu_photos": menu_photos,
        "menu_status": ("partial" if failed or partial else "loaded") if loaded else "unavailable",
        "menu_scope": "menu_photos",
        "menu_asset_schedule": _schedule_by_photo(books),
        **({"menu_asset_sources": {url: {"provider": "inline", "branch_url": branch_url,
                                        "menu_scope": "menu_photos"} for url in menu_photos}}
           if branch_url and client.parse_booking_url(branch_url) else {}),
        **({"menu_checked_at": checked.timestamp(),
            "menu_current_assets": current or [],
            "menu_current_checked_at": checked.strftime("%Y-%m-%dT%H:%M:%S.000Z")} if checked else {}),
        **({"menu_assets_partial": True} if (failed or partial) and loaded else {}),
        **({"_menu_failed": True} if failed and not loaded else {}),
    }


def _extract_menu_photos(menus: Any) -> list[str]:
    """Flatten ``menus`` schedules (``default`` / ``repeat_weekly`` / ``time_limit``) into unique URLs."""
    return _photos_from_groups(_menu_groups(menus))


def _normalize_venue(item: dict[str, Any], locale: str = "tw") -> dict[str, Any]:
    raw_link = item.get("bookingLink")
    parsed = client.parse_booking_url(raw_link)
    canonical = booking_link(raw_link, locale) if parsed else raw_link
    company_id = item.get("companyId") or (parsed[0] if parsed else None)
    branch_id = item.get("branchId") or (parsed[1] if parsed else None)
    vid = f"{company_id}/{branch_id}" if company_id and branch_id else branch_id

    loc = item.get("location") or {}
    lat, lng = loc.get("latitude"), loc.get("longitude")
    geo = {"lat": lat, "lng": lng} if isinstance(lat, (int, float)) and isinstance(lng, (int, float)) else None

    photos = [p for p in (item.get("photos") or []) if _by_shop(p)]
    menu_groups = _menu_groups(item.get("menus"))
    menu_photos = _photos_from_groups(menu_groups)
    thumbnail = item.get("thumbnail") if _by_shop(item.get("thumbnail")) else None
    photo_url = photos[0] if photos else thumbnail

    genres = _cuisines([item.get("mainCuisineType"), item.get("subCuisineType")])
    rating = item.get("rating")
    rating_count = item.get("ratingCount")

    row: dict[str, Any] = {
        "provider": "inline",
        "name": (item.get("name") or "").strip(),
        "url": canonical,
        "booking_url": canonical,
        "form_url": canonical,
        "id": vid,
        "provider_id": f"inline:{vid}" if vid else None,
        "company_id": company_id,
        "branch_id": branch_id,
        "google_place_id": item.get("placeId"),
        "rating_source": "google_maps",
        "rating": float(rating) if isinstance(rating, (int, float)) else None,
        "reviews": int(rating_count) if isinstance(rating_count, int) else None,
        "address": item.get("address"),
        "telephone": item.get("phoneNumber"),
        "geo": geo,
    }
    price_lo, price_hi = _price_bounds(item.get("priceRange"))
    if price_lo is not None:
        row["price_min"] = price_lo
    if price_hi is not None:
        row["price_max"] = price_hi
    price_range = _format_price_range(item.get("priceRange"))
    if price_range:
        row["price_range"] = price_range
    if photos:
        row["photos"] = photos
    if menu_photos:
        row.update(_menu_fields(groups=menu_groups, photos=menu_photos, partial=True, branch_url=canonical))
    if photo_url:
        row["photo_url"] = photo_url
    if genres:
        row["genres"] = genres
    if item.get("restaurantDescription"):
        row["description"] = item["restaurantDescription"]
    if item.get("restaurantHighlight"):
        row["highlights"] = item["restaurantHighlight"]
    hours = item.get("weekdayDescriptions")
    if isinstance(hours, list):
        hours = "\n".join(day.strip() for day in hours if isinstance(day, str) and day.strip())
    if isinstance(hours, str) and hours.strip():
        row["hours"] = hours.strip()
    if item.get("awards"):
        row["awards"] = item["awards"]
    if item.get("minBookingGroupSize") is not None:
        row["min_people"] = item["minBookingGroupSize"]
    if item.get("maxBookingGroupSize") is not None:
        row["max_people"] = item["maxBookingGroupSize"]
    if item.get("canJoinOnlineWaitlist") is not None:
        row["can_join_waitlist"] = bool(item["canJoinOnlineWaitlist"])
    if item.get("country"):
        row["country"] = item["country"]
    if item.get("timezone"):
        row["timezone"] = item["timezone"]
    reviews_recent = _normalize_reviews(item.get("reviews"))
    if reviews_recent:
        row["reviews_recent"] = reviews_recent
    return row


def restaurant_id(value: str | None) -> str | None:
    """Return ``"<company_id>/<branch_id>"`` parsed from an ``inline.app`` URL."""
    parsed = client.parse_booking_url(value)
    if not parsed:
        return None
    return f"{parsed[0]}/{parsed[1]}"


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return a canonical HTTPS ``inline.app`` booking handoff URL."""
    parsed = client.parse_booking_url(value)
    if not parsed:
        return None
    lang = "zh-tw" if locale == "tw" else ("en" if locale == "en" else None)
    return client.canonical_url(parsed[0], parsed[1], language=lang)


# (south, north, west, east). The search reads an area as words, so "Hong Kong" also finds Legendary Hong Kong in Singapore.
_WITHIN = {"TW": (21.8, 26.5, 118.1, 122.1), "HK": (22.1, 22.6, 113.8, 114.5), "SG": (1.1, 1.5, 103.6, 104.1)}


def _elsewhere(row: dict[str, Any], market: str | None) -> bool:
    """Whether the place is certainly in another country than the asked one."""
    spot, box = row.get("geo"), _WITHIN.get(market)
    return bool(spot and box) and not (box[0] <= spot["lat"] <= box[1] and box[2] <= spot["lng"] <= box[3])


class InlineCatalog:
    """Read-only ``VenueCatalog`` implementation for Taiwan ``inline.app``."""

    search_matches_names = True  # only shops whose name or text has the word
    search_shows_times = False  # a dated list names places with seats, without their times

    def __init__(self, *, opener=None):
        self._opener = opener

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def identity(self, venue: dict[str, Any], locale: str = "tw") -> dict[str, Any]:
        """The list already prints the shop's own name, with its branch: no page to read."""
        return {"name": venue.get("name")}

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        """Search restaurants via ``dining.inline.app`` with server-side filters and sorting."""
        city = _city_code(query.area)
        parts: list[str] = []
        for raw in (None if city else query.area, query.keyword, search_word(query.genre, "TW"), query.dish[0] if query.dish else None):
            text = (raw or "").strip()
            if text and text not in parts:
                parts.append(text)
        term = " ".join(parts)
        lang = client.api_language(query.locale)
        target = max(1, int(query.limit or 20))
        pages = max(1, int(query.pages or 1))
        start_page = max(1, int(query.start_page or 1))
        sort_key = list_workflow.order(query)
        by_price = sort_key in ("price", "price_asc")
        server_sort = sort_key if sort_key in ("distance", "random") else None
        others = ["familyWithKids"] if query.kid_friendly else None
        has_client_filter = bool(query.min_rating or query.budget_min is not None or query.budget_max is not None)
        fetch_limit = min(50, max(target * 2, 20)) if (has_client_filter or by_price or sort_key in list_workflow.BY_RATING | list_workflow.BY_REVIEWS) else min(target, 50)

        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for page in range(start_page, start_page + pages):
            data = client.search(
                term,
                language=lang,
                page=page,
                limit=fetch_limit,
                cities=city,
                others=others,
                start_time=query.vacancy_date,
                end_time=query.vacancy_date,
                flexible_group_size=query.people if query.vacancy_date else None,
                sort_by=server_sort,
                opener=self._opener,
            )
            items = data.get("result") or []
            if not items:
                break
            for item in items:
                if not isinstance(item, dict):
                    continue
                row = _normalize_venue(item, query.locale)
                if not row.get("name") or _elsewhere(row, query.market):
                    continue
                if query.min_rating and row.get("rating") is not None and row["rating"] < query.min_rating:
                    continue
                if not normalize_price(row, "TW", provider="inline").overlaps(query.budget_min, query.budget_max):
                    continue
                key = row.get("id") or row.get("google_place_id") or row.get("url") or row["name"]
                if key in seen:
                    continue
                seen.add(key)
                rows.append(row)
            if not data.get("hasMore"):
                break

        if not rows and query.keyword and query.area and not city:
            return self.search(replace(query, area=None))  # a name need not hold the name of its city
        if by_price:
            rows.sort(key=lambda r: (r.get("price_min") is None, r.get("price_min") or 0))
        return list_workflow.ranked(rows, query)[:target]

    def detail(
        self,
        url: str,
        locale: str = "tw",
        *,
        place_id: str | None = None,
        include_menu: bool = True,
    ) -> dict[str, Any]:
        if place_id:
            preview, ok = optional(
                lambda: client.restaurant_card_preview(place_id, language=client.api_language(locale), opener=self._opener),
                None,
            )
            if ok and isinstance(preview, dict) and preview.get("name"):
                info = _normalize_venue(preview, locale)
                if include_menu:
                    info.update(self._menu_fields_for(info, preview.get("menus")))
                return info
        parsed = client.parse_booking_url(url)
        if not parsed:
            raise ValueError(f"Unsupported inline.app URL: {url!r}")
        company_id, branch_id = parsed
        target = booking_link(url, locale)
        info: dict[str, Any] = {
            "provider": "inline",
            "id": f"{company_id}/{branch_id}",
            "provider_id": f"inline:{company_id}/{branch_id}",
            "company_id": company_id,
            "branch_id": branch_id,
            "url": target,
            "booking_url": target,
            "form_url": target,
        }
        profile, profile_ok = optional(
            lambda: client.branch_profile(company_id, branch_id, language=locale, opener=self._opener),
            None,
        )
        if profile_ok and isinstance(profile, dict):
            if profile.get("fullName") or profile.get("name"):
                info["name"] = (profile.get("fullName") or profile.get("name") or "").strip()
            if profile.get("address"):
                info["address"] = profile["address"]
            if profile.get("phoneNumber"):
                info["telephone"] = profile["phoneNumber"]
            loc = profile.get("location") if isinstance(profile.get("location"), dict) else {}
            lat, lng = loc.get("lat"), loc.get("lng")
            if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
                info["geo"] = {"lat": lat, "lng": lng}
            photos = [url for raw in (profile.get("images") or []) if (url := client.photo_url(raw)) and _by_shop(url)]
            if photos:
                info["photos"] = photos
                info["photo_url"] = photos[0]
            if profile.get("cuisineTypes"):
                info["genres"] = _cuisines([profile["cuisineTypes"]] if isinstance(profile["cuisineTypes"], str) else profile["cuisineTypes"])
        if not info.get("name"):
            meta, ok = optional(lambda: client.page_metadata(company_id, branch_id, opener=self._opener), None)
            if ok and isinstance(meta, dict):
                for key in ("name", "description", "photo_url"):
                    if meta.get(key):
                        info[key] = meta[key]
        if include_menu:
            info.update(self._menu_fields_for(info))
        return info

    def _menu_fields_for(self, info: dict[str, Any], menus: Any = None) -> dict[str, Any]:
        groups = _menu_groups(menus) if menus is not None else []
        failed = False
        checked, current = None, []
        company_id, branch_id = info.get("company_id"), info.get("branch_id")
        if company_id and branch_id:
            asked = datetime.now(timezone.utc).replace(microsecond=0)
            stamp = asked.strftime("%Y-%m-%dT%H:%M:%S.000Z")
            rows, ok = optional(
                lambda: client.branch_menus(str(company_id), str(branch_id), when=stamp, opener=self._opener),
                None,
            )
            if ok:
                current = _photos_from_menu_rows(rows)
                checked = asked
                groups = _with_current_group(groups, current)
            else:
                failed = True
        return _menu_fields(groups=groups, failed=failed, partial=not (company_id and branch_id),
                            branch_url=info.get("url"), current=current, checked=checked)

    def enrich(
        self,
        venue: dict[str, Any],
        locale: str = "tw",
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict[str, Any]:
        url = venue.get("url") or venue.get("booking_url") or ""
        place_id = venue.get("google_place_id") or venue.get("place_id")
        detail = self.detail(url, locale, place_id=place_id, include_menu=menu_mode != "never")
        info = {**detail, **venue}
        if menu_mode != "never":
            for key in _MENU_DATA:
                info.pop(key, None)
                if key in detail:
                    info[key] = detail[key]
            if not detail.get("menu_photos") and venue.get("menu_photos"):
                for key in _MENU_DATA:
                    if key in venue:
                        info[key] = venue[key]
                info.update(menu_status="partial", menu_assets_partial=True)
        if menu_mode != "never" and not info.get("menu_photos"):
            info.update(self.menus(venue, locale, info))
        return info

    def gallery(self, venue: dict[str, Any], locale: str = "tw", *, categories=(1, 3, 4)) -> dict[str, Any]:
        url = venue.get("url") or venue.get("booking_url") or ""
        if isinstance(venue.get("photos"), list) and venue["photos"]:
            photos = [p for p in venue["photos"] if isinstance(p, str) and p]
            menu_photos = [p for p in (venue.get("menu_photos") or []) if isinstance(p, str) and p]
            material = venue if menu_photos else self.menus(venue, locale, venue)
            menu_photos = list(material.get("menu_photos") or [])
            out: dict[str, Any] = {"provider": "inline", "url": url, "photos": photos, "count": len(photos)}
            if menu_photos:
                out.update({key: material[key] for key in _MENU_DATA if key in material and key not in ("menus", "menu")})
            return out
        place_id = venue.get("google_place_id") or venue.get("place_id")
        info = self.detail(url, locale, place_id=place_id)
        photos = list(info.get("photos") or ([info["photo_url"]] if info.get("photo_url") else []))
        out = {"provider": "inline", "url": info.get("url") or url, "photos": photos, "count": len(photos)}
        if info.get("menu_photos"):
            out.update({key: info[key] for key in _MENU_DATA if key in info and key not in ("menus", "menu")})
        return out

    @staticmethod
    def supports_area(market: str | None, area: str | None) -> bool:
        return market == "TW" and _city_code(area) is not None

    def listing(self, query: SearchQuery) -> list[dict]:
        if query.market != "TW" or not _city_code(query.area):
            raise ValueError("inline discovery requires a supported Taiwan city")
        rows = self.search(query)
        if any(str(r.get("country") or "TW").casefold() not in ("tw", "taiwan", "台灣", "臺灣") for r in rows):
            raise ValueError("inline returned a different market")
        if any(not client.parse_booking_url(r.get("url")) for r in rows):
            raise ValueError("Unverified inline listing URL")
        return [dict(r, area_genre=f"{query.area} / {', '.join(r.get('genres') or [])}",
                     cuisine=next(iter(r.get("genres") or []), None), rating_source="google_maps")
                for r in rows if r.get("url")]

    def enrich_shortlist(self, venue, locale="tw", *, on_photos=None, **_):
        info = self.enrich(venue, locale)
        info["hero_photo_urls"] = [_card_size(p) for p in info.get("photos", [])
                                   if isinstance(p, str) and p not in (info.get("menu_photos") or ())]
        info["hero_photo_url"] = next(iter(info["hero_photo_urls"]), None)  # else the original of the list row leads
        if on_photos:
            on_photos(info["hero_photo_urls"])
        return info

    enrich_for_ranking = enrich_shortlist

    def menus(self, venue, locale="tw", info=None):
        held = info if isinstance(info, dict) else {}
        if held.get("menu_photos") and held.get("menu_status") != "partial":
            return {key: held[key] for key in _MENU_DATA if key in held}
        url = venue.get("url") or venue.get("booking_url") or held.get("url") or ""
        place_id = venue.get("google_place_id") or venue.get("place_id") or held.get("google_place_id")
        detail = self.detail(str(url), locale, place_id=place_id, include_menu=True) if url or place_id else held
        if held.get("menu_photos") and not detail.get("menu_photos"):
            return {**{key: held[key] for key in _MENU_DATA if key in held},
                    "menu_status": "partial", "menu_assets_partial": True}
        return {**{"menus": [], "menu": [], "menu_photos": [], "menu_status": "unavailable",
                   "menu_scope": "menu_photos"}, **{key: detail[key] for key in _MENU_DATA if key in detail}}

    def selected_menu(self, venue, locale="tw", info=None):
        """Recover schedule books from a preview of the same exact branch."""
        held = info if isinstance(info, dict) else {}
        result = {key: held[key] for key in _MENU_DATA if key in held}
        url = venue.get("url")
        branch = client.parse_booking_url(url)
        pid = venue.get("google_place_id") or held.get("google_place_id")
        if not branch or not pid:
            return {**result, "menu_status": "partial", "menu_assets_partial": True} if result.get("menu_photos") else result
        preview, ok = optional(lambda: client.restaurant_card_preview(
            pid, language=client.api_language(locale), opener=self._opener), None)
        if ok and isinstance(preview, dict) and preview.get("name") and preview.get("placeId") in (None, pid):
            proof = _normalize_venue(preview, locale)
            preview_branch = (proof.get("company_id"), proof.get("branch_id"))
            linked = client.parse_booking_url(proof.get("url"))
            if preview_branch == branch and linked in (None, branch) and isinstance(preview.get("menus"), dict):
                groups = _menu_groups(preview["menus"])
                current = list(held.get("menu_current_assets") or [])
                groups = _with_current_group(groups, current)
                fields = _menu_fields(groups=groups, failed=bool(held.get("_menu_failed")),
                                      partial=held.get("menu_status") in ("partial", "unavailable"),
                                      branch_url=proof.get("url") or url)
                for key in ("menu_checked_at", "menu_current_assets", "menu_current_checked_at"):
                    if key in held:
                        fields[key] = held[key]
                return fields
        # A wrong or unreadable preview does not add photos or qualify the existing set.
        return {**result, "menu_status": "partial" if result.get("menu_photos") else "unavailable",
                "menu_assets_partial": True}

    def counterpart(self, place: dict[str, Any], market: str, locale: str = "tw") -> dict[str, Any] | None:
        """What inline knows of a place on Google Maps. It uses the same place ids, so the match is exact.

        Its rating is Google's own and is left out. A place that takes no bookings here has no link."""
        pid = place.get("google_place_id")
        if not pid:
            return None
        raw = client.restaurant_card_preview(pid, language=client.api_language(locale), opener=self._opener)
        if not raw.get("name") or raw.get("placeId") not in (None, pid):
            return None
        row = _normalize_venue(raw, locale)
        bookable = client.parse_booking_url(row["url"]) is not None
        found = {"provider": "inline", "name": row["name"], "url": row["url"] if bookable else None,
                "branch_id": row["branch_id"] if bookable else None, "address": row["address"],
                "telephone": row["telephone"], "geo": row["geo"], "price_text": _price_text(raw.get("priceRange")),
                "photo_urls": [_card_size(url) for url in row.get("photos") or []][:5]}
        if row.get("menu_photos"):
            found.update({key: row[key] for key in _MENU_DATA if key in row})
            found["menu_status"] = row.get("menu_status") or "partial"
        return found

    def day_times(self, venue: dict[str, Any], day: str, people: int) -> tuple[list[str], str | None]:
        """Start times on sale for this party size, or why there are none. A failed read raises."""
        return self.day_answer(venue, day, people)[:2]

    def day_answer(self, venue: dict[str, Any], day: str, people: int) -> tuple[list[str], str | None, str | None]:
        """`day_times`, and the last day on sale when this day comes after it."""
        parsed = client.parse_booking_url(venue.get("url"))
        branch = venue.get("branch_id") or (parsed[1] if parsed else str(venue.get("id") or "").rpartition("/")[2])
        if not branch:
            return [], None, None

        def times_for(party):
            raw = client.bookable_timeslots(branch, day, people=party, opener=self._opener)
            states = {row.get("date"): row.get("status") for row in raw.get("result") or [] if isinstance(row, dict)}
            return [slot["time"] for slot in client.parse_bookable_timeslots(raw, date=day, people=party)], states
        times, states = times_for(people)
        if times:
            return times, None, None
        if state := states.get(day):
            full = state == "open" and (day_times.other_party(people, lambda two: times_for(two)[0]) or "sold_out")
            return [], full or {"closed": "closed", "booking-off": "no_booking_day"}.get(state), None
        # The answer leaves out a day after the last one on sale. All the days before it name that one.
        today = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
        rows = client.bookable_timeslots(branch, today, end_date=day, people=people, opener=self._opener).get("result") or [] if day > today else []
        last = max((row["date"] for row in rows if isinstance(row, dict) and row.get("date")), default="")
        return [], "not_open_yet" if last and day > last else None, last or None

    def seat_reads(self, venue, days, sizes, time=None):
        """One read: every start time names the party sizes that it takes, for a range of days."""
        parsed = client.parse_booking_url(venue.get("url"))
        branch = venue.get("branch_id") or (parsed[1] if parsed else str(venue.get("id") or "").rpartition("/")[2])

        def read():
            raw = client.bookable_timeslots(branch, days[0], end_date=days[-1], people=sizes, opener=self._opener)
            if not raw.get("result"):
                return {}
            found = {(day, size): {} for day in days for size in sizes}
            for slot in client.parse_bookable_timeslots(raw):
                for size in slot["party_sizes"]:
                    if (slot["date"], size) in found:
                        found[slot["date"], size][slot["time"]] = None
            return found
        return [read] if branch else []

    def seats(self, page: dict[str, Any], day: str, people: int, clock: str) -> list[str]:
        """Start times on sale that day for a page from `counterpart`."""
        return self.seats_answer(page, day, people, clock)[0]

    def seats_answer(self, page: dict[str, Any], day: str, people: int, clock: str) -> tuple[list[str], str | None]:
        return self.day_times({"branch_id": page["branch_id"]}, day, people)[:2] if page.get("branch_id") else ([], None)

    def availability_slots(self, venue: dict[str, Any], date: str, people: int = 2, locale: str = "tw") -> list[str]:
        return self.day_times(venue, date, people or 2)[0]


def booking_check(args, *, catalog: InlineCatalog | None = None) -> dict[str, Any]:
    return {**day_times.booking_check(args, catalog or InlineCatalog(), "inline"),
            "guest_booking": True, "account_required": False}


def create_catalog() -> InlineCatalog:
    """Factory called by ``providers.registry``."""
    return InlineCatalog()
