"""Read shared platform facts without loading an adapter or a host."""
import json
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple


class Facts(NamedTuple):
    primary: bool = False
    price_market: str = ""
    price_model: str = ""
    rating: str = ""
    rating_max: int = 5
    badge: str = ""
    icon: str | None = None
    contact: int = 0
    budget: int = 0
    hours: bool = False
    maintains_address: bool = False
    menu_page: str = ""
    mine_reviews: bool = True
    histogram_requires_native_total: bool = False
    native_review_aspects: tuple[str, ...] = ()
    native_review_aspect_max: int = 0  # Capability, never a rights attestation.
    traditional_text: bool = False
    early_partner: bool = False
    map_identity: bool = False
    verified_map_link: bool = False
    official_lookup: bool = False
    name_lookup_priority: int = 0
    listing_link: str = ""
    public_specialty_field: str = ""  # Native item name attests a public lead only.
    plain_named_menu: bool = False  # Published restaurant menu may contain plain unlinked item titles.
    branch_menu_read: bool = False
    partner_menu: bool = False
    partner_waitlist: bool = False
    ordered_reads: bool = False
    points: str = ""
    per_person: tuple[int, ...] = ()
    some_shops: bool = False
    logo_bg: str = ""
    logo_size: str = ""
    guest_photos: tuple[str, ...] = ()  # in the address of a photo that a guest posted, not the restaurant
    map_search: str = ""  # its own map, for the guest in its country
    map_country: tuple[str, ...] = ()  # market code and phone prefix of that country
    context_locality_fields: tuple[str, ...] = ()  # native structured branch fields, never query fields
    context_locality_market: str = ""  # intrinsically dedicated-market source only
    context_locality_alternate: str = ""  # a translated spelling may not resolve independently
    context_menu_fields: tuple[str, ...] = ()  # exact native operator-menu paths
    context_menu_hosts: tuple[str, ...] = ()  # exact hosts for branch-bound item links
    context_menu_path: str = ""  # pattern with a branch ID group and a named menu group


def _load():
    path = Path(__file__).parents[1] / "knowledge" / "platforms.json"
    return {name: Facts(**{k: tuple(v) if isinstance(v, list) else v for k, v in fields.items()})
            for name, fields in json.loads(path.read_text(encoding="utf-8")).items()}


PLATFORMS = MappingProxyType(_load())
_UNKNOWN = Facts()
DEFAULT, = (name for name, value in PLATFORMS.items() if value.primary)
MAP_SOURCE, = (name for name, value in PLATFORMS.items() if value.map_identity)
LISTING_LINKS = tuple(value.listing_link for value in PLATFORMS.values() if value.listing_link)
GUEST_PHOTOS = tuple(mark for value in PLATFORMS.values() for mark in value.guest_photos)
ORDERED_READS = tuple(name for name, value in PLATFORMS.items() if value.ordered_reads)


def facts(provider):
    return PLATFORMS.get(provider, _UNKNOWN)


def five_point(provider, value):
    """A platform's rating on the scale of five that the shared rules use."""
    return value and value * 5 / facts(provider).rating_max


def meets(provider, value, floor):
    """Whether a rating reaches a floor. A floor above five was given on the platform's own scale."""
    return bool(value) and (value if floor > 5 else five_point(provider, value)) >= floor


def country_maps(market=None, phone=None):
    """(name, search address) of the maps people use in the country of this place."""
    number = (phone or "").replace(" ", "")
    return [(value.rating, value.map_search) for value in PLATFORMS.values()
            if value.map_search and (market == value.map_country[0] or number.startswith(value.map_country[1]))]
