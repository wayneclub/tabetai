"""Read-only SevenRooms adapter backed by pure HTTP widget JSON endpoints.

SevenRooms is a direct-booking widget platform with no public consumer search
directory, no ratings, and no user reviews. This adapter provides:
- ``detail`` / ``card`` / ``gallery`` for known SevenRooms URLs or ``url_key`` slugs
- ``vacancy`` / ``booking_check`` for live shifts, timeslots, pricing, policies,
  credit-card requirements, valid dates, experiences, and multi-language labels.

It never submits, modifies, or cancels reservations.
"""

from __future__ import annotations

import re
import threading
from typing import Any

from tabetai.providers.clients import sevenrooms as client
from tabetai.providers.transport.cooldown import optional
from tabetai.providers.transport.reading import Opener

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MEAL_TO_SHIFT = {
    "breakfast": "BREAKFAST",
    "brunch": "BRUNCH",
    "lunch": "LUNCH",
    "dinner": "DINNER",
}


def restaurant_id(value: str | None) -> str | None:
    """Return the SevenRooms ``url_key`` extracted from ``value``."""
    return client.url_key(value)


def booking_link(value: str | None, locale: str = "en") -> str | None:
    """Return the canonical HTTPS SevenRooms reservation URL."""
    slug = client.url_key(value)
    return client.restaurant_url(slug) if slug else None


def _strip_html(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = _HTML_TAG_RE.sub(" ", value)
    cleaned = " ".join(text.split())
    return cleaned or None


def _clean_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    return cleaned or None


def _clean_place_part(value: Any) -> str | None:
    cleaned = _clean_text(value)
    if not cleaned:
        return None
    return cleaned.strip(" ,") or None


def _collect_photos(
    widget_settings: dict[str, Any] | None,
    base_venue: dict[str, Any] | None,
    extra_settings: dict[str, Any] | None = None,
) -> list[str]:
    candidates: list[str] = []

    def add(raw: Any) -> None:
        url = client.photo_url(raw if isinstance(raw, str) else None)
        if url and url not in candidates:
            candidates.append(url)

    for settings in (extra_settings or {}, widget_settings or {}):
        photo_dict = settings.get("header_img_photo_dict")
        if isinstance(photo_dict, dict):
            for key in ("raw", "mega", "large", "medium", "small"):
                val = photo_dict.get(key)
                if isinstance(val, str) and val.strip():
                    if val.startswith("/") or val.startswith("http"):
                        add(val)
                    else:
                        add(f"/.h/download/{val}")
                    break
        add(settings.get("header_img_url"))
        add(settings.get("header_img_mobile_url"))
        bg_dict = settings.get("background_img_photo_dict")
        if isinstance(bg_dict, dict):
            for key in ("raw", "mega", "large", "medium"):
                val = bg_dict.get(key)
                if isinstance(val, str) and val.strip():
                    add(val if (val.startswith("/") or val.startswith("http")) else f"/.h/download/{val}")
                    break
        add(settings.get("background_img_url"))

    return candidates


def _format_address(base_venue: dict[str, Any]) -> str | None:
    raw_parts: list[str] = []
    for key in ("address", "city_state", "postal_code"):
        val = _clean_text(base_venue.get(key))
        if val:
            raw_parts.append(val)
    if not raw_parts:
        for key in ("city", "state", "country"):
            val = _clean_text(base_venue.get(key))
            if val:
                raw_parts.append(val)
    segments: list[str] = []
    for raw in raw_parts:
        for piece in raw.split(","):
            cleaned = piece.strip()
            if cleaned and (not segments or segments[-1].casefold() != cleaned.casefold()):
                segments.append(cleaned)
    return ", ".join(segments) or None


def _extract_upgrades(upgrades: dict[str, Any] | None, *, currency: str | None = None) -> list[dict[str, Any]]:
    dishes: list[dict[str, Any]] = []
    if not isinstance(upgrades, dict):
        return dishes
    categories: dict[str, tuple[str, int]] = {}
    raw_cats = upgrades.get("categories")
    if isinstance(raw_cats, list):
        for cat in raw_cats:
            if not isinstance(cat, dict) or cat.get("deleted"):
                continue
            cid = cat.get("id")
            cname = _clean_text(cat.get("name"))
            if isinstance(cid, str) and cname:
                order = cat.get("sort_order")
                categories[cid] = (cname, order if isinstance(order, int) else 9999)
    inventory = upgrades.get("inventory")
    if not isinstance(inventory, list):
        return dishes

    def _sort_key(item: dict[str, Any]) -> tuple[int, int]:
        cat_order = categories.get(item.get("category_id"), ("", 9999))[1] if isinstance(item.get("category_id"), str) else 9999
        item_order = item.get("sort_order")
        return (cat_order, item_order if isinstance(item_order, int) else 9999)

    seen: set[tuple] = set()
    for item in sorted((x for x in inventory if isinstance(x, dict)), key=_sort_key):
        if item.get("deleted"):
            continue
        label = _clean_text(item.get("name") or item.get("title"))
        if not label:
            continue
        key = (item.get("id"),label.casefold(),item.get("category_id"),str(item.get("price")),str(item.get("cost")),bool(item.get("is_price_hidden")))
        if key in seen:
            continue
        seen.add(key)
        entry: dict[str, Any] = {"name": label,"name_original":label,"source":"booking_upgrade"}
        cat_info = categories.get(item.get("category_id")) if isinstance(item.get("category_id"), str) else None
        if cat_info:
            entry["category"] = cat_info[0]
            entry["section"] = cat_info[0]
        desc = _strip_html(item.get("description") or item.get("public_description"))
        if desc:
            entry["description"] = desc
        if not item.get("is_price_hidden"):
            price = item.get("price") if item.get("price") is not None else item.get("cost")
            if isinstance(price, (int, float)) and not isinstance(price,bool) and 0<=price<float("inf"):
                entry["price"] = float(price)
                entry["price_text"] = str(price)
                if currency:
                    entry["currency"] = currency
        raw_photo = item.get("photo") or item.get("image_url") or item.get("preview_image_url")
        photo = client.photo_url(raw_photo if isinstance(raw_photo, str) else None)
        if photo:
            entry["photo_url"] = photo
        dishes.append(entry)
    return dishes


def _normalize_languages(base_venue: dict[str, Any]) -> list[str]:
    langs = base_venue.get("venue_languages")
    if not isinstance(langs, list):
        return []
    result: list[str] = []
    for item in langs:
        if not isinstance(item, dict):
            continue
        if item.get("is_enabled") is False:
            continue
        val = item.get("value")
        if isinstance(val, str) and val.strip() and val.strip() not in result:
            result.append(val.strip())
    return result


def _normalize_slot(slot: dict[str, Any], shift: dict[str, Any], page_url: str) -> dict[str, Any]:
    time_24 = client.parse_time_24(slot.get("time_iso") or slot.get("time"))
    slot_type = str(slot.get("type") or "").strip().lower()
    is_held = bool(slot.get("is_held"))
    available = slot_type == "book" and not is_held
    entry: dict[str, Any] = {
        "time": time_24 or slot.get("time"),
        "label": slot.get("time") or time_24,
        "time_iso": slot.get("time_iso"),
        "utc_datetime": slot.get("utc_datetime"),
        "duration": slot.get("duration"),
        "type": slot_type or None,
        "available": available,
        "shift_name": shift.get("name"),
        "shift_category": shift.get("shift_category"),
        "require_credit_card": bool(slot.get("require_credit_card")),
        "form_url": page_url,
    }
    for key in (
        "cost",
        "charge_type",
        "min_spend",
        "min_spend_charge_type",
        "service_charge",
        "gratuity",
        "tax_rate",
        "pacing_covers_remaining",
        "experience_id",
        "access_seating_area_id",
    ):
        val = slot.get(key)
        if val is not None:
            entry[key] = val
    title = slot.get("public_description_title")
    if isinstance(title, str) and title.strip():
        entry["title"] = title.strip()
    desc = _strip_html(slot.get("public_long_form_description") or slot.get("public_time_slot_description"))
    if desc:
        entry["description"] = desc
    policy = _strip_html(slot.get("cancellation_policy") or slot.get("policy") or slot.get("custom_checkout_policy"))
    if policy:
        entry["cancellation_policy"] = policy
    photo = client.photo_url(slot.get("public_photo"))
    if photo:
        entry["photo_url"] = photo
    return entry


class SevenRoomsCatalog:
    """Read-only SevenRooms catalog for known venue URLs / slugs."""

    restaurant_id = staticmethod(restaurant_id)
    booking_link = staticmethod(booking_link)

    def __init__(self, opener: Opener | None = None):
        self._opener = opener
        self._day_lock = threading.Lock()
        self._day_cache: dict[tuple[str, int, str, str], list[str]] = {}

    def detail(self, value: str, locale: str = "tw") -> dict[str, Any]:
        slug = client.url_key(value)
        if not slug:
            raise ValueError(f"Invalid SevenRooms venue URL or slug: {value!r}")
        widget = client.widget_info(slug, opener=self._opener)
        base = widget.get("base_venue") if isinstance(widget.get("base_venue"), dict) else {}
        ws = widget.get("widget_settings") if isinstance(widget.get("widget_settings"), dict) else {}
        template = widget.get("template_data") if isinstance(widget.get("template_data"), dict) else {}

        failed: list[str] = []
        extra, extra_ok = optional(lambda: client.venue_info(slug, opener=self._opener), failed)
        v_info = extra.get("venue_info") if (extra_ok and isinstance(extra, dict) and isinstance(extra.get("venue_info"), dict)) else {}
        extra_ws = extra.get("widget_settings") if (extra_ok and isinstance(extra, dict) and isinstance(extra.get("widget_settings"), dict)) else {}
        upgrades = extra.get("upgrades") if (extra_ok and isinstance(extra, dict)) else None

        lat, lng = base.get("latitude"), base.get("longitude")
        geo = {"lat": float(lat), "lng": float(lng)} if isinstance(lat, (int, float)) and isinstance(lng, (int, float)) else None
        currency = base.get("currency_code") or base.get("currency") or v_info.get("currency_code")
        photos = _collect_photos(ws, base, extra_ws)
        dishes = _extract_upgrades(upgrades, currency=currency)
        page_url = widget.get("full_url") if isinstance(widget.get("full_url"), str) and widget.get("full_url").startswith("https://") else client.restaurant_url(slug)
        gmaps_link = base.get("gmaps_link_by_place_id") or base.get("venue_gmaps_link")
        place_id = client.place_id_from_gmaps_link(gmaps_link)
        country_code = base.get("country_code")
        market = country_code.strip().upper() if isinstance(country_code, str) and country_code.strip() else None
        clean_name = _clean_text(base.get("name")) or _clean_text(v_info.get("name")) or _clean_text(template.get("meta_og_title")) or slug

        info: dict[str, Any] = {
            "provider": "sevenrooms",
            "id": slug,
            "venue_id": base.get("id") or v_info.get("id"),
            "name": clean_name,
            "url": page_url,
            "explore_url": client.explore_url(slug),
            "address": _format_address(base),
            "city": _clean_place_part(base.get("city")),
            "state": _clean_place_part(base.get("state")),
            "postal_code": _clean_place_part(base.get("postal_code")),
            "country_code": market,
            "market": market,
            "cross_street": _clean_place_part(base.get("cross_street")),
            "geo": geo,
            "phone": _clean_text(base.get("phone_number")),
            "telephone": _clean_text(base.get("phone_number")),
            "website": _clean_text(base.get("website")),
            "official_url": _clean_text(base.get("website")),
            "instagram": _clean_text(base.get("instagram_link")),
            "google_place_id": place_id,
            "venue_group": _clean_text(base.get("venue_group_name")),
            "venue_class": _clean_text(base.get("venue_class_name") or base.get("venue_class")),
            "currency": currency,
            "currency_symbol": base.get("currency_symbol") or v_info.get("currency_symbol"),
            "timezone": base.get("timezone") or v_info.get("timezone"),
            "locale": base.get("locale") or v_info.get("locale"),
            "venue_today": base.get("venue_today"),
            "venue_languages": _normalize_languages(base),
            "requested_lang_code": client.lang_code(locale),
            "description": _strip_html(v_info.get("policy") or template.get("meta_og_description")),
            "default_service_charge": base.get("default_service_charge"),
            "default_gratuity": base.get("default_gratuity"),
            "default_tax": base.get("default_tax"),
            "tax_groups": base.get("tax_groups") if isinstance(base.get("tax_groups"), list) else [],
            "reservations_enabled": bool(base.get("new_res_widget_reservations_enabled", True)),
            "experiences_enabled": bool(base.get("new_res_widget_experiences_enabled", False)),
            "has_active_experience": bool(base.get("has_active_experience", False)),
            "prearrival_menus_enrolled": bool(base.get("prearrival_menus_enrolled", False)),
            "photos": photos,
            "hero_photo_urls": photos,
            "photo_url": photos[0] if photos else None,
            "dishes": dishes,
            "booking_upgrades": dishes,
            "menu": [],
            "menu_scope": "booking_upgrades" if dishes else "unavailable",
            "menu_source": "booking_upgrades",
            "menu_status": "partial" if dishes else "unavailable",
        }
        if failed:
            info["read_failed"] = failed
        return info

    def enrich(self, venue: dict[str, Any], locale: str = "tw") -> dict[str, Any]:
        target = venue.get("url") or venue.get("id")
        if not target:
            raise ValueError("venue must include url or id")
        return self.detail(str(target), locale=locale)

    def gallery(self, venue: dict[str, Any], locale: str = "tw") -> dict[str, Any]:
        info = self.enrich(venue, locale=locale)
        photos = info.get("photos") or []
        return {
            "provider": "sevenrooms",
            "id": info["id"],
            "name": info["name"],
            "url": info["url"],
            "photos": photos,
            "photo_count": len(photos),
        }

    def availability_slots(
        self,
        venue: dict[str, Any],
        date: str,
        people: int = 2,
        locale: str = "tw",
    ) -> list[str]:
        """Return sorted unique bookable ``HH:MM`` times for ``availability.vacancy``.

        Fetches ``num_days=3`` on a miss and caches all returned days in-memory on
        this catalog instance so multi-day previews send 1 request per 3 days
        instead of 1 per day.
        """
        target = venue.get("url") or venue.get("id")
        slug = client.url_key(str(target)) if target else None
        if not slug:
            return []
        party = max(1, int(people or 2))
        sr_lang = client.lang_code(locale)
        key = (slug, party, sr_lang, date)
        with self._day_lock:
            cached = self._day_cache.get(key)
        if cached is not None:
            return list(cached)
        vac = self.vacancy(slug, date=date, people=party, num_days=3, locale=locale)
        days = vac.get("days") or {}
        fetched: dict[tuple[str, int, str, str], list[str]] = {}
        for day_key, day_slots in days.items():
            times = sorted({
                s["time"]
                for s in day_slots
                if s.get("available") and isinstance(s.get("time"), str) and s["time"]
            })
            fetched[(slug, party, sr_lang, day_key)] = times
        # Ensure requested date is cached even if upstream omitted it.
        fetched.setdefault(key, [])
        with self._day_lock:
            self._day_cache.update(fetched)
        return list(fetched[key])

    def valid_dates(self, value: str, *, party_size: int = 2, start_date: str | None = None) -> list[str]:
        slug = client.url_key(value)
        if not slug:
            raise ValueError(f"Invalid SevenRooms venue URL or slug: {value!r}")
        return client.valid_dates(slug, party_size=party_size, start_date=start_date, opener=self._opener)

    def vacancy(
        self,
        value: str,
        *,
        date: str,
        people: int = 2,
        time: str = "19:00",
        meal: str | None = None,
        num_days: int = 1,
        locale: str = "tw",
    ) -> dict[str, Any]:
        slug = client.url_key(value)
        if not slug:
            raise ValueError(f"Invalid SevenRooms venue URL or slug: {value!r}")
        page_url = client.restaurant_url(slug)
        sr_lang = client.lang_code(locale)
        raw = client.availability_range(
            slug,
            start_date=date,
            party_size=people,
            time_slot=time,
            num_days=num_days,
            selected_lang_code=sr_lang,
            opener=self._opener,
        )
        availability = raw.get("availability") if isinstance(raw.get("availability"), dict) else {}
        meal_filter = _MEAL_TO_SHIFT.get((meal or "").strip().lower())

        days: dict[str, list[dict[str, Any]]] = {}
        shifts_out: list[dict[str, Any]] = []
        slots: list[dict[str, Any]] = []
        for day_key, day_shifts in availability.items():
            if not isinstance(day_shifts, list):
                continue
            day_slots: list[dict[str, Any]] = []
            for shift in day_shifts:
                if not isinstance(shift, dict):
                    continue
                category = str(shift.get("shift_category") or "").strip().upper()
                # All-day dining shifts ("DAY") serve every meal period; never drop them on meal filters.
                if meal_filter and category and category not in (meal_filter, "DAY"):
                    continue
                if shift.get("is_closed"):
                    continue
                shifts_out.append({
                    "date": day_key,
                    "name": shift.get("name"),
                    "category": category or None,
                    "closed": bool(shift.get("is_closed")),
                    "time_count": len(shift.get("times") or []),
                })
                for slot in shift.get("times") or []:
                    if not isinstance(slot, dict):
                        continue
                    normalized = _normalize_slot(slot, shift, page_url)
                    normalized["date"] = day_key
                    day_slots.append(normalized)
                    slots.append(normalized)
            days[day_key] = day_slots

        return {
            "provider": "sevenrooms",
            "id": slug,
            "url": page_url,
            "date": date,
            "time": client.parse_time_24(time) or time,
            "people": max(1, int(people or 2)),
            "lang_code": sr_lang,
            "shifts": shifts_out,
            "days": days,
            "slots": slots,
            "bookable_slots": [s for s in slots if s.get("available")],
        }


def create_catalog() -> SevenRoomsCatalog:
    return SevenRoomsCatalog()


def booking_check(args, *, catalog: SevenRoomsCatalog | None = None) -> dict[str, Any]:
    """Pre-check SevenRooms live timeslots, policies, and card requirements (never submits)."""
    from tabetai.domain.values import large_party_feedback

    cat = catalog or SevenRoomsCatalog()
    raw_id = getattr(args, "id", None) or getattr(args, "url", None)
    if not raw_id:
        raise ValueError("booking-check needs --url or --id for SevenRooms")
    slug = client.url_key(str(raw_id))
    if not slug:
        raise ValueError(f"Invalid SevenRooms venue URL or slug: {raw_id!r}")

    date = args.date
    people = getattr(args, "people", 2) or 2
    raw_wanted = getattr(args, "time", None)
    wanted = client.parse_time_24(raw_wanted) or raw_wanted
    meal = getattr(args, "meal", None)
    locale = getattr(args, "lang", None) or getattr(args, "locale", "tw")
    page_url = client.restaurant_url(slug)

    failed: list[str] = []
    info, info_ok = optional(lambda: cat.detail(slug, locale=locale), failed)
    vac, vac_ok = optional(
        lambda: cat.vacancy(slug, date=date, people=people, time=wanted or "19:00", meal=meal, locale=locale),
        failed,
    )
    all_slots = vac.get("slots", []) if (vac_ok and isinstance(vac, dict)) else []
    bookable = [s for s in all_slots if s.get("available")]
    request_slots = [s for s in all_slots if s.get("type") == "request"]
    matched = next((s for s in bookable if s.get("time") == wanted), None) if wanted else None

    target_slots = [matched] if matched else bookable
    requires_card = any(bool(s.get("require_credit_card")) for s in target_slots)
    has_cost = any(isinstance(s.get("cost"), (int, float)) and s.get("cost") > 0 for s in target_slots)
    feedback = large_party_feedback(people, bookable)

    result: dict[str, Any] = {
        "provider": "sevenrooms",
        "id": slug,
        "venue_id": info.get("venue_id") if (info_ok and isinstance(info, dict)) else None,
        "name": info.get("name") if (info_ok and isinstance(info, dict)) else None,
        "date": date,
        "time": wanted,
        "people": people,
        "slots": all_slots,
        "shifts": vac.get("shifts", []) if (vac_ok and isinstance(vac, dict)) else [],
        "slot_available": bool(matched) if (wanted and vac_ok) else None,
        "times_status": "shown" if bookable else "times_not_shown",
        "times_source": "sevenrooms_widget_range" if bookable else None,
        "request_only": bool(request_slots and not bookable),
        "request_slot_count": len(request_slots),
        "form_url": page_url,
        "guest_booking": True,
        "account_required": False,
        "form": {
            "requires_card": requires_card,
            "has_prepayment": has_cost,
            "login_required": False,
            "guest_booking_supported": True,
            "policy": info.get("description") if (info_ok and isinstance(info, dict)) else None,
            "default_service_charge": info.get("default_service_charge") if (info_ok and isinstance(info, dict)) else None,
            "default_gratuity": info.get("default_gratuity") if (info_ok and isinstance(info, dict)) else None,
            "default_tax": info.get("default_tax") if (info_ok and isinstance(info, dict)) else None,
            "currency": info.get("currency") if (info_ok and isinstance(info, dict)) else None,
            "timezone": info.get("timezone") if (info_ok and isinstance(info, dict)) else None,
            "note": "SevenRooms bookings open the venue widget directly; cost/min_spend and require_credit_card indicate payment rules.",
        },
    }
    if not bookable:
        result["availability_status"] = "unavailable" if vac_ok else "unknown"
    if failed:
        result["read_failed"] = failed
    if feedback:
        result["large_party"] = feedback
    return result
