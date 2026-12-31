"""Bind static profiles to lazy provider modules and enforce per-provider limits."""

from contextlib import contextmanager
from dataclasses import dataclass
from functools import cached_property
from importlib import import_module
from urllib.parse import urlsplit

from tabetai.providers.transport.errors import status_error
from tabetai.domain.booking_steps import to_confirm
from tabetai.domain.destination import time_zone
from tabetai.domain.google_place import linked_place
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.markets import HOME, covers, place_country, route
from tabetai.providers.profiles import PROFILES, Profile
from tabetai.providers.transport.cooldown import Cooldown, refusal

DEFAULT = route("JP", "discover").direct[0]


@dataclass(frozen=True)
class Provider:
    profile: Profile

    @property
    def name(self):
        return self.profile.name

    def supports(self, command):
        if command == "booking-check":
            return bool(self.profile.booking_module)
        if command == "session-sync":
            return bool(self.profile.session)
        return command in self.profile.commands

    @cached_property
    def module(self):
        return import_module("tabetai.providers.adapters." + self.name)

    def catalog(self):
        """A read-only catalog. After a refusal it sends nothing more; see ``refused``."""
        catalog = self.module.create_catalog()
        return catalog if self.profile.own_limits else _Watched(self, catalog)

    def search(self, args):
        custom = getattr(self.module, "search", None)
        if custom:
            return custom(args)
        catalog = self.catalog()
        query = SearchQuery.from_args(args)
        rows = catalog.search(query)
        if verify := getattr(catalog, "verify_search_menu", None):
            verify(query, rows)
        return {"provider": self.name, "status": "ok", "results": rows, "count": len(rows)}

    def detail(self, args):
        custom = getattr(self.module, "detail", None)
        info = custom(args) if custom else self.catalog().detail(args.url, getattr(args, "locale", "tw"))
        return {key: value for key, value in info.items() if key != "reviews_read"}  # whole lists are for choosing samples

    def card(self, args):
        own = getattr(self.module, "card", None)
        return own(args) if own else self.catalog().enrich({"url": args.url}, getattr(args, "locale", "tw"))

    def gallery(self, args):
        own = getattr(self.module, "gallery", None)
        return own(args) if own else self.catalog().gallery({"url": args.url}, getattr(args, "locale", "tw"))

    def booking_check(self, args):
        if not self.profile.booking_module:
            raise ValueError(f"{self.name} does not support booking checks")
        with self.limits():
            adapter = import_module("tabetai.providers.adapters." + self.profile.booking_module)
            checked = adapter.booking_check(args)
        steps = to_confirm(checked)
        return {**checked, "to_confirm": steps} if steps else checked

    @contextmanager
    def limits(self):
        """Hold a paused provider, and record a limit this call runs into."""
        if self.profile.own_limits:
            yield
            return
        if Cooldown(self.name).remaining():
            raise self._named(status_error("", 429, "Waiting after a recent request limit", None))
        try:
            yield
        except Exception as error:
            named = (getattr(error, "payload", None) or {}).get("provider")
            if not (named and named != self.name):
                self.note(error)
            raise

    def note(self, error):
        """Record a refusal once and name its provider. Other errors return None."""
        named = (getattr(error, "payload", None) or {}).get("provider")
        if named and named != self.name:
            return None  # another provider's limit stays on that provider
        status, asked = refusal(error)
        if status:
            cooldown = Cooldown(self.name)
            if status == 429 and not cooldown.remaining():
                cooldown.start(asked)
            elif status != 429 and not self.profile.own_limits:
                cooldown.refuse()
            self._named(error)
        return status

    def _named(self, error):
        error.payload = {
            "error": str(error),
            **(getattr(error, "payload", None) or {}),
            "provider": self.name,
        }
        return error


# These read no page, so a paused provider still answers them and the other sources can take over.
_TEXT_ONLY = frozenset(("restaurant_id", "booking_link", "area_scope", "area_known", "landmark"))


class _Watched:
    """A catalog that remembers a refusal, even when the workflow handles the error."""

    def __init__(self, provider, catalog):
        self._provider, self._catalog, self.refused = provider, catalog, None

    def __getattr__(self, name):
        value = getattr(self._catalog, name)
        if not callable(value):
            return value

        def call(*args, **kwargs):
            if self.refused and name not in _TEXT_ONLY:
                raise self.refused
            if name not in _TEXT_ONLY and Cooldown(self._provider.name).remaining():
                self.refused = self._provider._named(
                    status_error("", 429, "Waiting after a recent request limit", None)
                )
                raise self.refused
            try:
                return value(*args, **kwargs)
            except Exception as error:
                if self._provider.note(error):
                    self.refused = error
                raise

        return call


_PROVIDERS = {profile.name: Provider(profile) for profile in PROFILES}


def card_labels():
    return {p.name: p.card_label or p.label for p in PROFILES if p.name != DEFAULT}


def rating_scales():
    """(poor, outstanding) ratings of each platform. One without a scale is judged by rank alone."""
    return {p.name: p.rating_scale for p in PROFILES if p.rating_scale}


def booking_sources(primary=None, *, market="JP"):
    """Both waitlist monitoring and direct comparisons use the same readers.

    With `primary`, the others are only extras: one that refused us lately is not asked again. A `primary` that sells
    no seats abroad only tells which restaurant it is, so it comes without a reader."""
    sources = {}
    names = route(market, "compare").direct
    if primary and primary not in names and names and market != HOME:
        names = (primary, *names)
    for name in names:
        if name not in _PROVIDERS:
            continue
        p = _PROVIDERS[name]
        if name == primary and not p.supports("booking-check"):
            sources[name] = (p.catalog(), None)
        elif p.supports("booking-check") and "detail" in p.profile.commands:
            catalog = p.catalog()
            if primary and p.name != primary and isinstance(catalog, _Watched) and Cooldown(p.name).refused():
                catalog.refused = p._named(status_error("", 403, "Refused access recently", None))
            sources[p.name] = (catalog, p.booking_check)
    return sources


def names(command=None):
    return [p.name for p in _PROVIDERS.values() if command is None or p.supports(command)]


def beside(name, *, market="JP", task="discover", city=None, locale=None, area=None):
    """Catalogs to search beside this provider, and why the rest are left out."""
    allowed = route(market, task).direct
    catalogs, states = {}, {}
    planned = []
    for other in _PROVIDERS.values():
        if other.name == name or (other.profile.markets is not None and market not in other.profile.markets):
            continue
        if other.name not in allowed or not other.profile.joins:
            states[other.name] = "not_connected"
        elif task == "discover" and other.profile.discovery_cities and (market, city) not in other.profile.discovery_cities:
            states[other.name] = "unsupported_city"
        elif task == "discover" and other.profile.discovery_locales and locale not in other.profile.discovery_locales:
            states[other.name] = "unsupported_locale"
        else:
            planned.append(other)
    # The CLI has no direct host connector. A planned host-only reader stays in the denominator.
    for host in route(market, task).host:
        if host != name and host not in allowed:
            states[host] = "unavailable"
    # Resolve transient health only after fixing the eligible set.
    for other in planned:
        if Cooldown(other.name).remaining():
            states[other.name] = "paused"
        elif Cooldown(other.name).refused():
            states[other.name] = "refused"
        else:
            try:
                catalog = other.catalog()
                supports = getattr(catalog, "supports_area", None)
                if task == "discover" and area is not None and supports and not supports(market, area):
                    states[other.name] = "unsupported_city"
                else:
                    catalogs[other.name] = catalog
            except Exception as error:
                status = other.note(error)
                states[other.name] = {401: "refused", 403: "refused", 429: "paused"}.get(status, "failed")
    return catalogs, states


def directory_catalogs(market, primary, catalogs, partners):
    """Resolve extra link readers without adding live discovery slots."""
    routed = dict(catalogs)
    readers = [p.name for p in PROFILES if market in p.directory_markets]
    if not catalogs or not readers or primary in readers or not covers(primary, market):
        return routed
    for name in readers:
        pause = Cooldown(name)
        if name not in routed and not (pause.remaining() or pause.refused()):
            routed[name] = resolve(name).catalog()
    for profile in PROFILES:
        if profile.directory_partner and profile.name in partners:
            routed.setdefault(profile.name, partners[profile.name])
    return routed


def partners(market):
    """Catalogs that find their own page of a known place (`counterpart`), except those that stopped us lately."""
    return {name: _PROVIDERS[name].catalog() for name in route(market, "partners").direct
            if not Cooldown(name).remaining() and not Cooldown(name).refused()}


def owner(url):
    """Name of the platform that owns this page, or None."""
    try:
        parts = urlsplit(url or "")
        host = parts.hostname if parts.scheme == "https" and parts.username is None else None
    except ValueError:
        host = None
    owned = next((p.name for p in _PROVIDERS.values() if host in p.profile.hosts), None)
    if owned:
        return owned
    # Map pages share Place ids, but a search URL on the same host is not a restaurant.
    if host in ("map.naver.com", "m.map.naver.com"):
        from tabetai.providers.clients.naver import restaurant_id
        return "naver" if restaurant_id(url) else None
    if host in ("map.kakao.com", "m.map.kakao.com"):
        from tabetai.providers.clients.kakao import restaurant_id
        return "kakao" if restaurant_id(url) else None
    return None


def zone(row):
    """The IANA time zone of a saved place: from its area or address, else from the one country its platform covers.

    None when neither settles it, as for most of the United States."""
    for text in (row.get("area"), row.get("address")):
        if text and (country := place_country(text)):
            return time_zone(text, country)
    markets = _PROVIDERS[name].profile.markets if (name := row.get("provider") or owner(row.get("url"))) in _PROVIDERS else None
    if not name and not linked_place(row.get("url")):
        return time_zone(None, HOME)  # only a name: records from before other countries
    return time_zone(None, markets[0]) if markets and len(markets) == 1 else None


def seat_market(row):
    """The country whose platforms can hold a table at this place: from its area, else from the platform of its page.

    None when the page belongs to a platform of several countries, so only an area can tell."""
    if row.get("area"):
        return place_country(row["area"]) or HOME
    name = row.get("provider") or owner(row.get("url"))
    if not name:
        return None if linked_place(row.get("url")) else HOME
    markets = _PROVIDERS[name].profile.markets
    return HOME if markets and HOME in markets else markets[0] if markets and len(markets) == 1 else None


def witnesses(market, primary):
    """Reads the catalogs that sell no table but know the places of a country, to prove a place that one platform has."""
    from tabetai.providers.clients.openstreetmap import OpenStreetMap
    return lambda: {"openstreetmap": OpenStreetMap(), **beside(primary, market=market, task="witness")[0]} if market != HOME else {}


def identity_source(market):
    """Who tells which restaurant a bare name is, before its seats are asked for."""
    return DEFAULT if market == HOME else "naver" if market == "KR" else "google_maps"


def resolve(name=None, url=None):
    """The named provider, else the one that owns the URL, else the default."""
    return _PROVIDERS[name or owner(url) or ("google_maps" if linked_place(url) else DEFAULT)]
