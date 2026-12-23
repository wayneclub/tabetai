"""Fictional published corpus and catalog for food-understanding tests."""
from copy import deepcopy
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.storage.food_import import write_corpus
from tabetai.storage.food_index import FoodIndex

NOW = "2026-12-22T12:00:00Z"
LANGS = ("ja", "en", "zh-TW", "zh-CN", "ko")


def entity(key, ja, en, **names):
    labels = {"ja": ja, "en": en, "zh-TW": names.get("tw"), "zh-CN": names.get("cn"), "ko": names.get("ko")}
    return {"schema_version": 1, "id": key, "kind": key.split(":")[0], "labels": labels,
            "aliases": {lang: [] for lang in LANGS}, "source_ids": ["source:demo"], "review_status": "reviewed",
            "classification_candidates": [], "legacy": None}


def claim(number, subject, predicate, value, **changes):
    row = {"schema_version": 1, "id": f"claim:demo:{number}", "subject": subject, "predicate": predicate,
           "value": {"kind": "entity_ref", "entity_id": value} if isinstance(value, str) else value,
           "source_ids": ["source:demo"], "evidence": [{"source_id": "source:demo", "locator": f"/{number}"}],
           "verified_at": "2026-12-01T00:00:00Z",
           "scope": {"region_ids": [], "months": [], "year": None, "conditions": []}, "exceptions": [],
           "freshness": {"layer": "static", "expires_at": None, "next_review_at": "2027-12-01T00:00:00Z"},
           "confidence": "supported", "assertion": "typical", "basis": "source_statement",
           "evidence_group": "source:demo", "review_status": "reviewed", "reviewed_at": "2026-12-01T00:00:00Z",
           "reviewer": "reviewer:synthetic", "supersedes": [], "legacy": None}
    return {**row, **changes}


def senses(**dims):
    return {"kind": "sensory", "dimensions": dims, "aroma_ids": [], "texture_ids": [], "temperature": "unknown"}


def records():
    return deepcopy({
        "entity": [
            entity("dish_family:kushi", "架空串", "Demo skewers", tw="虛構串", cn="虚构串", ko="가상꼬치"),
            entity("dish_family:nabe", "架空鍋", "Demo hotpot", tw="虛構鍋", cn="虚构锅", ko="가상전골"),
            entity("dish_family:men", "架空麺", "Demo noodles", tw="虛構麵", cn="虚构面", ko="가상면"),
            entity("dish_variant:men-clear", "架空清麺", "Demo clear noodles"),
            entity("cut:lean", "架空赤身", "Demo lean cut"), entity("cut:fatty", "架空霜降", "Demo fatty cut"),
            entity("technique:charcoal", "架空炭火", "Demo charcoal"), entity("sauce:sweet", "架空甘だれ", "Demo sweet sauce"),
            entity("ingredient:sesame", "胡麻", "Sesame"), entity("place:demo", "架空町", "Demo town"),
            entity("context_concept:winter", "冬", "Winter"), entity("context_concept:solo", "一人", "Solo")],
        "claim": [
            claim(1, "dish_family:kushi", "associated_with_place", "place:demo"),
            claim(2, "dish_family:kushi", "uses_technique", "technique:charcoal"),
            claim(3, "cut:lean", "has_sensory_profile", senses(fat_coating=[0, 1])),
            claim(4, "cut:fatty", "has_sensory_profile", senses(fat_coating=[3, 4])),
            claim(5, "dish_family:nabe", "has_sensory_profile", senses(fat_coating=[3, 4], body=[3, 4])),
            claim(6, "dish_family:nabe", "uses_ingredient", "sauce:sweet"),
            claim(7, "dish_family:men", "has_sensory_profile", senses(fat_coating=[0, 1], body=[3, 4])),
            claim(8, "dish_variant:men-clear", "variant_of", "dish_family:men"),
            claim(9, "dish_family:nabe", "contextual_affinity", "context_concept:winter"),
            claim(10, "dish_family:men", "contextual_affinity", "context_concept:solo"),
            claim(11, "dish_family:nabe", "contrasts_with", "dish_family:men"),
            claim(12, "dish_family:men", "may_use_ingredient", "ingredient:sesame"),
            claim(13, "dish_family:men", "associated_with_place", "place:demo")],
        "source": [{"schema_version": 1, "id": "source:demo", "kind": "publication", "publisher": "Fictional",
                    "title": "Fictional reference", "url": "https://example.invalid/food", "language": "ja",
                    "retrieved_at": NOW, "published_at": None, "content_hash": None,
                    "rights": {"status": "redistribution_approved", "terms_url": None, "checked_at": NOW,
                               "attribution": "Synthetic"}, "evidence_group": "source:demo"}]})


def corpus(directory, rows=None, status="published"):
    out = Path(directory) / "corpus"
    write_corpus(out, rows or records(), release="demo-v1", changelog=["Fictional"], status=status)
    return out


def index(directory, rows=None, status="published", allow_draft=False, as_of=NOW):
    return FoodIndex.open(corpus(directory, rows, status), as_of=as_of, allow_draft=allow_draft)


def context(**changes):
    return {"schema_version": 1, "id": "context:demo", "intent": "recommend", "language": "zh-TW",
            "destination_id": None, "meal_at": None, "timezone": "Asia/Tokyo", "meal_period": "unknown",
            "party_size": None, "budget": None, "max_travel_minutes": None, "max_wait_minutes": None,
            "preferences": [], "restriction_ids": [], "rejected_entity_ids": [], "recent_meal_ids": [], **changes}


def wish(target, direction="avoid", number=1, **changes):
    return {"schema_version": 1, "id": f"preference:{number}", "member_id": "member:user", "target": target,
            "direction": direction, "strength": "strong", "hard": False, "scope": "meal", "source": "explicit",
            "evidence_turn": "turn:1", "created_at": "2026-12-22T11:00:00Z", "expires_at": "2027-01-30T00:00:00Z",
            "superseded_by": None, **changes}


def direction(entity_id="dish_family:kushi", number=1, terms=("架空串",), **changes):
    return {"schema_version": 1, "id": f"direction:{number}", "entity_ids": [entity_id], "claim_ids": [],
            "intent_paths": [], "unknowns": [], "search_terms_ja": list(terms), **changes}


def venue(number, name=None, **changes):
    return {"id": f"1300000{number}", "url": f"https://tabelog.com/tw/tokyo/A1301/A130101/1300000{number}/",
            "name": name or f"架空店{number}", "rating": 3.6, "reviews": 200, "area_genre": "架空町 100m / 架空料理",
            "budget_lunch_low": None, "budget_dinner": None, "available_times": [], **changes}


class Catalog:
    """Counts every provider call; details map venue id -> info or exception."""

    def __init__(self, rows, details=None, slots=None, fail=None):
        self.rows, self.details, self.slots, self.fail = rows, details or {}, slots or {}, fail
        self.searches, self.enriched, self.probed = [], [], []

    def search(self, query):
        self.searches.append(query)
        if self.fail:
            raise self.fail
        rows = self.rows(query) if callable(self.rows) else self.rows
        return [dict(r) for r in rows]

    def enrich(self, row, locale, **_):
        self.enriched.append(row["id"])
        found = self.details.get(row["id"], {})
        if isinstance(found, Exception):
            raise found
        return found

    def availability_slots(self, row, day, people, locale):
        self.probed.append((row["id"], day, people))
        return self.slots.get(row["id"], [])


def course(name, price=5000, **changes):
    return {"courses": [{"name": name, "price_jpy": price, "meal": None, "summary": None, "rule": None}], **changes}
