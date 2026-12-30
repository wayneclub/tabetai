"""A dish the user names, such as 小籠包. The program finds its Japanese name and its cuisine."""
from functools import lru_cache
import re
import unicodedata

from tabetai.domain.cuisines import BROAD, CUISINES, asked_cuisine, cuisine_id
from tabetai.domain.food_policy import whole_word
from tabetai.domain.ranking import _genre_tokens
from tabetai.domain.signals.preferences import preference
from tabetai.storage.food_catalog import cuisine_endings, food_catalog, names_of
from tabetai.storage.food_index import fold, japanese_form

_SITE_CODE = re.compile(r"[A-Z]{2}\d{2,6}")


def _plain(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


@lru_cache(maxsize=1)
def _endings():
    """What a dish name ends in, longest first: 味噌ラーメン and 味噌拉麵 are ramen."""
    known = {_plain(word): key for key, words in CUISINES.items() if key not in BROAD for word in words if len(word) > 1}
    return sorted({**known, **cuisine_endings()}.items(), key=lambda pair: -len(pair[0]))


def _served_as(names):
    for name in names:
        if cuisine_id(name) in CUISINES:
            return cuisine_id(name)
    return next((key for name in map(_plain, names) for ending, key in _endings() if name.endswith(ending)), None)


@lru_cache(maxsize=1)
def _cuisine_words():
    words = {**food_catalog()[1], **{word: key for key, names in CUISINES.items() for word in names}}
    words["炒麵"] = "yakisoba"  # alone it is also the Chinese dish
    return {fold(name): key for name, key in words.items()
            if len(name) > 1 and not name.isascii() and key in CUISINES and key not in BROAD}


def _local_version(typed):
    """(cuisine, Japanese name) of an unlisted dish that is a place and a cuisine: 鹿兒島拉麵 is 鹿児島ラーメン."""
    text = fold(typed)
    start = next((i for i in range(1, len(text) - 1) if text[i:] in _cuisine_words()), None)
    if start is None or not re.fullmatch("[一-鿿]+", text[:start]):
        return None, japanese_form(typed)
    cuisine = _cuisine_words()[text[start:]]
    return cuisine, japanese_form(text[:start]) + CUISINES[cuisine][0]


def find_dish(term):
    """(cuisine or None, names) of a dish, the Japanese name first. An unlisted dish keeps its own word."""
    typed = term.strip()
    names, japanese = names_of(typed)
    if not names:
        cuisine, name = _local_version(typed)
        return cuisine or _served_as([name]), list(dict.fromkeys((name, typed)))
    # Endings are Japanese. A translation can end the same way by chance: 瑞士薯餅 is no 餅.
    return _served_as(names[:japanese]), list(dict.fromkeys((*names, typed)))


def settle(genre, dish=None, *, market="JP"):
    """(cuisine, dish names). A dish given as the genre works too: a site would ignore the unknown word."""
    if market != "JP":
        from tabetai.domain.market_food import known_genre, market_genre
        # Japanese suffix inference and transliteration do not apply abroad.
        if genre and dish:
            return market_genre(genre, market), (dish,)
        kind = market_genre(genre or dish, market)
        if dish and not known_genre(kind):
            return None, (dish,)
        return kind, ()
    genre = asked_cuisine(genre)
    if genre and not dish and genre not in CUISINES and not _SITE_CODE.fullmatch(genre):
        genre, dish = None, genre
    if not dish:
        return genre, ()
    if not genre and cuisine_id(dish) in CUISINES:
        return cuisine_id(dish), ()
    cuisine, names = find_dish(dish)
    return genre or cuisine, tuple(names)


_AYCE = frozenset("吃到飽 吃到饱 放題 食べ放題 무한리필 뷔페 all-you-can-eat ayce".split()) | {"all you can eat"}


def condition(word):
    """The option for a word that names no cuisine but a wish about the place, or None."""
    word = fold(word).strip()
    word = word if word in _AYCE else re.sub(r"(?:餐廳|餐厅|레스토랑)$", "", word)
    if word in _AYCE:
        return "--ayce only"
    key = {"素食": "vegetarian", "吃素": "vegetarian", "vegan": "vegetarian", "ビーガン": "vegetarian", "清真": "halal"}.get(word) or preference(word)
    return f"--prefer {key}" if key else None


def require_cuisine(genre, dish):
    """A recommendation reads the list of one cuisine, so a dish alone is not enough."""
    if dish and not genre:
        error = ValueError(f"No cuisine is known for {dish[-1]!r}")
        if option := condition(dish[-1]):
            error.payload = {"error": f"{dish[-1]!r} is a condition, not a cuisine", "next_step":
                             f"Run the same command again at once with {option} in its place. Add --genre only when the user "
                             "named a cuisine too. Do not ask the user."}
            raise error
        error.payload = {"error": str(error), "next_step":
                         "Run the same command again at once with --genre set to the closest cuisine and "
                         f"--dish {dish[-1]!r}. Do not ask the user."}
        raise error


def _named(names, text):
    text = fold(text or "")
    return any(whole_word(fold(name), text) for name in names if len(name) > 1)


def listed_as(row, names):
    """What the list alone proves: "name", "platform" when the site files the shop under the dish, or None.

    A text search also returns shops that do not serve it."""
    if not names:
        return None
    if _named(names, row.get("name")):
        return "name"
    labels = {fold(label) for label in _genre_tokens(row)}
    return "platform" if row.get("dish_listed") or labels & set(map(fold, names)) else None


def found_in(row, info, names):
    """Where the dish was seen: as `listed_as`, "menu", "reviews" or None. None does not mean it is not served."""
    if source := listed_as(row, names):
        return source
    items = [item for key in ("menu", "lunch_menu", "drink_menu", "courses") for item in info.get(key) or []]
    if any(_named(names, item.get(key)) for item in items for key in ("name", "name_original", "summary", "summary_original")):
        return "menu"
    reviews = info.get("reviews_recent") or []
    return "reviews" if any(_named(names, r.get(key)) for r in reviews for key in ("title", "excerpt")) else None
