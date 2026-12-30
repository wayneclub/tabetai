"""Tabetai ranking."""

import re

from tabetai.domain.spend import listing_spend
from tabetai.domain.platforms import DEFAULT
from tabetai.domain.awards import held, points
from tabetai.domain.context_fit import context_bonus
from tabetai.domain.cuisines import cuisine_id
from tabetai.domain.labels import traditional
from tabetai.domain.values import budget_low, is_basement, seat_count, smoking_status
from tabetai.domain.signals import _COOKED_WORDS, _RAW_PRIMARY_WORDS, _RAW_WORDS, _ayce_info, plan_fit


# ---------- recommend (fixed pipeline: search -> rank -> cards, saves agent tokens) ----------
# SCORE_WEIGHTS are fixed in code; the agent must not improvise them per run (explained in docs/architecture/ranking.md)
GENRE_WORDS = {"sushi":["壽司","寿司","鮨"],"ramen":["拉麵","ラーメン"],
  "yakiniku":["燒肉","焼肉"],"izakaya":["居酒屋"],"cafe":["咖啡","カフェ"],
  "yakitori":["燒鳥","焼鳥","串燒"],"steak":["牛排","ステーキ"],
  "italian":["義大利","イタリアン"],"washoku":["日本料理","和食"],
  "teppanyaki":["鐵板燒","鉄板焼","鐵板"]}


# Strict cuisine classification. Tabelog genre buckets are broad: the
# yakiniku bucket also returns yakitori, Korean BBQ, churrasco, gyutan
# specialists and buffets. They are different cuisines, not yakiniku:
# yakiniku (焼肉) != yakitori (焼鳥) != Korean (韓国料理/サムギョプサル)
# != gyutan specialist (牛タン専門, e.g. lemon-gyutan shops) != churrasco
# (シュラスコ). Classification uses Tabelog's genre tokens (area_genre
# after the slash, first token = primary genre). A place whose primary
# genre is the asked cuisine stays even with sibling secondary tokens
# (yakiniku + Korean secondary is still yakiniku); a sibling-primary
# place is excluded from the top 10, not merely down-ranked, unless the
# strict pool cannot fill the list (then relaxed with a note).
GENRE_CATEGORIES = {
  "yakiniku": ("燒肉", "焼肉", "焼き肉", "yakiniku"),
  "yakitori": ("燒鳥", "焼鳥", "焼き鳥", "烤雞肉串", "串燒", "串焼", "yakitori"),
  "korean": ("韓國料理", "韓国料理", "韓式烤肉", "韓國", "韓国", "サムギョプサル", "korean"),
  "gyutan": ("牛舌", "牛タン", "gyutan"),
  "churrasco": ("巴西烤肉", "巴西燒肉", "シュラスコ", "churrasco"),
  "jingisukan": ("蒙古烤肉", "ジンギスカン", "成吉思汗"),
  "buffet": ("西式自助餐", "自助餐", "ビュッフェ", "ブッフェ", "buffet"),
  "steak": ("牛排", "ステーキ", "steak"),
  "sushi": ("壽司", "寿司", "鮨", "sushi"),
  "ramen": ("拉麵", "ラーメン", "ramen"),
  "teppanyaki": ("鐵板燒", "鉄板焼", "teppanyaki"),
  "italian": ("義大利", "イタリア", "italian"),
  "cafe": ("咖啡", "カフェ", "cafe"),
  "seafood": ("海鮮", "魚介", "seafood"),
  "shabu": ("涮涮鍋", "しゃぶしゃぶ", "shabu"),
  "sukiyaki": ("壽喜燒", "すき焼き", "sukiyaki"),
  "nabe": ("鍋物", "火鍋", "鍋", "nabe"),
  "crab": ("螃蟹", "かに", "蟹", "crab"),
  "dessert": ("甜點", "スイーツ", "dessert"),
  "izakaya": ("居酒屋", "izakaya"),
}
# With one of these as its main label a place is no izakaya, although Tabelog lists it as one too.
_FROM_ABROAD = frozenset("""chinese sichuan beijing cantonese shanghai dimsum taiwanese korean thai vietnamese indian indonesian singaporean
    italian french spanish german russian turkish mexican hawaiian pizza pasta""".split())
_GENERIC_GENRES = ("居酒屋", "日本料理", "和食", "餐吧", "酒館", "料理", "washoku", "izakaya")


def _genre_tokens(r, info=None):
    """The labels to judge by. Tabelog's are in Traditional Chinese whatever language its page was read in."""
    return [traditional(label) for label in printed_labels(r, info)]


def printed_labels(r, info=None):
    """The labels to show, as the platform wrote them."""
    tokens = []
    ag = (r or {}).get("area_genre") or ""
    if "/" in ag:
        # The area may hold a slash of its own: 東銀座/新橋 / 焼鳥・鳥料理.
        kinds = (re.split(r"\s/\s", ag, maxsplit=1) if re.search(r"\s/\s", ag) else ag.split("/", 1))[1]
        tokens += [t.strip() for t in re.split(r"[,、・×/／]", kinds) if t.strip()]
    cuisine = (info or {}).get("cuisine") or ""
    if cuisine:
        tokens += [t.strip() for t in re.split(r"[,、/]", cuisine) if t.strip()]
    return tokens


def _token_category(token):
    low = (token or "").lower()
    for cat, words in GENRE_CATEGORIES.items():
        if any(w.lower() in low for w in words):
            return cat
    return None


def _genre_class(r, genre, info=None):
    """{primary, tokens, category, sibling, strict_ok} for the asked genre.
    strict_ok=False means a sibling cuisine (yakitori/Korean/churrasco/
    gyutan/buffet when yakiniku was asked, etc.) that must not enter the
    top 10 unless the strict pool runs short."""
    result = _genre_verdict(r, genre, _genre_tokens(r, info))
    shown = printed_labels(r, info)
    return {**result, "primary": shown[0] if shown else None, "tokens": shown}


def _genre_verdict(r, genre, tokens):
    primary = tokens[0] if tokens else None
    cats = [_token_category(t) for t in tokens]
    primary_cat = cats[0] if cats else None
    if not genre or genre not in GENRE_CATEGORIES or not tokens:
        return {"primary": primary, "tokens": tokens, "category": primary_cat,
                "sibling": None, "strict_ok": True}
    # name explicitly says a sibling cuisine without the asked cuisine
    # (e.g. 韓國酒場 filed under yakiniku) -> sibling, whatever tokens say
    _name = ((r or {}).get("name") or "").lower()
    if not any(w.lower() in _name for w in GENRE_CATEGORIES[genre]):
        for cat, words in GENRE_CATEGORIES.items():
            if cat != genre and cat in ("yakitori", "korean", "gyutan", "churrasco") \
                    and any(w.lower() in _name for w in words):
                return {"primary": primary, "tokens": tokens, "category": primary_cat,
                        "sibling": cat, "strict_ok": False}
    if primary_cat == genre:
        return {"primary": primary, "tokens": tokens, "category": primary_cat,
                "sibling": None, "strict_ok": True}
    if primary_cat and primary_cat != genre and primary_cat not in ("izakaya", "washoku") and not any(primary.startswith(g) for g in _GENERIC_GENRES):
        return {"primary": primary, "tokens": tokens, "category": primary_cat,
                "sibling": primary_cat, "strict_ok": False}
    if genre == "izakaya" and cuisine_id(primary) in _FROM_ABROAD:
        return {"primary": primary, "tokens": tokens, "category": primary_cat,
                "sibling": cuisine_id(primary), "strict_ok": False}
    # primary is generic (izakaya/washoku/...): keep only when the asked
    # cuisine is present and no sibling cuisine is; a yakitori place filed
    # under izakaya with yakiniku as a minor token is still yakitori.
    sibling = next((c for c in cats if c and c != genre and c not in ("izakaya", "washoku")), None)
    if genre in cats and not sibling:
        return {"primary": primary, "tokens": tokens, "category": primary_cat,
                "sibling": None, "strict_ok": True}
    if sibling:
        return {"primary": primary, "tokens": tokens, "category": primary_cat,
                "sibling": sibling, "strict_ok": False}
    # asked cuisine absent from genre tokens: check the name before excluding.
    # A row from the platform's own list of that cuisine needs no word for it (yakitori filed as 和食).
    name = ((r or {}).get("name") or "").lower()
    if (r or {}).get("genre_listed") or any(w.lower() in name for w in GENRE_CATEGORIES[genre]):
        return {"primary": primary, "tokens": tokens, "category": primary_cat,
                "sibling": None, "strict_ok": True}
    return {"primary": primary, "tokens": tokens, "category": primary_cat,
            "sibling": "other", "strict_ok": False}


def _dist(r):
    m = re.search(r"(\d+)\s*m\b", r.get("area_genre") or "")
    return int(m.group(1)) if m else None


def _meal_service(r, info=None):
    """Infer which meals are served from lunch/dinner budgets, the lunch menu, and
    course meal tags. only_* only when a single meal is served; weak signal = unknown."""
    info = info or {}
    courses = info.get("courses") or []
    # Only the main platform keeps its lunch menu on a page of its own. Elsewhere "Lunch" is one menu among others.
    stated = bool(r.get("budget_lunch_low") or budget_low(r.get("budget_lunch"))
                  or (info.get("menu_counts") or {}).get("lunch")
                  or (info.get("lunch_menu") and (r.get("provider") or DEFAULT) == DEFAULT)
                  or any(c.get("meal") == "lunch" for c in courses))
    lunch = stated or bool(info.get("lunch_menu"))
    dinner = bool(budget_low(r.get("budget_dinner"))
                  or any(c.get("meal") == "dinner" for c in courses))
    if lunch and not dinner: return "only_lunch" if stated else "unknown"
    if dinner and not lunch: return "only_dinner"
    if lunch and dinner: return "both"
    return "unknown"


def _query_meal(args):
    return getattr(args, "meal", None) or ("lunch" if (args.time or "12:00") < "15:00" else "dinner")


def _bayes_rating(r, mean=3.4, m=100):
    """Bayesian weighted rating: few reviews shrink toward the pool mean C,
    so a high rating on a handful of reviews cannot inflate the score.
    (v/(v+m))*R + (m/(v+m))*C，m=100。"""
    v = r.get("reviews") or 0
    rating = r.get("rating") or mean
    return (v / (v + m)) * rating + (m / (v + m)) * mean


def _meal_budget_low(r, meal):
    """Budget low end for the queried meal (dinner queries must not be
    priced against lunch budgets: a ¥6,000 dinner course looked terrible
    value next to a ¥2,000 lunch median, and a place with no course price
    won on neutral value)."""
    if meal == "dinner":
        return budget_low(r.get("budget_dinner")) or r.get("budget_lunch_low")
    return r.get("budget_lunch_low") or budget_low(r.get("budget_lunch"))


def visit_budget(row, args):
    """What the platform says the meal of this visit costs. Without a stated meal or time, dinner comes first.

    A closed meal is written "-", so only a text with a number counts."""
    if getattr(args, "budget", None):
        # The default ranking meal is lunch. Never display dinner as evidence for it.
        text = row.get("budget_" + _query_meal(args))
        return text if re.search(r"\d", text or "") else None
    stated = getattr(args, "meal", None) or getattr(args, "time", None)
    meals = ("lunch", "dinner") if stated and _query_meal(args) == "lunch" else ("dinner", "lunch")
    return next((text for meal in meals if re.search(r"\d", text := row.get(f"budget_{meal}") or "")), None)


def _assessment_price(row, meal, course, display_price, *, budget=None):
    """A fallback dish can be displayed but cannot establish restaurant spend."""
    if budget and (not course or course.get("source") == "menu_fallback"):
        return None  # Let the scorer consult both listing bounds.
    if course and course.get("source") == "menu_fallback":
        return _meal_budget_low(row, meal)
    return display_price


def _usual_price(r, meal):
    """What eating there costs, for comparing places: the asked meal, else the only price shown."""
    return _meal_budget_low(r, meal) or budget_low(r.get("budget_dinner"))


def _likely_price(row, meal, budget, market=None):
    """The usual price. A band that only starts at the budget, 5,000 to 5,999 for 5,000, costs more than it.

    Known ends of a range settle a budget. Rows without one keep the usual price."""
    if budget and (spend := listing_spend(row, meal, market)):
        return spend.budget_price(budget)
    price = _usual_price(row, meal)
    if price and price == budget:
        band = row.get(f"budget_{meal}") or row.get("budget_dinner") or ""
        top = max((int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", band)), default=0)
        return price + 1 if top > price else price
    return price


def within_budget(row, args):
    """Whether the list shows a price for this place that the budget covers."""
    price = _likely_price(row, _query_meal(args), args.budget, getattr(args, "market", None))
    return bool(price and price <= args.budget)


def _score_ctx(pool, meal="lunch"):
    ratings = [r["rating"] for r in pool if r.get("rating")]
    prices = sorted(p for p in (_usual_price(r, meal) for r in pool) if p)
    median = prices[len(prices)//2] if prices else None
    return {"mean_rating": sum(ratings)/len(ratings) if ratings else 3.4,
            "price_median": median, "prices": prices}


# Value-first: Bayesian rating 35% + value 20% (price advantage 70% + rating
# quality 30%; not simply cheapest-wins). Bookable slot is only 5%, and unknown
# availability gets a neutral 0.5 instead of a penalty (unknown is not "full";
# confirm on the Japanese site after picking). The view bonus is outside the
# weights: +2 only when the user explicitly asks for a view/night view
# (--prefer-view), never by default.
VIEW_BONUS = 2


SCORE_WEIGHTS = {"bayes_rating": .35, "reviews_log": .10, "recent_reviews": .10,
                 "price_value": .20, "distance": .05, "availability": .05,
                 "meal_match": .05, "genre_match": .05, "awards": .05}


def _clamp01(x): return max(0.0, min(1.0, x))


def _score_parts(r, args, price=None, ctx=None, info=None):
    """Each component normalized to 0-1 (missing data = neutral 0.5, never
    invented), fixed weights summed x100: Bayesian rating .35 / log reviews .10 /
    recent reviews .10 / value .20 (price advantage .7 + rating quality .3) /
    distance decay .05 / bookable slot .05 (unknown availability neutral 0.5) /
    meal match .05 / cuisine match .05 / badges .05."""
    import math
    ctx = ctx or {}; info = info or {}
    bayes = _bayes_rating(r, ctx.get("mean_rating") or 3.4)
    parts = {"bayes_rating": _clamp01((bayes - 3.0) / 0.8)}
    parts["reviews_log"] = _clamp01(math.log10(1 + (r.get("reviews") or 0)) / math.log10(1001))
    recent = [x["rating"] for x in (info.get("reviews_recent") or []) if x.get("rating")]
    average = (info.get("review_basis") or {}).get("mean") or (sum(recent) / len(recent) if recent else None)
    parts["recent_reviews"] = _clamp01((average - 2.5) / 2) if average else 0.5
    if evidence := r.get("reputation"):
        parts.update(bayes_rating=evidence["quality"], reviews_log=evidence["volume"])
        parts["recent_reviews"] = 0.5  # sampled on one platform only, so it cannot compare them
    p = price if price is not None else _usual_price(r, _query_meal(args))
    prices = ctx.get("prices") or []
    if p and prices:
        pct = sum(1 for x in prices if x < p) / len(prices)  # price percentile (higher = pricier)
        value = 1 - pct
    elif p and ctx.get("price_median"):
        value = _clamp01(1.25 - 0.5 * (p / ctx["price_median"]))
    else:
        value = 0.5
    if args.budget:
        # A displayed lower bound cannot prove that the visit fits.
        assessed = p
        if price is None:
            spend = listing_spend(r, _query_meal(args), getattr(args, "market", None))
            if spend is not None:
                assessed = spend.budget_price(args.budget)
        fit = (1.0 if assessed and assessed <= args.budget else
               max(0.0, 1 - 2 * (assessed - args.budget) / args.budget) if assessed else 0.2)
        value = 0.8 * fit + 0.2 * value
    # value is not cheapest-wins: price advantage 70% + Bayesian rating quality 30%
    if evidence and not evidence.get("rating") and not args.budget:
        # Low price alone does not prove value, so it counts half. A ceiling would tie whole platforms.
        value = min(value, 0.5 + (value - 0.5) / 2)
    parts["price_value"] = _clamp01(0.7 * value + 0.3 * parts["bayes_rating"])
    # Between platforms only `from_place_m` compares. The metres in a Tabelog label lead to any station.
    d = r.get("from_place_m") if r.get("reputation") else _dist(r)
    parts["distance"] = math.exp(-max(1, round(d/80)) / 10) if d is not None else 0.5
    times = r.get("available_times") or []
        # unknown availability (pool filler / no online booking yet) gets a
        # neutral 0.5, not treated as full; known other slots without the
        # target slot get 0.4
    parts["availability"] = (1.0 if args.time and args.time in times else
                             0.4 if times else 0.5)
    svc = _meal_service(r, info)
    # No meal or time asked for: either service fits. Defaulting to lunch
    # here scored every dinner-only bar 0 on this component.
    meal_asked = getattr(args, "meal", None) or getattr(args, "time", None)
    parts["meal_match"] = (1.0 if not meal_asked else
                           0.0 if svc in ("only_lunch", "only_dinner")
                           and svc != "only_" + _query_meal(args) else
                           0.7 if svc == "unknown" else 1.0)
    # strict cuisine match from Tabelog genre tokens (primary genre):
    # sibling cuisines (yakitori/Korean/churrasco/gyutan for yakiniku)
    # score 0 and are excluded from the top 10 by the pipeline filter.
    if args.genre:
        gc = _genre_class(r, args.genre, info)
        parts["genre_match"] = 1.0 if gc["category"] == args.genre else (0.8 if gc["strict_ok"] else 0.0)
    else:
        parts["genre_match"] = 0.5
    parts["awards"] = points(held(r, info))
    return parts


def _score(r, args, price=None, ctx=None, info=None):
    parts = _score_parts(r, args, price, ctx, info)
    score = 100 * sum(SCORE_WEIGHTS[k] * parts[k] for k in SCORE_WEIGHTS)
    # Ambience deductions (Wayne): smoking allowed -3, separated -1.5,
    # basement floor -2. Unknown smoking status deducts nothing.
    status = smoking_status(info, r)
    score -= {"allowed": 3.0, "separated": 1.5}.get(status, 0.0)
    if is_basement((info or {}).get("address") or r.get("address")):
        score -= 2.0
    # Any-cuisine context (hour, season, temperature): a light nudge, capped
    # in context_fit, never applied over a named cuisine.
    score += context_bonus(_genre_tokens(r, info), args)
    seats = seat_count(info, r)  # few seats: harder to get in
    if seats is not None and seats <= 10:
        score -= 2.0
    elif seats is not None and seats <= 20:
        score -= 1.0
    return round(score, 1)


_DRINK_ONLY_WORDS = ("飲み放題", "暢飲", "喝到飽", "ドリンクバー", "drink bar")
_FOOD_COURSE = re.compile(
    r"套餐|コース|セット|燒肉|焼肉|料理|宴會|宴会|道菜|食べ放題|食べ飲み放題|飲み食べ放題|吃到飽|吃喝|おまかせ|壽司|寿司|\d+\s*(?:品|道)")
# Food is ordered separately, unless the plan also names a number of dishes.
_SINGLE_ITEMS = re.compile(r"単品|單品|单品|單點|アラカルト|a la carte", re.I)
_ENGLISH_DRINKS = re.compile(r"all[ -]you[ -]can[ -]drink", re.I)
_DISHES = re.compile(r"食べ放題|吃到飽|吃喝|\d+\s*(?:品|道)|all[ -]you[ -]can[ -]eat|\d+ dishes", re.I)
# "Beef hot pot with free drinks" names its food in words no list can hold.
_WITH_DRINKS = re.compile(r"(?:附|含(?!む)|[+＋]).{0,14}(?:暢飲|飲み放題|喝到飽)|(?:暢飲|飲み放題)(?:付|附)")
_SEAT_ONLY = re.compile(r"僅訂位|席のみ|seat only|僅限?(?:於)?(?:預約|預訂)?座位", re.I)


def _is_drink_or_seat_only(name):
    """Drink-only (all-you-can-drink with no food) and seat-only entries are
    not a recommended course: picking the cheapest one (e.g. ¥1,470 drink
    plan) misstates the price and inflates the value score."""
    n = name or ""
    if _SEAT_ONLY.search(n):
        return True
    single = _SINGLE_ITEMS.search(n)
    if not any(w in n for w in _DRINK_ONLY_WORDS) and not (single and _ENGLISH_DRINKS.search(n)):
        return False
    if single:
        return not _DISHES.search(n)
    return not _FOOD_COURSE.search(n) and not _WITH_DRINKS.search(n)


def course_meal(name):
    """The meal a course is limited to by its name, or None for either."""
    n = name or ""
    lunch = "午餐" in n or "ランチ" in n or re.search(r"\blunch\b", n, re.I)
    dinner = "晚餐" in n or "ディナー" in n or re.search(r"\bdinner\b", n, re.I)
    return None if bool(lunch) == bool(dinner) else "lunch" if lunch else "dinner"


def _plan_text(item):
    return " ".join(filter(None, (item.get(key) for key in ("name", "summary", "summary_original", "desc"))))


def _pick_course(courses, meal, budget, usual=None, dish=(), drinks=False, **needs):
    """The course to recommend: one the user can eat, near what a visit usually costs. None when no course suits.

    The cheapest one is often a short or side offer, so it says little about the place."""
    pool = [c for c in courses if (c.get("price_jpy") or 0) >= 1000]  # under 1000 is usually a deposit/placeholder course
    pool = [c for c in pool if not _is_drink_or_seat_only(c.get("name"))]
    pool = [c for c in pool if c.get("meal") in (meal, None)] or pool
    fits = [(fit, c) for c in pool if (fit := plan_fit(_plan_text(c), **needs)) is not None]
    if not fits:
        return None
    best = min(fit for fit, _ in fits)
    pool = [c for fit, c in fits if fit == best]
    # The course with the asked dish, unless only a dearer one has it.
    asked = [c for c in pool if any(name.casefold() in _plan_text(c).casefold() for name in dish or ())]
    pool = [c for c in asked if not budget or c["price_jpy"] <= budget] or pool
    if drinks:  # the same for a course with all-you-can-drink
        pool = [c for c in pool if _ayce_info(_plan_text(c))["drink"] and (not budget or c["price_jpy"] <= budget)] or pool
    # Prefer set/course-like entries over a single dish listed as a course
    # (e.g. a ¥2,500 beef rice bowl beating the ¥5,000 yakiniku set on price
    # alone misstates what booking there costs).
    pool = [c for c in pool if _FOOD_COURSE.search(c.get("name") or "")] or pool
    within = [c for c in pool if budget and c["price_jpy"] <= budget]
    if budget and not within:
        return min(pool, key=lambda c: c["price_jpy"])
    pool = sorted(within or pool, key=lambda c: c["price_jpy"])
    target = usual or pool[(len(pool) - 1) // 2]["price_jpy"]
    return min(pool, key=lambda c: abs(c["price_jpy"] - target))


_SHARED_PLATE = re.compile(r"刺身|生魚片|生鱼片|お造り|sashimi|拼盤|拼盘|盛り?合|盛合|platter|assort|(?:每|per |/)\s*100\s*(?:g|克|公克)|100\s*(?:g|克|グラム)(?:あたり|当たり)", re.I)


def _pick_menu_fallback(info, meal, budget, ref_price=None, no_raw=False, **needs):
    """Menu fallback when there are no online courses: pick the set-like item
    closest to the budget/meal, tag source=menu_fallback, and label the card
    "menu set, confirm at booking". Never show a "check the original page"
    message that dumps the work on the user."""
    junk = ("備註", "可按", "增量", "【牛排】", "注意事項")
    cands, seen = [], set()
    for src, items in (("lunch", info.get("lunch_menu") or []), ("menu", info.get("menu") or [])):
        if src == "lunch" and meal == "dinner":
            continue  # not served in the evening
        for m in items:
            n = (m.get("name") or "").strip()
            if not n or n in seen or any(j in n for j in junk): continue
            seen.add(n); cands.append((src, m))
    cands = [(src, m) for src, m in cands if plan_fit(_plan_text(m), no_raw=no_raw, **needs) is not None]
    if not cands: return None
    priced = [(src, m) for src, m in cands if (m.get("price_jpy") or 0) >= 1000]
    # No set-like item at a course-like price (e.g. a yakitori menu of ¥300
    # skewers): return None so the Recommended box is omitted (empty-section
    # rule) instead of presenting a single skewer as the plan and inflating
    # the value score with its price.
    set_words = ("套餐", "コース", "セット", "course", "set", "ランチ", "午餐", "ディナー", "晚餐", "おまかせ", "廚師推薦")
    # One dish stands for the meal only when it is no shared plate and costs a fair part of the usual spend.
    pool = [(src, m) for src, m in priced if any(w in m["name"].lower() for w in (*set_words, "定食", "御膳"))
            or not _SHARED_PLATE.search(m["name"]) and m["price_jpy"] >= (ref_price or 0) / 2]
    if not pool: return None
    meal_words = {"lunch": ("午餐", "ランチ", "lunch"), "dinner": ("晚餐", "ディナー", "dinner")}
    other = "dinner" if meal == "lunch" else "lunch"
    target = budget or ref_price
    def key(item):
        src, m = item; n = m["name"].lower(); price = m.get("price_jpy") or 0
        score = 0
        if any(w in n for w in set_words): score -= 40
        if any(w in n for w in ("牛排", "沙朗", "里脊", "菲力", "ステーキ", "steak")): score -= 15
        if any(w in n for w in ("車蝦", "扇貝", "前菜", "甜點", "飲料", "沙拉", "湯")) and not any(w in n for w in set_words): score += 20
        if any(w in n for w in meal_words.get(meal, ())): score -= 30
        if any(w in n for w in meal_words.get(other, ())): score += 30
        if no_raw:  # cooked first: raw items heavily penalized, cooked items bonused
            if any(w in n for w in _RAW_WORDS + _RAW_PRIMARY_WORDS): score += 60
            if any(w in n for w in _COOKED_WORDS): score -= 20
        if src == "lunch" and meal == "lunch": score -= 10
        if target and price:
            score += abs(price - target) / target * 50
            if budget and price > budget: score += 20
        elif price:
            score += min(price, 20000) / 2000  # no budget/reference price: prefer cheaper, all else equal
        else:
            score += 25
        return score
    src, m = min(pool, key=key)
    return {"name": m["name"], "price_jpy": m.get("price_jpy"), "meal": meal,
            "summary": m.get("desc"), "photo_url": m.get("photo_url"),
            "source": "menu_fallback"}
