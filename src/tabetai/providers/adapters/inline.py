"""Read-only Taiwan inline.app adapter exposing handoff links and availability reads."""

from __future__ import annotations

from typing import Any

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import inline as client
from tabetai.providers.transport.cooldown import optional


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


class InlineCatalog:
    """Read-only ``VenueCatalog`` implementation for Taiwan ``inline.app``."""

    def __init__(self, *, opener=None):
        self._opener = opener

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        """inline.app has no public directory search endpoint."""
        return []

    def detail(self, url: str, locale: str = "tw") -> dict[str, Any]:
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
        meta, ok = optional(lambda: client.page_metadata(company_id, branch_id, opener=self._opener), None)
        if ok and isinstance(meta, dict):
            for key in ("name", "description", "photo_url"):
                if meta.get(key):
                    info[key] = meta[key]
        return info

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
        return {**self.detail(url, locale), **venue}

    def gallery(self, venue: dict[str, Any], locale: str = "tw", *, categories=(1, 3, 4)) -> dict[str, Any]:
        url = venue.get("url") or venue.get("booking_url") or ""
        info = self.detail(url, locale)
        photos = [info["photo_url"]] if info.get("photo_url") else []
        return {"provider": "inline", "url": info.get("url") or url, "photos": photos, "count": len(photos)}

    def availability_slots(self, url: str, date: str, people: int = 2, locale: str = "tw") -> list[dict[str, Any]]:
        parsed = client.parse_booking_url(url)
        if not parsed:
            return []
        company_id, branch_id = parsed
        data, ok = optional(lambda: client.booking_capacities(company_id, branch_id, opener=self._opener), None)
        if not ok or not isinstance(data, dict):
            return []
        return client.parse_capacities(data, date=date)


def create_catalog() -> InlineCatalog:
    """Factory called by ``providers.registry``."""
    return InlineCatalog()
