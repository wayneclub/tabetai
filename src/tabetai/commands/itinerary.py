"""Wire the itinerary to the catalogs, the area names and the cards."""
from concurrent.futures import ThreadPoolExecutor
import time

from tabetai.application.itinerary import itinerary
from tabetai.providers import registry
from tabetai.providers.transport.cooldown import refusal


class Lookups:
    """What planning asks of the outside. Shops are read from the platforms only.

    The shared name index is left out: a whole trip in it would say more than one shop does."""

    def __init__(self, locale="tw"):
        self.locale = locale
        self.main = registry.resolve(registry.DEFAULT).catalog()
        self.pool = ThreadPoolExecutor(max_workers=8)
        others, self.states = registry.beside(registry.DEFAULT)
        self.catalogs = {registry.DEFAULT: self.main, **others}

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)

    # ---------- names, without a request ----------
    @staticmethod
    def _spelled(name):
        """Travel texts write 京都車站 for 京都駅."""
        return name.replace("車站", "駅").replace("车站", "駅")

    def position(self, name):
        from tabetai.providers.geography.places import airport_point, exact_point, locate
        name = self._spelled(name)
        point = airport_point(name) or exact_point(name)
        if point:
            return point
        place = None if self.choices(name) else locate(name)
        # A place without a position of its own gets the one beside it. That is close enough for an
        # estimate, and without it nothing stops a meal across the city.
        return dict(zip(("lat", "lng"), place.point)) if place and place.point else None

    def searchable(self, name):
        from tabetai.providers.geography.tabelog_areas import area_path
        return bool(area_path(self._spelled(name))) and not self.choices(name)

    def choices(self, name):
        from tabetai.providers.geography.tabelog_areas import same_name
        return same_name(name)

    def cuisine(self, text, genre):
        """(cuisine, dish names), or None when no cuisine is known for it."""
        from tabetai.application.search.dish import settle
        found, dish = settle(genre, text)
        return (found, dish) if found else None

    def kind(self, row):
        from tabetai.domain.ranking import _genre_tokens, _token_category
        return next((kind for kind in map(_token_category, _genre_tokens(row)) if kind), None)

    def regional(self, area, kind):
        from tabetai.providers.geography.tabelog_areas import area_path
        from tabetai.storage.food_catalog import food_catalog
        scope = area_path(self._spelled(area)) or ""
        return any(fact["category"] == kind and (scope + "/").startswith(fact["scope"] + "/") for fact in food_catalog()[2])

    # ---------- requests ----------
    def find(self, name, area):
        from tabetai.application.search.by_name import find
        from tabetai.providers.geography.tabelog_areas import area_path
        area = area and self._spelled(area)
        path = area_path(area) or ""
        return find(name, area, self.catalogs, states=self.states, locale=self.locale,
                    wider=path.split("/")[0] if "/" in path else None)

    def recommend(self, request):
        """Ranked rows without cards. The ranking is the one `recommend` uses."""
        from tabetai.application.recommendation import recommend_with_retry
        from tabetai.application.recommendation.candidates import _availability_7d, discover
        from tabetai.application.recommendation.plan import Run
        from tabetai.commands.arguments import parse_args
        argv = ["recommend", "--area", self._spelled(request.area), "--people", str(request.people), "--limit", str(request.limit),
                "--locale", self.locale, "--search-pages", "1"]
        for name in ("date", "meal", "budget"):
            if getattr(request, name):
                argv += [f"--{name}", str(getattr(request, name))]
        if request.date:
            argv += ["--time", request.time]
        args = parse_args(argv)
        args.genre, args.dish = request.genre, request.dish
        for name in ("allergy", "avoid", "prefer", "no_raw", "prefer_vegetarian"):
            setattr(args, name, getattr(request.options, name))
        run = Run(args=args, catalog=self.main, background=self.pool, seat_pool=self.pool, started=time.monotonic(), availability=_availability_7d,
                  first_rank=1, chosen=None, selector=None, assist=None, others=None, prepare_photos=None)
        return [{**row, "provider": registry.DEFAULT} for row in recommend_with_retry(lambda: discover(run)).pool[:request.limit]]

    def detail(self, row):
        return registry.resolve(row["provider"]).catalog().detail(row["url"], self.locale)

    def slots(self, row, day, people):
        catalog = self.catalogs.get(row["provider"])
        read = getattr(catalog, "availability_slots", None)
        if not read or not getattr(catalog, "lists_times", True):
            raise ValueError("Seats are read on the booking page")
        return read(row, day, people, self.locale)

    def seat_state(self, row, day, people, time):
        """`open`, why there is no seat, or None when the platform does not tell."""
        read = getattr(self.catalogs.get(row["provider"]), "seat_state", None)
        return read(row, day, people, self.locale, time) if read else None


def run_itinerary(options):
    from tabetai.presentation.muse.itinerary import export_itinerary, render_itinerary, share_itinerary
    options.wait_providers = registry.names("vacancy")
    if options.itinerary_cmd == "show":
        return itinerary(options, render=render_itinerary)
    if options.itinerary_cmd == "export":
        return itinerary(options, render=export_itinerary)
    if options.itinerary_cmd == "share":
        return itinerary(options, render=share_itinerary)
    provider = registry.resolve(registry.DEFAULT)
    lookups = Lookups(options.locale)
    try:
        with provider.limits():
            if pacing := getattr(lookups.main, "assisted_pacing", None):
                pacing()
            return itinerary(options, lookups=lookups, render=render_itinerary)
    except Exception as error:
        if refusal(error)[0]:
            provider.note(error)
        raise
    finally:
        lookups.close()
