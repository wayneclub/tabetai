"""Choose reviews that stand for what recent guests thought.

Only visible facts exclude a review: its date, its author's history or a repeated text. Words such
as "invited" or "treat" do not, because guests use them about friends. A score without words still counts.
"""

import re
import unicodedata
from math import ceil
from statistics import mean, median

from tabetai.domain.dishes import extract_dishes, fruit_signals

RECENT, YEAR = 6, 12  # months
ENOUGH = 10  # reviews within half a year that make older ones unnecessary
SAMPLES, EXCERPT = 5, 160  # reviews passed on, and characters of each
PAGE, PAGES = 20, 3  # reviews on a list page, and the most pages read for one place
PLENTY = 40  # usable reviews after which another page hardly moves the mean score
NEW_AUTHOR = 2  # an author with this few reviews and a top or bottom score is left out
EXTREME = (2.0, 4.5)
SPECIFIC = 14  # characters left once stock phrases are gone

STOCK = re.compile(
    r"(?:真的|非常|十分|很|太|超|都|也|相當|特別|最|令人|讓(?:我|人)(?:感到)?|感到|覺得|味道|料理|食物|餐點|所有的?|每一?[道貫種]|"
    r"整體來說|這家店|店內|氣氛|氛圍|服務|店員|態度|壽司|拉麵)*"
    r"(?:美味|好吃|好喝|滿意|周到|親切|愉快|開心|高興|棒|不錯|推薦|很好|最好)(?:極了|了|的)?"
    r"|(?:下次|有機會|一定)*(?:還)?(?:想|會)?再(?:來|訪|次光顧)|謝謝(?:您的|你的)?(?:招待|款待)|感謝款待|多謝款待"
    r"|(?:very|so|really|all|was|were|is|the|food|service|and|it|staff|will|come|back|again)\b"
    r"|delicious|great|good|amazing|excellent|friendly|とても|美味しかった(?:です)?|ごちそうさまでした|また(?:行|来)きたい", re.I)

# Guide copy tells nothing about a visit: thanks for watching, an introduction of the restaurant, or a list of
# address and hours. Only the start of a review is visible, so nothing better follows.
FIELD = r"(?:交通方式|交通|地址|地點|電話|營業時間|公休日|定休日|座位數|付款方式)\s*:"
GUIDE = re.compile(
    r"^\W*感謝(?:您|你|大家)?的?(?:觀看|閱讀|瀏覽)"
    r"|^\W*(?:餐廳|店家|店鋪|店舖|店舗)(?:介紹|紹介|資訊|情報)\W"
    rf"|{FIELD}.*{FIELD}.*{FIELD}", re.S)


def months(text):
    match = re.search(r"(20\d\d)\D{1,3}(\d{1,2})", text or "")
    return int(match[1]) * 12 + int(match[2]) - 1 if match else None


def _plain(text):
    text = unicodedata.normalize("NFKC", text or "").casefold()
    return "".join(c for c in re.sub(r"https?://\S+|[#@]\S+", "", text) if c.isalnum())


def _pairs(text):
    return {text[i:i + 2] for i in range(len(text) - 1)}


def specific(text):
    """Characters that say something about this restaurant, not only that it was good."""
    text = re.sub(r"https?://\S+|[#@]\S+", " ", unicodedata.normalize("NFKC", text or ""))
    return 0 if GUIDE.search(text) else len(set(_plain(STOCK.sub(" ", text))))


def _median(rows):
    scores = [x["rating"] for x in rows if x.get("rating") is not None]
    return {"median": round(median(scores), 1), "low": sum(score <= 3.0 for score in scores)} if scores else {}


def _by_height(rows):
    """Lowest to highest. Platforms score on different scales, so each score counts by its rank among its own."""
    own = {}
    for x in rows:
        own.setdefault(x.get("source"), []).append(x["rating"])

    def height(x):
        scores = own[x.get("source")]
        return (sum(s < x["rating"] for s in scores) + sum(s <= x["rating"] for s in scores)) / len(scores)
    return sorted(rows, key=lambda x: (height(x), x["rating"]))


def digest(items, today, main=None):
    """Return (samples, basis) from review dicts, or ([], None) when nothing usable is left.

    Reviews of one restaurant may come from several platforms, named by `source`. Then `basis` tells
    their scores apart, and `mean` is that of `main`, the platform the restaurant is ranked by.

    `basis` says what the samples stand for. The first samples are the middle, the lowest and the
    highest score, so a reader who stops early still sees the range."""
    now = today.year * 12 + today.month - 1
    dropped = dict.fromkeys(("old", "repeated", "new_author"), 0)
    kept, authors, texts = [], set(), []
    for item in sorted(items, key=lambda x: -(months(x.get("visit")) or 0)):
        text, author, rating = item.get("excerpt") or "", item.get("author"), item.get("rating")
        pairs = _pairs(_plain(text))
        if (author and author in authors) or any(
                pairs and len(pairs & other) >= 0.8 * max(len(pairs), len(other)) for other in texts):
            dropped["repeated"] += 1
        elif (item.get("author_reviews") is not None and item["author_reviews"] <= NEW_AUTHOR
              and rating is not None and not EXTREME[0] < rating < EXTREME[1]):
            dropped["new_author"] += 1
        elif pairs or rating is not None:
            kept.append({**item, "age": now - months(item["visit"]) if months(item.get("visit")) is not None else None})
            texts.append(pairs)
        else:
            continue
        if author:
            authors.add(author)
    for limit in (RECENT, YEAR, None):
        window = [x for x in kept if limit is None or (x["age"] is not None and x["age"] < limit)]
        if len(window) >= ENOUGH or limit == YEAR and len(window) >= SAMPLES or limit is None:
            break
    dropped["old"] = len(kept) - len(window)
    if not window:
        return [], None
    rated = _by_height([x for x in window if x.get("rating") is not None])
    sources = {name: [x for x in window if x.get("source") == name] for name in dict.fromkeys(x.get("source") for x in window)}
    scores = [x["rating"] for x in rated if main is None or x.get("source") == main]
    ages = [x["age"] for x in window if x["age"] is not None]
    since = now - max(ages) if ages else None
    rated = [x for x in rated if _plain(x.get("excerpt"))]
    mention_texts = [
        f"{x.get('title') or ''} {x.get('excerpt') or ''}".strip()
        for x in window
        if (x.get("title") or x.get("excerpt"))
    ]
    mentions = (extract_dishes(mention_texts) + fruit_signals(mention_texts))[:10] if mention_texts else []
    basis = {"read": len(items), "used": len(window),
             "since": f"{since // 12}/{since % 12 + 1:02d}" if since is not None else None,
             **({"mean": round(mean(scores), 2)} if scores else {}),
             **({"sources": {name: {"used": len(rows), **_median(rows)} for name, rows in sources.items()}}
                if len(sources) > 1 else _median(window)),
             **({"older_than_a_year": True} if ages and max(ages) >= YEAR else {}),
             **({"mentions_of": len(mention_texts), "mentions": mentions} if mentions else {}),
             "dropped": {key: n for key, n in dropped.items() if n}}
    return _spread(rated or [x for x in window if _plain(x.get("excerpt"))]), {key: value for key, value in basis.items() if value not in (None, {})}


def pages_wanted(first, today, size=PAGE, most=PAGES):
    """How many list pages, newest first, are worth reading, judged by the dates on the first one.

    The months it spans tell how many reviews the rest of the half year holds. The total number of
    reviews does not: an old favourite can have hundreds and few of them recent."""
    now = today.year * 12 + today.month - 1
    ages = [now - month for item in first if (month := months(item.get("visit"))) is not None]
    if len(first) < size or not ages or max(ages) >= RECENT:
        return 1
    left = size * RECENT // (max(ages) + 1) - size
    used = (digest(first, today)[1] or {}).get("used") or 1
    short = max(PLENTY - used, 0) * size / used
    return min(most, 1 + ceil(min(left, short) / size))


def _spread(rows):
    """One telling review from each part of the score range, so few words show the whole picture."""
    size = min(SAMPLES, len(rows))
    parts = [rows[len(rows) * i // size:len(rows) * (i + 1) // size] for i in range(size)]
    order = [size // 2, 0, size - 1, *range(1, size - 1)]
    chosen, seen = [], set()
    for index in dict.fromkeys(i for i in order if 0 <= i < size):
        def worth(row):
            pairs = _pairs(_plain(row.get("excerpt")))
            fresh = len(pairs - seen) / len(pairs) if pairs else 0
            heard = 0.7 if row.get("source") in {x.get("source") for x in chosen} else 1  # let every platform speak
            return min(specific(row.get("excerpt")), 60) * fresh * heard, -(row["age"] or 0)
        best = max(parts[index], key=worth)
        if specific(best.get("excerpt")) < SPECIFIC and any(specific(x.get("excerpt")) >= SPECIFIC for x in rows):
            continue
        seen |= _pairs(_plain(best.get("excerpt")))
        text = best["excerpt"]
        chosen.append({**{key: best.get(key) for key in ("title", "rating", "visit")},
                       "excerpt": text if len(text) <= EXCERPT else text[:EXCERPT] + "…",
                       **({"source": best["source"]} if best.get("source") else {})})
    return chosen
