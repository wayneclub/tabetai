"""Provider interfaces and normalized search inputs."""

from dataclasses import dataclass, field
from typing import Protocol, Required, TypedDict

SUPPORTED_LOCALES = ("tw", "en", "kr", "cn", "th")


_CHINESE_PAGES = {"JP", "KR", "TW", "HK", "MO", "CN"}


def page_locale(lang: str | None, market: str | None) -> str:
    """The language to read pages in, for a guest who reads `lang`.

    Korean pages have a Korean original, so a Korean guest gets that and not its translation into Chinese.
    In the countries of `_CHINESE_PAGES` the platforms' Chinese labels are the ones every reader knows. Elsewhere
    a guest who reads no Chinese gets the English page: a London address is not for them in Chinese."""
    if lang == "ko" and market == "KR":
        return "kr"
    return "en" if lang in ("en", "ja", "ko") and market and market not in _CHINESE_PAGES else "tw"


@dataclass(frozen=True)
class SearchQuery:
    area: str | None = None
    keyword: str | None = None
    genre: str | None = None
    dish: tuple[str, ...] = ()  # names of the dish asked for, the Japanese one first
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
    listed_within: int | None = None  # only places whose listed price for `meal` stays under this, where `filters_prices`
    non_smoking: bool | None = None
    counter: bool = False
    kid_friendly: bool = False
    ayce_food: bool = False
    ayce_drink: bool = False
    card_accepted: bool = False
    scene: str | None = None
    market: str = "JP"  # the country the area is in
    spend: int | None = None  # what the user will pay a person. A hint for `listing`, not a filter
    going_now: bool = False  # leaving now: a list that can carry opening hours should

    destination: dict | None = field(default=None, hash=False)
    default_rating: bool = False

    @classmethod
    def from_args(cls, args) -> "SearchQuery":
        """Build a normalized SearchQuery from CLI/handler argparse Namespace."""
        return cls(
            area=getattr(args, "area", None),
            keyword=getattr(args, "keyword", None),
            genre=getattr(args, "genre", None),
            vacancy_date=getattr(args, "vacancy_date", None),
            vacancy_time=getattr(args, "vacancy_time", None),
            people=getattr(args, "people", None),
            pages=getattr(args, "pages", 1),
            limit=getattr(args, "limit", 10),
            locale=getattr(args, "locale", "tw"),
            min_rating=getattr(args, "min_rating", None),
            default_rating=getattr(args, "default_rating", False),
            max_lunch_budget=getattr(args, "max_lunch_budget", None),
            budget_min=getattr(args, "budget_min", None),
            budget_max=getattr(args, "budget_max", None),
            meal=getattr(args, "meal", None),
            private_room=bool(getattr(args, "private_room", False)),
            non_smoking=getattr(args, "non_smoking", None),
            counter=bool(getattr(args, "counter", False)),
            kid_friendly=bool(getattr(args, "kid_friendly", False)),
            ayce_food=bool(getattr(args, "ayce_food", False)),
            ayce_drink=bool(getattr(args, "ayce_drink", False)),
            card_accepted=bool(getattr(args, "card_accepted", False)),
            scene=getattr(args, "scene", None),
            sort=getattr(args, "sort", None),
            market=getattr(args, "market", None) or "JP",
            destination=getattr(args, "destination", None),
            going_now=bool(getattr(args, "now", False)),
        )


class Row(TypedDict, total=False):
    """What every platform's list gives, under these names. Other keys belong to the platform.

    A platform that spells one differently is not refused: its value is silently missing from the ranking.
    `tests/test_catalog_rows.py` holds a sample of every platform against this."""

    provider: str  # left out only by Tabelog, the default
    name: Required[str]
    url: Required[str | None]
    rating: float | int | None  # on the platform's own scale
    reviews: int | None  # how many. The texts are `reviews_recent`
    reviews_recent: list[dict]  # each with `rating` and `excerpt`
    address: str | None
    telephone: str | None
    geo: dict | None  # {"lat", "lng"}


class Directory(Protocol):
    """Smallest searchable source. Its rows follow `Row`."""

    def search(self, query: SearchQuery) -> list[dict]: ...


class Listing(Protocol):
    """An optional side list independent of primary search filters."""

    def listing(self, query: SearchQuery) -> list[dict]: ...


class Identity(Protocol):
    """A single page of evidence for an ambiguous listing."""

    def identity(self, row: dict, locale: str) -> dict: ...


class Courses(Protocol):
    """Optional seller-specific course read for a confirmed match."""

    def courses(self, venue: dict, locale: str) -> list[dict]: ...


class Catalog(Directory, Protocol):
    """Full lookup contract for recommendation."""

    def detail(self, url: str, locale: str) -> dict: ...
    def enrich(
        self,
        venue: dict,
        locale: str,
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict: ...
    def gallery(self, venue: dict, locale: str, *, categories=(1, 3, 4)) -> dict: ...


class MenuDetail(Protocol):
    """Optional selected-menu detail without unrelated review reads."""

    def menu_detail(self, url: str, locale: str) -> dict: ...


class VenueCatalog(Catalog, Protocol):
    """Optional availability capability for a provider-specific venue URL."""

    def restaurant_id(self, url: str) -> str | None: ...
    def booking_link(self, url: str, locale: str) -> str | None: ...


class PhasedCatalog(Catalog, Protocol):
    """Optional enrichment split; callers decide whether menus affect ranking."""

    def enrich_for_ranking(self, venue: dict, locale: str) -> dict: ...
    def menus(self, venue: dict, locale: str, info: dict) -> dict: ...
    def own_photos(self, venue: dict, locale: str) -> list[str]: ...  # for a page read with `_photos_deferred`


class VenueCandidates(Protocol):
    """Optional seller-specific lookup. Only the domain may confirm identity."""

    def venue_candidates(self, target: dict, query: SearchQuery) -> list[dict]: ...
