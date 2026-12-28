"""Select automatic sources by destination and task, independently of display language."""
from dataclasses import dataclass

from tabetai.domain.destination import destination

HOME = "JP"


@dataclass(frozen=True)
class Route:
    direct: tuple[str, ...] = ()
    host: tuple[str, ...] = ()


_JAPAN = ("tabelog", "tablecheck", "ikyu", "hotpepper", "omakase")
# Google Maps lists restaurants of every country, so a country without a row of its own still has an answer.
_WORLD = {
    "discover": Route(("google_maps",)),
    "name": Route(("google_maps",)),
    "compare": Route(),
    "after_pick": Route(),
    "partners": Route(),
}
_ROUTES = {
    "JP": {
        "discover": Route(_JAPAN),
        "name": Route(_JAPAN),
        "compare": Route(_JAPAN),
        "after_pick": Route(host=("opentable",)),
        "partners": Route(),
    },
    # OpenTable adds places that book there, judged by its own ratings. The host's connector books, after the pick.
    "US": {**_WORLD, "discover": Route(("google_maps", "opentable", "yelp")), "name": Route(("google_maps", "opentable", "yelp")), "after_pick": Route(host=("opentable",)),
           # Asked for the page of one known place, to complete its card.
           "partners": Route(("opentable", "yelp", "resy"))},
    "TW": {**_WORLD, "partners": Route(("inline",))},
    # Naver Place is the restaurant catalog people in Korea actually open.
    "KR": {**_WORLD, "discover": Route(("naver",)), "name": Route(("naver",))},
}


def route(market, task):
    """Which platforms serve a task in a country: the ones the program asks, and the ones the host asks."""
    policy = _ROUTES.get(market, _WORLD)
    if task not in policy:
        raise ValueError(f"Unsupported task: {task}")
    return policy[task]


def market_of(area, given=None):
    """The country to search in: the one that was given, else what the name says, else Japan."""
    if given:
        return given
    from tabetai.providers.geography.tabelog_areas import area_path
    return HOME if area_path(area) else destination(area) or HOME


def covers(name, market):
    from tabetai.providers.profiles import PROFILES
    markets = next((p.markets for p in PROFILES if p.name == name), ())
    return markets is None or market in markets


def _ranks(name):
    from tabetai.providers.profiles import PROFILES
    profile = next((p for p in PROFILES if p.name == name), None)
    return bool(profile and "recommend" in profile.commands)


def choose(area, given=None, *, provider=None, command="search"):
    """(market, platform) of a request, or an error before anything is sent.

    A platform that does not serve the country would answer "nothing found", which is not true."""
    market = market_of(area, given)
    if command == "vacancy" and market != HOME:
        host = route(market, "after_pick").host
        reason, what = "no_seat_source", f"No platform that this program can ask has seats in {market}"
        step = ("Check the seat with the OpenTable connector: references/opentable.md." if "opentable" in host
                else "Give the restaurant's own page or phone. Never say that it is full.")
    elif provider and not covers(provider, market):
        reason, what = "provider_not_in_country", f"{provider} does not cover {area or market} ({market})"
        step = "Nothing was searched. Run it again without --provider."
    elif command == "recommend" and market != HOME and provider and not _ranks(provider):
        reason, what = "no_ratings", f"{provider} gives no ratings to rank places by in {market}"
        step = "Nothing was searched. Run it again without --provider."
    else:
        return market, provider or route(market, "discover").direct[0]
    error = ValueError(what)
    error.payload = {"error": what, "reason": reason, "market": market,
                     "platforms": list(route(market, "discover").direct), "next_step": step}
    raise error
