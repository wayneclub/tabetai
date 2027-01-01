"""Dishes on the rise in Taiwan, Korea and the US. A trend adds an idea: it never states a restaurant fact."""
from datetime import date, timedelta
from functools import lru_cache
import re
import unicodedata
from urllib.parse import urlencode

from tabetai.domain.food_trends import KEEP_DAYS, OF_PEAK, of_peak

MARKETS = ("TW", "KR", "US")
GROWN = 1.5        # searches of the last 13 weeks against the same weeks of last year
QUARTER = 13
PARTS = ((0, 4), (4, 8), (8, 13))
MAX_EMPTY = 1      # weeks without a number in the quarter: a rarely searched word jumps by chance


def growth(weeks, everyone=1):
    """(growth of the quarter, growth of its three parts, share of the best quarter), or None for too few searches.

    `everyone` is the growth of a usual dish. One that holds its searches while all others lose some has grown."""
    if len(weeks) < 52 + QUARTER:
        return None
    new, old = weeks[-QUARTER:], weeks[-QUARTER - 52:-52]
    if new.count(0) > MAX_EMPTY:
        return None
    # A dish that nobody searched a year ago has zeros there. One point a week keeps the ratio finite.
    ratio = lambda start, end: round(sum(new[start:end]) / max(sum(old[start:end]), end - start) / everyone, 2)
    return ratio(0, QUARTER), [ratio(*part) for part in PARTS], of_peak(weeks)


def _holds(row):
    """High over the quarter, still high in its last weeks, and not far below the peak of a craze."""
    parts = row["parts"]
    return (len(parts) == len(PARTS) and all(0 <= part <= 100 for part in parts) and GROWN <= row["searches"] <= 100
            and parts[-1] >= GROWN and max(parts[:-1]) >= GROWN and OF_PEAK <= row["of_peak"] <= 10)


def usual_growth(measured):
    """The middle growth of all counted dishes: how much more or less people search for food at all."""
    found = sorted(row[0] for weeks in measured.values() if (row := growth(weeks)))
    return min(1.5, max(0.5, found[len(found) // 2])) if len(found) >= 20 else 1


def adopt(market, measured, today, everywhere=(), source="google", everyone=1):
    """`measured` is {dish: weekly numbers}. Those of `everywhere` count all searches, not only the food category. A fad that already fades and a single loud week both stay out."""
    trends = []
    for dish, weeks in measured.items():
        if found := growth(weeks, everyone):
            row = {"dish": dish, "searches": found[0], "parts": found[1], "of_peak": found[2]}
            if dish in everywhere:
                row["everywhere"] = True
            if source != "google":
                row["source"] = source
            if _holds(row):
                trends.append(row)
    return {"schema_version": 1, "market": market, "learned": today.isoformat(),
            "expires": (today + timedelta(days=KEEP_DAYS)).isoformat(),
            "trends": sorted(trends, key=lambda row: (-row["searches"], row["dish"]))}


@lru_cache(maxsize=4)
def _watched(market):
    from tabetai.knowledge.catalog import bundled_catalog
    return bundled_catalog().trend_watch(market) or {}


def watched(market=None, *, catalog=None):
    """Watched dishes for one market, or the whole mapping when explicitly asked."""
    return _watched(market) if catalog is None else catalog.trend_watch(market) or {}


def _folded(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _entry(keyword, market):
    asked = _folded(keyword or "")
    return next(((dish, row) for dish, row in watched(market).items()
                 if asked in map(_folded, (dish, *row["names"]))), (None, None))


def _finder(names):
    """Latin names count as whole words, so `pho` is not in "phone". Spaces inside a name may be missing."""
    forms = []
    for name in map(_folded, names):
        form = r"[\s-]*".join(map(re.escape, name.split()))
        forms.append(rf"(?<![a-z]){form}(?![a-z])" if name.isascii() else form)
    return re.compile("|".join(forms))


def dish_matcher(keyword, market):
    """Whether a row names a watched dish in its name or its kind of food, or None for any other word."""
    dish, row = _entry(keyword, market)
    if not dish:
        return None
    return word_matcher(dish, *row["names"])


def word_matcher(*names):
    """Whether a row has one of these words in its name or its kind of food."""
    found = _finder(names)

    def matches(place):
        return any(found.search(_folded(text)) for text in
                   (place.get("name"), place.get("cuisine"), *(place.get("genres") or [])) if isinstance(text, str))
    return matches


_SWEET = _finder(("cafe", "café", "coffee", "tea", "bakery", "patisserie", "pâtisserie", "dessert", "desserts", "cake",
                  "chocolate", "chocolatier", "sweets", "ice cream", "brownie", "matcha",
                  "咖啡", "甜點", "甜点", "點心", "点心", "烘焙", "麵包", "面包", "蛋糕", "巧克力", "朱古力", "下午茶", "冰店",
                  "茶", "糕", "카페", "커피", "디저트", "베이커리", "제과", "빵", "케이크", "떡", "초콜릿", "초콜렛"))


def likely_shop(keyword, market, *places):
    """Whether the kind of shop suits a watched sweet. True for every other word: nothing speaks against the place."""
    dish, row = _entry(keyword, market)
    if not dish or "sweet_break" not in row["fits"]:
        return True
    return any(_SWEET.search(_folded(text)) for place in places for text in
               (place.get("name"), place.get("cuisine"), *(place.get("genres") or [])) if isinstance(text, str))


def current(data, today, *, catalog=None):
    try:
        learned, expires = date.fromisoformat(data["learned"]), date.fromisoformat(data["expires"])
        if data["schema_version"] != 1 or data["market"] not in MARKETS or not learned <= today <= expires <= (
                learned + timedelta(days=KEEP_DAYS)):
            return []
        listed = watched(data["market"], catalog=catalog)  # The file may come from the network: only a listed word reaches the host.
        return [row for row in data["trends"][:30] if row["dish"] in listed and _holds(row)]
    except (KeyError, TypeError, ValueError, AttributeError):
        return []


def latest(market, files, today, *, catalog=None):
    """The rows of the last file learned for this market. A newer file without trends counts too."""
    usable = [data for data in files if isinstance(data, dict) and data.get("market") == market
              and isinstance(data.get("learned"), str) and data["learned"] <= today.isoformat()]
    return current(max(usable, key=lambda data: data["learned"]), today, catalog=catalog) if usable else []


@lru_cache(maxsize=4)
def _bundled(market):
    from tabetai.knowledge.catalog import bundled_catalog
    return bundled_catalog().trend_feed(market) or {}


def bundled(market, *, catalog=None):
    return _bundled(market) if catalog is None else catalog.trend_feed(market) or {}


def direction(row, market):
    if row.get("source") == "datalab":  # The page has no address for one word.
        return _direction(row, "https://datalab.naver.com/keyword/trendSearch.naver")
    link = {"geo": market, **({} if row.get("everywhere") is True else {"cat": 71}), "date": "today 5-y", "q": row["dish"]}
    return _direction(row, "https://trends.google.com/trends/explore?" + urlencode(link))


def _direction(row, url):
    return {"keyword": row["dish"], "search": row["dish"], "scope": "trend",
            "why": {"searches": row["searches"], "url": url}}


def join(wish, directions, trends, market, *, catalog=None):
    """Put the strongest rising dish that suits the wish after the city dishes. Nothing usual is dropped."""
    named = {row.get("search") for row in directions}
    row = next((row for row in trends if row["dish"] not in named
                and wish in watched(market, catalog=catalog).get(row["dish"], {}).get("fits", ())), None)
    if not row:
        return directions
    city = sum(item["scope"] == "city" for item in directions)
    return [*directions[:city], direction(row, market), *directions[city:]]
