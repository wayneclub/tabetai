"""Select automatic sources by destination and task, independently of display language."""
from dataclasses import dataclass

from tabetai.domain.destination import destination

HOME = "JP"


@dataclass(frozen=True)
class Route:
    direct: tuple[str, ...] = ()
    host: tuple[str, ...] = ()


_JAPAN = ("tabelog", "tablecheck", "ikyu", "hotpepper", "omakase")
_ROUTES = {
    "JP": {
        "discover": Route(_JAPAN),
        "name": Route(_JAPAN),
        "compare": Route(_JAPAN),
        "after_pick": Route(host=("opentable",)),
    },
}
# Preview only. Host support and destination-specific checks must pass before activation.
_PILOTS = {
    "US": {task: Route(host=("opentable",)) for task in ("discover", "name", "compare", "after_pick")},
}


def route(market, task, *, preview=False):
    policy = _ROUTES.get(market)
    if policy is None and preview:
        policy = _PILOTS.get(market)
    if not policy or task not in policy:
        raise ValueError(f"Unsupported market or task: {market}/{task}")
    return policy[task]


def market_of(area, given=None):
    """The country to search in: the one that was given, else what the name says, else Japan."""
    if given:
        return given
    from tabetai.providers.geography.tabelog_areas import area_path
    return HOME if area_path(area) else destination(area) or HOME


def require_market(area, given=None, *, command="recommend", provider=None):
    """The market of this request, or an error before anything is sent. A place abroad is not "no results".

    A platform that covers every country may be searched by name of the platform. That turns no market on."""
    market = market_of(area, given)
    if market in _ROUTES:
        return market
    if command == "search" and provider:
        from tabetai.providers.profiles import PROFILES
        if any(p.name == provider and p.worldwide for p in PROFILES):
            return market
    error = ValueError(f"{area or market} is outside the countries this program covers")
    error.payload = {"error": str(error), "reason": "unsupported_destination", "market": market,
                     "supported": sorted(_ROUTES), "next_step":
                     "Tell the user that only Japan is covered. Nothing was searched, so do not say that nothing was "
                     "found. Use general restaurant search for this place."}
    raise error
