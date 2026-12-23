"""Provider interfaces and normalized search inputs."""
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class SearchQuery:
    area: str | None = None
    keyword: str | None = None
    genre: str | None = None
    vacancy_date: str | None = None
    vacancy_time: str | None = None
    people: int | None = None
    pages: int = 1
    limit: int = 20
    locale: str = "tw"
    min_rating: float | None = None
    max_lunch_budget: int | None = None
    sort: str | None = None
    start_page: int = 1
    budget_min: int | None = None
    budget_max: int | None = None
    meal: str | None = None
    private_room: bool = False
    non_smoking: bool | None = None
    counter: bool = False
    kid_friendly: bool = False
    ayce_food: bool = False
    ayce_drink: bool = False
    card_accepted: bool = False
    scene: str | None = None


class Catalog(Protocol):
    """One provider's lookup contract; no ranking, rendering or booking writes."""

    def search(self, query: SearchQuery) -> list[dict]: ...
    def detail(self, url: str, locale: str) -> dict: ...
    def enrich(self, venue: dict, locale: str, *, include_gallery: bool = True,
               meal: str | None = None, menu_mode: str = "always") -> dict: ...
    def gallery(self, venue: dict, locale: str, *, categories=(1, 3, 4)) -> dict: ...


class VenueCatalog(Catalog, Protocol):
    """Optional availability capability for a provider-specific venue URL."""

    def restaurant_id(self, url: str) -> str | None: ...
    def booking_link(self, url: str, locale: str) -> str | None: ...


class PhasedCatalog(Catalog, Protocol):
    """Optional enrichment split; callers decide whether menus affect ranking."""

    def enrich_for_ranking(self, venue: dict, locale: str) -> dict: ...
    def menus(self, venue: dict, locale: str, info: dict) -> dict: ...
    def recommendation_photos(self, venue: dict, locale: str) -> dict: ...
