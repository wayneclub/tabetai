"""Select automatic sources by destination and task, independently of display language."""
from dataclasses import dataclass

from tabetai.domain.destination import destination
from tabetai.domain.market_directory import MARKET_DIRECTORY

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
    "witness": Route(("tripadvisor",)),  # who else knows a place that the map does not have by this name
    "seats": Route(),  # readers that `vacancy` may choose by itself. OpenTable follows them, see `route`
}
_ROUTES = {
    "CN": {**_WORLD, "discover": Route(("google_maps", "tripadvisor"))},
    "AU": {**_WORLD, "discover": Route(("google_maps", "tripadvisor", "yelp"))},
    "CA": {**_WORLD, "discover": Route(("google_maps", "tripadvisor", "resy", "yelp")), "seats": Route(("resy",))},
    # TheFork answers with the places nearest to a city centre, so it adds places but finds no names.
    **{market: {**_WORLD, "discover": Route(("google_maps", "tripadvisor", "thefork", "yelp")), "seats": Route(("thefork",))}
       for market in ("FR", "ES", "IT", "GB", "DE", "NL", "BE", "CH", "PT", "AT", "SE", "PL")},
    "SG": {**_WORLD, "discover": Route(("google_maps", "tripadvisor", "eatigo", "hungry_hub", "chope", "grab_dineout")), "name": Route(("google_maps", "eatigo", "hungry_hub", "chope", "grab_dineout")),
           "partners": Route(("inline",)), "seats": Route(("chope", "hungry_hub", "eatigo", "inline"))},
    # Wongnai is the restaurant catalog people in Thailand actually open.
    "TH": {**_WORLD, "discover": Route(("wongnai", "google_maps", "tripadvisor", "eatigo", "hungry_hub", "chope", "grab_dineout")), "name": Route(("wongnai", "google_maps", "eatigo", "hungry_hub", "chope", "grab_dineout")),
           "witness": Route(("wongnai", "tripadvisor")), "seats": Route(("hungry_hub", "chope", "eatigo"))},
    "ID": {**_WORLD, "discover": Route(("google_maps", "chope", "grab_dineout", "tripadvisor")), "name": Route(("google_maps", "chope", "grab_dineout")),
           "seats": Route(("chope",))},
    "MY": {**_WORLD, "discover": Route(("google_maps", "grab_dineout", "hungry_hub", "eatigo", "tripadvisor")), "name": Route(("google_maps", "grab_dineout", "hungry_hub", "eatigo")),
           "seats": Route(("hungry_hub", "eatigo", "grab_dineout"))},
    "PH": {**_WORLD, "discover": Route(("google_maps", "grab_dineout", "eatigo", "tripadvisor")), "name": Route(("google_maps", "grab_dineout", "eatigo")),
           "seats": Route(("eatigo",))},
    "VN": {**_WORLD, "discover": Route(("google_maps", "grab_dineout", "hungry_hub", "tripadvisor")), "name": Route(("google_maps", "grab_dineout", "hungry_hub")),
           "seats": Route(("hungry_hub", "grab_dineout"))},
    # OpenRice is the restaurant catalog people in Hong Kong actually open.
    "HK": {**_WORLD, "discover": Route(("openrice", "google_maps", "tripadvisor", "eatigo")), "name": Route(("openrice", "google_maps", "eatigo")), "partners": Route(("inline",)),
           "seats": Route(("openrice", "inline", "eatigo"))},
    "JP": {
        "discover": Route(_JAPAN + ("opentable", "tripadvisor")),
        "name": Route(_JAPAN),
        "compare": Route(_JAPAN),
        "after_pick": Route(host=("opentable",)),
        "partners": Route(),
        "witness": Route(),
        "seats": Route(),
    },
    # OpenTable adds places that book there, judged by its own ratings. The host's connector books, after the pick.
    "US": {**_WORLD, "discover": Route(("google_maps", "opentable", "resy", "tripadvisor", "yelp")),
           "name": Route(("google_maps", "opentable", "yelp")), "after_pick": Route(host=("opentable",)),
           # Asked for the page of one known place, to complete its card.
           "partners": Route(("opentable", "yelp", "resy")), "seats": Route(("resy",))},
    "TW": {**_WORLD, "discover": Route(("google_maps", "inline", "ifoodie", "tripadvisor")), "partners": Route(("inline",)),
           "witness": Route(("ifoodie", "tripadvisor")), "seats": Route(("inline",))},
    # Naver Place is the restaurant catalog people in Korea actually open. Kakao Map joins beside it.
    "KR": {**_WORLD, "discover": Route(("naver", "kakao", "tripadvisor")), "name": Route(("naver", "kakao")),
           "witness": Route(("kakao", "tripadvisor")), "partners": Route(("catchtable",)), "seats": Route(("catchtable", "naver"))},
    # Reztoran lists curated Turkish restaurants with live reservation widgets.
    "TR": {**_WORLD, "discover": Route(("reztoran", "google_maps", "tripadvisor")), "name": Route(("reztoran", "google_maps")),
           "seats": Route(("reztoran",))},
    # Zomato and Eat App cover Dubai / Abu Dhabi with live reservation availability.
    "AE": {**_WORLD, "discover": Route(("zomato", "eatapp", "google_maps", "tripadvisor")), "name": Route(("zomato", "eatapp", "google_maps")),
           "seats": Route(("zomato", "eatapp"))},
}


def route(market, task):
    """Which platforms serve a task in a country: the ones the program asks, and the ones the host asks."""
    policy = _ROUTES.get(market, _WORLD)
    if task not in policy:
        raise ValueError(f"Unsupported task: {task}")
    selection = policy[task]
    if task == "compare" and market != HOME:
        seats = route(market, "seats").direct  # whoever sells a table there. SevenRooms has no search, so only a known page asks it
        return Route(seats + ("sevenrooms",) if seats else ())
    if task == "seats" and market in MARKET_DIRECTORY and market not in (HOME, "KR", "CN"):
        return Route(selection.direct + ("opentable",), selection.host)
    # Seoul returned a distant namesake only. Keep explicit lookup there.
    if task == "discover" and market in MARKET_DIRECTORY and market != "KR" and "opentable" not in selection.direct:
        return Route(selection.direct + ("opentable",), selection.host)
    # Where it takes bookings, it also has the photos that a restaurant chose itself.
    if task == "partners" and market in MARKET_DIRECTORY and market not in (HOME, "KR") and "opentable" not in selection.direct:
        return Route(selection.direct + ("opentable",), selection.host)
    return selection


def market_of(area, given=None):
    """The country to search in: the one that was given, else what the name says, else Japan."""
    if given:
        return given
    from tabetai.providers.geography.tabelog_areas import area_path
    return HOME if area_path(area) else destination(area) or HOME


def place_country(text):
    """The country an area or address names, or None."""
    from tabetai.providers.geography.tabelog_areas import area_path
    return HOME if area_path(text) else destination(text)


def resolve_destination(area, given=None):
    from tabetai.domain.destination import resolve
    from tabetai.providers.geography.tabelog_areas import area_path, require_one_place
    require_one_place(area)
    path = area_path(area)
    japan_paths = ()
    if area and not path:
        # Recognize a JP locality even when followed by a contradictory country.
        # If two exact Japanese components are unrelated the domain must
        # clarify rather than silently select the first.
        import re
        parts = [part.strip() for part in re.split("[,、]", area)]
        path = area_path(parts[0])
        japan_paths = tuple(found for part in parts if (found := area_path(part)))
    japanese = area in ("富士山", "Mt Fuji", "Mount Fuji")
    if area and not path and not japanese:
        from tabetai.providers.geography.places import PLACES, exact_point
        japanese = area in PLACES or bool(exact_point(area))
    return resolve(area, given, japan_path=path, japanese=japanese, japan_paths=japan_paths)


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
    market = resolve_destination(area, given)["market"]
    return select_provider(market, area, provider=provider, command=command)


def _first_available(market, *, command="search"):
    """First direct provider in the market route not paused or refused lately."""
    candidates = route(market, "discover").direct
    if market == HOME:
        return candidates[0]
    from tabetai.providers.transport.cooldown import Cooldown
    for name in candidates:
        if command == "recommend" and not _ranks(name):
            continue
        pause = Cooldown(name)
        if not pause.remaining() and not pause.refused():
            return name
    return candidates[0]


def _has_seats(name):
    from tabetai.providers.profiles import PROFILES
    profile = next((p for p in PROFILES if p.name == name), None)
    return bool(profile and "vacancy" in profile.commands and profile.booking_module)


def seat_readers(market):
    """Platforms that can be asked for a table in this country without being named, except those that stopped us lately."""
    from tabetai.providers.transport.cooldown import Cooldown
    return [name for name in route(market, "seats").direct
            if not Cooldown(name).remaining() and not Cooldown(name).refused()]


def select_provider(market, area, *, provider=None, command="search"):
    """Select a platform only after the caller validated the destination."""
    if command == "vacancy" and market != HOME:
        if provider and covers(provider, market) and _has_seats(provider):
            return market, provider
        ready = [] if provider else seat_readers(market)
        if ready:
            return market, ready[0]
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
        return market, provider or _first_available(market, command=command)
    error = ValueError(what)
    error.payload = {"error": what, "reason": reason, "market": market,
                     "platforms": list(route(market, "discover").direct), "next_step": step}
    raise error


def verified_context_scope(area, market=None):
    """An exact source locality with an established city, never a free-text address guess."""
    from tabetai.domain.destination import context_scope_id, exact_context_locality
    from tabetai.providers.geography.tabelog_areas import area_path
    if not isinstance(area, str) or not area.strip() or len(area) > 180:
        return None
    try:
        resolved = resolve_destination(area, market)
    except ValueError:
        return None
    # The exact JP provider path is the established district-to-city mapping.
    if resolved["market"] == HOME and area_path(area):
        return context_scope_id(resolved)
    if exact_context_locality(area, resolved):
        return context_scope_id(resolved)
    return None
