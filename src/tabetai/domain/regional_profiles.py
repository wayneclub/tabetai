"""Typical recipe examples. Never use these to attest to a restaurant's ingredients."""
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "knowledge/regional-profiles.json"


@lru_cache(maxsize=1)
def _profiles():
    return json.loads(_PATH.read_text(encoding="utf-8"))


def profile(key):
    row = _profiles().get(key)
    if not row:
        return {}
    return {"recipe": {**deepcopy(row), "language": "zh-TW", "scope": "typical_example",
                       "dietary_status": "unverified", "confirm_with_venue": True}}


def concerns(key):
    """Expand possible ingredients for exclusion only, never for positive preference matches."""
    checks = set(_profiles().get(key, {}).get("check", ()))
    # "Seafood" says nothing about the kind, so every kind is possible.
    if "seafood" in checks:
        checks |= {"fish", "shellfish", "crustacean"}
    if "crustacean" in checks:
        checks |= {"shrimp", "crab"}
    if "poultry" in checks:
        checks.add("chicken")
    if checks & {"shrimp", "crab"}:
        checks.add("crustacean")
    if checks & {"shellfish", "crustacean", "fish"}:
        checks.add("seafood")
    if checks & {"pork", "beef", "chicken", "poultry", "lamb"}:
        checks.add("meat")
    if checks & {"wheat", "barley", "rye"}:
        checks.add("gluten")
    return checks

def recipe_topic(key, topic):
    """Match explicit culinary fields only. Do not use precaution labels as ingredients."""
    field, _, term = topic.partition(":")
    field = {"食材": "ingredients", "製法": "method", "風味": "flavor"}.get(field, field)
    if field not in ("ingredients", "method", "flavor") or not term.strip():
        return False
    value = _profiles().get(key, {}).get(field, "")
    return any(term.strip() in part for part in (value if isinstance(value, list) else [value]))
