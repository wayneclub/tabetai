"""A dish the user names, such as 小籠包. The program finds its Japanese name and its cuisine."""
from dataclasses import dataclass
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


# How visitors write Japanese dishes: in Latin letters, Korean or Simplified Chinese, by the name on the menu.
_SPOKEN = {word.replace("_", " "): name for name, words in (row.split("=") for row in """
ちらし寿司=chirashi,chirashi_sushi,chirashizushi,지라시스시,지라시 親子丼=oyakodon,오야코동 天丼=tendon,tempura_bowl かつ丼=豬排丼,猪排丼,katsudon,katsu_don,가츠동,카츠동,炸猪排饭,猪排饭
牛カツ=gyukatsu,gyu_katsu,beef_katsu,규카츠 ざるそば=蕎麥冷麵,荞麦冷面,zaru_soba,cold_soba,자루소바 神戸牛=kobe_beef,kobe_steak,고베규 そうめん=somen,素麺,素麵,素面,소면 流しそうめん=nagashi_somen,流水素麵,流水素面 うに丼=uni_don,海膽飯,海膽丼,海胆饭,우니동
いか=ika,魷魚,鱿鱼,花枝 ほたるいか=螢火蟲魷魚,萤火虫鱿鱼,螢烏賊 しらす=shirasu,魩仔魚,吻仔魚 手羽先=tebasaki,雞翅,鸡翅,닭날개 ぼたん鍋=山豬,山豬肉,山豬鍋,野豬肉,野猪肉 メロン=哈密瓜,蜜瓜 うに=uni,sea_urchin,우니 いくら=ikura,salmon_roe,이쿠라
まぐろ=toro,otoro,chutoro,maguro,tuna,bluefin_tuna,참치,오토로 わらび餅=warabimochi,warabi_mochi,와라비모찌 カステラ=castella,長崎蛋糕,长崎蛋糕,카스테라 弁当=bento,벤토,便當 卵焼き=tamagoyaki,玉子燒,계란말이
茶碗蒸し=chawanmushi,자완무시 納豆=natto,낫토 湯葉=yuba,유바 皿うどん=sara_udon,사라우동 冷麺=cold_noodles,reimen,冷麵,冷面,레이멘 たまごサンド=tamago_sando,egg_sando,egg_sandwich,雞蛋三明治,타마고산도
カツサンド=katsu_sando,katsu_sandwich,豬排三明治,猪排三明治,카츠산도 明太子=mentaiko,명란,멘타이코 うな重=unaju,우나쥬,우나주,장어덮밥 かき氷=kakigori,빙수,카키고리 つけ麺=沾面,蘸面,츠케멘 すき焼き=寿喜锅,寿喜烧
おにぎり=onigiri,rice_ball,rice_balls,오니기리,주먹밥 たい焼き=taiyaki,타이야키,붕어빵 だし巻き卵=dashimaki,dashimaki_tamago うにいくら丼=uni_ikura_don,uni_don 焼き鳥丼=yakitori_don
""".split()) for word in words.split(",")}


_NOT_ITS_ENDING = {"皿うどん": "champon", "カステラ": "dessert"}  # crispy noodles are no udon


def find_dish(term):
    """(cuisine or None, names) of a dish, the Japanese name first. An unlisted dish keeps its own word."""
    typed = term.strip()
    typed = _SPOKEN.get(_plain(typed), typed)
    names, japanese = names_of(typed)
    if not names:
        cuisine, name = _local_version(typed)
        return cuisine or _served_as([name]), list(dict.fromkeys((name, typed)))
    if japanese and (cuisine := _NOT_ITS_ENDING.get(names[0])):
        return cuisine, list(dict.fromkeys((*names, typed)))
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


def named_food(word, market="JP"):
    """The word is a listed dish or a cuisine, so shops that serve it matter, not only shops named after it.

    Wine and sake stay words: they are as often a wish for a restaurant as for a bar."""
    word = word.strip()
    if market != "JP":
        return bool(settle(None, word, market=market)[0])
    cuisine = settle(None, word)[0]
    return bool(cuisine and cuisine not in ("wine_bar", "sake_bar") and (cuisine_id(word) in CUISINES or names_of(word)[0]))


def split_wishes(text):
    """(the words that name no condition, the conditions) of a search text. As text, 個室 only finds shops with it in their name."""
    words = text.split()
    wishes = [word for word in words if preference(word)]
    return " ".join(word for word in words if word not in wishes) or None, wishes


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


# What may follow 味噌 on the menu of a ramen shop. 味噌汁 is no 味噌ラーメン.
_SAME_BOWL = r"(?:らーめん|ラーメン|拉麵|拉面|チャーシュー|叉燒|バター|コーン|麺|麵)?"


@lru_cache(maxsize=64)
def _short(names):
    """味噌ラーメン is just 味噌 on many menus. A place name such as 札幌 says nothing about the dish alone."""
    found = {fold(name[:-len(end)]) for name in names for end in ("ラーメン", "拉麵", "拉面") if name.endswith(end)}
    return re.compile(f"(?:{'|'.join(map(re.escape, sorted(found & _BROTHS)))}){_SAME_BOWL}") if found & _BROTHS else None


_BROTHS = {fold(word) for word in ("味噌", "みそ", "塩", "鹽味", "醤油", "醬油", "豚骨", "とんこつ")}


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
    if (short := _short(tuple(names))) and any(short.fullmatch(fold(item.get(key) or "")) for item in items for key in ("name", "name_original")):
        return "menu"
    reviews = info.get("reviews_recent") or []
    return "reviews" if any(_named(names, r.get(key)) for r in reviews for key in ("title", "excerpt")) else None


def prepare_named_food_query(args):
    """Preserve a genuinely named food independently of seasonal context.

    Raw --dish is an item request except for a recognized broad cuisine
    without a dish identity. A raw keyword is strict only when the pinned
    lexical index resolves it as a specific variant/ingredient, or the
    Japanese parser already recognized a dish. No cultural claim is added.
    """
    raw = getattr(args,"requested_food",{}) or {}
    requested = raw.get("dish") or raw.get("keyword")
    if not isinstance(requested,str) or not requested.strip():
        return None
    from tabetai.storage.food_repository import FoodRepository, _forms
    from tabetai.knowledge.db_schema import CatalogError
    import sqlite3
    repository = None
    terms = tuple(getattr(args,"dish",()) or ())
    native = terms[0] if terms else requested.strip()
    exact_item = False
    try:
        repository = FoodRepository()
        rows = repository.resolve_identity(requested,folded=False)
        if len(rows)==1:
            subject = rows[0]["id"]
            refs = repository.catalog.by_canonical(subject)
            exact_item = any(ref["id"].partition(":")[0] in ("dish_variant","ingredient","ingredient_variant")
                             for ref in refs)
            if exact_item:
                market = getattr(args,"market",None)
                language = (repository.catalog.market_config(market) or {}).get("language")
                if language:
                    label = repository.display_label(subject,language)
                    hits = repository.resolve_identity(label["name"],folded=False)
                    if not label["name_fallback"] and len(hits)==1 and hits[0]["id"]==subject:
                        native = label["name"]
                aliases = [text for ref in refs for _,text,_ in _forms(ref)
                           if isinstance(text,str) and 1<len(text)<=180]
                exact = []
                for term in dict.fromkeys(aliases):
                    if len(exact)>=48:
                        break
                    hits = repository.resolve_identity(term,folded=False)
                    if len(hits)==1 and hits[0]["id"]==subject:
                        exact.append(term)
                terms = tuple(dict.fromkeys((native, requested.strip(), *exact)))
    except (CatalogError,sqlite3.Error,OSError,ValueError):
        repository = None  # a named raw dish still retains its actual word
    # A broad cuisine is not a specific menu item. A generic keyword may
    # be a restaurant name or wish; do not turn it into a hard food filter.
    if not (exact_item or terms and (raw.get("dish") or raw.get("keyword"))):
        return repository
    if not raw.get("dish") and raw.get("genre") and not exact_item:
        return repository
    args.keyword = native
    args.dish = tuple(dict.fromkeys((native,*terms)))
    args.strict_named_food = True
    return repository


def named_food_evidence(row,info,names,*,args,scope_resolver=None):
    """Actual positive printed title, without a review or category shortcut.

    For an ordinary named item use a verified native marker/branch link
    where present, or a menu explicitly returned by the same verified
    branch's ordinary native adapter. Never use recommended-items, photo
    descriptions, generic sections, delivery or inferred ingredients.
    """
    if not matching_branch(row, info, args, scope_resolver):
        return None
    if (proof := info.get("_same_branch_named_title")) and isinstance(proof, BranchMenuProof):
        if proof.valid_for(row, args, names):
            return {"basis": "provider_menu_named_title", "requires_restaurant_confirmation": True,
                    "printed_title": proof.printed_title, "source_provider": proof.source_provider}
    return direct_named_title(row, info, names, args=args)


def matching_branch(row, info, args, scope_resolver=None):
    from tabetai.domain.venue import identity_conflict
    if (not isinstance(row, dict) or not isinstance(info, dict) or identity_conflict(row, info)
            or any(value.get(flag) for value in (row, info) for flag in
                   ("link_status", "_enrich_failed", "identity_conflict", "_identity_conflict"))):
        return None
    if any(row.get(k) and info.get(k) and str(row[k])!=str(info[k]) for k in ("id","provider_id","provider","branch_id")):
        return None
    # An independently known contradictory locality is never an ordinary
    # named place either. Missing typed locality remains a weaker ordinary
    # result, not a contextual geographic proof.
    from tabetai.domain.context_evidence import branch_locality
    market = getattr(args, "market", None) or "JP"
    locality = branch_locality(row, info, scope_resolver, market)
    requested_scope = scope_resolver(getattr(args, "area", None), market) if callable(scope_resolver) else None
    if (locality.reason in ("source_identity_conflict", "source_locality_conflict")
            or (row.get("_branch_locality") or info.get("_branch_locality")) and not locality.regions
            or requested_scope and locality.regions and requested_scope not in locality.regions):
        return None
    return True


def item_exceeds_budget(item, args):
    """A known too-expensive item vetoes a match, never proves the whole meal affordable."""
    from tabetai.domain.market_directory import MARKET_DIRECTORY
    from tabetai.domain.spend import positive
    cap = getattr(args, "budget", None)
    if not cap:
        return False
    market = getattr(args, "market", None) or "JP"
    local = MARKET_DIRECTORY.get(market, (None, None))[1]
    price = item.get("price")
    currency = item.get("currency") or item.get("price_currency")
    if positive(price):
        return bool(currency and local != currency or price > cap)
    return positive(item.get("price_jpy")) and item["price_jpy"] > cap


def direct_named_title(row, info, names, *, args, allow_native_scope=True):
    """Read the original typed menu, not a proxy ranking match or a transformed display menu."""
    from tabetai.domain.context_evidence import source_menu_title, menu_matches
    from tabetai.knowledge.db_schema import normalize
    from tabetai.domain.course_rules import exclusion
    from tabetai.domain.ranking import course_meal
    if (info.get("_menu_failed") or info.get("menu_hints_only")
            or info.get("menu_scope") in ("recommended_items", "dish_hints", "menu_photos", "menu_link", "menu_photo_links")
            or info.get("menu_source") in ("popular_dishes", "booking_upgrades")
            or info.get("menu_provider") not in (None, row.get("provider"), "official")):
        return None
    mapping = {normalize(term):"requested" for term in names[:64] if isinstance(term,str) and len(term)<=180}
    same = bool(row.get("id") and info.get("id") and str(row["id"])==str(info["id"]))
    from tabetai.domain.platforms import facts
    native_scope = (allow_native_scope and info.get("menu_scope") in ("provider_menu", "listed_items")
                    and facts(row.get("provider")).plain_named_menu)
    day,clock = getattr(args,"date",None),getattr(args,"time",None)
    for field in ("menu","lunch_menu","courses"):
        if field=="lunch_menu" and (getattr(args,"meal",None)=="dinner" or clock and clock>="16:00"):
            continue
        for item in (info.get(field) or ())[:180]:
            if (not isinstance(item,dict) or item_exceeds_budget(item, args) or item.get("_native_public_specialty") or item.get("source") in
                    ("review","dish_hint","recommended_item","photo","delivery","pickup","section","menu_link","option","menu_file","document","booking_upgrade","order_menu")
                    or item.get("sold_out") or item.get("serving") is False
                    or exclusion(item,day,clock,getattr(args,"people",None),market=getattr(args,"destination",None))):
                continue
            meal = item.get("meal") or course_meal(item.get("name") or "")
            if getattr(args, "meal", None) and meal in ("lunch", "dinner") and meal != args.meal:
                continue
            title = source_menu_title(row,info,item)
            if (title is None and same and native_scope and not item.get("_native_menu_title")
                    and not item.get("source_url") and field!="courses"
                    and item.get("source") in (None, "provider_menu", "official_menu")):
                # Existing direct native menu adapters without contextual
                # marker capability may still establish an ordinary named
                # menu match, but not the stronger regional context claim.
                title = item.get("name_original") or item.get("name")
            if menu_matches(title,mapping):
                return {"basis": "provider_menu_named_title", "requires_restaurant_confirmation": True,
                        "printed_title": title, "source_provider": info.get("menu_provider") or row.get("provider")}
    return None

@dataclass(frozen=True)
class BranchMenuProof:
    """In-memory only: bound to the venue, exact query and visit, not serialized or cached."""
    venue: tuple
    request: tuple
    printed_title: str
    source_provider: str

    @staticmethod
    def branch(row):
        return (row.get("provider"), str(row.get("id") or ""), row.get("url"), row.get("official_url"))

    @staticmethod
    def criteria(args, names):
        return (tuple(names), *(getattr(args, k, None) for k in ("market", "area", "date", "time", "people", "meal", "budget")))

    def valid_for(self, row, args, names):
        return self.venue == self.branch(row) and self.request == self.criteria(args, names)
