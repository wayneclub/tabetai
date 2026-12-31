"""Infer affinity from shared category traits and real, same-scope supply."""
from collections import Counter
from dataclasses import dataclass
from typing import Callable
import unicodedata

from tabetai.domain.cuisines import CUISINES, DRINK_PLACES, FOREIGN, JAPANESE, LABELLED_AS, WIDER, cuisine_id
from tabetai.domain.food_policy import whole_word
from tabetai.domain.market_food import listing_matcher, matches_label
from tabetai.domain.signals.preferences import preference
from tabetai.domain.ranking import _genre_tokens, _meal_service, _token_category, printed_labels

# These are provider-searchable category IDs, never origin/destination pairs.
SEARCHABLE = {"sushi", "steak", "ramen", "udon", "soba", "hoto", "tofu",
              "shabu", "sukiyaki", "seafood", "yakiniku", "yakitori", "tempura", "italian", "cafe", "tonkatsu"}


def titled_after(dish, market, fold=str.casefold):
    """Tell places named after a dish such as 牛肉湯 or bak kut teh, which platforms file under any label.

    None for a cuisine, whose labels say more than names do, and for a wish such as 約會."""
    if not dish or len(dish) < 2 or dish in CUISINES or preference(dish):
        return None
    word = fold(dish)
    return listing_matcher(dish, market) or (lambda row: whole_word(word, fold(row["name"])))


@dataclass(frozen=True)
class FoodIntent:
    requested: str
    features: dict
    aliases: dict
    sources: dict
    fold: Callable = str.casefold  # one form for each character, so 懷石 is 懐石
    titled: Callable | None = None  # whether a place is named after a dish that no cuisine label can say

    def category(self, token):
        # The asked cuisine's own names come before the food catalog, which files 海鮮蓋飯 under a wider dish.
        # 火鍋 is the hot pot that a guest in Hong Kong asked for, though alone it reads as the Japanese kind.
        if matches_label(self.requested, token) or cuisine_id(token) == self.requested or {token, cuisine_id(token)} & LABELLED_AS.get(self.requested, frozenset()):
            return self.requested
        known = self.aliases.get(" ".join(unicodedata.normalize("NFKC", token).casefold().split()))
        if known:
            return known
        if self.requested in self.aliases.values():
            return None
        # The food catalog has no entry for some offered cuisines, such as izakaya and gyutan.
        return self.requested if _token_category(token) == self.requested else None

    def affinity(self, key):
        left = self.features.get(self.requested, frozenset())
        right = self.features.get(key, frozenset())
        shared = left & right
        # A shared specific ingredient is more informative than "meat" or "snack".
        def weight(tags):
            return sum(3 if tag in {"beef", "chicken", "pork"} else 1 for tag in tags)
        return weight(shared) / max(1, weight(left | right)), sorted(shared)

    def matches(self, row):
        if self.requested == "any":
            return True
        return (bool(row.get("dish_listed") or row.get("word_listed")) or any(self.category(token) == self.requested for token in _genre_tokens(row))
                or self.named(row))

    def named(self, row):
        """The name says the cuisine and the label is only a wide one: 京懐石 吉泉 is filed under 日本料理.

        An izakaya's name often lists everything it sells, so it proves nothing."""
        if self.titled:
            return bool(self.titled({"name": row.get("name") or ""}))
        tokens = _genre_tokens(row)
        if not tokens or cuisine_id(tokens[0]) not in {"washoku", "seafood", "creative", WIDER.get(self.requested)}:
            return False
        name = self.fold(row.get("name") or "")
        words = [self.requested, *(word for word in CUISINES.get(self.requested, ()) if not word.isascii())]
        return any(whole_word(self.fold(word), name) for word in words)

    def on_the_side(self, row):
        """A burger shop labelled 漢堡, 啤酒酒吧 is not first of all a bar. The first label is the main one."""
        tokens = _genre_tokens(row)
        return bool(self.requested in DRINK_PLACES and tokens and self.category(tokens[0]) != self.requested
                    and not (row.get("dish_listed") or row.get("word_listed") or self.named(row)))

    def nearness(self, row):
        """0 for the asked cuisine, 1 for a near one, 2 for one that a platform's search gave, 3 for anything else. `word_listed`: a platform's own
        search or category page settled the kind, whatever wide label it prints.

        Near is the wider kind it belongs to, or a restaurant that is also the asked bar or cafe."""
        if self.matches(row):
            return int(self.on_the_side(row))
        wider, tokens = WIDER.get(self.requested), _genre_tokens(row)
        main = cuisine_id(tokens[0]) if tokens else None
        if self.requested in JAPANESE:
            # A search for sushi also finds a Thai restaurant that sells some.
            if main in FOREIGN:
                return 3
            if main == "washoku":
                return 1
        # The platform lists it under the asked dish. That says little of an izakaya, which serves everything.
        serves = row.get("genre_listed") and main != "izakaya"
        return 1 if wider and main == wider else 2 if serves else 3

    def probe(self, prefer_local=False):
        choices = []
        for key in sorted(SEARCHABLE.intersection(self.features) - {self.requested}):
            similarity, shared = self.affinity(key)
            cooking = bool(set(shared) & {"grill", "hotpot"})
            local = prefer_local and key in self.sources
            choices.append((similarity + 0.2 * cooking + 1.25 * local, key))
        score, key = max(choices, default=(0, None))
        return key if score >= 0.45 else None


def meal_compatible(row, meal, info=None):
    return not meal or _meal_service(row, info) != ("only_dinner" if meal == "lunch" else "only_lunch")


def local_candidates(intent, rows, primary, eligible, meal, *, host=False):
    """Disallow name-only matches, uncorroborated popularity and duplicate venues."""
    seen = {row.get("id") or row["url"] for row in primary}
    candidates, counts = [], Counter()
    for row in rows:
        key = row.get("id") or row["url"]
        if key in seen or not eligible(row) or not meal_compatible(row, meal):
            continue
        tokens = [(intent.category(t), shown) for t, shown in zip(_genre_tokens(row), printed_labels(row))]
        if any(k == intent.requested for k, _ in tokens):
            continue
        recognized = [(k, label) for k, label in tokens if k]
        if recognized:
            seen.add(key)
            counts.update({k for k, _ in recognized})
            candidates.append((row, recognized))
    result = []
    for row, recognized in candidates:
        options = []
        for dish, label in recognized:
            similarity, shared = intent.affinity(dish)
            source = intent.sources.get(dish)
            requested_tags = intent.features.get(intent.requested, frozenset())
            if not requested_tags or ("snack" in requested_tags) != ("snack" in intent.features[dish]):
                continue
            if not host and not source and (similarity < 0.25 or not set(shared) - {"meat", "snack", "rice"}):
                continue
            # Observed support only breaks close ties. It cannot create a food link.
            score = similarity + (0.65 if source else 0) + 0.02 * min(counts[dish], 5)
            options.append((score, dish, label, shared, source))
        if not options:
            continue
        score, dish, label, shared, source = max(options)
        result.append({**row, "regional_dish": dish, "category_evidence": label,
                       "food_evidence": {"shared_traits": shared, "source": source,
                                         "observed_venues": counts[dish], "fit": round(score, 3)}})
    return sorted(result, key=lambda r: (r["food_evidence"]["fit"], r.get("rating") or 0,
                                         r.get("reviews") or 0), reverse=True)


def compose(primary, alternatives, limit, accepted):
    """Keep qualified originals and up to two credible local examples before switching."""
    strong = [r for r in primary if accepted(r)]
    if len(strong) >= limit:
        return primary
    other = sorted((r for r in primary if not accepted(r) and (r.get("rating") or 0) >= 3.2
                    and (r.get("reviews") or 0) >= 20),
                   key=lambda r: (r["rating"], r["reviews"]), reverse=True)
    # Let one well-rated small venue survive the review-count prior.
    standout = next((row for row in other if row["rating"] >= 3.7 and row["reviews"] >= 50), None)
    if standout:
        strong.append(standout)
        other.remove(standout)
    needed = max(0, min(2, limit) - len(strong), limit - len(strong) - len(alternatives))
    keep = strong + other[:needed]
    return keep + alternatives[:max(0, limit - len(keep))]
