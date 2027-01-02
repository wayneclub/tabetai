"""Source-native branch locality and bounded printed menu-title mentions.

These are advisory observation inputs, not ingredient, service, availability,
price, dietary or ranking evidence. Never copy a search location or tokenize a
free-form street address to invent the restaurant's locality.
"""
from dataclasses import dataclass
from hashlib import sha256
from functools import lru_cache
import re
from urllib.parse import urlsplit

from tabetai.domain.destination import _state
from tabetai.domain.market_directory import MARKET_DIRECTORY
from tabetai.knowledge.db_schema import normalize


# Source field paths, not a city/food taxonomy. Only the two dedicated-market
# services establish a country independently of their structured address value.
_LOCALITY_FIELDS = {
    ("ifoodie", "restaurant.city"): "TW",
    ("tabelog", "Restaurant.address"): "JP",
    ("tablecheck", "shop.address"): None,
    ("tablecheck", "shop.alt_address"): None,
    ("opentable", "restaurant.address"): None,
    ("yelp", "business.location.address"): None,
}
_MENU_FIELDS = {("opentable", "restaurantProfile.menus.menuData"),
                ("naver", "business.placeMenus.items")}
_COUNTRIES = {normalize(name): code for code, (name, _) in MARKET_DIRECTORY.items()}


def _text(value, limit=180):
    if (not isinstance(value, str) or not 0 < len(value.strip()) <= limit
            or any(ord(ch) < 32 for ch in value) or re.search(r"[<>]|https?://", value, re.I)):
        return None
    return value.strip()


def _key(provider, ident):
    if not isinstance(provider, str) or not re.fullmatch(r"[a-z_]+", provider):
        return None
    if type(ident) not in (str, int):
        return None
    ident = str(ident).strip()
    if ident.startswith(provider + ":"):
        ident = ident[len(provider) + 1:]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", ident):
        return None
    return provider + ":" + ident


def _identity(entry, provider):
    if not isinstance(entry, dict) or entry.get("provider") not in (None, "", provider):
        return None
    explicit = entry.get("provider_id")
    if explicit is not None:
        return explicit if isinstance(explicit, str) and _key(provider, explicit) == explicit else None
    return _key(provider, entry.get("id"))


def native_locality(provider, ident, source, *, city, region=None, country=None):
    """An internal adapter observation, deliberately not a normalized city guess.

    Retain inconsistent structured values so the consumer can reject them. This
    factory is only called when the adapter actually receives those native fields.
    """
    if (provider, source) not in _LOCALITY_FIELDS or not (key := _key(provider, ident)):
        return {}
    if not (city := _text(city)):
        return {}
    if isinstance(country, dict) and country.get("@type") == "Country":
        country = country.get("name")
    fields = {"provider": provider, "provider_id": key, "source": source, "city": city}
    for name, value in (("region", region), ("country", country)):
        if value is not None and value != "":
            if not (value := _text(value)):
                return {}
            fields[name] = value
    return {"_branch_locality": [fields]}


def _country(value):
    if not isinstance(value, str):
        return None
    return value.upper() if value.upper() in MARKET_DIRECTORY else _COUNTRIES.get(normalize(value))


def _market(scope):
    return scope.split(":")[1].upper() if isinstance(scope, str) and re.fullmatch(r"place:[a-z]{2}:[a-z0-9_-]+:[a-z0-9-]+", scope) else None


def _city_scope(record, resolver, market):
    """Resolve typed native fields using the existing exact locality resolver.

    For structured Japanese prefecture+ward, try the actual concatenated native
    components. For multinationals do not supply query country to the resolver;
    an independently named locality or explicit source country must establish it.
    """
    fixed = _LOCALITY_FIELDS[(record["provider"], record["source"])]
    city, region = record.get("city"), record.get("region")
    country = record.get("country")
    declared = _country(country) if country is not None else None
    if country is not None and declared is None:
        return None, "source_country_unrecognized"
    if fixed and declared and fixed != declared or declared and declared != market or fixed and fixed != market:
        return None, "source_locality_conflict"
    if (not _text(city) or re.search(r"[,、/]", city)
            or region is not None and (not _text(region) or re.search(r"[,、/]", region))):
        return None, "source_locality_unrecognized"
    trusted_market = declared or fixed
    city_global = resolver(city, None)
    city_qualified = resolver(city, trusted_market) if trusted_market else city_global
    region_global = resolver(region, None) if region else None
    if region:
        combined = resolver(f"{city}, {region}", trusted_market)
        if (trusted_market == "JP" or not trusted_market) and not combined:
            combined = resolver(region + city, trusted_market)
        # The resolver accepts exact locality aliases but can otherwise choose
        # the recognized component of a compound. Never let the region replace
        # an independently known different city, or two named cities agree.
        if combined and region_global and region_global != combined:
            return None, "source_locality_conflict"
        if city_global and combined and city_global != combined:
            # A structured state may disambiguate the same place name (Paris,
            # TX). A result for a different city is never a disambiguation.
            if city_global.rsplit(":", 1)[-1] != combined.rsplit(":", 1)[-1]:
                return None, "source_locality_conflict"
        if not combined:
            stated_state = _state(f"{city}, {region}")
            conflict = city_global and (_market(city_global) != market or (
                _market(city_global) == "US" and stated_state and stated_state != city_global.split(":")[2]))
            return None, "source_locality_conflict" if conflict else "source_locality_unrecognized"
        # US subdivisions are part of the existing exact scope; validate the
        # stated state too. The query resolver can ignore an unknown suffix.
        if _market(combined) == "US" and _state(f"{city}, {region}") != combined.split(":")[2]:
            return None, "source_locality_conflict"
        scope = combined
    else:
        scope = city_qualified
    if not scope:
        return None, ("source_locality_conflict" if city_global and _market(city_global) != market
                      else "source_locality_unrecognized")
    if _market(scope) != market or trusted_market and _market(scope) != trusted_market:
        return None, "source_locality_conflict"
    return scope, "matched_source_locality"


@dataclass(frozen=True)
class BranchLocality:
    regions: frozenset[str]
    reason: str


def branch_locality(row, info, resolver, market):
    """Only this provider branch's mutually consistent structured fields count."""
    unknown = lambda why: BranchLocality(frozenset(), why)
    if not callable(resolver) or market not in MARKET_DIRECTORY or not isinstance(row, dict):
        return unknown("source_locality_unavailable")
    info = info or {}
    provider = row.get("provider") or info.get("provider")
    if not provider:
        return unknown("source_identity_missing")
    identity = _identity(row, provider)
    detail_identity = _identity(info, provider)
    if (not identity or detail_identity and identity != detail_identity
            or any(rec.get(flag) for rec in (row, info) for flag in
                   ("link_status", "_enrich_failed", "identity_conflict", "_identity_conflict"))):
        return unknown("source_identity_conflict")
    if info.get("provider") not in (None, "", provider) or any(
        record.get("market") not in (None, "", market) for record in (row, info)
    ):
        return unknown("source_locality_conflict")
    scopes = set()
    unresolved_alternate = False
    primary_tablecheck = False
    for record in (row, info):
        evidence = record.get("_branch_locality")
        if evidence is None:
            continue
        if not isinstance(evidence, list) or not 1 <= len(evidence) <= 4:
            return unknown("source_locality_unrecognized")
        if _identity(record, provider) != identity:
            return unknown("source_identity_conflict")
        for item in evidence:
            if (not isinstance(item, dict) or set(item) - {"provider", "provider_id", "source", "city", "region", "country"}
                    or item.get("provider") != provider or item.get("provider_id") != identity
                    or (provider, item.get("source")) not in _LOCALITY_FIELDS):
                return unknown("source_identity_conflict")
            scope, reason = _city_scope(item, resolver, market)
            if not scope:
                if item["source"] == "shop.alt_address" and reason == "source_locality_unrecognized":
                    # A localized romanization of the very same source address
                    # can be unsupported. It does not override a recognized
                    # native address, but it can never prove a locality alone.
                    unresolved_alternate = True
                    continue
                return unknown(reason)
            primary_tablecheck |= item["source"] == "shop.address"
            scopes.add(scope)
    if unresolved_alternate and not primary_tablecheck:
        return unknown("source_locality_unrecognized")
    if len(scopes) != 1:
        return unknown("source_locality_conflict" if scopes else "source_locality_missing")
    return BranchLocality(frozenset(scopes), "matched_source_locality")


def branch_regions(row, info, resolver, market):
    return set(branch_locality(row, info, resolver, market).regions)


def native_menu_title(provider, ident, source, title):
    """Bind a provider-owned structured item title before any translations."""
    if (provider, source) not in _MENU_FIELDS or not (key := _key(provider, ident)) or not (title := _text(title)):
        return {}
    return {"_native_menu_title": {"provider_id": key, "source": source,
                                   "title_sha256": sha256(title.encode()).hexdigest()}}


def _source_url(value):
    if not isinstance(value, str) or len(value) > 1000:
        return None
    try:
        url = urlsplit(value)
        if url.scheme != "https" or not url.hostname or url.username is not None or url.port not in (None, 443):
            return None
        return url
    except ValueError:
        return None


def _tabelog_menu_url(row, item):
    base, source = _source_url(row.get("url")), _source_url(item.get("source_url"))
    if not base or not source or base.hostname not in ("tabelog.com", "www.tabelog.com", "s.tabelog.com") or source.hostname != base.hostname:
        return False
    # Same exact restaurant id and route, never a generic list or another
    # branch's menu/review page. Localized paths may differ only by language.
    pattern = r"/(?:tw/|en/|kr/|cn/|th/)?([a-z]+/A\d+/A\d+/\d{6,})(?:/dtlmenu(?:/(?:lunch|food|drink))?)?/?"
    a, b = re.fullmatch(pattern, base.path), re.fullmatch(pattern, source.path)
    return bool(a and b and a[1] == b[1] and "/dtlmenu" in source.path and a[1].rsplit("/", 1)[-1] == str(row.get("id")))


def source_menu_title(row, info, item):
    """Return an actual printed name only; an unproven menu/hint/section abstains.

    Existing accepted first-party menu identity and native structured item proofs
    are reused. Do not reinterpret user-recommended dishes as operator menus.
    Timing and eligibility checks are still the caller's responsibility.
    """
    if not all(isinstance(x, dict) for x in (row, info, item)):
        return None
    if (info.get("menu_hints_only") or info.get("_menu_failed") or info.get("_enrich_failed")
            or info.get("menu_source") in ("popular_dishes", "booking_upgrades")
            or info.get("menu_scope") in ("recommended_items", "dish_hints", "menu_photos", "menu_link", "menu_photo_links", "courses_only")
            or item.get("source") in ("review", "dish_hint", "delivery", "pickup", "section", "menu_link", "option", "menu_file", "document", "booking_upgrade", "order_menu")
            or item.get("sold_out") or item.get("serving") is False):
        return None
    provider = row.get("provider") or info.get("provider")
    if (not provider or not (identity := _identity(row, provider))
            or _identity(info, provider) != identity or any(rec.get(flag) for rec in (row, info) for flag in
                ("link_status", "identity_conflict", "_identity_conflict"))):
        return None
    title = _text(item.get("name_original") or item.get("name"))
    if not title or any(_NEGATED.search(normalize(value)) for key in ("name_original", "name", "variant")
                        if isinstance(value := item.get(key), str)):
        return None
    marker = item.get("_native_menu_title")
    if isinstance(marker, dict) and (provider, marker.get("source")) in _MENU_FIELDS:
        if marker == {"provider_id": identity, "source": marker["source"], "title_sha256": sha256(title.encode()).hexdigest()}:
            return title
        return None
    if provider == "tabelog" and _tabelog_menu_url(row, item):
        return title
    if ((item.get("source") == "official_menu" or info.get("menu_source") == "official_menu")
            and info.get("menu_scope") == "official_items"
            and item.get("source_url") == info.get("official_menu_url") and _source_url(item.get("source_url"))):
        return title
    return None


# General lexical disqualifiers, not cuisine or country-specific data. Do not
# turn absence, substitutions or imitation/variant-only advertisements into a
# positive dish/ingredient mention. Exact positive names remain the fast path.
_NEGATED = re.compile(r"(?:\b(?:without|no|free[- ]?of|imitation|mock|substitute|not|flavou?red|style|sin|sans|sans sucre)\b|\bfree\b|[- ]free\b|不含|不加|無添加|無糖|无糖|無酒精|无酒精|非|仿|風味|风味|抜き|なし|不使用|맛만|없는|무첨가|무설탕|대체)", re.I)
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+\Z")


@lru_cache(maxsize=2048)
def _alias_pattern(alias):
    if _CJK.fullmatch(alias):
        return re.compile(rf"(?<!\w){re.escape(alias)}(?=$|[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]|\W)")
    return re.compile(rf"(?<!\w){re.escape(alias)}(?!\w)")


def menu_matches(value, verified_alias_map):
    """Exact canonical alias names mentioned in a bounded positive printed title.

    Latin and other spaced languages require Unicode token boundaries. Where
    CJK scripts have no spaces, accept a known multi-character alias only at
    the start of a native title token, never an arbitrary interior substring.
    Overlapping aliases prefer the longest; equal-span distinct IDs abstain.
    Caller supplies only globally unique, approved exact alias mappings. A title
    mention does not establish the recipe, real ingredient, local sourcing,
    eligibility, allergen status or availability.
    """
    if not (value := _text(value)) or not isinstance(verified_alias_map, dict) or len(verified_alias_map) > 1024:
        return ()
    title = normalize(value)
    if not title or _NEGATED.search(title):
        return ()
    if (direct := verified_alias_map.get(title)) and isinstance(direct, str):
        return (direct,)
    matches = []
    for alias, subject in verified_alias_map.items():
        if (not isinstance(alias, str) or not isinstance(subject, str) or len(alias) < 2
                or len(alias) > 180 or alias != normalize(alias) or not subject):
            continue
        for hit in _alias_pattern(alias).finditer(title):
            matches.append((hit.start(), hit.end(), subject))
    chosen = []
    for start, end, subject in sorted(matches, key=lambda m: (-(m[1] - m[0]), m[0], m[2])):
        if any(start < b and end > a for a, b, _ in chosen):
            continue
        chosen.append((start, end, subject))
    return tuple(dict.fromkeys(subject for _, _, subject in sorted(chosen)))
