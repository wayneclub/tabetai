"""Read-only Tripadvisor adapter backed by pure-HTTP GraphQL persisted queries.

This adapter exposes Tripadvisor through Tabetai's ``VenueCatalog`` interface
so ``--provider tripadvisor`` and Tripadvisor restaurant URLs resolve through
``providers.registry``. It never submits, edits, or cancels bookings.
"""

from __future__ import annotations

import base64
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Any

from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.domain.review_capture import sample_capture
from tabetai.domain.review_topics import for_venue as venue_topics
from tabetai.domain.market_places import aliases
from tabetai.domain.market_food import search_word
from tabetai.domain.values import clean_html
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters.list_workflow import (
    BY_RATING, BY_REVIEWS, limit, order, ranked, target_of, with_gallery,
)
from tabetai.providers.adapters.review_list import ReviewList
from tabetai.providers.clients import tripadvisor as client
from tabetai.providers.transport.cooldown import refusal
from tabetai.providers.clients.listing import passes_rating

WEB_BASE = "https://www.tripadvisor.com"


def restaurant_id(value: str | None) -> str | None:
    """Return the numeric Tripadvisor location id extracted from ``value``."""
    return client.location_id(value)


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS Tripadvisor restaurant URL."""
    if not isinstance(value, str) or not value:
        return None
    if value.startswith("https://") or value.startswith("/"):
        return client.restaurant_url(value)
    location = client.location_id(value)
    if not location:
        return None
    geo = client.geo_id(value) or "0"
    return f"{WEB_BASE}/Restaurant_Review-g{geo}-d{location}-Reviews.html"


def _cuisines(row: dict[str, Any]) -> list[str]:
    items = ((row.get("cuisines") or {}).get("items") or [])
    names = []
    for item in items:
        name = ((item or {}).get("tag") or {}).get("localizedName")
        if isinstance(name, str) and name.strip():
            names.append(name.strip())
    return names


def _price(row: dict[str, Any]) -> str | None:
    items = ((row.get("priceTypes") or row.get("price_types") or {}).get("items") or [])
    if items and isinstance(items[0], dict):
        return items[0].get("secondaryName") or items[0].get("secondary_name")
    return None


def _rating_pair(row: dict[str, Any]) -> tuple[float | None, int | None]:
    summary = row.get("reviewRatingAndCount") or row.get("reviewSummary") or {}
    data = summary.get("responseData") if isinstance(summary, dict) else None
    source = data if isinstance(data, dict) else summary if isinstance(summary, dict) else {}
    rating = source.get("rating")
    count = source.get("count")
    return (rating if isinstance(rating, (int, float)) else None,
            count if isinstance(count, int) else None)


def _geo(row: dict[str, Any]) -> dict[str, float] | None:
    point = ((row.get("location") or {}).get("geoPoint") or {})
    lat, lng = point.get("latitude"), point.get("longitude")
    if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
        return {"lat": lat, "lng": lng}
    return None


def _thumb(row: dict[str, Any]) -> str | None:
    photo = ((row.get("thumbnail") or {}).get("photo") or row.get("thumbnail") or {})
    template = ((photo.get("photoSizeDynamic") or {}).get("urlTemplate")
                if isinstance(photo, dict) else None)
    return client.photo_url(template)


def _snippets(row: dict[str, Any]) -> list[dict[str, Any]]:
    reviews = ((row.get("reviewSnippetsV2") or {}).get("reviews") or [])
    out = []
    for item in reviews:
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        if isinstance(text, str) and text:
            out.append({"rating": None, "excerpt": text})
    return out


def _normalize_list_row(row: dict[str, Any]) -> dict[str, Any]:
    location = row.get("locationId")
    url = client.restaurant_url(((row.get("detailPageRoute") or {}).get("url")))
    rating, reviews = _rating_pair(row)
    contact = ((row.get("taLocation") or {}).get("contact") or {})
    address = ((contact.get("streetAddress") or {}).get("fullAddress"))
    phone = contact.get("telephone")
    return {
        "provider": "tripadvisor",
        "provider_id": f"tripadvisor:{location}" if location else None,
        "locationId": location,
        "name": row.get("name"),
        "name_en": row.get("name"),
        "url": url,
        "rating": rating,
        "reviews": reviews,
        "price_range": _price(row),
        "categories": _cuisines(row),
        "address": address if isinstance(address, str) and address else None,
        "telephone": phone if isinstance(phone, str) and phone else None,
        "geo": _geo(row),
        "photo_url": _thumb(row),
        "hours": _hours(row.get("openHours") or row.get("open_hours")),
        "reviews_recent": _snippets(row),
    }


def _normalize_search_hit(hit: dict[str, Any]) -> dict[str, Any]:
    details = hit.get("details") or {}
    location = hit.get("locationId") or details.get("locationId")
    rating, reviews = _rating_pair(details)
    hierarchy = (((details.get("locationV2") or {}).get("names") or {}).get("longOnlyHierarchyTypeaheadV2"))
    template = ((details.get("thumbnail") or {}).get("photoSizeDynamic") or {}).get("urlTemplate")
    return {
        "provider": "tripadvisor",
        "provider_id": f"tripadvisor:{location}" if location else None,
        "locationId": location,
        "name": details.get("localizedName"),
        "name_en": details.get("localizedName"),
        "url": client.restaurant_url(details.get("defaultUrl")),
        "rating": rating,
        "reviews": reviews,
        "address": hierarchy if isinstance(hierarchy, str) and hierarchy else None,
        "telephone": None,
        "geo": None,
        "geoId": client.geo_id(details.get("defaultUrl")),
        "photo_url": client.photo_url(template),
        "reviews_recent": [],
    }


def _normalize_review(node: dict[str, Any]) -> dict[str, Any]:
    profile = node.get("userProfile") or {}
    translation = node.get("translationInfo") or {}
    return {
        "id": node.get("id"),
        "rating": node.get("rating"),
        "author": profile.get("displayName"),
        "created_at": node.get("publishedDate"),
        "excerpt": node.get("text"),
        "title": node.get("title"),
        "language": translation.get("originalLanguage"),
    }


def _normalize_detail(
    detail: dict[str, Any],
    *,
    content: dict[str, Any] | None = None,
    ratings: dict[str, Any] | None = None,
    reviews: list[dict[str, Any]] | None = None,
    url: str | None = None,
) -> dict[str, Any]:
    info = ((content or {}).get("detail") or {}).get("info") or {}
    location = info.get("locationId") or client.location_id(url)
    page = url or client.restaurant_url(((detail.get("detailPageRoute") or {}).get("url")))
    page = page or client.restaurant_url(((info.get("primaryRoute") or {}).get("url")))
    rating, count = _rating_pair({"reviewRatingAndCount": (content or {}).get("reviewRatingAndCount")})
    if ratings:
        rating = ratings.get("overallRating", rating)
        count = ratings.get("reviewCount", count)
    if rating is None or count is None:
        pair = _rating_pair(detail)
        rating = rating if rating is not None else pair[0]
        count = count if count is not None else pair[1]
    photo = ((((content or {}).get("primaryMedia") or {}).get("photo") or {}).get("photoSizeDynamic") or {})
    hours = _hours(detail.get("open_hours") or detail.get("openHours"))
    english = detail.get("name") or info.get("localizedName")
    records = [dict(id=r.get("id"), text=r.get("text"), published_at=r.get("publishedDate"))
               for r in reviews or [] if (r.get("translationInfo") or {}).get("translationType") == "NONE"]
    returned = info.get("locationId") or detail.get("locationId")
    requested = client.location_id(url) if url else None
    verified = bool(returned and requested and str(returned) == str(requested))
    capture = sample_capture("tripadvisor", records, basis="native_review_sample", branch_verified=verified)
    sample_row = dict(provider="tripadvisor", provider_id=f"tripadvisor:{returned}") if verified else {}
    topics = venue_topics("tripadvisor", sample_row, sample_row, records) if verified else None
    return {
        **({"review_integrity": {"tripadvisor": audit}} if (audit := audit_reviews(records)) else {}),
        **({"_review_capture": [capture]} if capture else {}),
        **({"review_topics": [topics]} if topics else {}),
        "provider": "tripadvisor",
        "provider_id": f"tripadvisor:{location}" if location else None,
        "locationId": location,
        "name": english,
        "name_en": english,
        "url": page,
        "rating": rating,
        "reviews": count,
        "price_range": _price(detail),
        "categories": _cuisines(detail),
        "address": detail.get("localizedRealtimeAddress"),
        "telephone": detail.get("telephone"),
        "geo": None,
        "photo_url": client.photo_url(photo.get("urlTemplate")),
        "description": clean_html(detail.get("description")) or None,
        "hours": hours,
        "reviews_recent": [_normalize_review(row) for row in reviews or []],
        "review_counts_by_rating": (ratings or {}).get("reviewCountByRating"),
        "sub_ratings": (ratings or {}).get("subratings") or detail.get("sub_ratings"),
    }


_DAY_LABELS = (
    ("mon", "Mon"), ("tue", "Tue"), ("wed", "Wed"), ("thu", "Thu"),
    ("fri", "Fri"), ("sat", "Sat"), ("sun", "Sun"),
)


def _clock(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    return value[:5] if len(value) >= 5 and value[2] == ":" else value


def _hours(value: Any) -> str | None:
    """Turn Tripadvisor's hours object into a short weekly line."""
    if isinstance(value, str) and value.strip():
        return value.strip()
    if not isinstance(value, dict):
        return None
    schedule = value.get("schedule") or value.get("localized_schedule")
    if isinstance(schedule, dict) and schedule:
        parts = []
        for key, label in _DAY_LABELS:
            slots = schedule.get(key) or []
            ranges = []
            for slot in slots:
                if not isinstance(slot, dict):
                    continue
                opened, closed = _clock(slot.get("open_time")), _clock(slot.get("close_time"))
                if opened and closed:
                    ranges.append(f"{opened}-{closed}")
            parts.append(f"{label} {', '.join(ranges)}" if ranges else f"{label} closed")
        return "; ".join(parts)
    status = value.get("openStatusText") or value.get("open_status_text")
    return status.strip() if isinstance(status, str) and status.strip() else None


def _display_name(localized: str | None, english: str | None) -> str | None:
    """Keep a real localized name, and drop the place glued onto English (台灣Yangtse River)."""
    text = (localized or "").strip()
    base = (english or "").strip()
    if text.startswith("日本") and text[2:].isascii():
        text = text[2:].strip()
    if base and base.isascii() and text.endswith(base) and not text[:-len(base)].isascii():
        text = base
    return text or base or None


def _same_id(left: Any, right: Any) -> bool:
    return left is not None and right is not None and str(left) == str(right)


def _merge_facts(row: dict[str, Any], facts: dict[str, Any]) -> None:
    """Copy list or detail facts onto a thinner search hit."""
    if facts.get("telephone") and not row.get("telephone"):
        row["telephone"] = facts["telephone"]
    if facts.get("address"):
        row["address"] = facts["address"]
    if facts.get("geo") and not row.get("geo"):
        row["geo"] = facts["geo"]
    if facts.get("categories") and not row.get("categories"):
        row["categories"] = facts["categories"]
    if facts.get("price_range") and not row.get("price_range"):
        row["price_range"] = facts["price_range"]
    if facts.get("photo_url") and not row.get("photo_url"):
        row["photo_url"] = facts["photo_url"]
    if facts.get("reviews_recent") and not row.get("reviews_recent"):
        row["reviews_recent"] = facts["reviews_recent"]
    if facts.get("name") and not row.get("name"):
        row["name"] = facts["name"]


def _hydrate_rows(
    rows: list[dict[str, Any]],
    geo: int,
    locale: str,
    opener,
    limit: int,
    *,
    need_tags: bool = False,
) -> None:
    """Fill phone, street address and coordinates that keyword hits omit."""
    if not rows:
        return
    listed = client.list_restaurants(geo, locale=locale, limit=30, opener=opener)
    by_id = {
        item.get("locationId"): _normalize_list_row(item)
        for item in listed.get("restaurants") or []
        if isinstance(item, dict)
    }
    missing: list[dict[str, Any]] = []
    for row in rows:
        extra = next((facts for ident, facts in by_id.items() if _same_id(ident, row.get("locationId"))), None)
        if extra:
            _merge_facts(row, extra)
            if extra.get("hours") and not row.get("hours"):
                row["hours"] = extra["hours"]
            if extra.get("name_en") and not row.get("name_en"):
                row["name_en"] = extra["name_en"]
        if row.get("geo") is None or row.get("telephone") is None or need_tags:
            missing.append(row)
    workers = min(5, max(1, len(missing)))
    targets = missing[: max(1, int(limit))]
    if targets:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            overview_job = pool.map(lambda row: _apply_overview(row, locale, opener), targets)
            cards_job = pool.submit(_fill_from_cards, rows, geo, locale, opener)
            list(overview_job)
            cards_job.result()
    else:
        _fill_from_cards(rows, geo, locale, opener)


def _overview_facts(payload: dict[str, Any], locale: str) -> dict[str, Any]:
    location = payload.get("location") or {}
    contact = payload.get("contact") or {}
    lat, lng = location.get("latitude"), location.get("longitude")
    geo = None
    if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
        geo = {"lat": lat, "lng": lng}
    tag_texts = ((payload.get("detailCard") or {}).get("tagTexts") or {})
    tags = ((tag_texts.get("cuisines") or {}).get("tags") or [])
    categories = [tag.get("tagValue") for tag in tags if isinstance(tag, dict) and tag.get("tagValue")]
    price_tags = ((tag_texts.get("priceRange") or {}).get("tags") or [])
    price = price_tags[0].get("tagValue") if price_tags and isinstance(price_tags[0], dict) else None
    meal_tags = [tag for tag in ((tag_texts.get("meals") or {}).get("tags") or []) if isinstance(tag, dict)]
    feature_tags = [tag for tag in ((tag_texts.get("features") or {}).get("tags") or []) if isinstance(tag, dict)]
    meals = [tag.get("tagValue") for tag in meal_tags if tag.get("tagValue")]
    features = [tag.get("tagValue") for tag in feature_tags if tag.get("tagValue")]
    meal_ids = [tag.get("tagId") for tag in meal_tags if isinstance(tag.get("tagId"), int)]
    feature_ids = [tag.get("tagId") for tag in feature_tags if isinstance(tag.get("tagId"), int)]
    rating = ((payload.get("rating") or {}).get("primaryRating"))
    reviews = ((payload.get("rating") or {}).get("reviewCount"))
    name = payload.get("name")
    if isinstance(name, str) and "," in name:
        name = name.split(",", 1)[0].strip()
    return {
        "name": name if isinstance(name, str) and name.strip() else None,
        "telephone": contact.get("phone") if isinstance(contact.get("phone"), str) else None,
        "address": contact.get("address") if isinstance(contact.get("address"), str) else None,
        "geo": geo,
        "categories": categories,
        "price_range": price,
        "rating": rating if isinstance(rating, (int, float)) else None,
        "reviews": reviews if isinstance(reviews, int) else None,
        "neighborhood": location.get("neighborhood") if isinstance(location.get("neighborhood"), str) else None,
        "meals": [meal for meal in meals if isinstance(meal, str) and meal],
        "features": [feature for feature in features if isinstance(feature, str) and feature],
        "meal_ids": meal_ids,
        "feature_ids": feature_ids,
    }


def _merge_overview(row: dict[str, Any], payload: dict[str, Any], locale: str) -> None:
    facts = _overview_facts(payload, locale)
    _merge_facts(row, facts)
    if facts.get("geo"):
        row["geo"] = facts["geo"]
    if facts.get("telephone"):
        row["telephone"] = facts["telephone"]
    if facts.get("address"):
        row["address"] = facts["address"]
    display = _display_name(facts.get("name"), row.get("name_en") or row.get("name"))
    if display and row.get("_localize_name"):
        row["name"] = display
    if facts.get("categories") and client.overview_base(locale) != client.WEB_BASE:
        row["categories"] = facts["categories"]
    if facts.get("rating") is not None and row.get("rating") is None:
        row["rating"] = facts["rating"]
    if facts.get("reviews") is not None and row.get("reviews") is None:
        row["reviews"] = facts["reviews"]
    if facts.get("meals"):
        row["meals"] = facts["meals"]
    if facts.get("meal_ids"):
        row["meal_ids"] = facts["meal_ids"]
    if facts.get("features"):
        row["features"] = facts["features"]
    if facts.get("feature_ids"):
        row["feature_ids"] = facts["feature_ids"]
    if facts.get("features") or facts.get("feature_ids"):
        row["card_accepted"] = _accepts_card(row)


def _apply_overview(row: dict[str, Any], locale: str, opener) -> None:
    location = row.get("locationId")
    if not location:
        return
    try:
        payload = client.restaurant_overview(int(location), locale=locale, opener=opener)
    except (OSError, RuntimeError, ValueError) as error:
        if refusal(error)[0]:
            raise
        return
    _merge_overview(row, payload, locale)


def _card_hours(card: dict[str, Any]) -> str | None:
    return _hours(card.get("open_hours") or card.get("openHours"))


def _fill_from_cards(rows: list[dict[str, Any]], geo: int, locale: str, opener) -> None:
    """Copy hours and card facts from GraphQL detail batches of five."""
    missing = [row for row in rows if row.get("locationId") and not row.get("hours")]
    if not missing:
        return
    cards: dict[int, dict[str, Any]] = {}
    pairs = [(int(row["locationId"]), int(row.get("geoId") or geo)) for row in missing]
    for start in range(0, len(pairs), 5):
        try:
            cards.update(client.restaurant_cards(pairs[start:start + 5], locale=locale, opener=opener))
        except (OSError, RuntimeError, ValueError) as error:
            if refusal(error)[0]:
                raise
            continue
    for row in missing:
        card = cards.get(int(row["locationId"]))
        if not card:
            continue
        hours = _card_hours(card)
        if hours:
            row["hours"] = hours
        if card.get("telephone") and not row.get("telephone"):
            row["telephone"] = card["telephone"]
        address = card.get("localizedRealtimeAddress")
        if isinstance(address, str) and address and not row.get("address"):
            row["address"] = address
        meals = ((card.get("meal_types") or {}).get("items") or [])
        meal_ids = [item.get("id") for item in meals if isinstance(item, dict) and isinstance(item.get("id"), int)]
        if meal_ids and not row.get("meal_ids"):
            row["meal_ids"] = meal_ids
            row["meals"] = [
                ((item.get("tag") or {}).get("localizedName"))
                for item in meals if isinstance(item, dict) and (item.get("tag") or {}).get("localizedName")
            ]
        dining = ((card.get("dining_options") or {}).get("items") or [])
        feature_ids = [item.get("id") for item in dining if isinstance(item, dict) and isinstance(item.get("id"), int)]
        if feature_ids and not row.get("feature_ids"):
            row["feature_ids"] = feature_ids
            row["features"] = [
                ((item.get("tag") or {}).get("localizedName"))
                for item in dining if isinstance(item, dict) and (item.get("tag") or {}).get("localizedName")
            ]
            row["card_accepted"] = _accepts_card(row)


def _amount_text(value: Any) -> str:
    text = str(value if value is not None else "").strip().replace(",", "")
    if not text:
        return ""
    try:
        number = float(text)
    except ValueError:
        return str(value).strip()
    if number.is_integer():
        return str(int(number))
    return text


def _price_text(prices: Any, currency: str | None) -> str | None:
    parts = []
    for item in prices or []:
        if not isinstance(item, dict):
            continue
        amount = _amount_text(item.get("price"))
        top = _amount_text(item.get("maxprice"))
        label = str(item.get("title") or "").strip()
        unit = str(item.get("unit") or "").strip()
        if not amount and not top:
            continue
        text = f"{amount}-{top}" if amount and top else (amount or top)
        if currency:
            text = f"{text} {currency}"
        if unit:
            text = f"{text}/{unit}"
        if label:
            text = f"{label} {text}"
        parts.append(text)
    return "; ".join(parts) or None


def _price_jpy(prices: Any, currency: str | None) -> int | None:
    """A range or multi-size table is not one unqualified yen price."""
    if (currency or "").strip().upper() != "JPY":
        return None
    entries = [p for p in prices or [] if isinstance(p, dict)]
    if len(entries) != 1:
        return None
    item = entries[0]
    if any(item.get(k) not in (None, "") for k in ("maxprice", "title", "unit")):
        return None
    text = str(item.get("price") if item.get("price") is not None else "").strip().replace(",", "")
    if not re.fullmatch(r"\d+(?:\.0+)?", text):
        return None
    return int(text.split(".")[0])


def _menu_items(section: dict[str, Any], *, book: str | None, currency: str | None, path: list[str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    title = str(section.get("title") or "").strip() or None
    description = clean_html(section.get("description")) or None
    here = path + ([title] if title else [])
    items = []
    flat = []
    for item in section.get("items") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("title") or item.get("name") or "").strip()
        if not name:
            continue
        price = _price_text(item.get("prices"), currency)
        desc = clean_html(item.get("description")) or None
        yen = _price_jpy(item.get("prices"), currency)
        source_prices = [{k: v for k, v in entry.items() if k in ("title", "price", "maxprice", "unit")
                          and isinstance(v, (str, int, float))} for entry in item.get("prices") or [] if isinstance(entry, dict)]
        variants = []
        for entry in source_prices:
            displayed = _price_text([entry], currency)
            if displayed:
                variants.append({"name": entry.get("title") or None, "price_text": displayed,
                                 "currency": currency, "price_original": str(entry.get("price")) if entry.get("price") is not None else None,
                                 "price_max": entry.get("maxprice") or None, "unit": entry.get("unit") or None})
        row = {
            "name": name, "name_original": name, "description": desc, "desc": desc, "price": price,
            "price_jpy": yen, "prices": source_prices,
        }
        items.append(row)
        flat.append({
            **row,
            "price_text": price,
            "variations": variants if len(variants) > 1 or any(v.get("name") or v.get("unit") or v.get("price_max") for v in variants) else [],
            "currency": currency,
            "section": " / ".join(here) if here else None,
            "section_note": description,
            "menu": book,
        })
    children = []
    for child in section.get("sections") or []:
        if not isinstance(child, dict):
            continue
        nested, nested_flat = _menu_items(child, book=book, currency=currency, path=here)
        children.append(nested)
        flat.extend(nested_flat)
    return ({"title": title, "description": description, "items": items, "sections": children}, flat)


def _menu_value(value):
    """Decode wrapped menu fields only when both three-character tags exist."""
    if isinstance(value, list):
        return [_menu_value(v) for v in value]
    if isinstance(value, dict):
        return {k: _menu_value(v) for k, v in value.items()}
    if isinstance(value, str) and len(value) >= 12:
        try:
            raw = base64.b64decode(value, validate=True).decode("utf-8")
        except ValueError:
            return value
        match = re.fullmatch(r"[a-zA-Z0-9]{3}_(.*)_[a-zA-Z0-9]{3}", raw, re.S)
        if match:
            return match[1]
    return value


def parse_menus(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Keep every Tripadvisor menu book, nested section and item."""
    data = payload if isinstance(payload, dict) else {}
    books = []
    flat: list[dict[str, Any]] = []
    for book in _menu_value((data.get("providerMenuData") or {}).get("menu") or []):
        if not isinstance(book, dict):
            continue
        title = str(book.get("title") or "").strip() or None
        currency = str(book.get("currency") or "").strip() or None
        sections = []
        for section in book.get("sections") or []:
            if not isinstance(section, dict):
                continue
            parsed, rows = _menu_items(section, book=title, currency=currency, path=[])
            sections.append(parsed)
            flat.extend(rows)
        books.append({"title": title, "currency": currency, "sections": sections})
    menu_url = data.get("externalMenuUrl")
    menu_url = menu_url.strip() if isinstance(menu_url, str) and menu_url.strip() else None
    return {
        "menu_url": menu_url,
        "official_menu_url": menu_url,
        "menus": books,
        "menu": flat,
        "menu_status": "loaded" if flat else "partial" if menu_url else "unavailable",
        "menu_scope": "provider_menu" if flat else "menu_link" if menu_url else "unavailable",
    }


_MEAL_IDS = {"breakfast": 10597, "lunch": 10598, "dinner": 10599, "brunch": 10606}
_MEAL_WORDS = {
    "breakfast": ("breakfast", "早餐", "아침", "อาหารเช้า", "朝食"),
    "brunch": ("brunch", "早午餐", "브런치", "บรันช์", "ブランチ"),
    "lunch": ("lunch", "午餐", "점심", "อาหารกลางวัน", "ランチ"),
    "dinner": ("dinner", "晚餐", "저녁", "อาหารเย็น", "ディナー", "夕食"),
}
_CARD_FEATURE_ID = 11780
_CARD_WORDS = ("credit card", "信用卡", "신용카드", "บัตรเครดิต", "クレジットカード")


def _accepts_card(row: dict[str, Any]) -> bool:
    if _CARD_FEATURE_ID in (row.get("feature_ids") or []):
        return True
    features = [str(item).lower() for item in row.get("features") or []]
    return any(word in feature for feature in features for word in _CARD_WORDS)


def _matches_meal(row: dict[str, Any], meal: str | None) -> bool:
    wanted = (meal or "").strip().lower()
    if not wanted:
        return True
    meal_id = _MEAL_IDS.get(wanted)
    ids = row.get("meal_ids") or []
    if meal_id and ids:
        return meal_id in ids
    meals = [str(item).lower() for item in row.get("meals") or []]
    if not meals:
        return True
    labels = _MEAL_WORDS.get(wanted, (wanted,))
    return any(label in item for item in meals for label in labels)


# Match the requested area, not just a parent city. Umeda resolves to
# Osaka on the provider, so require district evidence on each row below.
_GEO_IDS = {
    "MY": {"kuala_lumpur": 298570}, "ID": {"jakarta": 294229, "bali": 294226},
    "VN": {"hanoi": 293924, "ho_chi_minh_city": 293925},
    "PH": {"manila": 298573},
    "JP": {"tokyo": 298184, "ginza": 14129573, "osaka": 298566, "umeda": 298566, "kyoto": 298564},
    "US": {"nyc": 60763, "la": 32655}, "TW": {"taipei": 293913, "taichung": 297910, "kaohsiung": 297908},
    "KR": {"seoul": 294197, "busan": 297884},
    "GB": {"london": 186338}, "AU": {"sydney": 255060}, "FR": {"paris": 187147},
    "HK": {"hong_kong": 294217}, "SG": {"singapore": 294265}, "TH": {"bangkok": 293916, "chiang_mai": 293917, "phuket": 293920},
}
_GEOS = {(market, word): codes[key] for market, codes in _GEO_IDS.items()
         for word, key in aliases(market, codes).items()}


# These cities have listings but no local holiday calendar. Keep their
# geography scoped to discovery until calendar coverage is available.
# Check a new id by the addresses it lists: a lookup of "Nice, France" gave a resort in Florida.
for _market, _area_id, _spellings in (
    ("CA", 155019, ("Toronto", "多倫多", "多伦多", "トロント", "토론토")),
    ("CN", 294212, ("Beijing", "北京", "北京市", "베이징")),
    ("IT", 187791, ("Rome", "Roma", "羅馬", "罗马", "ローマ", "로마")),
    ("CA", 154943, ("Vancouver", "溫哥華", "温哥华", "バンクーバー", "밴쿠버")),
    ("US", 60713, ("San Francisco", "舊金山", "旧金山", "サンフランシスコ", "샌프란시스코")),
    ("US", 35805, ("Chicago", "芝加哥", "シカゴ", "시카고")),
    ("AU", 255100, ("Melbourne", "墨爾本", "墨尔本", "メルボルン", "멜버른")),
    ("CN", 308272, ("Shanghai", "上海", "上海市", "상하이")),
    ("IT", 187849, ("Milan", "Milano", "米蘭", "米兰", "ミラノ", "밀라노")),
    ("ES", 187514, ("Madrid", "馬德里", "马德里", "マドリード", "마드리드")),
    ("DE", 187323, ("Berlin", "柏林", "ベルリン", "베를린")),
    ("NL", 188590, ("Amsterdam", "阿姆斯特丹", "アムステルダム", "암스테르담")),
    ("BE", 188644, ("Brussels", "Bruxelles", "布魯塞爾", "布鲁塞尔", "ブリュッセル", "브뤼셀")),
    ("CH", 188113, ("Zurich", "Zürich", "蘇黎世", "苏黎世", "チューリッヒ", "취리히")),
    ("PT", 189158, ("Lisbon", "Lisboa", "里斯本", "リスボン", "리스본")),
    ("AT", 190454, ("Vienna", "Wien", "維也納", "维也纳", "ウィーン", "빈")),
    ("SE", 189852, ("Stockholm", "斯德哥爾摩", "斯德哥尔摩", "ストックホルム", "스톡홀름")),
    ("PL", 274856, ("Warsaw", "Warszawa", "華沙", "华沙", "ワルシャワ", "바르샤바")),
    ("US", 55711, ("Dallas", "Dallas, TX", "達拉斯", "达拉斯", "ダラス", "댈러스")),
    ("US", 30196, ("Austin", "Austin, TX", "奧斯汀", "奥斯汀")),
    ("US", 56003, ("Houston", "Houston, TX", "休士頓", "休斯敦")),
    ("US", 60898, ("Atlanta", "Atlanta, GA", "亞特蘭大", "亚特兰大")),
    ("US", 60795, ("Philadelphia", "Philadelphia, PA", "費城", "费城")),
    ("US", 33388, ("Denver", "Denver, CO", "丹佛")),
    ("US", 55229, ("Nashville", "Nashville, TN", "納許維爾", "纳什维尔")),
    ("US", 60864, ("New Orleans", "New Orleans, LA", "紐奧良", "新奥尔良")),
    ("US", 52024, ("Portland", "Portland, OR", "波特蘭", "波特兰")),
    ("US", 31350, ("Scottsdale", "Scottsdale, AZ")),
    ("US", 54171, ("Charleston", "Charleston, SC", "查爾斯頓")),
    ("US", 43323, ("Minneapolis", "Minneapolis, MN", "明尼亞波利斯", "明尼阿波利斯")),
    ("US", 34515, ("Orlando", "Orlando, FL", "奧蘭多", "奥兰多")),
    ("TW", 304163, ("Taitung", "台東", "臺東", "台東市", "臺東市", "台东")),
    ("TW", 297904, ("Chiayi", "嘉義", "嘉義市", "嘉义")),
    ("TW", 608526, ("Yilan", "宜蘭", "宜蘭縣", "宜兰")),
    ("SE", 189894, ("Gothenburg", "Göteborg", "哥德堡")),
    ("BE", 188636, ("Antwerp", "Antwerpen", "安特衛普", "安特卫普")),
    ("BE", 188666, ("Ghent", "Gent", "根特")),
    ("GB", 186534, ("Glasgow", "格拉斯哥")),
    ("IT", 187855, ("Turin", "Torino", "杜林", "都靈", "都灵")),
    ("KR", 297889, ("Incheon", "仁川", "인천")),
    ("FR", 187265, ("Lyon", "里昂", "リヨン", "리옹")),
    ("FR", 187234, ("Nice", "尼斯", "ニース", "니스")),
    ("FR", 187253, ("Marseille", "馬賽", "马赛", "マルセイユ", "마르세유")),
    ("FR", 187079, ("Bordeaux", "波爾多", "波尔多", "ボルドー", "보르도")),
    ("FR", 187075, ("Strasbourg", "史特拉斯堡", "斯特拉斯堡", "ストラスブール", "스트라스부르")),
    ("IT", 187895, ("Florence", "Firenze", "佛羅倫斯", "佛罗伦萨", "フィレンツェ", "피렌체")),
    ("IT", 187870, ("Venice", "Venezia", "威尼斯", "ヴェネツィア", "ベネチア", "베네치아")),
    ("IT", 187785, ("Naples", "Napoli", "拿坡里", "那不勒斯", "ナポリ", "나폴리")),
    ("IT", 187801, ("Bologna", "波隆那", "博洛尼亚", "ボローニャ", "볼로냐")),
    ("ES", 187443, ("Seville", "Sevilla", "塞維亞", "塞维利亚", "セビリア", "세비야")),
    ("ES", 187529, ("Valencia", "瓦倫西亞", "瓦伦西亚", "バレンシア", "발렌시아")),
    ("ES", 187441, ("Granada", "格拉納達", "格拉纳达", "グラナダ", "그라나다")),
    ("DE", 187309, ("Munich", "München", "慕尼黑", "ミュンヘン", "뮌헨")),
    ("DE", 187331, ("Hamburg", "漢堡", "汉堡", "ハンブルク", "함부르크")),
    ("DE", 187337, ("Frankfurt", "法蘭克福", "法兰克福", "フランクフルト", "프랑크푸르트")),
    ("NL", 188632, ("Rotterdam", "鹿特丹", "ロッテルダム", "로테르담")),
    ("PT", 189180, ("Porto", "波多", "波尔图", "ポルト", "포르투")),
    ("CH", 188057, ("Geneva", "Genève", "日內瓦", "日内瓦", "ジュネーブ", "제네바")),
    ("AT", 190441, ("Salzburg", "薩爾斯堡", "萨尔茨堡", "ザルツブルク", "잘츠부르크")),
    ("BE", 188671, ("Bruges", "Brugge", "布魯日", "布鲁日", "ブルージュ", "브뤼허")),
    ("PL", 274772, ("Krakow", "Kraków", "克拉科夫", "クラクフ", "크라쿠프")),
    ("GB", 186525, ("Edinburgh", "愛丁堡", "爱丁堡", "エディンバラ", "에든버러")),
    ("GB", 187069, ("Manchester", "曼徹斯特", "曼彻斯特", "マンチェスター", "맨체스터")),
    ("CA", 155032, ("Montreal", "Montréal", "蒙特婁", "蒙特利尔", "モントリオール", "몬트리올")),
    ("CA", 154913, ("Calgary", "卡加利", "卡尔加里", "カルガリー", "캘거리")),
    ("AU", 255068, ("Brisbane", "布里斯本", "布里斯班", "ブリスベン", "브리즈번")),
    ("AU", 255103, ("Perth", "伯斯", "珀斯", "パース", "퍼스")),
    ("US", 45963, ("Las Vegas", "拉斯維加斯", "拉斯维加斯", "ラスベガス", "라스베이거스")),
    ("US", 60878, ("Seattle", "西雅圖", "西雅图", "シアトル", "시애틀")),
    ("US", 60745, ("Boston", "波士頓", "波士顿", "ボストン", "보스턴")),
    ("US", 60750, ("San Diego", "聖地牙哥", "圣地亚哥", "サンディエゴ", "샌디에이고")),
    ("US", 60982, ("Honolulu", "檀香山", "火奴魯魯", "ホノルル", "호놀룰루")),
    ("US", 34438, ("Miami", "邁阿密", "迈阿密", "マイアミ", "마이애미")),
    ("US", 28970, ("Washington DC", "Washington, DC", "華盛頓特區", "华盛顿特区", "ワシントンDC", "워싱턴 DC")),
    ("TH", 293919, ("Pattaya", "芭達雅", "芭堤雅", "パタヤ", "파타야")),
    ("TH", 293920, ("普吉島", "普吉岛")),
    ("TH", 297927, ("Krabi", "甲米", "クラビ", "끄라비")),
    ("TH", 297922, ("Hua Hin", "華欣", "华欣", "ホアヒン", "후아힌")),
    ("TH", 293918, ("Koh Samui", "Ko Samui", "Samui", "蘇梅島", "苏梅岛", "サムイ島", "코사무이")),
    ("TH", 297920, ("Chiang Rai", "清萊", "清莱", "チェンライ", "치앙라이")),
    ("MY", 298303, ("Penang", "George Town", "Georgetown", "檳城", "槟城", "ペナン", "페낭")),
    ("MY", 306997, ("Malacca", "Melaka", "馬六甲", "马六甲", "マラッカ", "말라카")),
    ("MY", 298278, ("Johor Bahru", "新山", "ジョホールバル", "조호르바루")),
    ("MY", 298307, ("Kota Kinabalu", "亞庇", "亚庇", "コタキナバル", "코타키나발루")),
    ("PH", 298450, ("Makati", "馬卡蒂", "马卡蒂")),
    ("PH", 1758900, ("BGC", "Bonifacio Global City", "Taguig", "塔吉格")),
    ("ID", 297701, ("Ubud", "烏布", "乌布", "ウブド", "우붓")),
    ("ID", 469404, ("Seminyak", "水明漾", "スミニャック", "스미냑")),
    ("ID", 311298, ("Canggu", "倉古", "チャングー", "짱구")),
    ("PH", 298460, ("Cebu", "Cebu City", "宿霧", "宿务", "セブ", "세부")),
    ("PH", 294260, ("Boracay", "長灘島", "长滩岛", "ボラカイ", "보라카이")),
    ("PH", 298459, ("Davao", "Davao City", "達沃", "达沃", "ダバオ", "다바오")),
    ("VN", 298085, ("Da Nang", "Danang", "峴港", "岘港", "ダナン", "다낭")),
    ("VN", 298082, ("Hoi An", "會安", "会安", "ホイアン", "호이안")),
    ("ID", 297715, ("Surabaya", "泗水", "スラバヤ", "수라바야")),
    ("ID", 297704, ("Bandung", "萬隆", "万隆", "バンドン", "반둥")),
    ("KR", 297885, ("Jeju", "濟州", "濟州島", "济州", "济州岛", "済州", "제주")),
    ("TW", 293912, ("Tainan", "台南", "臺南", "台南市", "タイナン", "타이난")),
    ("TW", 13806634, ("Hualien", "花蓮", "花莲", "花蓮市", "화롄")),
    ("JP", 298207, ("Fukuoka", "福岡", "福岡市", "福冈", "후쿠오카")),
    ("JP", 298560, ("Sapporo", "札幌", "札幌市", "삿포로")),
    ("JP", 298106, ("Nagoya", "名古屋", "名古屋市", "나고야")),
    ("ES", 187497, ("Barcelona", "巴塞隆納", "巴塞罗那", "バルセロナ", "바르셀로나")),
):
    _GEOS.update({(_market, name.casefold()): _area_id for name in _spellings})


FEW_HITS = 5  # with fewer places named after a dish, the list of its cuisine is read too


def _unique_hits(batches) -> list[dict[str, Any]]:
    rows: dict[Any, dict[str, Any]] = {}
    for hit in (hit for hits in batches for hit in hits):
        row = _normalize_search_hit(hit)
        rows.setdefault(row.get("locationId") or row.get("url"), row)
    return list(rows.values())


class TripadvisorCatalog(ReviewList):
    """Read-only ``VenueCatalog`` implementation for Tripadvisor."""

    list_names_inexact = True
    search_matches_names = True  # listing names stay English; a translated page name is proved by identity()

    def __init__(self, *, opener=None):
        self._opener = opener

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    @staticmethod
    def supports_area(market, area):
        return (market, client.area_query(area).casefold()) in _GEOS

    def listing(self, query: SearchQuery):
        area = client.area_query(query.area).casefold()
        geo = _GEOS.get((query.market, area))
        if not geo:
            raise ValueError("Unsupported Tripadvisor area")
        rows = self._search(replace(query, pages=1, sort=None), listing_geo=geo)
        if area in ("umeda", "梅田"):
            rows = [r for r in rows if any(t in (r.get("address") or "").casefold() for t in ("umeda", "梅田"))]
        return self.candidates(rows, query, {"www.tripadvisor.com", "tripadvisor.com"})

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        return self._search(query)

    def by_name(self, query: SearchQuery) -> list[dict[str, Any]]:
        """The hits for a name as they are. `search` also reads a page for each one. `identity` proves the wanted ones."""
        geo, _ = client.resolve_geo((query.area or "").strip(), query.locale, opener=self._opener)
        rows = _unique_hits([client.search_eateries(query.keyword, geo, locale=query.locale, opener=self._opener)])
        return [row for row in rows if row.get("name") and row.get("url")][:limit(query)]

    def _search(self, query, *, listing_geo=None):
        area = (query.area or "").strip()
        if not area:
            return []
        geo, cuisine_from_url = ((listing_geo, None) if listing_geo else
                                 client.resolve_geo(area, query.locale, opener=self._opener))
        words = (query.keyword or " ".join(query.dish) or "").strip()
        genre = (search_word(query.genre, "US") or "").strip()
        most = limit(query)
        pages = max(1, int(query.pages or 1))
        sorting = order(query) in BY_RATING | BY_REVIEWS
        if sorting:
            pages = max(pages, 3)
        start = max(0, (int(query.start_page or 1) - 1) * 30)
        rows: list[dict[str, Any]] = []
        if words:
            queries = client.search_queries(words)
            if genre:
                queries.extend(client.search_queries(f"{words} {genre}"))
            texts = list(dict.fromkeys(queries))

            def _search_pages(text: str) -> list[dict[str, Any]]:
                found: list[dict[str, Any]] = []
                for page in range(pages):
                    hits = client.search_eateries(
                        text, geo, locale=query.locale, offset=start + page * 30, opener=self._opener
                    )
                    found.extend(hit for hit in hits if isinstance(hit, dict))
                    if len(hits) < 30:
                        break
                return found

            if len(texts) == 1:
                batches = [_search_pages(texts[0])]
            else:
                with ThreadPoolExecutor(max_workers=min(4, len(texts))) as pool:
                    batches = list(pool.map(_search_pages, texts))
            rows = _unique_hits(batches)
        else:
            cuisine_id = cuisine_from_url

            def listed_at(offset):
                return client.list_restaurants(
                    geo, locale=query.locale, limit=30, offset=offset,
                    cuisine_id=cuisine_id, min_rating=query.min_rating, meal=query.meal,
                    card_accepted=query.card_accepted, opener=self._opener,
                )

            listed = listed_at(start)
            listed_pages = True
            if genre and not cuisine_id:
                cuisine_id = client.match_cuisine(listed.get("facets"), genre)
                if cuisine_id:
                    listed = listed_at(start)
                else:
                    rows = _unique_hits(client.search_eateries(text, geo, locale=query.locale, opener=self._opener)
                                        for text in client.search_queries(genre))
                    cuisine_id = client.match_cuisine(listed.get("facets"), genre, broader=True) if len(rows) < FEW_HITS else None
                    listed_pages = bool(cuisine_id)
                    listed = listed_at(start) if cuisine_id else listed
            if listed_pages:
                for page in range(pages):
                    if page:
                        listed = listed_at(start + page * 30)
                    batch = listed.get("restaurants") or []
                    rows.extend(_normalize_list_row(row) for row in batch if isinstance(row, dict))
                    if len(batch) < 30:
                        break
        kept = [row for row in rows if row.get("name") and row.get("url") and passes_rating(row, query.min_rating)]
        if (words and query.meal) or query.card_accepted:
            window = most * 3
        elif sorting:
            window = len(kept)
        else:
            window = most
        kept = kept[:window]
        list_card_filter = bool(query.card_accepted and not words)
        need_tags = bool((query.card_accepted and words) or (words and query.meal))
        if not listing_geo and (
            any(row.get("telephone") is None or row.get("geo") is None for row in kept)
            or (words and any(not row.get("hours") for row in kept))
            or need_tags
        ):
            _hydrate_rows(
                kept, geo, query.locale, self._opener, window,
                need_tags=need_tags,
            )
        if list_card_filter:
            for row in kept:
                row["card_accepted"] = True
        if words and query.meal:
            kept = [row for row in kept if _matches_meal(row, query.meal)]
        if query.card_accepted:
            kept = [row for row in kept if row.get("card_accepted") is not False]
        return ranked(kept, query)[:most]

    def detail(
        self,
        url: str,
        locale: str = "tw",
        *,
        max_review_pages: int = 1,
        per_page: int = 10,
        include_menu: bool = True,
        include_reviews: bool = True,
    ) -> dict[str, Any]:
        location = client.location_id(url)
        if not location:
            raise ValueError("Tripadvisor detail needs a restaurant URL or location id")
        geo = client.geo_id(url)
        if not geo:
            preview = client.restaurant_content(int(location), locale=locale, opener=self._opener)
            route = ((((preview.get("detail") or {}).get("info") or {}).get("primaryRoute") or {}).get("url"))
            geo = client.geo_id(route) or "1"
            url = client.restaurant_url(route) or url
        with ThreadPoolExecutor(max_workers=3) as pool:
            page_job = pool.submit(
                client.restaurant_page,
                int(location), int(geo), locale=locale, review_limit=per_page, opener=self._opener,
                **({"include_reviews": False} if not include_reviews else {}),
            )
            overview_job = pool.submit(
                client.restaurant_overview, int(location), locale=locale, opener=self._opener,
            )
            menu_job = pool.submit(
                client.restaurant_menus, int(location), locale=locale, opener=self._opener,
            ) if include_menu else None
            content, detail, ratings, first_page = page_job.result()
            try:
                overview = overview_job.result()
            except (OSError, RuntimeError, ValueError) as error:
                if refusal(error)[0]:
                    raise
                overview = {}
            try:
                menus = menu_job.result() if menu_job else {}
            except (OSError, RuntimeError, ValueError) as error:
                if refusal(error)[0]:
                    raise
                menus = {}
        reviews: list[dict[str, Any]] = list(first_page)
        for page in range(1, max(1, int(max_review_pages)) if include_reviews else 1):
            batch = client.restaurant_reviews(
                int(location), locale=locale, limit=per_page, offset=page * per_page, opener=self._opener
            )
            reviews.extend(batch)
            if len(batch) < per_page:
                break
        if max_review_pages <= 1 and len(first_page) >= per_page:
            reviews = first_page[:per_page]
        page = client.restaurant_url(url) or booking_link(url, locale)
        info = _normalize_detail(detail, content=content, ratings=ratings, reviews=reviews, url=page)
        info["_localize_name"] = client.overview_base(locale) != client.WEB_BASE
        if overview:
            street = info.get("address")
            _merge_overview(info, overview, locale)
            # The overview puts a translated city after the street and drops the postcode: 倫敦 英格蘭.
            info["address"] = street or info.get("address")
        if include_menu:
            info.update(parse_menus(menus))
        info.pop("_localize_name", None)
        return info

    def menu_detail(self, url: str, locale: str = "tw") -> dict:
        return self.detail(url, locale, include_reviews=False)

    def identity(self, row: dict[str, Any], locale: str = "tw") -> dict[str, Any]:
        """Prove a translated listing with the English name, phone and coordinates."""
        # Name hits have only a city. A single overview supplies branch evidence
        # without fetching reviews, menus or galleries on a secondary lookup.
        if row.get("locationId") and row.get("name_en") and not row.get("geo"):
            enriched = dict(row, _localize_name=client.overview_base(locale) != client.WEB_BASE)
            _apply_overview(enriched, locale, self._opener)
            if enriched.get("geo"):
                return {key: enriched.get(key) for key in ("name", "name_en", "geo", "telephone", "address")}
        target = row.get("url") or row.get("locationId")
        info = self.detail(str(target), locale, max_review_pages=1, per_page=1, include_menu=False)
        return {
            "name": info.get("name_en") or info.get("name"),
            "name_ja": info.get("name"),
            "geo": info.get("geo") or row.get("geo"),
            "telephone": info.get("telephone") or row.get("telephone"),
            "address": info.get("address") or row.get("address"),
        }

    def enrich(
        self,
        venue: dict[str, Any],
        locale: str = "tw",
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict[str, Any]:
        target = target_of(venue, "url", "locationId")
        return with_gallery(self, self.detail(str(target), locale, include_menu=menu_mode != "never"), locale, include_gallery)

    def menus(self, venue: dict[str, Any], locale: str = "tw", info: dict | None = None) -> dict[str, Any]:
        target = (info or {}).get("locationId") or venue.get("url") or venue.get("locationId")
        location = client.location_id(str(target)) if target is not None else None
        if not location:
            raise ValueError("Tripadvisor menus need a restaurant URL or location id")
        try:
            payload = client.restaurant_menus(int(location), locale=locale, opener=self._opener)
        except (OSError, RuntimeError, ValueError) as error:
            if refusal(error)[0]:
                raise
            return {"menu": [], "menus": [], "menu_url": None, "menu_status": "unavailable", "_menu_failed": True}
        return parse_menus(payload)

    def gallery(self, venue: dict[str, Any], locale: str = "tw", *, categories=(1, 3, 4)) -> dict[str, Any]:
        target = target_of(venue, "url", "locationId")
        location = client.location_id(str(target))
        if not location:
            raise ValueError("Tripadvisor gallery needs a restaurant URL or location id")
        photos: list[str] = []
        content = client.restaurant_content(int(location), locale=locale, opener=self._opener)
        primary = ((((content.get("primaryMedia") or {}).get("photo") or {}).get("photoSizeDynamic") or {}).get("urlTemplate"))
        if url := client.photo_url(primary):
            photos.append(url)
        media_ids = []
        for review in client.restaurant_reviews(int(location), locale=locale, limit=20, opener=self._opener):
            for photo in review.get("photos") or []:
                ident = photo.get("id") if isinstance(photo, dict) else photo
                if isinstance(ident, int) and ident not in media_ids:
                    media_ids.append(ident)
        for url in client.media_urls(media_ids, opener=self._opener):
            if url not in photos:
                photos.append(url)
        page = venue.get("url") or client.restaurant_url(
            ((((content.get("detail") or {}).get("info") or {}).get("primaryRoute") or {}).get("url"))
        )
        return {
            "provider": "tripadvisor",
            "locationId": int(location),
            "url": page,
            "photos": photos,
            "count": len(photos),
        }


def create_catalog() -> TripadvisorCatalog:
    """Factory called by ``providers.registry``."""
    return TripadvisorCatalog()
