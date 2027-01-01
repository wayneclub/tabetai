"""Search identities, with market defaults independent of the reader's language."""
from functools import lru_cache
import re
import unicodedata

from tabetai.domain.cuisines import CUISINES, cuisine_id, japanese_word
from tabetai.domain.market_trends import dish_matcher, word_matcher
from tabetai.domain.platforms import MAP_SOURCE


def _fold(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _require(ok, field):
    if not ok:
        raise ValueError(f"Invalid food vocabulary: {field}")


class Vocabulary:
    """Compile exact aliases and the transitive parent graph once per release."""

    def __init__(self, data, *, allow_empty_market=False):
        _require(data["schema_version"] == 2 and data["status"] == "search_only", "version")
        self.revision = data["revision"]
        self.entities = data["entities"]
        self.markets = data["markets"]
        self.index = {}
        self.lineage = {}
        self.query_ids = {}
        _require(self.entities and (self.markets or allow_empty_market), "empty vocabulary")
        for key, row in self.entities.items():
            _require(re.fullmatch("[a-z][a-z0-9_]{0,63}", key), "id")
            _require("en" in row["labels"], "English fallback")
            for language in row["labels"]:
                _require(re.fullmatch("[a-z]{2,3}(-[A-Za-z0-9]{2,8})*", language), "language")
            for name in (key, *row["labels"].values(), *row["aliases"]):
                _require(name.isprintable() and self.index.setdefault(_fold(name), key) == key, "alias")

        def visit(key, path):
            _require(key in self.entities and key not in path and len(path) < 32, "parent")
            if key not in self.lineage:
                ids = {key}
                for parent in self.entities[key]["parents"]:
                    ids.update(visit(parent, path | {key}))
                self.lineage[key] = frozenset(ids)
            return self.lineage[key]

        for key in self.entities:
            visit(key, set())
        for market, pack in self.markets.items():
            _require(re.fullmatch("[A-Z]{2}", market), "market")
            _require(set(pack["picks"]) <= self.entities.keys(), "picks")
            # Search-only words can be broader than a dish. Never add them to menu evidence.
            ids = self.query_ids[market] = {}
            for key, rule in pack.get("queries", {}).items():
                _require(re.fullmatch("[a-z][a-z0-9_]{0,63}", key), "query id")
                _require(rule.get("word") or key in self.entities, "missing query word")
                for term in (key, self.query_word(key, market), *rule.get("aliases", ())):
                    _require(term.strip() and ids.setdefault(_fold(term), key) == key, "ambiguous query")
            for city, ids in pack["cities"].items():
                _require(city.strip() and city.isprintable() and set(ids) <= set(pack["picks"]), "city")
            for word, key in pack["defaults"].items():
                _require(word and word.isprintable() and word == _fold(word) and key in self.entities and word not in self.entities, "default")

    def query_word(self, key, market):
        rule = self.markets[market].get("queries", {}).get(key, {})
        return rule.get("word") or self.word(key, market)

    def query_aliases(self, market):
        """Market spellings for text clients, including known translations of the same food."""
        ids = self.query_ids[market]
        words = {key: self.query_word(key, market) for key in set(ids.values())}
        aliases = {name: words[key] for name, key in self.index.items() if key in words}
        aliases.update({name: words[key] for name, key in ids.items()})
        return aliases

    def core_identity(self, text):
        """One exact core alias, without market-default or cuisine routing."""
        word = _fold(text)
        return self.index.get(word) or self.index.get(word.replace(" ", "_"))

    def route_query(self, text, market):
        """A market search direction, not an assertion of observed identity."""
        word = _fold(text)
        defaults = self.markets.get(market, {}).get("defaults", {})
        return defaults.get(word) or self.core_identity(text) or cuisine_id(text)

    def identify(self, text, market):
        """Historical method name; actual identity resolution uses the catalog."""
        return self.route_query(text, market)

    def label(self, key, language):
        labels = self.entities[key]["labels"]
        return labels.get(language) or labels.get(language.split("-")[0]) or labels["en"]

    def word(self, key, market):
        if key in self.entities:
            return self.label(key, self.markets.get(market, {}).get("language", "en"))
        rule = self.markets.get(market, {}).get("queries", {}).get(key, {})
        return rule.get("word") or (key.replace("_", " ") if key in CUISINES else key)

    def features(self, key):
        return self.lineage[key].union(*(self.entities[k]["tags"] for k in self.lineage[key]))


def vocabulary_for(catalog, market=None):
    """Compile the lightweight core and only the requested routing config.

    Identity, aliases, profiles and regional context remain separate indexed
    queries. A market view never has to load the full lexical corpus.
    """
    if market is None:
        markets = catalog.market_configs()
    else:
        config = catalog.market_config(market)
        markets = {market: config} if config is not None else {}
    return _core_view(catalog, markets, allow_empty_market=market is not None)


def _core_view(catalog, markets, *, allow_empty_market=False):
    book = Vocabulary({"schema_version": 2, "status": "search_only", "revision": catalog.revision,
                       "entities": catalog.core_entities(), "markets": markets}, allow_empty_market=allow_empty_market)
    book.catalog = catalog
    return book


@lru_cache(maxsize=1)
def bundled_vocabulary():
    from tabetai.knowledge.catalog import bundled_catalog
    return vocabulary_for(bundled_catalog())


@lru_cache(maxsize=1)
def _bundled_core_vocabulary():
    from tabetai.knowledge.catalog import bundled_catalog
    return _core_view(bundled_catalog(), {}, allow_empty_market=True)


@lru_cache(maxsize=14)
def _bundled_market_vocabulary(market):
    from tabetai.knowledge.catalog import bundled_catalog
    return vocabulary_for(bundled_catalog(), market)


def bundled_query_aliases(market):
    """Only a provider that actually routes a query opens its market config."""
    return _bundled_market_vocabulary(market).query_aliases(market)


class _LazyVocabulary:
    """Shared lightweight search view; imports do not open the database."""
    _CORE_MEMBERS = frozenset({"revision", "entities", "index", "lineage", "catalog",
                               "label", "features", "core_identity"})

    def __getattr__(self, name):
        book = _bundled_core_vocabulary() if name in self._CORE_MEMBERS else bundled_vocabulary()
        return getattr(book, name)

    def route_query(self, text, market):
        return _bundled_market_vocabulary(market).route_query(text, market)

    def identify(self, text, market):
        return self.route_query(text, market)

    def word(self, key, market):
        return _bundled_market_vocabulary(market).word(key, market)

    def query_word(self, key, market):
        return _bundled_market_vocabulary(market).query_word(key, market)

    def query_aliases(self, market):
        return bundled_query_aliases(market)


BUNDLED = _LazyVocabulary()


def market_genre(text, market):
    """Keep ambiguous Taiwanese 燒肉 broad and preserve the historical CLI value."""
    if not text or market == "JP":
        return cuisine_id(text)
    book = _bundled_market_vocabulary(market)
    key = book.route_query(text, market)
    if key == text.strip() and key not in book.entities and key not in CUISINES:
        key = book.query_ids.get(market, {}).get(_fold(text), key)
    if market not in _READS_CHINESE and not known_genre(key):
        stem = _CUISINE_END.sub("", text.strip())
        key = next((found for word in (stem + "料理", stem + "菜") if known_genre(found := BUNDLED.route_query(word, market))), None
                   ) or _abroad_word(text) or key
    if market == "TW" and key == "grilled_meat" and text in ("燒肉", "烧肉"):
        return BUNDLED.word(key, market)
    return key


# Where a Chinese or Korean word is itself the best search text.
_READS_CHINESE = frozenset({"TW", "HK", "MO", "CN", "KR"})
_CUISINE_END = re.compile(r"(?:餐廳|餐厅|料理|菜|요리)$")


def _abroad_word(text):
    """The English word for a country's food that only labels abroad name: 葡萄牙菜 -> portuguese."""
    from tabetai.domain.labels import ABROAD_WORDS
    return ABROAD_WORDS.get(_CUISINE_END.sub("", _fold(text)).strip())


def known_genre(genre):
    return genre in BUNDLED.entities or genre in CUISINES


def search_word(genre, market):
    if not genre:
        return genre
    if market == "JP":
        return japanese_word(genre)
    # Shops are not named after these, but every dim sum house serves them.
    return BUNDLED.word("dimsum" if genre in ("har_gow", "siu_mai") else genre, market)


# Words for a people or a country. Alone they also name its museums, embassies and souvenir shops.
_NATIONS = frozenset(
    "swiss german american french italian indian korean chinese japanese thai vietnamese spanish portuguese greek mexican "
    "british english irish scottish dutch belgian austrian russian ukrainian polish hungarian czech turkish danish swedish "
    "norwegian finnish georgian lebanese moroccan ethiopian persian iranian indonesian malaysian singaporean filipino "
    "taiwanese brazilian peruvian argentinian cuban hawaiian mediterranean european african nepalese pakistani".split())


def place_words(word):
    """The words that find restaurants of a cuisine on a map of every kind of place."""
    return f"{word} restaurant" if (word or "").strip().casefold() in _NATIONS else word


def matches_label(genre, label):
    return bool(genre in BUNDLED.entities and label and BUNDLED.index.get(_fold(label)) == genre)


# Restrict these inflections and dish subtypes to card menu evidence.
_SUSHI_LABEL = re.compile(
    r"鮨|鮓|(?<!で)すし|スシ|스시|سوشي|סושי|სუში|\b(?:суши|суші|suši|sushis|suşi|súshi)\b"
)
_SUSHI_ITEM = re.compile(
    r"\b(?:nigiris?|hosomaki|futomaki|uramaki|temaki|maki sushi|california rolls?)\b"
    r"|握[壽寿]司|握り寿司|にぎり寿司|巻き寿司|巻寿司|握鮨"
)
_SUSHI_SUPPLY = re.compile(
    r"\b(?:sushi|nigiri) (?:rice|vinegar|sauce|kit|mou?ld|mat|ginger|seasoning)\b|"
    r"[壽寿]司[醋米醬酱]|(?:すし|スシ)[酢醋]"
)


def _sushi_listing(row):
    description = row.get("description")
    if row.get("provider") == MAP_SOURCE and isinstance(description, str):
        text = _fold(description)
        if (re.search(r"\b(?:serves?|serving|offers?|offering|specializes in|spotlighting|for|like)\b"
                      r"[^.!?]{0,65}\bsushi\b(?=\s*[,;&.]|$)", text)
                and not re.search(r"\b(?:no|not|without|except|excluding|delivery|takeaway|takeout|formerly|never|near|opposite|next to|unlike|closed)\b", text)):
            return True
    labels = row.get("_map_categories") or ()
    if isinstance(labels, (list, tuple)) and any(
        isinstance(label, str) and _fold(label) in ("sushi", "sushi restaurant", "conveyor belt sushi restaurant")
        for label in labels
    ):
        return True
    for field in ("name", "venue_alias", "cuisine"):
        value = row.get(field)
        if isinstance(value, str) and _SUSHI_LABEL.search(_fold(value)) and not _SUSHI_SUPPLY.search(_fold(value)):
            return True
    return False


_MENU_FORMS = {
    "pizza": re.compile(r"\bpizze\b"),
    "sushi": _SUSHI_ITEM,
    "hamburger": re.compile(r"(?:牛肉|雞肉|鸡肉|炸雞|炸鸡|豬肉|猪肉|鮮魚|鲜鱼)堡"),
}
_DRINK_SECTION = re.compile(
    r"(?:(?:red|white|rose|rosé|sparkling) wines?|wines?|beer|beers|gin|whisk(?:e)?y|"
    r"sparkling / champagne|champagne|fruit liquor|(?:sour )?highballs?|cocktails?|soft drinks?|beverages?|飲料|饮料|ドリンク|음료)"
)
_DRINK_TITLE = re.compile(
    r"(?:(?:half a )?(?:bottle of )?(?:still |sparkling |mineral )?water|coffee|espresso|"
    r"cuv[ée]e .*(?:rosé|wine) \d{4}.*|americano|cappuccino|latte|tea|咖啡|礦泉水|矿泉水|コーヒー|커피)"
)


def drinks_only(items):
    """Exclude a menu only when every title has explicit beverage evidence."""
    return bool(items) and all(
        _DRINK_SECTION.fullmatch(_fold(item.get("section") or ""))
        or all(_DRINK_TITLE.fullmatch(_fold(item[k])) for k in ("name", "name_original") if item.get(k))
        for item in items
    )


def listing_matcher(keyword, market, *, for_menu=False):
    """Prefer direct lexical evidence for a known dish, never query echoes or reviews."""
    if not keyword or not market or (market == "JP" and not for_menu):
        return None
    key = BUNDLED.route_query(keyword, market)
    if key not in BUNDLED.entities:
        return dish_matcher(keyword, market)
    entity = BUNDLED.entities[key]
    forms = set()
    for name in (*entity["labels"].values(), *entity["aliases"]):
        text = _fold(name)
        # The colloquial shorthand is a valid query but too ambiguous inside a title.
        if len(text) < 2 or text == "아아":
            continue
        pattern = r"[\s-]*".join(map(re.escape, text.split()))
        if text.isascii():
            pattern = r"(?<![a-z])" + pattern + r"(?![a-z])"
        if key == "steak" and text == "steak":
            # Steak frites is a steak dish. Steak fries and tartare are not grilled steak.
            pattern += r"(?![ -]+(?:tartare?|fries|sandwich|salad|sauce)\b)"
        forms.add(pattern)
    if not forms:
        return None
    if key in ("caffe_latte", "iced_latte"):
        # A bare "latte" is coffee, but a matcha latte is not. The flavor precedes the word.
        forms -= {"拿鐵", "拿铁"}
        bare = r"(?<![^\W\d_])(?<![^\W\d_] )(?:라떼|latte|拿[鐵铁])"
        if key == "caffe_latte":
            forms.add(bare)
    if key in ("iced_americano", "iced_latte"):
        americano = key == "iced_americano"
        drink = r"(?:카페 *)?아메리카노|americano|美式(?:咖啡)?" if americano else r"(?:카페 *)?라떼|latte|拿[鐵铁]"
        served = drink if americano else rf"카페 *라떼|caff?[eè] latte|{bare}"
        ice = r"(?:아이스|(?<![a-z])ice(?:d)?(?![a-z])|冰)"
        sep = r"[\s()（）/·-]*"
        forms.update((rf"{ice}{sep}(?:{drink})(?![a-z])", rf"(?:{served}){sep}{ice}(?![a-z])"))
    matcher = re.compile("|".join(sorted(forms)))

    plain_drink = "drink" in entity["tags"] and "alcohol" not in entity["tags"]

    def matches(row):
        evidence = row.get("food_match") or {}
        if (evidence.get("food") == key and evidence.get("market") == market and
                evidence.get("basis") in {"item", "section", "delivery_item", "option"}):
            return True
        if key == "sushi" and row.get("_card_listing") and _sushi_listing(row):
            return True
        if row.get("_menu_title") and key in _MENU_FORMS:
            title = _fold(row["name"])
            section = row.get("section")
            if _DRINK_TITLE.fullmatch(title) or (isinstance(section, str) and _DRINK_SECTION.fullmatch(_fold(section))):
                return False
            if key == "sushi":
                if _SUSHI_SUPPLY.search(title):
                    return False
                if _SUSHI_LABEL.search(title):
                    return True
            if _MENU_FORMS[key].search(title) and not re.search(
                    r"\bonigiris?\b|\bnigiris? (?:sauce|mold|mould|kit)\b|堡(?:醬|酱|麵包|面包)|\bpizze sauce\b", title):
                return True
        if plain_drink and row.get("name"):
            from tabetai.domain.food_policy import contains_alcohol
            if isinstance(row["name"], str) and contains_alcohol(row["name"]):
                return False
        return any(matcher.search(_fold(value)) for value in
                   (row.get("name"), row.get("cuisine"), *(row.get("genres") or []))
                   if isinstance(value, str))

    return matches


def ranking_matcher(keyword, genre, market):
    """`listing_matcher`, or for a word the vocabulary lacks (牛肉湯, 흑돼지) whether a place names that word itself.

    It only orders places. A wish such as 約會 is in no name, so it changes nothing, and no card says it is missing."""
    known = listing_matcher(keyword or genre, market)
    if known or not keyword or not market or market == "JP" or len(_fold(keyword)) < 2:
        return known
    return None if BUNDLED.route_query(keyword, market) in CUISINES else word_matcher(keyword)


def menu_evidence(matches, info, *, sections=False):
    """Keep the actual item title and channel. Prefer regular menu items to delivery."""
    if (not matches or info.get("menu_hints_only") or info.get("menu_source") == "popular_dishes"
            or info.get("_menu_failed") or info.get("_enrich_failed")):
        return None
    alternate = section = None
    for field in ("menu", "lunch_menu"):
        for item in info.get(field) or ():
            if (not isinstance(item, dict) or item.get("source") in ("review", "dish_hint", "menu_link", "menu_file", "document", "booking_upgrade", "order_menu")
                    or item.get("sold_out") is True or item.get("serving") is False):
                continue
            title = item.get("section")
            if (sections and not section and isinstance(title, str) and title.strip()
                    and item.get("source") not in ("delivery", "pickup", "option")
                    and (item.get("name_original") or item.get("name")) and matches({"name": title, "_menu_title": True})):
                section = {"basis": "section", "section": title}
                if provider := info.get("menu_provider") or info.get("provider"):
                    section["provider"] = provider
            for name in (item.get("name_original"), item.get("name")):
                card_title = sections and item.get("source") not in ("option", "delivery", "pickup")
                if not isinstance(name, str) or not matches({"name": name, "_menu_title": card_title, "section": title}):
                    continue
                basis = {"delivery": "delivery_item", "pickup": "pickup_item"}.get(item.get("source"), "menu")
                evidence = {"basis": basis, "item": name}
                source = item.get("source_url")
                if (info.get("menu_source") == "official_menu" and isinstance(source, str)
                        and source.startswith("https://") and source == info.get("official_menu_url")):
                    evidence["source"] = source
                provider = info.get("menu_provider") or info.get("provider")
                if provider:
                    evidence["provider"] = provider
                if basis == "menu":
                    return evidence
                alternate = alternate or evidence
    return alternate or section


_ICED_BASE = {
    "iced_americano": r"(?:카페 *)?아메리카노|(?:caff?[eè] )?americano|美式(?:咖啡)?",
    "iced_latte": r"(?:카페 *)?라떼|(?:caff?[eè] )?latte|拿[鐵铁](?:咖啡)?|咖啡拿[鐵铁]",
}


def base_drink_evidence(keyword, market, info):
    """The menu has the coffee but does not say iced. A lead to ask about, never a confirmation.

    Korean cafes usually print one "아메리카노" and take the temperature at the counter.
    """
    base = _ICED_BASE.get(BUNDLED.route_query(keyword, market)) if keyword and market else None
    if not base:
        return None

    def plain(row):
        title = _fold(row["name"])
        return bool(re.fullmatch(rf"(?:{base})(?: *\([^)]*\))?", title)
                    and not re.search(r"hot|핫|따뜻|뜨거|[熱热]", title))

    evidence = menu_evidence(plain, info)
    if not evidence or evidence["basis"] != "menu":
        return None
    return {**evidence, "basis": "base_item", "unstated": "iced"}


def menu_match(matches, info):
    return (menu_evidence(matches, info) or {}).get("item")
