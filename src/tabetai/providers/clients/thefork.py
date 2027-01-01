"""Read-only HTTP client for TheFork's public GraphQL gateway.

All network requests go through ``tabetai.providers.transport.browser_http`` so
they share Tabetai's host turn pacing, refusal tracking, and single-egress
contract. No login session or stored cookies are used.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import json
import re
import zlib
from typing import Any
from urllib.parse import urlsplit

from tabetai.domain.platforms import meets
from tabetai.domain.venue import without_accents
from tabetai.providers.clients import listing
from tabetai.providers.transport import browser_http, reading, web
from tabetai.providers.transport.disk_cache import DiskCache
from tabetai.providers.transport.errors import status_error

_ANSWERS = DiskCache("answers")
_CACHEABLE_OPS: dict[str, float] = {
    "RestaurantDetail": reading.PAGE_S,
    "RestaurantMenuOverview": reading.PAGE_S,
    "RestaurantAndDinersPhotos": reading.LIST_S,
    "ReviewsList": reading.PAGE_S,
    "SeoCrossSellRestaurants": reading.LIST_S,
}
_NEARLY_EMPTY = 120

PROVIDER = "thefork"
ORIGIN_URL = "https://www.thefork.com"
GRAPHQL_URL = "https://www.thefork.com/api/graphql"
IMAGE_HOSTS = ("cdn.thefork.com",)

THEFORK_HOSTS = frozenset({
    "www.thefork.com", "thefork.com",
    "www.thefork.fr", "thefork.fr",
    "www.thefork.co.uk", "thefork.co.uk",
    "www.thefork.es", "thefork.es",
    "www.thefork.it", "thefork.it",
    "www.thefork.de", "thefork.de",
    "www.thefork.nl", "thefork.nl",
    "www.thefork.be", "thefork.be",
    "www.thefork.ch", "thefork.ch",
    "www.thefork.pt", "thefork.pt",
    "www.thefork.at", "thefork.at",
    "www.thefork.se", "thefork.se",
    "www.thefork.pl", "thefork.pl",
    "www.lafourchette.com", "lafourchette.com",
})

MARKETS = ("FR", "ES", "IT", "GB", "DE", "NL", "BE", "CH", "PT", "AT", "SE", "PL")

_LOCALE_MAP = {
    "en": "en-US",
    "en-us": "en-US",
    "en-gb": "en-GB",
    "en_gb": "en-GB",
    "fr": "fr-FR",
    "fr-fr": "fr-FR",
    "es": "es-ES",
    "es-es": "es-ES",
    "it": "it-IT",
    "it-it": "it-IT",
    "de": "de-DE",
    "de-de": "de-DE",
    "pt": "pt-PT",
    "pt-pt": "pt-PT",
    "nl": "nl-NL",
    "nl-nl": "nl-NL",
    "sv": "sv-SE",
    "sv-se": "sv-SE",
    "pl": "pl-PL",
    "pl-pl": "pl-PL",
    "tw": "zh-TW",
    "zh-tw": "zh-TW",
    "zh_tw": "zh-TW",
    "zh-hk": "zh-HK",
    "zh-hant": "zh-TW",
    "cn": "zh-CN",
    "zh-cn": "zh-CN",
    "zh_cn": "zh-CN",
    "zh-hans": "zh-CN",
    "ja": "ja-JP",
    "jp": "ja-JP",
    "ja-jp": "ja-JP",
    "ko": "ko-KR",
    "kr": "ko-KR",
    "ko-kr": "ko-KR",
}

_CURRENCY_SYMBOLS = {
    "EUR": "€",
    "GBP": "£",
    "CHF": "CHF ",
    "SEK": "SEK ",
    "PLN": "zł ",
    "USD": "$",
}

# (country_id, latitude, longitude, timezone) for SeoCrossSellRestaurants discovery.
CITY_POINTS: dict[str, tuple[str, float, float, str]] = {
    "paris": ("1", 48.856614, 2.3522219, "Europe/Paris"),
    "lyon": ("1", 45.764043, 4.835659, "Europe/Paris"),
    "marseille": ("1", 43.296482, 5.36978, "Europe/Paris"),
    "nice": ("1", 43.710173, 7.261953, "Europe/Paris"),
    "bordeaux": ("1", 44.837789, -0.57918, "Europe/Paris"),
    "london": ("2", 51.507218, -0.127586, "Europe/London"),
    "madrid": ("3", 40.416775, -3.70379, "Europe/Madrid"),
    "barcelona": ("3", 41.387397, 2.168568, "Europe/Madrid"),
    "seville": ("3", 37.389092, -5.984459, "Europe/Madrid"),
    "valencia": ("3", 39.469908, -0.376288, "Europe/Madrid"),
    "rome": ("4", 41.902783, 12.496366, "Europe/Rome"),
    "milan": ("4", 45.464203, 9.189982, "Europe/Rome"),
    "florence": ("4", 43.76956, 11.255814, "Europe/Rome"),
    "venice": ("4", 45.440847, 12.315515, "Europe/Rome"),
    "naples": ("4", 40.851775, 14.268124, "Europe/Rome"),
    "berlin": ("8", 52.520007, 13.404954, "Europe/Berlin"),
    "munich": ("8", 48.135125, 11.581981, "Europe/Berlin"),
    "amsterdam": ("5", 52.367573, 4.904139, "Europe/Amsterdam"),
    "brussels": ("6", 50.85034, 4.35171, "Europe/Brussels"),
    "zurich": ("7", 47.376887, 8.541694, "Europe/Zurich"),
    "geneva": ("7", 46.204391, 6.143158, "Europe/Zurich"),
    "lisbon": ("9", 38.722252, -9.139337, "Europe/Lisbon"),
    "porto": ("9", 41.157944, -8.629105, "Europe/Lisbon"),
    "vienna": ("10", 48.208174, 16.373819, "Europe/Vienna"),
    "stockholm": ("11", 59.329323, 18.068581, "Europe/Stockholm"),
    "warsaw": ("12", 52.229676, 21.012229, "Europe/Warsaw"),
    "strasbourg": ("1", 48.5734, 7.7521, "Europe/Paris"),
    "toulouse": ("1", 43.6047, 1.4442, "Europe/Paris"),
    "lille": ("1", 50.6292, 3.0573, "Europe/Paris"),
    "edinburgh": ("2", 55.9533, -3.1883, "Europe/London"),
    "manchester": ("2", 53.4808, -2.2426, "Europe/London"),
    "granada": ("3", 37.1773, -3.5986, "Europe/Madrid"),
    "malaga": ("3", 36.7213, -4.4214, "Europe/Madrid"),
    "bilbao": ("3", 43.263, -2.935, "Europe/Madrid"),
    "palma": ("3", 39.5696, 2.6502, "Europe/Madrid"),
    "bologna": ("4", 44.4949, 11.3426, "Europe/Rome"),
    "turin": ("4", 45.0703, 7.6869, "Europe/Rome"),
    "verona": ("4", 45.4384, 10.9916, "Europe/Rome"),
    "palermo": ("4", 38.1157, 13.3615, "Europe/Rome"),
    "hamburg": ("8", 53.5511, 9.9937, "Europe/Berlin"),
    "frankfurt": ("8", 50.1109, 8.6821, "Europe/Berlin"),
    "cologne": ("8", 50.9375, 6.9603, "Europe/Berlin"),
    "rotterdam": ("5", 51.9244, 4.4777, "Europe/Amsterdam"),
    "the hague": ("5", 52.0705, 4.3007, "Europe/Amsterdam"),
    "utrecht": ("5", 52.0907, 5.1214, "Europe/Amsterdam"),
    "antwerp": ("6", 51.2194, 4.4025, "Europe/Brussels"),
    "ghent": ("6", 51.0543, 3.7174, "Europe/Brussels"),
    "bruges": ("6", 51.2093, 3.2247, "Europe/Brussels"),
    "basel": ("7", 47.5596, 7.5886, "Europe/Zurich"),
    "lausanne": ("7", 46.5197, 6.6323, "Europe/Zurich"),
    "gothenburg": ("11", 57.7089, 11.9746, "Europe/Stockholm"),
    "malmo": ("11", 55.605, 13.0038, "Europe/Stockholm"),
    "krakow": ("12", 50.0647, 19.945, "Europe/Warsaw"),
    "gdansk": ("12", 54.352, 18.6466, "Europe/Warsaw"),
}

_MARKET_DEFAULT_CITY = {
    "FR": "paris",
    "GB": "london",
    "ES": "madrid",
    "IT": "rome",
    "DE": "berlin",
    "NL": "amsterdam",
    "BE": "brussels",
    "CH": "zurich",
    "PT": "lisbon",
    "AT": "vienna",
    "SE": "stockholm",
    "PL": "warsaw",
}

_AREA_ALIASES = {
    "巴黎": "paris",
    "里昂": "lyon",
    "馬賽": "marseille",
    "尼斯": "nice",
    "波爾多": "bordeaux",
    "倫敦": "london",
    "馬德里": "madrid",
    "巴塞隆納": "barcelona",
    "巴塞罗那": "barcelona",
    "塞維亞": "seville",
    "瓦倫西亞": "valencia",
    "羅馬": "rome",
    "罗马": "rome",
    "米蘭": "milan",
    "米兰": "milan",
    "佛羅倫斯": "florence",
    "佛罗伦萨": "florence",
    "威尼斯": "venice",
    "拿坡里": "naples",
    "柏林": "berlin",
    "慕尼黑": "munich",
    "阿姆斯特丹": "amsterdam",
    "布魯塞爾": "brussels",
    "蘇黎世": "zurich",
    "日內瓦": "geneva",
    "里斯本": "lisbon",
    "波多": "porto",
    "維也納": "vienna",
    "斯德哥爾摩": "stockholm",
    "華沙": "warsaw",
    "史特拉斯堡": "strasbourg",
    "斯特拉斯堡": "strasbourg",
    "土魯斯": "toulouse",
    "图卢兹": "toulouse",
    "里爾": "lille",
    "里尔": "lille",
    "愛丁堡": "edinburgh",
    "爱丁堡": "edinburgh",
    "曼徹斯特": "manchester",
    "曼彻斯特": "manchester",
    "格拉納達": "granada",
    "格拉纳达": "granada",
    "málaga": "malaga",
    "馬拉加": "malaga",
    "马拉加": "malaga",
    "畢爾包": "bilbao",
    "毕尔巴鄂": "bilbao",
    "帕爾馬": "palma",
    "帕尔马": "palma",
    "波隆那": "bologna",
    "博洛尼亚": "bologna",
    "torino": "turin",
    "杜林": "turin",
    "都靈": "turin",
    "都灵": "turin",
    "維洛納": "verona",
    "维罗纳": "verona",
    "巴勒摩": "palermo",
    "巴勒莫": "palermo",
    "漢堡": "hamburg",
    "汉堡": "hamburg",
    "法蘭克福": "frankfurt",
    "法兰克福": "frankfurt",
    "köln": "cologne",
    "科隆": "cologne",
    "鹿特丹": "rotterdam",
    "海牙": "the hague",
    "烏特勒支": "utrecht",
    "乌得勒支": "utrecht",
    "antwerpen": "antwerp",
    "安特衛普": "antwerp",
    "安特卫普": "antwerp",
    "gent": "ghent",
    "根特": "ghent",
    "brugge": "bruges",
    "布魯日": "bruges",
    "布鲁日": "bruges",
    "巴塞爾": "basel",
    "巴塞尔": "basel",
    "洛桑": "lausanne",
    "göteborg": "gothenburg",
    "哥德堡": "gothenburg",
    "malmö": "malmo",
    "馬爾默": "malmo",
    "马尔默": "malmo",
    "kraków": "krakow",
    "克拉科夫": "krakow",
    "gdańsk": "gdansk",
    "格但斯克": "gdansk",
    "roma": "rome",
    "milano": "milan",
    "firenze": "florence",
    "venezia": "venice",
    "napoli": "naples",
    "sevilla": "seville",
    "lisboa": "lisbon",
    "wien": "vienna",
    "zürich": "zurich",
    "genève": "geneva",
    "bruxelles": "brussels",
    "münchen": "munich",
    "warszawa": "warsaw",
}

_RESTAURANT_ID_RE = re.compile(r"(?:^|/|-)[rR](\d+)(?:$|[/?#])")
_NUMERIC_ID_RE = re.compile(r"^\d{2,10}$")

# GraphQL operations captured from www.thefork.com/api/graphql.
QUERY_DETAIL = """query RestaurantDetail($restaurantId: IntOrUUID!) {
  restaurant(restaurantId: $restaurantId) {
    id
    legacyId
    seoId
    name
    slug
    servesCuisine
    style
    description
    phone
    chefName
    foodRequirements
    openingHours
    isBookable
    hasStock
    address {
      street
      zipCode
      locality
      country
    }
    geolocation {
      latitude
      longitude
    }
    country {
      id
      iso
      name
    }
    city {
      id
      name
      slug
      latitude
      longitude
    }
    aggregateRatings {
      thefork {
        ratingValue
        reviewCount
      }
      tripadvisor {
        ratingValue
        reviewCount
      }
    }
    avgPrice {
      value
      currency {
        isoCurrency
        decimalPosition
      }
    }
    additionalProperty {
      parking
      transport
      additionalInformation
    }
    topChart {
      location {
        __typename
        ... on Country { id name }
        ... on City { id name }
      }
      size
      rank
    }
    awardsV2 {
      tfAwards { year }
      michelin {
        __typename
        ... on Star { stars link review }
        ... on Guide { link review }
        ... on Bib { link review }
      }
      insider { isInsider }
      topHost { isTopHost }
    }
    attributes {
      distinctions(contextType: RESTAURANT_PAGE, returnNewRestaurant: true) {
        label
        ... on MichelinAwardsDistinction { type }
        ... on NewRestaurantDistinction { text }
        ... on RestaurantMatchDistinction { description }
        ... on TopChartDistinction { locationType rank size }
      }
    }
  }
}"""

QUERY_MENU = """query RestaurantMenuOverview($restaurantId: IntOrUUID!) {
  restaurant(restaurantId: $restaurantId) {
    id
    legacyId
    seoId
    servesCuisine
    name
    chefName
    foodRequirements
    avgPrice {
      value
      currency {
        decimalPosition
        isoCurrency
      }
    }
    pdfMenus {
      pages
    }
    slug
    menu {
      presetMenus {
        id
        hasStock
      }
      menuPhotos: photos(group: MENU, pagination: {limit: 5, offset: 0}) {
        list {
          __typename
          ... on CustomerPhoto { id imageUrl alt }
          ... on RestaurantPhoto { id imageUrl alt }
        }
        pagination { totalCount }
      }
      foodPhotos: photos(group: FOOD, pagination: {limit: 5, offset: 0}) {
        list {
          ... on CustomerPhoto { id imageUrl alt }
          ... on RestaurantPhoto { id imageUrl alt }
        }
        pagination { totalCount }
      }
      aLaCarte {
        id
        sections {
          name
          items {
            id
            isMainDish
            name
            priceAmount {
              value
              currency {
                decimalPosition
                isoCurrency
              }
            }
            description
          }
        }
        updatedTs
      }
    }
  }
}"""

QUERY_PHOTOS = """query RestaurantAndDinersPhotos($restaurantId: IntOrUUID!, $pagination: PaginationParams!, $category: Category) {
  restaurant(restaurantId: $restaurantId) {
    id
    name
    city { id name }
    photos(withRawUrl: true, category: $category) {
      id
      src: imageUrl
      alt
      title
      createdTs
      likedByCustomer
      likes
    }
    customerPhotos(pagination: $pagination, category: $category) {
      photos {
        id
        src: imageUrl
        alt
        title
        createdTs
        likedByCustomer
        likes
      }
      pagination {
        totalCount
        limit
        offset
        hasNext
        currentPage
      }
    }
  }
}"""

# The gateway names no type for a date or a party size, so both stand in the text: see `fetch_availability`.
QUERY_AVAILABILITY_DATES = """query AvailabilityDatesSlots($restaurantId: IntOrUUID!) {
  availabilityDates(restaurantId: $restaurantId, partySize: %(people)d) {
    date
    bestOffer { discountPercentage label }
  }
}"""

QUERY_AVAILABILITY_TIMES = """query AvailabilityTimeSlots($restaurantId: IntOrUUID!) {
  availabilityTimeSlots(restaurantId: $restaurantId, date: "%(day)s", partySize: %(people)d) {
    dateTime hasNormalStock
    bestOffer { discountPercentage }
  }
}"""

QUERY_PARTY_SIZES = """query AvailabilityPartySizes($restaurantId: IntOrUUID!) {
  availabilityPartySizes(restaurantId: $restaurantId)
}"""

# A query of its own, as the website sends it. It takes the UUID only, and the detail and list replies have that.
QUERY_REVIEWS = """query ReviewsList($restaurantUuid: UUID!, $pagination: PaginationParams, $filters: RestaurantReviewsListFilters, $order: ReviewOrder) {
  restaurantReviewsList(restaurantUuid: $restaurantUuid, pagination: $pagination, filters: $filters, order: $order) {
    reviews {
      id
      mealDate
      comment { content translatedContent language }
      dinerRating { globalRating }
    }
  }
}"""

QUERY_SEO_LIST = """query SeoCrossSellRestaurants($params: SeoCrossSellRestaurantsParams!) {
  seoCrossSellRestaurants(params: $params) {
    list {
      restaurant {
        id
        legacyId
        name
        slug
        isStartPackage
        aggregateRatings {
          thefork {
            ratingValue
            reviewCount
          }
        }
        avgPrice {
          value
          currency {
            isoCurrency
            decimalPosition
          }
        }
        attributes {
          formattedShortAddress
          distinctions(contextType: RESTAURANT_ALTERNATIVES) {
            label
            ... on MichelinAwardsDistinction { type }
            ... on NewRestaurantDistinction { text }
            ... on RestaurantMatchDistinction { description }
            ... on TopChartDistinction { locationType rank size }
          }
          deals(contextType: RESTAURANT_ALTERNATIVES) {
            description
            label
            type
          }
        }
        servesCuisine
        geolocation { latitude longitude }
        address { street zipCode locality country }
        mainPhotoUrl
        mainPhotoAlt
      }
    }
  }
}"""


def accept_language(locale: str | None = "en") -> str:
    """Map a Tabetai locale code to TheFork's ``Accept-Language`` header."""
    if not locale:
        return "en-US"
    norm = locale.strip().lower().replace("_", "-")
    if norm in _LOCALE_MAP:
        return _LOCALE_MAP[norm]
    base = norm.split("-", 1)[0]
    return _LOCALE_MAP.get(base, "en-US")


def restaurant_id(value: str | None) -> str | None:
    """Extract the numeric TheFork legacy restaurant ID using shared ``listing.place_id``."""
    return listing.place_id(
        value,
        bare=lambda text: bool(_NUMERIC_ID_RE.match(text)),
        path=_RESTAURANT_ID_RE.search,
        owns=lambda host: host in THEFORK_HOSTS,
    )


def restaurant_url(rid: str | int, slug: str | None = None) -> str:
    """Build the canonical HTTPS restaurant URL on ``www.thefork.com``."""
    clean_id = str(rid).strip()
    clean_slug = (slug or "").strip().strip("/")
    if clean_slug:
        return f"{ORIGIN_URL}/restaurant/{clean_slug}-r{clean_id}"
    return f"{ORIGIN_URL}/restaurant/r{clean_id}"


_HOST_MARKETS: dict[str, str] = {
    "www.thefork.fr": "FR", "thefork.fr": "FR",
    "www.lafourchette.com": "FR", "lafourchette.com": "FR",
    "www.thefork.co.uk": "GB", "thefork.co.uk": "GB",
    "www.thefork.es": "ES", "thefork.es": "ES",
    "www.thefork.it": "IT", "thefork.it": "IT",
    "www.thefork.de": "DE", "thefork.de": "DE",
    "www.thefork.nl": "NL", "thefork.nl": "NL",
    "www.thefork.be": "BE", "thefork.be": "BE",
    "www.thefork.ch": "CH", "thefork.ch": "CH",
    "www.thefork.pt": "PT", "thefork.pt": "PT",
    "www.thefork.at": "AT", "thefork.at": "AT",
    "www.thefork.se": "SE", "thefork.se": "SE",
    "www.thefork.pl": "PL", "thefork.pl": "PL",
}


def market_from_url(value: str | None) -> str | None:
    """Infer an ISO market code from a regional TheFork hostname, or None."""
    if not isinstance(value, str) or not value.startswith(("http://", "https://")):
        return None
    try:
        host = (urlsplit(value).hostname or "").lower()
    except ValueError:
        return None
    return _HOST_MARKETS.get(host)


def resolve_city_point(area: str | None, market: str | None = None) -> tuple[str, float, float, str] | None:
    """Resolve an area name or market code to ``(country_id, lat, lon, timezone)``."""
    if area:
        norm = area.strip().lower()
        alias = _AREA_ALIASES.get(norm)
        if alias:
            return CITY_POINTS[alias]
        for key, point in CITY_POINTS.items():
            if re.search(rf"\b{key}\b", norm):
                return point
    if market:
        city = _MARKET_DEFAULT_CITY.get(market.strip().upper())
        if city:
            return CITY_POINTS[city]
    return None


def listed_city(area: str | None, market: str | None) -> tuple[str, float, float, str] | None:
    """The point to list around when ``area`` is a known city of ``market``. Never the default city of the country."""
    city = re.split("[,、，]", area or "", maxsplit=1)[0].strip().lower()
    point = CITY_POINTS.get(_AREA_ALIASES.get(city, city))
    home = CITY_POINTS.get(_MARKET_DEFAULT_CITY.get((market or "").upper(), ""))
    return point if point and home and point[0] == home[0] else None


def money_value(money: dict | None) -> tuple[float | None, str | None]:
    """Convert TheFork ``Money`` object to ``(amount, iso_currency)``."""
    if not isinstance(money, dict):
        return None, None
    raw = money.get("value")
    curr = money.get("currency") if isinstance(money.get("currency"), dict) else {}
    iso = curr.get("isoCurrency")
    decimals = curr.get("decimalPosition")
    if not isinstance(raw, (int, float)):
        return None, iso if isinstance(iso, str) else None
    scale = 10 ** int(decimals) if isinstance(decimals, int) and decimals >= 0 else 100
    return round(float(raw) / scale, 2), iso if isinstance(iso, str) else None


def format_money(money: dict | None) -> str | None:
    """Format a TheFork ``Money`` object into a compact localized string."""
    amount, iso = money_value(money)
    if amount is None:
        return None
    symbol = _CURRENCY_SYMBOLS.get(iso or "", f"{iso} " if iso else "")
    if amount == int(amount):
        return f"{symbol}{int(amount)}"
    return f"{symbol}{amount:.2f}"


def is_cdn_photo(url: str | None) -> bool:
    """Return True if ``url`` is an HTTPS image on an approved TheFork CDN host."""
    if not isinstance(url, str) or not url.startswith("https://"):
        return False
    host = (urlsplit(url).hostname or "").lower()
    return host in IMAGE_HOSTS


# What TheFork files a cuisine under where its label does not hold the word itself.
_FILED_AS = {"pizza": ("pizzeria",), "hamburger": ("burger",), "washoku": ("japanese",), "izakaya": ("japanese",), "steak": ("steakhouse", "meat specialist"),
             "yakiniku": ("korean barbecue", "meat specialist"), "pub": ("pub",), "bistro": ("bistro", "brasserie"), "roman": ("romano",)}


def _serves(genre: str, cuisine: str) -> bool:
    return any(word in genre for word in (cuisine, cuisine.replace("_", " "), *_FILED_AS.get(cuisine, ())))


def filter_and_sort_rows(
    rows: list[dict],
    *,
    keyword: str | None = None,
    cuisine: str | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    min_rating: float | None = None,
    deals_only: bool = False,
    sort: str | None = None,
    limit: int | None = None,
) -> list[dict]:
    """Filter and sort normalized TheFork listing rows in place-free fashion."""
    kw = without_accents((keyword or "").strip().lower())
    cuis = (cuisine or "").strip().lower()
    out: list[dict] = []
    for row in rows:
        name, genre, area = (without_accents((row.get(key) or "").lower()) for key in ("name", "genre", "area"))
        if kw and kw not in name and kw not in genre and kw not in area:
            continue
        if cuis and not _serves(genre, cuis):
            continue
        if min_price is not None:
            price = row.get("average_price")
            if isinstance(price, (int, float)) and price < min_price:
                continue
        if max_price is not None:
            price = row.get("average_price")
            if isinstance(price, (int, float)) and price > max_price:
                continue
        if min_rating is not None:
            if not meets(PROVIDER, row.get("rating"), min_rating):
                continue
        if deals_only and not row.get("offers"):
            continue
        out.append(row)

    key = (sort or "").strip().lower()
    if key in ("rating", "highest_rated", "score", "best"):
        out.sort(key=lambda r: (r.get("rating") or -1.0, r.get("reviews") or r.get("review_count") or 0), reverse=True)
    elif key in ("reviews", "review_count", "popular", "popularity"):
        out.sort(key=lambda r: (r.get("reviews") or r.get("review_count") or 0, r.get("rating") or -1.0), reverse=True)
    elif key in ("price", "price_asc", "cheap"):
        out.sort(key=lambda r: (r.get("average_price") is None, r.get("average_price") or 0.0))
    elif key in ("price_desc", "expensive"):
        out.sort(key=lambda r: (r.get("average_price") is None, -(r.get("average_price") or 0.0)))
    if isinstance(limit, int) and limit > 0:
        return out[:limit]
    return out


def _check_challenge(text: str, status: int) -> None:
    """Treat a challenge JSON/HTML response as a 429 limit instead of a silent parse error."""
    if status == 429 or "geo.captcha-delivery.com" in text[:600]:
        web.limited(PROVIDER)
        raise status_error(GRAPHQL_URL, 429, "TheFork asks to confirm the visitor")
    reading.reject_html(text.encode("utf-8", "replace")[:256], GRAPHQL_URL, "TheFork", provider=PROVIDER, record_refusal=True)


def _op_cache_key(op: dict[str, Any], lang: str) -> str:
    # A changed query asks for other fields, so an answer kept for the old one must not serve it.
    asked = zlib.crc32((op.get("query") or "").encode())
    return json.dumps([PROVIDER, op.get("operationName"), asked, op.get("variables") or {}, lang], sort_keys=True)


def _menu_photo_ids(page):
    """Recognize the observed explicit MENU list shape without filtering out guest rows."""
    if not isinstance(page,dict) or not isinstance(rows:=page.get("list"),list) or not 0<len(rows)<=5:
        return None
    ids=[]
    for row in rows:
        if (not isinstance(row,dict) or row.get("__typename") not in ("RestaurantPhoto","CustomerPhoto")
                or not isinstance(row.get("id"),str) or not row["id"].strip()):
            return None
        try:
            url=row.get("imageUrl")
            if not is_cdn_photo(url):
                return None
            parts=urlsplit(url)
            if parts.username is not None or parts.password is not None or parts.port not in (None,443) or parts.fragment:
                return None
            ids.append(sha256(row["id"].encode()).hexdigest())
        except (ValueError,UnicodeError):
            return None
    return ids if len(set(ids))==len(ids) else None


def menu_photo_overview(page):
    """An observed positive overview prefix, not evidence of unlisted photos."""
    ids=_menu_photo_ids(page)
    pagination=page.get("pagination") if isinstance(page,dict) else None
    total=pagination.get("totalCount") if isinstance(pagination,dict) else None
    if ids is None or type(total) is not int or not 0<len(ids)<=min(5,total):
        return None
    return {"revision":sha256(json.dumps(page,sort_keys=True).encode()).hexdigest(),"ids":ids,"total":total}


@dataclass(frozen=True)
class _MenuPhotoTail:
    rid: str
    offset: int
    limit: int
    total: int
    revision: str
    prefix_ids: tuple[str,...]

    @classmethod
    def scope(cls,rid,offset,limit,overview):
        if type(overview) is not dict or set(overview)!={"revision","ids","total"}:
            return None
        revision,ids,total=overview["revision"],overview["ids"],overview["total"]
        if (not isinstance(rid,str) or type(offset) is not int or type(limit) is not int or not 1<=limit<=5
                or not isinstance(revision,str) or not re.fullmatch(r"[0-9a-f]{64}",revision)
                or type(total) is not int or not 0<offset<total<=min(offset+limit,30)
                or not isinstance(ids,list) or len(ids)!=offset
                or not all(isinstance(x,str) and re.fullmatch(r"[0-9a-f]{64}",x) for x in ids)
                or len(set(ids))!=len(ids)):
            return None
        return cls(rid,offset,limit,total,revision,tuple(ids))

    def key(self,op,lang):
        return json.dumps(["thefork-menu-photo-tail-v1",GRAPHQL_URL,self.rid,self.offset,self.limit,
                           self.total,self.revision,self.prefix_ids,sha256(op["query"].encode()).hexdigest(),lang])

    def confirmed(self,data):
        if not isinstance(data,dict) or not isinstance(restaurant:=data.get("restaurant"),dict):
            return False
        if str(restaurant.get("legacyId"))!=self.rid or not isinstance(menu:=restaurant.get("menu"),dict):
            return False
        page=menu.get("menuPhotos")
        ids=_menu_photo_ids(page)
        pagination=page.get("pagination") if isinstance(page,dict) else None
        total=pagination.get("totalCount") if isinstance(pagination,dict) else None
        return (type(total) is int and total==self.total and ids is not None
                and len(ids)==self.total-self.offset and not set(ids).intersection(self.prefix_ids))


def confirmed_menu_photo_tail(rid,offset,overview,data,limit=5):
    scope=_MenuPhotoTail.scope(rid,offset,limit,overview)
    return bool(scope and scope.confirmed(data))


class TheForkClient:
    """Thin GraphQL client reusing ``browser_http``, ``DiskCache``, and ``web.one_reader``.

    Each batch call sends at most ONE HTTP POST over the shared keep-alive
    ``browser_http`` session. Read-only operations listed in ``_CACHEABLE_OPS``
    are cached on disk and deduplicated across concurrent callers; availability
    operations are always fetched live.
    """

    def __init__(self, opener=None, *, cache: DiskCache | None = None):
        self._opener = opener
        self._cache = cache if cache is not None else _ANSWERS
        self._session = None

    def _send(self, referer: str, headers: dict[str, str], body: str) -> tuple[int, str]:
        if self._opener is not None:
            return self._opener(referer, GRAPHQL_URL, method="POST", headers=headers, body=body)
        if self._session is None:
            self._session = browser_http.get_session()
        return self._session.fetch_text(
            referer,
            GRAPHQL_URL,
            method="POST",
            headers=headers,
            body=body,
        )

    def _answer_key(self,op,lang,menu_tail):
        name=op.get("operationName")
        if menu_tail is not None and name=="SelectedMenuPhotos":
            return menu_tail.key(op,lang),300.0
        if name=="RestaurantMenuOverview":
            # This generation explicitly asks for type evidence and admits only
            # successful overview answers as the prefix of a cached tail.
            return json.dumps(["thefork-menu-overview-v2",GRAPHQL_URL,sha256(op["query"].encode()).hexdigest(),
                               op.get("variables") or {},lang],sort_keys=True),_CACHEABLE_OPS[name]
        return _op_cache_key(op,lang),_CACHEABLE_OPS.get(name,0.0)

    def _cached_answer(self,op,lang,menu_tail):
        key,ttl=self._answer_key(op,lang,menu_tail)
        if not ttl or not (found:=self._cache.read(key)):
            return None
        try:
            data=json.loads(found[0])
        except ValueError:
            return None
        if op.get("operationName")=="SelectedMenuPhotos" and not menu_tail.confirmed(data):
            return None
        return data

    def batch(
        self,
        operations: list[dict[str, Any]],
        *,
        locale: str = "en",
        timezone: str = "Europe/Paris",
        referer: str = ORIGIN_URL,
        _menu_tail: _MenuPhotoTail | None = None,
    ) -> dict[str, Any]:
        """Execute a batched Apollo GraphQL POST, reusing cached read-only answers."""
        lang = accept_language(locale)
        out: dict[str, Any] = {}
        missing: list[dict[str, Any]] = []
        for op in operations:
            name = op.get("operationName", "")
            if (found:=self._cached_answer(op,lang,_menu_tail)) is not None:
                out[name]=found
                if name=="RestaurantMenuOverview": out["_confirmed_menu_overview"]=True
                continue
            missing.append(op)

        if not missing:
            return out

        headers = {
            "Accept": "application/graphql-response+json,application/json;q=0.9",
            "Accept-Language": lang,
            "Apollographql-Client-Name": "core-front-browser",
            "Content-Type": "application/json",
            "Timezone": timezone,
        }
        body = json.dumps(missing, ensure_ascii=False)
        dedup_key = json.dumps([PROVIDER, "batch", [_op_cache_key(op, lang) for op in missing]], sort_keys=True)
        with web.one_reader(dedup_key):
            # Re-check cache after acquiring single-flight lock for concurrent callers.
            still_missing: list[dict[str, Any]] = []
            for op in missing:
                name = op.get("operationName", "")
                if (found:=self._cached_answer(op,lang,_menu_tail)) is not None:
                    out[name]=found
                    if name=="RestaurantMenuOverview": out["_confirmed_menu_overview"]=True
                    continue
                still_missing.append(op)
            if not still_missing:
                return out

            send_body = body if len(still_missing) == len(missing) else json.dumps(still_missing, ensure_ascii=False)
            status, text = self._send(referer, headers, send_body)
            _check_challenge(text, status)
            if status >= 400:
                raise status_error(GRAPHQL_URL, status, f"TheFork GraphQL returned HTTP {status}")
            payload = json.loads(text)
            if not isinstance(payload, list):
                payload = [payload]
            for op, resp in zip(still_missing, payload):
                if not isinstance(resp, dict):
                    continue
                data = resp.get("data")
                if not isinstance(data, dict):
                    continue
                name = op.get("operationName", "")
                if name=="SelectedMenuPhotos" and (resp.get("errors") or resp.get("error")):
                    continue
                out[name] = data
                key,ttl=self._answer_key(op,lang,_menu_tail)
                if ttl and not resp.get("errors"):
                    if name=="RestaurantMenuOverview":
                        if status!=200 or resp.get("error"): continue
                        out["_confirmed_menu_overview"]=True
                    if name=="SelectedMenuPhotos" and (status!=200 or not _menu_tail.confirmed(data)):
                        continue
                    encoded = json.dumps(data, ensure_ascii=False)
                    if len(encoded) >= _NEARLY_EMPTY:
                        self._cache.write(key, encoded, ttl)
        return out

    @staticmethod
    def _reviews_op(uuid: str) -> dict[str, Any]:
        return {"operationName": "ReviewsList", "query": QUERY_REVIEWS, "variables": {
            "restaurantUuid": uuid, "pagination": {"limit": 10, "offset": 0}, "filters": {"withCommentOnly": True},
            "order": {"by": "MEAL_DATE", "direction": "DESC"}}}

    def fetch_reviews(self, rid: str, uuid: str, locale: str = "en") -> dict[str, Any]:
        return self.batch([self._reviews_op(uuid)], locale=locale, referer=restaurant_url(rid))

    def fetch_detail_bundle(self, rid: str, locale: str = "en", timezone: str = "Europe/Paris", uuid: str | None = None) -> dict[str, Any]:
        """The page, menu and photos, and with the UUID also the newest reviews, in one request."""
        referer = restaurant_url(rid)
        return self.batch(
            [
                {"operationName": "RestaurantDetail", "query": QUERY_DETAIL, "variables": {"restaurantId": rid}},
                {"operationName": "RestaurantMenuOverview", "query": QUERY_MENU, "variables": {"restaurantId": rid}},
                {
                    "operationName": "RestaurantAndDinersPhotos",
                    "query": QUERY_PHOTOS,
                    "variables": {"restaurantId": rid, "pagination": {"limit": 18, "offset": 0}},
                },
                *([self._reviews_op(uuid)] if uuid else []),
            ],
            locale=locale,
            timezone=timezone,
            referer=referer,
        )

    def fetch_menu_photos(self, rid: str, locale: str = "en", *, offset: int = 0, limit: int = 5,
                          overview: dict | None = None) -> dict[str, Any]:
        """Read one menu-photo page using the observed MENU category fields."""
        if not 0 <= offset <= 30 or not 1 <= limit <= 5:
            raise ValueError("TheFork menu photo page outside selected-menu bounds")
        query = """query SelectedMenuPhotos($restaurantId: IntOrUUID!) {
          restaurant(restaurantId: $restaurantId) {
            legacyId
            menu {
              menuPhotos: photos(group: MENU, pagination: {limit: %d, offset: %d}) {
                list {
                  __typename
                  ... on CustomerPhoto { id imageUrl alt }
                  ... on RestaurantPhoto { id imageUrl alt }
                }
                pagination { totalCount }
              }
            }
          }
        }""" % (limit, offset)
        return self.batch([{"operationName": "SelectedMenuPhotos", "query": query,
                            "variables": {"restaurantId": rid}}], locale=locale, referer=restaurant_url(rid),
                          _menu_tail=_MenuPhotoTail.scope(rid,offset,limit,overview))

    def fetch_photos(self, rid: str, locale: str = "en", limit: int = 18) -> dict[str, Any]:
        return self.batch(
            [
                {
                    "operationName": "RestaurantAndDinersPhotos",
                    "query": QUERY_PHOTOS,
                    "variables": {"restaurantId": rid, "pagination": {"limit": limit, "offset": 0}},
                },
            ],
            locale=locale,
            referer=restaurant_url(rid),
        )

    def fetch_availability(self, rid: str, day: str, people: int, *, timezone: str = "Europe/Paris") -> dict[str, Any]:
        """The days and the start times on sale for a party of this size, and the sizes the restaurant takes."""
        asked = {"day": date.fromisoformat(day).isoformat(), "people": int(people)}
        return self.batch(
            [
                {"operationName": name, "query": query, "variables": {"restaurantId": rid}}
                for name, query in (("AvailabilityDatesSlots", QUERY_AVAILABILITY_DATES % asked),
                                    ("AvailabilityTimeSlots", QUERY_AVAILABILITY_TIMES % asked),
                                    ("AvailabilityPartySizes", QUERY_PARTY_SIZES))
            ],
            timezone=timezone,
            referer=restaurant_url(rid),
        )

    def fetch_times(self, rid: str, days: list[str], sizes: list[int], *, timezone: str = "Europe/Paris") -> dict[tuple[str, int], Any]:
        """The start times of many days and party sizes in one request, as `AvailabilityTimeSlots` gives them for one."""
        cells = {f"c{index}": (date.fromisoformat(day).isoformat(), int(size)) for index, (day, size) in enumerate((day, size) for day in days for size in sizes)}
        fields = " ".join(f'{key}: availabilityTimeSlots(restaurantId: $restaurantId, date: "{day}", partySize: {size}) '
                          "{ dateTime hasNormalStock bestOffer { discountPercentage } }" for key, (day, size) in cells.items())
        answer = self.batch([{"operationName": "AvailabilityTimeSlots", "variables": {"restaurantId": rid},
                              "query": f"query AvailabilityTimeSlots($restaurantId: IntOrUUID!) {{ {fields} }}"}],
                            timezone=timezone, referer=restaurant_url(rid)).get("AvailabilityTimeSlots") or {}
        return {cell: answer[key] for key, cell in cells.items() if isinstance(answer.get(key), list)}

    def fetch_seo_list(
        self,
        country_id: str,
        latitude: float,
        longitude: float,
        *,
        locale: str = "en",
        timezone: str = "Europe/Paris",
        exclude_uuids: list[str] | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "place": {
                "coordinates": {
                    "countryId": str(country_id),
                    "latitude": float(latitude),
                    "longitude": float(longitude),
                }
            },
            "sort": {"type": "DISTANCE"},
        }
        if exclude_uuids:
            params["filter"] = {"excludedRestaurantUuids": list(exclude_uuids)}
        return self.batch(
            [
                {
                    "operationName": "SeoCrossSellRestaurants",
                    "query": QUERY_SEO_LIST,
                    "variables": {"params": params},
                }
            ],
            locale=locale,
            timezone=timezone,
        )
