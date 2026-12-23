"""Which provider answers a command. Add a provider here and nowhere else.

Provider modules load on first use, so one command never imports the others.
A module supplies ``create_catalog()``, ``search(args)``, ``detail(args)`` and
``booking_check(args)``. ``card`` and ``gallery`` come from the catalog unless
the module has its own.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from importlib import import_module
from urllib.error import HTTPError
from urllib.parse import urlsplit

from tabetai.providers.cooldown import Cooldown, refusal

DEFAULT = "tabelog"


@dataclass(frozen=True)
class Provider:
    name: str
    hosts: frozenset
    booking_module: str | None = None  # when booking_check lives in its own file
    snapshots: bool = False            # directory snapshots of a search
    own_limits: bool = False           # its HTTP client already pauses and stops
    joins: bool = False                # has an allowed one-request list for a combined search

    def _module(self, name=None):
        return import_module("tabetai.providers." + (name or self.name))

    def catalog(self):
        """A read-only catalog. After a refusal it sends nothing more; see ``refused``."""
        catalog = self._module().create_catalog()
        return catalog if self.own_limits else _Watched(self, catalog)

    def search(self, args):
        return self._module().search(args)

    def detail(self, args):
        return self._module().detail(args)

    def card(self, args):
        own = getattr(self._module(), "card", None)
        return own(args) if own else self.catalog().enrich({"url": args.url}, getattr(args, "locale", "tw"))

    def gallery(self, args):
        own = getattr(self._module(), "gallery", None)
        return own(args) if own else self.catalog().gallery({"url": args.url}, getattr(args, "locale", "tw"))

    def booking_check(self, args):
        return self._module(self.booking_module).booking_check(args)

    @contextmanager
    def limits(self):
        """Hold a paused provider, and record a limit this call runs into."""
        if self.own_limits:
            yield
            return
        if Cooldown(self.name).remaining():
            raise self._named(HTTPError("", 429, "Waiting after a recent request limit", None, None))
        try:
            yield
        except Exception as error:
            self.note(error)
            raise

    def note(self, error):
        """Record a refusal once and name its provider. Other errors return None."""
        status, asked = refusal(error)
        if status:
            cooldown = Cooldown(self.name)
            if status == 429 and not cooldown.remaining():
                cooldown.start(asked)
            self._named(error)
        return status

    def _named(self, error):
        error.payload = {"error": str(error), **(getattr(error, "payload", None) or {}), "provider": self.name}
        return error


class _Watched:
    """A catalog that remembers a refusal, even when the workflow handles the error."""

    def __init__(self, provider, catalog):
        self._provider, self._catalog, self.refused = provider, catalog, None

    def __getattr__(self, name):
        value = getattr(self._catalog, name)
        if not callable(value):
            return value

        def call(*args, **kwargs):
            if self.refused and name not in ("restaurant_id", "booking_link"):  # these only build text
                raise self.refused
            try:
                return value(*args, **kwargs)
            except Exception as error:
                if self._provider.note(error):
                    self.refused = error
                raise
        return call


_PROVIDERS = {p.name: p for p in (
    Provider("tabelog", frozenset({"tabelog.com", "s.tabelog.com"}), booking_module="booking",
             snapshots=True, own_limits=True),
    Provider("tablecheck", frozenset({"www.tablecheck.com", "tablecheck.com"}), joins=True),
    Provider("ikyu", frozenset({"restaurant.ikyu.com"}), joins=True),
    Provider("hotpepper", frozenset({"www.hotpepper.jp", "hotpepper.jp"}), joins=True),
)}


def names():
    return list(_PROVIDERS)


def beside(name):
    """Catalogs to search beside this provider, and why the rest are left out."""
    catalogs, states = {}, {}
    for other in _PROVIDERS.values():
        if other.name == name:
            continue
        if not other.joins:
            states[other.name] = "not_connected"
        elif Cooldown(other.name).remaining():
            states[other.name] = "paused"
        else:
            catalogs[other.name] = other.catalog()
    return catalogs, states


def resolve(name=None, url=None):
    """The named provider, else the one that owns the URL, else the default."""
    if name:
        return _PROVIDERS[name]
    try:
        parts = urlsplit(url or "")
        host = parts.hostname if parts.scheme == "https" and parts.username is None else None
    except ValueError:
        host = None
    return next((p for p in _PROVIDERS.values() if host in p.hosts), _PROVIDERS[DEFAULT])
