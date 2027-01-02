"""Resolve recommendation cost and evidence requirements once per query."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Callable

from tabetai.domain.local_calendar import destination_for
from tabetai.domain.course_rules import pick_course
from tabetai.domain.ranking import _likely_price, _meal_service, _usual_price
from tabetai.domain.signals import _allergy_list, _avoid_list, _no_raw, _pref_list
from tabetai.ports.catalog import Catalog, SearchQuery


@dataclass(frozen=True)
class RecommendationPlan:
    shortlist: bool
    meal: str
    budget: int | None
    menu_required: bool
    page_limit: int
    output_count: int
    target_count: int
    candidate_count: int
    calendar_location: str | dict | None = None
    visit: tuple = (None, None, None)  # day, time and party size
    dishes_decide: bool = False  # only a menu can prove what was asked for
    market: str | None = None
    prefers_budget: bool = False  # the user named a budget and no assistant chooses: places within it come first

    def discovery_query(self, args, catalog):
        """Keep broad discovery for catalogs that apply preferences during ranking."""
        query = SearchQuery(
            area=args.area,
            market=getattr(args, "market", None) or "JP",
            destination=getattr(args, "destination", None),
            keyword=args.keyword,
            genre=args.genre,
            dish=getattr(args, "dish", None) or (),
            vacancy_date=args.date,
            vacancy_time=args.time,
            people=args.people,
            locale=args.locale,
            sort="rating" if self.shortlist else None,
            ayce_food=getattr(args, "ayce", None) == "only",  # a condition, so every provider gets it
            going_now=bool(getattr(args, "now", False)),
        )
        if not getattr(catalog, "accepts_preferences", False):
            return query
        prefs = set(_pref_list(args))
        return replace(
            query,
            budget_max=self.budget,
            meal=self.meal,
            private_room="private_room" in prefs,
            ayce_drink="ayce_drink" in prefs,
            non_smoking=True if "non_smoking" in prefs else None,
            counter="counter" in prefs,
            kid_friendly="child_friendly" in prefs,
            scene="date" if "date" in prefs else "anniversary" if "celebration" in prefs else None,
        )

    def budget_rank(self, row, course=None):
        """0 within, 1 unknown or up to double, then by how many times over. Orders rows, never removes them.

        A course read on the page counts when it costs more than the usual spend in the list."""
        price = _likely_price(row, self.meal, self.budget, getattr(self, "market", None))
        if course and course.get("price_jpy") and course.get("source") != "menu_fallback":
            price = max(price or 0, course["price_jpy"])
        if not self.budget or (price is not None and price <= self.budget):
            return 0
        return 1 if price is None or price <= self.budget * 2 else max(2, price // self.budget)

    def over_budget(self, row):
        price = _likely_price(row, self.meal, self.budget, getattr(self, "market", None))
        return bool(self.budget and price is not None and price > self.budget)

    def price_tier(self, row, course=None):
        """`budget_rank` where the program chooses. 0 for all places without a budget, or when the assistant chooses."""
        return self.budget_rank(row, course) if self.prefers_budget else 0

    def can_defer_menu(self, row, info):
        return (
            not self.menu_required
            and _meal_service(row, info) in ("only_lunch", "both")
            and bool(pick_course(info.get("courses") or [], self.meal, self.budget, *self.visit, market=self.calendar_location))
        )


DISH_SPARES = 5  # places read beyond the asked number, to find more that serve the dish
DISH_WISHES = {"vegetarian", "halal", "ayce", "ayce_drink"}  # the others are about the room or the visit


def plan_recommendation(args, catalog):
    prefs = set(_pref_list(args))
    needs = bool(
        _no_raw(args)
        or _avoid_list(args)
        or _allergy_list(args)
        or (getattr(args, "ayce", None) or "any") != "any"
    )
    menu_required = needs or bool(prefs)
    selected_context = bool(getattr(args, "context_selected", False) or getattr(args,"strict_named_food",False))
    supported = all(callable(getattr(catalog, name, None)) for name in ("enrich_shortlist", "menus"))
    # The host weighs diet itself, so the list flow stays available with menus loaded early.
    judged = getattr(args, "next_batch", False) or getattr(args, "continues", False)
    shortlist = supported and (judged or not menu_required)
    backups = getattr(args, "backup_limit", None) or 0
    # A stricter evidence requirement widens ranking, never the requested output.
    output = args.limit + backups
    return RecommendationPlan(
        shortlist=shortlist,
        meal=args.meal or ("lunch" if (args.time or "12:00") < "15:00" else "dinner"),
        budget=args.budget,
        market=getattr(args, "market", None),
        menu_required=menu_required or selected_context,
        dishes_decide=needs or bool(prefs & DISH_WISHES) or selected_context,
        page_limit=getattr(args, "search_pages", None) or 3,
        output_count=output,
        target_count=output if shortlist else args.limit + 5,
        # Most well-rated rows may be full, so slot-only requests read more lists.
        # Only the page tells whether a place serves the asked dish.
        candidate_count=30
        if getattr(args, "available_only", False)
        else output + (DISH_SPARES if getattr(args, "dish", None) and not judged else 0)
        if shortlist
        else args.limit + 5,
        calendar_location=destination_for(args),
        visit=tuple(getattr(args, key, None) for key in ("date", "time", "people")),
    )


@dataclass(frozen=True, kw_only=True)
class Run:
    """Inputs and resources scoped to one recommendation batch."""

    args: object
    catalog: Catalog
    background: ThreadPoolExecutor
    seat_pool: ThreadPoolExecutor  # a slow booking page never holds up a restaurant page
    started: float
    availability: Callable
    first_rank: int
    chosen: list | None
    selector: Callable | None
    assist: object | None
    others: object | None
    prepare_photos: Callable | None
    google: object | None = None
    context_ranker: object | None = None
    source_owner: Callable | None = None
    write_leads: Callable | None = None


def is_preview(args, chosen):
    """Defer secondary seller searches only for the first undated US slate."""
    return (getattr(args, "market", None) == "US" and not chosen and not args.date
            and not getattr(args, "next_batch", False))
