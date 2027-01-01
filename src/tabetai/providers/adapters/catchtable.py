"""Read-only Catchtable adapter backed by signed-out HTTP.

This adapter exposes Catchtable through Tabetai's ``VenueCatalog`` interface so
``--provider catchtable`` and Catchtable shop URLs resolve through
``providers.registry``. It reads ratings, reviews, photos and open seats. It
never submits, edits, or cancels bookings.
"""

from __future__ import annotations

from collections.abc import Callable
import re
import math
from typing import Any
from functools import partial

from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.domain.market_food import search_word
from tabetai.domain.market_places import aliases
from tabetai.domain.venue import SAME_BLOCK_M, distance_m, identity_conflict, same_listing
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import day_times, list_workflow
from tabetai.providers.clients import catchtable as client
from tabetai.providers.transport.cooldown import refusal
from tabetai.providers.clients.listing import passes_rating, point


def restaurant_id(value: str | None) -> str | None:
    """Return the Catchtable alias or shopRef extracted from ``value``."""
    return client.restaurant_id(value)


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS Catchtable shop URL."""
    ident = client.restaurant_id(value)
    return client.restaurant_url(ident) if ident else None  # an id that is not a plain one gets no link


def _geo(row: dict[str, Any]) -> dict[str, float] | None:
    return point(row.get("latitude"), row.get("longitude"))


def _meal_prices(detail):
    prices = detail.get("prices")
    if isinstance(prices, dict):
        for meal in ("lunch", "dinner"):
            block = prices.get(meal)
            if isinstance(block, dict):
                yield "price_" + meal, (block.get("priceMin"), block.get("priceMax"))


def _price_text(detail: dict[str, Any]) -> str | None:
    prices = detail.get("prices") if isinstance(detail.get("prices"), dict) else {}
    parts = []
    for meal in ("lunch", "dinner"):
        block = prices.get(meal) if isinstance(prices.get(meal), dict) else {}
        text = block.get("priceText")
        if isinstance(text, str) and text.strip():
            parts.append(text.strip())
            continue
        low, high = block.get("priceMin"), block.get("priceMax")
        if isinstance(low, (int, float)) and isinstance(high, (int, float)):
            parts.append(f"{int(low):,}–{int(high):,} KRW")
    return " / ".join(parts) or None


def _hours(detail: dict[str, Any]) -> str | None:
    hours = detail.get("businessHours") if isinstance(detail.get("businessHours"), dict) else {}
    schedules = hours.get("daySchedules") if isinstance(hours.get("daySchedules"), list) else []
    if not schedules:
        default = hours.get("defaultSchedule") if isinstance(hours.get("defaultSchedule"), dict) else {}
        schedules = [default] if default else []
    lines = []
    for schedule in schedules:
        if not isinstance(schedule, dict):
            continue
        label = schedule.get("dayOfWeek") or schedule.get("date")
        if schedule.get("isClosed"):
            text = " ".join(part for part in (label, "closed") if part)
            if text:
                lines.append(text)
            continue
        window = schedule.get("operationTime") if isinstance(schedule.get("operationTime"), dict) else {}
        start, end = window.get("startTime"), window.get("endTime")
        if isinstance(start, str) and isinstance(end, str):
            lines.append(" ".join(part for part in (label, f"{start}–{end}") if part))
    return " / ".join(lines) or None


def _photo_rows(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        rows = []
        for key in ("images", "list"):
            rows.extend(value.get(key) or [])
        return rows
    return []


def _photos(detail: dict[str, Any]) -> list[str]:
    photos = []
    for key in ("heroImages", "images", "shopImageList"):
        for item in _photo_rows(detail.get(key)):
            url = None
            if isinstance(item, dict):
                url = item.get("imgUrl") or item.get("originalUrl") or item.get("imageUrl") or item.get("url")
            else:
                url = item
            cleaned = client.photo_url(url)
            if cleaned and cleaned not in photos:
                photos.append(cleaned)
    preview = client.photo_url(detail.get("previewImage"))
    if preview and preview not in photos:
        photos.insert(0, preview)
    return photos


def _text(*values: Any) -> str | None:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _price_label(item: dict[str, Any]) -> str | None:
    low = item.get("minPrice") if item.get("minPrice") not in (None, "") else item.get("price")
    high = item.get("maxPrice")
    def amount(value: Any) -> str | None:
        if isinstance(value, str) and value.strip():
            text = value.strip().replace(",", "")
            return f"{int(text):,}" if text.isdigit() else None if re.fullmatch(r"-\d+", text) else value.strip()
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:  # -1 stands for a price that is not given
            return f"{int(value):,}" if int(value) == value else f"{value:,}"
        return None
    start, stop = amount(low), amount(high)
    if start and stop and start != stop:
        return f"{start}–{stop}" + (" KRW" if re.fullmatch(r"[\d,.]+", start) and re.fullmatch(r"[\d,.]+", stop) else "")
    if start or stop:
        text = start or stop
        return text + (" KRW" if re.fullmatch(r"[\d,.]+", text) else "")
    return None


def _menu_item(item: dict[str, Any], *, section: str | None = None, section_original: str | None = None) -> dict[str, Any] | None:
    name = _text(item.get("menuName"), item.get("menuNameOrigin"), item.get("name"))
    if not name:
        return None
    desc = _text(item.get("menuDesc"), item.get("menuDescOrigin"), item.get("description"))
    photo = client.photo_url(item.get("imageUrl") or item.get("imgUrl"))
    price = _price_label(item)
    def numeric(value):
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
            return value
        if isinstance(value, str) and re.fullmatch(r"\d[\d,]*", value.strip()):
            return int(value.strip().replace(",", ""))
        return None
    row = {
        "name": name,
        "description": desc,
        "desc": desc,
        "price": price,
        "price_text": price,
        "price_min": numeric(item.get("minPrice")),
        "price_max": numeric(item.get("maxPrice")),
        "currency": "KRW" if price and any(marker in price for marker in ("KRW","₩","원")) else None,
        "name_original": _text(item.get("menuNameOrigin")),
        "description_original": _text(item.get("menuDescOrigin")),
        "section_original": section_original,
        "photo_url": photo,
        "section": section,
        "source": "official_menu",
        "source_item_id": str(item["foodMenuSeq"]) if isinstance(item.get("foodMenuSeq"), (str, int)) and not isinstance(item["foodMenuSeq"], bool) else None,
    }
    return {key: value for key, value in row.items() if value not in (None, "")}


def parse_menu(payload: dict[str, Any] | None, *, localized_locale: str | None = None) -> dict[str, Any]:
    """Keep every Catchtable category, item, price, description and menu photo."""
    data = payload if isinstance(payload, dict) else {}
    categories = {}
    sections: dict[str, list[dict[str, Any]]] = {}
    for item in data.get("categoryMenuList") or []:
        if not isinstance(item, dict):
            continue
        name = _text(item.get("menuName"), item.get("menuNameOrigin"))
        seq = item.get("foodMenuSeq")
        if name and seq is not None:
            categories[str(seq)] = (name, _text(item.get("menuNameOrigin")), item.get("parentFoodMenuSeq"))
            sections.setdefault(name, [])
    flat: list[dict[str, Any]] = []
    photos: list[str] = []
    dish_photos: list[str] = []
    seen: set[Any] = set()
    rows = []
    for key in ("subMenuOfCategoryList", "noCategoryMenuList", "mainMenuList"):
        rows.extend(item for item in (data.get(key) or []) if isinstance(item, dict))
    def category_path(parent):
        path, origins, visited = [], [], set()
        translated = True
        while str(parent) in categories and str(parent) not in visited:
            visited.add(str(parent))
            label, original, parent = categories[str(parent)]
            path.insert(0, label)
            if original:
                origins.insert(0, original)
            translated = translated and bool(original and label != original)
        return (" / ".join(path) or None,
                " / ".join(origins) if origins and len(origins) == len(path) else None,
                bool(path and translated))

    for item in rows:
        section, section_original, section_translated = category_path(item.get("parentFoodMenuSeq"))
        row = _menu_item(item, section=section, section_original=section_original)
        if not row:
            continue
        # The localeCode menu endpoint publishes distinct localized and Origin
        # fields. Preserve identical/fallback values as unqualified originals;
        # do not infer the original language from the shop's country.
        if localized_locale in {"en-US", "ja-JP", "ko-KR", "zh-TW", "zh-CN"}:
            translated = []
            for raw, original, field in (("menuName", "menuNameOrigin", "name_translation"),
                                         ("menuDesc", "menuDescOrigin", "description_translation")):
                candidate, source = _text(item.get(raw)), _text(item.get(original))
                if candidate and source and candidate != source:
                    translated.append(field)
            if section_translated: translated.append("category_translation")
            if translated:
                row.update(translation_locale=localized_locale, translation_fields=translated)
        key = (str(item.get("foodMenuSeq")), row["name"].casefold(), row.get("price"),
               row.get("section"), row.get("description"), row.get("name_original"), row.get("description_original"))
        if key in seen:
            continue
        seen.add(key)
        flat.append(row)
        if section:
            sections.setdefault(section, []).append(row)
        elif "Menu" not in sections:
            sections.setdefault("Menu", []).append(row)
        else:
            sections["Menu"].append(row)
        if row.get("photo_url") and row["photo_url"] not in dish_photos:
            dish_photos.append(row["photo_url"])
    for item in data.get("menuImageList") or []:
        url = None
        if isinstance(item, dict):
            url = item.get("imageUrl") or item.get("imgUrl") or item.get("thumbUrl")
        else:
            url = item
        cleaned = client.photo_url(url)
        if cleaned and cleaned not in photos:
            photos.append(cleaned)
    books = []
    if flat or photos:
        books.append({
            "title": "Menu",
            "currency": "KRW",
            "sections": [
                {"title": title, "items": items, "sections": []}
                for title, items in sections.items() if items
            ],
        })
    loaded = bool(flat or photos)
    return {
        "dishes": flat,
        "menu": flat,
        "menus": books,
        "menu_photos": photos,
        "dish_photos": dish_photos,
        "menu_status": "loaded" if loaded else "unavailable",
        "menu_scope": "provider_menu" if flat else "menu_photos" if photos else "unavailable",
    }


def _normalize_search_row(row: dict[str, Any], area: str | None = None) -> dict[str, Any]:
    alias = row.get("alias") or row.get("shopRef")
    review = row.get("review") if isinstance(row.get("review"), dict) else {}
    category = row.get("foodKind") or row.get("mainFoodType")
    photo = client.photo_url(row.get("previewImage"))
    name = row.get("shopName") or row.get("shopNameEn") or row.get("shopNameKo")
    return {
        "provider": "catchtable",
        "provider_id": f"catchtable:{row.get('shopRef')}" if row.get("shopRef") else None,
        "id": alias,
        "shop_ref": row.get("shopRef"),
        "alias": row.get("alias"),
        "name": name,
        "korean_name": row.get("shopNameKo"),
        "name_ko": row.get("shopNameKo"),
        "url": client.restaurant_url(alias) if alias else None,
        "rating": client.parse_rating(review.get("totalScoreAvg")),
        "reviews": client.parse_count(review.get("totalCount")),
        "categories": [category] if category else [],
        "cuisine": category,
        "area_genre": f"{area} / {category}" if area and category else (category or area),
        "address": row.get("address") or row.get("address2"),
        "telephone": None,
        "geo": _geo(row),
        "photo_url": photo,
        "reviews_recent": [],
        "land_name": row.get("landName"),
    }


def _normalize_review(node: dict[str, Any]) -> dict[str, Any]:
    photos = []
    for item in node.get("photoList") or []:
        url = client.photo_url((item or {}).get("originalUrl") or (item or {}).get("reviewImgUrl") if isinstance(item, dict) else item)
        if url:
            photos.append(url)
    excerpt = node.get("reviewContent") or node.get("reviewContentOrigin")
    return {
        "id": node.get("reviewRef") or node.get("reviewSeq"),
        "rating": client.parse_rating(node.get("totalScore")),
        "author": node.get("writerDisplayName"),
        "created_at": node.get("regDate"),
        "excerpt": excerpt.strip() if isinstance(excerpt, str) and excerpt.strip() else None,
        "language": None,
        "photos": photos,
        "photo": photos[0] if photos else None,
    }


def _detail_row(detail: dict[str, Any]) -> dict[str, Any]:
    alias = detail.get("alias") or detail.get("shopRef")
    meta = detail.get("shopReviewMetaData") if isinstance(detail.get("shopReviewMetaData"), dict) else {}
    photos = _photos(detail)
    category = detail.get("foodKind")
    services = detail.get("serviceTypes")
    remote = (isinstance(services, list) and "REMOTE_WAITING_GLOBAL" in services
              and detail.get("shopStatus") == "REGISTERED" and alias)
    return {
        "provider": "catchtable",
        "provider_id": f"catchtable:{detail.get('shopRef')}" if detail.get("shopRef") else None,
        "id": alias,
        "shop_ref": detail.get("shopRef"),
        "alias": detail.get("alias"),
        "name": detail.get("shopName") or detail.get("shopNameEn") or detail.get("shopNameKo"),
        "korean_name": detail.get("shopNameKo"),
        "name_ko": detail.get("shopNameKo"),
        "url": client.restaurant_url(alias) if alias else None,
        "rating": client.parse_rating(meta.get("avgScore")),
        "reviews": client.parse_count(meta.get("reviewCount")),
        "review_counts_by_rating": [meta.get(f"score{i}Count") for i in range(1, 6)]
        if all(f"score{i}Count" in meta for i in range(1, 6)) else None,
        "categories": [category] if category else [],
        "cuisine": category,
        "address": detail.get("shopAddressKo") or detail.get("shopAddress") or detail.get("shopAddressEn"),
        "telephone": detail.get("shopPhone"),
        "geo": _geo(detail),
        "photo_url": photos[0] if photos else None,
        # Two manager originals can already require 6 MiB. Keep the rest in the gallery.
        "hero_photo_urls": [u for u in photos if "/shop/manager/images/" in u][:2],
        "photos": photos,
        "hours": _hours(detail),
        "price_text": _price_text(detail),
        **dict(_meal_prices(detail)),
        "description": detail.get("serviceDesc") or detail.get("shopIntroduce"),
        "google_place_id": detail.get("googleMapsPlaceId"),
        **({"remote_waitlist_url": client.restaurant_url(alias)} if remote and client.restaurant_url(alias) else {}),
        "reviews_recent": [],
    }


_KOREAN_PLACES = aliases("KR")


def _area_tokens(area: str | None) -> set[str]:
    raw = (area or "").strip()
    if not raw:
        return set()
    mapped = client.place_query(raw)
    tokens = {raw.casefold(), mapped.casefold()}
    if mapped.endswith("동") and len(mapped) > 1:
        tokens.add(mapped[:-1].casefold())
    if key := _KOREAN_PLACES.get(mapped.casefold()):
        tokens.add(key.replace("_", " "))
    return {token for token in tokens if token}


def _in_area(row: dict[str, Any], area: str | None) -> bool:
    tokens = _area_tokens(area)
    if not tokens:
        return True
    hay = " ".join(
        str(row.get(key) or "")
        for key in ("land_name", "landName", "address", "name", "korean_name", "shopName", "shopNameKo")
    ).casefold()
    return any(token in hay for token in tokens)


def _cuisine_tokens(words: str | None) -> set[str]:
    raw = (words or "").strip()
    if not raw:
        return set()
    mapped = client.cuisine_query(raw)
    tokens = {raw.casefold(), mapped.casefold()}
    english = {
        "라멘": ("ramen", "라멘", "拉麵", "拉面", "ラーメン"),
        "라면": ("ramen", "라면", "ramyeon", "拉麵", "拉面"),
        "초밥": ("sushi", "초밥", "스시", "壽司", "寿司"),
        "고기구이": ("bbq", "barbecue", "grill", "고기"),
        "카페": ("cafe", "café", "커피"),
        "한식": ("korean",),
        "일식": ("japanese",),
        "중식": ("chinese",),
        "양식": ("western",),
    }
    tokens.update(english.get(mapped, ()))
    return {token for token in tokens if token}


def _matches_cuisine(row: dict[str, Any], words: str | None) -> bool:
    tokens = _cuisine_tokens(words)
    if not tokens:
        return True
    hay = " ".join(
        str(row.get(key) or "")
        for key in ("cuisine", "name", "korean_name", "shopName", "shopNameKo", "foodKind")
    ).casefold()
    hay += " " + " ".join(str(item) for item in (row.get("categories") or [])).casefold()
    return any(token in hay for token in tokens)


def _area_queries(area: str | None) -> list[str]:
    place = client.place_query(area) if area else ""
    queries = []
    for item in (place, (area or "").strip(), place[:-1] if place.endswith("동") and len(place) > 1 else ""):
        if item and item not in queries:
            queries.append(item)
    return queries


def _clock(value: str | None) -> str | None:
    digits = "".join(ch for ch in (value or "") if ch.isdigit())
    if len(digits) == 3:
        digits = "0" + digits
    if len(digits) != 4:
        return None
    return f"{digits[:2]}:{digits[2:]}"


def _seoul_match(place, detail):
    """Exact Korean names and Seoul road numbers survive translated display addresses."""
    if identity_conflict(place, detail):
        return False
    apart = distance_m(place.get("geo"), detail.get("geo"))
    if apart is not None and apart > SAME_BLOCK_M:
        return False
    road = r"서울(?:특별시)?\s+([가-힣]+구)\s+([가-힣0-9·.]+[길로])\s+(\d+(?:-\d+)?)(?=\s|,|$)"
    a, b = (str(r.get("address_ko") or r.get("address") or "") for r in (place, detail))
    left, right = re.match(road, a), re.match(road, b)
    if left and right:
        if left.groups() != right.groups():
            return False
        for pattern in (r"(?:지하\s*|B)?\d+층", r"\d+호"):
            x, y = re.findall(pattern, a), re.findall(pattern, b)
            if x and y and not set(x).intersection(y):
                return False
        ko = place.get("name_ko") or place.get("korean_name") or place.get("name") or ""
        if re.search("[가-힣]", ko) and detail.get("name_ko"):
            return "".join(ko.split()) == "".join(detail["name_ko"].split())
    return same_listing(place, detail)


# `timeSlotState` of a day without a free time
_NO_TIMES = {"OK": "sold_out", "PERIOD_EXCEEDED": "not_open_yet", "NOT_OPENED_YET": "not_open_yet", "ONLINE_DISABLED": "no_online_booking"}


class CatchtableCatalog:
    """Read-only ``VenueCatalog`` implementation for Catchtable."""

    search_shows_times = False  # a list says nothing about seats
    days_probed = 1  # each day of each shop waits its turn of 0.5 s

    def __init__(self, *, opener=None):
        self._opener = opener

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        area = (query.area or "").strip()
        if not area:
            return []
        words = (query.keyword or " ".join(query.dish) or search_word(query.genre, "KR") or "").strip()
        pages = max(1, int(query.pages or 1))
        combined = client.search_text(area, words or None)

        def fits(text: str, row: dict[str, Any]) -> bool:
            asked_for_both = text == combined
            return (asked_for_both or _in_area(row, area) and _matches_cuisine(row, words)) and passes_rating(
                row, query.min_rating)

        rows = self._listed(client.search_queries(area, words or None), query.locale, area, pages=pages, keep=fits)
        # Combined and cuisine-only queries often miss a neighborhood. The area
        # list still names those shops, so keep the ones whose cuisine matches.
        if words and not rows:
            rows = self._listed(
                _area_queries(area), query.locale, area, pages=max(pages, 10), every_text=True,
                keep=lambda _, row: _in_area(row, area) and _matches_cuisine(row, words) and passes_rating(
                    row, query.min_rating))
        mark = list_workflow.genre_mark(query)
        return [{**row, **mark} for row in list_workflow.ranked(rows, query)[:list_workflow.limit(query)]]

    def _listed(self, texts, locale: str, area: str | None = None, *, pages: int = 1, every_text: bool = False,
                keep: Callable[[str, dict], bool] = lambda text, row: True) -> list[dict[str, Any]]:
        """The kept shops of the first text that finds any, or of every text. A shop counts once.

        The site says itself whether there is another page, so its page size is not used."""
        rows: dict[str, dict[str, Any]] = {}
        for text in texts:
            for page in range(pages):
                listed = client.keyword_search(text, page=page, locale=locale, opener=self._opener)
                for item in listed.get("items") or []:
                    row = _normalize_search_row(item, area)
                    key = row.get("shop_ref") or row.get("url")
                    if row.get("name") and row.get("url") and key not in rows and keep(text, row):
                        rows[key] = row
                if not listed.get("items") or not listed.get("has_next"):
                    break
            if rows and not every_text:
                break
        return list(rows.values())

    def detail(self, url: str, locale: str = "tw", *, max_review_pages: int = 1, per_page: int = 10) -> dict[str, Any]:
        ident = client.restaurant_id(url)
        if not ident:
            raise ValueError("Catchtable detail needs a shop URL, alias or shopRef")
        raw = client.shop_detail(ident, locale=locale, opener=self._opener)
        info = _detail_row(raw)
        shop_ref = raw.get("shopRef")
        reviews: list[dict[str, Any]] = []
        originals = []
        if shop_ref and int(max_review_pages) > 0:
            for page in range(int(max_review_pages)):
                batch = client.reviews(shop_ref, page=page, size=per_page, locale=locale, opener=self._opener)
                items = batch.get("items") or []
                for row in items:
                    review = _normalize_review(row)
                    reviews.append(review)
                    originals.append(dict(id=review.get("id"), text=row.get("reviewContentOrigin")))
                if not batch.get("has_next") or not items:
                    break
        if audit := audit_reviews(originals):
            info["review_integrity"] = {"catchtable": audit}
        info["reviews_recent"] = [row for row in reviews if row.get("excerpt")]
        menu = self._menu(ident, locale)
        info.update(menu)
        for url in [*(menu.get("menu_photos") or []), *(menu.get("dish_photos") or [])]:
            if url not in (info.get("photos") or []):
                info.setdefault("photos", []).append(url)
        if info.get("photos") and not info.get("photo_url"):
            info["photo_url"] = info["photos"][0]
        return info

    def menu_detail(self, url: str, locale: str = "tw") -> dict:
        return self.detail(url, locale, max_review_pages=0)

    def enrich(
        self,
        venue: dict[str, Any],
        locale: str = "tw",
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict[str, Any]:
        target = str(list_workflow.target_of(venue, "url", "id", "shop_ref"))
        info = self.detail(target, locale, max_review_pages=1, per_page=10)
        return list_workflow.with_gallery(self, info, locale, include_gallery)

    def _menu(self, ident: str, locale: str) -> dict[str, Any]:
        try:
            return parse_menu(client.shop_menu(ident, locale=locale, opener=self._opener),
                              localized_locale=client.locale_code(locale))
        except (ValueError, OSError) as error:
            if refusal(error)[0]:
                raise
            return {**parse_menu(None), "_menu_failed": True}

    def menus(self, venue: dict[str, Any], locale: str = "tw", info: dict | None = None) -> dict[str, Any]:
        target = (
            (info or {}).get("url") or (info or {}).get("id") or (info or {}).get("shop_ref")
            or venue.get("url") or venue.get("id") or venue.get("shop_ref")
        )
        ident = client.restaurant_id(str(target)) if target is not None else None
        if not ident and target is not None:
            ident = str(target)
        if not ident:
            raise ValueError("Catchtable menus need a shop URL, alias or shopRef")
        known = list_workflow.known_menu(info, "menus")
        if known is not None and not info.get("_menu_failed"):
            return {**known, "menu_scope": info.get("menu_scope") or ("provider_menu" if known["menu"] else "menu_photos" if known["menu_photos"] else "unavailable")}
        return self._menu(ident, locale)

    def gallery(self, venue: dict[str, Any], locale: str = "tw") -> dict[str, Any]:
        target = list_workflow.target_of(venue, "url", "id", "shop_ref")
        ident = client.restaurant_id(str(target)) or str(target)
        detail = venue if venue.get("photos") else _detail_row(client.shop_detail(ident, locale=locale, opener=self._opener))
        photos = list(detail.get("photos") or [])
        for url in [*(detail.get("menu_photos") or []), *(detail.get("dish_photos") or [])]:
            cleaned = client.photo_url(url)
            if cleaned and cleaned not in photos:
                photos.append(cleaned)
        shop_ref = detail.get("shop_ref")
        if shop_ref:
            scroll = None
            for _ in range(40):
                try:
                    batch = client.shop_photos(shop_ref, scroll_key=scroll, opener=self._opener)
                except (ValueError, OSError) as error:
                    if refusal(error)[0]:
                        raise
                    break
                items = batch.get("items") or []
                for item in items:
                    cleaned = client.photo_url(item.get("originalUrl") or item.get("staticThumbnailUrl") if isinstance(item, dict) else item)
                    if cleaned and cleaned not in photos:
                        photos.append(cleaned)
                next_key = batch.get("scroll_key")
                if not batch.get("has_next") or not items or next_key == scroll:
                    break
                scroll = next_key if isinstance(next_key, str) else None
                if not scroll:
                    break
        reviews = venue.get("reviews_recent") if venue.get("reviews_recent") else (
            [_normalize_review(row) for row in client.reviews(shop_ref, size=20, locale=locale, opener=self._opener).get("items") or []]
            if shop_ref else []
        )
        for item in reviews:
            for url in item.get("photos") or []:
                cleaned = client.photo_url(url)
                if cleaned and cleaned not in photos:
                    photos.append(cleaned)
        return {
            "provider": "catchtable",
            "id": detail.get("id") or ident,
            "url": detail.get("url") or client.restaurant_url(ident),
            "photos": photos,
            "count": len(photos),
        }

    def counterpart(self, place: dict[str, Any], market: str, locale: str = "tw") -> dict[str, Any] | None:
        """Catchtable's page of a known restaurant, when name and street or phone agree."""
        if market != "KR":
            return None
        names = dict.fromkeys(filter(None, (place.get("name_ko"), place.get("korean_name"), place.get("name"))))
        for row in self._listed(names, locale):
            # Apply the existing branch-distance veto before the detail request.
            apart = distance_m(place.get("geo"), row.get("geo"))
            if apart is not None and apart > SAME_BLOCK_M:
                continue
            detail = row
            if row.get("url"):
                try:
                    ident = client.restaurant_id(row["url"])
                    if not ident:
                        continue
                    raw = client.shop_detail(ident, locale=locale, opener=self._opener)
                    if row.get("shop_ref") and raw.get("shopRef") != row["shop_ref"]:
                        continue
                    detail = {**row, **_detail_row(raw), "address_ko": raw.get("shopAddressKo")}
                except (ValueError, OSError) as error:
                    if refusal(error)[0]:
                        raise
                    detail = row
            if detail.get("url") and _seoul_match(place, detail):
                # Never read a menu for an unverified candidate.
                menu = self.menus(detail, locale)
                return {
                    **menu,
                    "provider": "catchtable",
                    "name": detail.get("name"),
                    "url": detail["url"],
                    **({"remote_waitlist_url": detail["remote_waitlist_url"]} if detail.get("remote_waitlist_url") else {}),
                    "shop_ref": detail.get("shop_ref"),
                    "alias": detail.get("alias"),
                    "address": detail.get("address"),
                    "telephone": detail.get("telephone"),
                    "geo": detail.get("geo"),
                    "rating": detail.get("rating"),
                    "reviews": detail.get("reviews"),
                    "price_text": detail.get("price_text"),
                    "photo_urls": list(detail.get("photos") or ([detail["photo_url"]] if detail.get("photo_url") else []))[:5],
                }
        return None

    def day_times(self, venue: dict[str, Any], day: str, people: int, clock: str = "19:00") -> tuple[list[str], str | None]:
        """Start times on sale for this party size, or why there are none. A failed read raises."""
        shop_ref = venue.get("shop_ref")
        if not shop_ref:
            ident = client.restaurant_id(str(list_workflow.target_of(venue, "url", "id")))
            if not ident:
                return [], None
            shop_ref = client.shop_detail(ident, opener=self._opener)["shopRef"]
        raw = client.time_slots(shop_ref, day=day, people=people, clock=clock, opener=self._opener)
        times = [stamp for slot in raw.get("timeSlotList") or []
                 if isinstance(slot, dict) and slot.get("isAvailable") and (stamp := _clock(slot.get("time")))]
        if raw.get("timeSlotState") == "PERSON_COUNT_OUT_OF_RANGE":
            return [], "party_too_small" if people < 2 else "party_too_large"
        return times, None if times else _NO_TIMES.get(raw.get("timeSlotState"))

    def seat_reads(self, venue, days, sizes, time=None):
        """Its calendar names the party sizes that each day still takes, so only those are asked for their times."""
        shop_ref = venue.get("shop_ref") or client.shop_detail(client.restaurant_id(str(list_workflow.target_of(venue, "url", "id"))), opener=self._opener)["shopRef"]
        rows = {row.get("date"): row for row in client.day_slots(shop_ref, opener=self._opener).get("daySlotList") or [] if isinstance(row, dict)}
        taken = {day: rows[day].get("availablePersonCounts") or [] for day in days if day in rows}
        cells = [(day, size) for size in sizes for day in days[:7] if size in taken.get(day, ())]

        def read(day, size):
            return {(day, size): dict.fromkeys(self.day_times({"shop_ref": shop_ref}, day, size)[0])}
        return [lambda: {(day, size): {} for day, open_to in taken.items() for size in sizes if size not in open_to},
                *(partial(read, *cell) for cell in cells[:36])]

    def seats(self, page: dict[str, Any], day: str, people: int, clock: str) -> list[str]:
        """Start times on sale that day for a page from `counterpart`."""
        return self.seats_answer(page, day, people, clock)[0]

    def seats_answer(self, page: dict[str, Any], day: str, people: int, clock: str) -> tuple[list[str], str | None]:
        return self.day_times({"shop_ref": page["shop_ref"]}, day, people, clock or "19:00")[:2] if page.get("shop_ref") else ([], None)

    def availability_slots(self, venue: dict[str, Any], date: str, people: int = 2, locale: str = "tw") -> list[str]:
        return self.day_times(venue, date, people or 2)[0]


def booking_check(args, *, catalog: CatchtableCatalog | None = None) -> dict[str, Any]:
    return day_times.booking_check(args, catalog or CatchtableCatalog(), "catchtable")


def create_catalog() -> CatchtableCatalog:
    """Factory called by ``providers.registry``."""
    return CatchtableCatalog()
