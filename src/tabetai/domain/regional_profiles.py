"""Typical recipe examples. Never use these to attest to a restaurant's ingredients."""
from copy import deepcopy
from dataclasses import dataclass, field
from functools import lru_cache
import json
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "knowledge/regional-profiles.json"


@lru_cache(maxsize=1)
def _profiles():
    return json.loads(_PATH.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class MarketProfileView:
    """Pin one origin's example recipes and the explicitly legacy other origins."""

    market: str
    profiles: dict
    legacy: dict | None = field(default=None, repr=False)

    def entry(self, key):
        if key in self.profiles:
            return self.profiles[key], "market_pack"
        other = (self.legacy if self.legacy is not None else _profiles()).get(key)
        if other and isinstance(other.get("market"), str) and other["market"] != self.market:
            return other, "bundled_cross_market"
        # An absent profile for the selected origin remains absent.
        return None, None


def _entry(key, view):
    return view.entry(key) if view is not None else (_profiles().get(key), None)


def profile(key, *, view=None):
    row, provenance = _entry(key, view)
    if not row:
        return {}
    return {"recipe": {**deepcopy(row), "language": "zh-TW", "scope": "typical_example",
                       "dietary_status": "unverified", "confirm_with_venue": True,
                       **({"profile_source": provenance} if provenance else {})}}


def restriction_eligible(key, *, view=None):
    """New source examples never substitute for exclusion coverage."""
    row, _ = _entry(key, view)
    return bool(row) and row.get("check_scope") != "example_only"


def concerns(key, *, view=None):
    """Expand possible ingredients for exclusion only, never for positive preference matches."""
    row, _ = _entry(key, view)
    checks = set((row or {}).get("check", ()))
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


# One food of a kind that the profiles know. The whole kind is left out: a guess about an oyster in a stew helps nobody.
_KINDS = {word: kind for kind, words in {
    "shellfish": "生蠔 生蚝 牡蠣 牡蛎 蚵仔 蚵 蛤蜊 蛤 干貝 扇貝 帆立 鮑魚 花枝 魷魚 鱿鱼 章魚 章鱼 烏賊 墨魚 小卷 軟絲 いか イカ たこ タコ ホタテ "
                 "あさり squid octopus clam clams oyster oysters scallop scallops mussel mussels abalone mollusc molluscs 굴 오징어 문어 낙지",
    "crustacean": "龍蝦 龙虾 ロブスター lobster 랍스터 小龍蝦 crayfish krill 蝦醬",
    "fish": "鮭魚 鮪魚 鯖魚 鱈魚 鰻魚 鰻 うなぎ salmon tuna mackerel cod eel 魚露",
    "milk": "起司 芝士 乳酪 奶酪 奶油 鮮奶油 優格 乳糖 チーズ バター cheese butter cream lactose 치즈",
    "nuts": "杏仁 核桃 腰果 開心果 榛果 夏威夷豆 くるみ アーモンド almond walnut cashew pistachio hazelnut",
    "alliums": "大蒜 蒜 蒜頭 洋蔥 洋葱 蔥 葱 青蔥 韭菜 にんにく ニンニク ねぎ 玉ねぎ garlic onion onions 마늘 양파 파",
    "alcohol": "酒 酒精 アルコール 알코올", "caffeine": "咖啡因 カフェイン 카페인", "honey": "蜂蜜 はちみつ 꿀",
    "mustard": "芥末 芥子 からし", "egg": "蛋白 蛋黃", "wheat": "麵 麵包", "peanut": "花生醬",
}.items() for word in words.split()}
_CHECKS = {"beef", "pork", "chicken", "poultry", "lamb", "fish", "shellfish", "shrimp", "crab", "crustacean", "seafood", "wheat",
           "gluten", "barley", "rye", "buckwheat", "milk", "egg", "soy", "sesame", "peanut", "nuts", "alliums", "alcohol", "raw",
           "honey", "mustard", "caffeine", "sugar", "meat"}


def kind_of(food):
    """The kind in the profiles that covers this food, or None when no profile tells."""
    word = str(food).strip().casefold()
    return word if word in _CHECKS else _KINDS.get(word)


def names(key, food, *, view=None):
    """Whether the recipe itself names the food. Its absence says nothing."""
    row, _ = _entry(key, view)
    return any(str(food) in part for part in (row or {}).get("ingredients", ()))


def recipe_topic(key, topic, *, view=None):
    """Match explicit culinary fields only. Do not use precaution labels as ingredients."""
    field, _, term = topic.partition(":")
    field = {"食材": "ingredients", "製法": "method", "風味": "flavor"}.get(field, field)
    if field not in ("ingredients", "method", "flavor") or not term.strip():
        return False
    row, _ = _entry(key, view)
    value = (row or {}).get(field, "")
    return any(term.strip() in part for part in (value if isinstance(value, list) else [value]))
