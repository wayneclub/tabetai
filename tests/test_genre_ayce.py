"""Strict cuisine classification + AYCE food/drink separation."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
try:
    from tabetai.domain.ranking import _genre_class
    from tabetai.domain.signals import _ayce_info, _ayce_offer, _ayce_pill, _is_ayce
except ModuleNotFoundError:  # local skill layout
    sys.path.insert(0, "/home/hatch/workspace/custom-skills/tabelog-booking/lib")
    from tabetai.domain.ranking import _genre_class
    from tabetai.domain.signals import _ayce_info, _ayce_offer, _ayce_pill, _is_ayce


def gc(name, genres, genre="yakiniku"):
    return _genre_class({"name": name, "area_genre": f"駅 100m / {genres}"}, genre)


def test_yakiniku_primary_kept_even_with_korean_secondary():
    assert gc("Aging Beef", "燒肉, 內臟類, 韓國料理")["strict_ok"]
    assert gc("Ushigoro", "燒肉, 牛排, 內臟類")["strict_ok"]


def test_sibling_cuisines_excluded_from_yakiniku():
    assert gc("鶏彩", "居酒屋 (酒館), 烤雞肉串, 燒肉")["sibling"] == "yakitori"
    assert gc("Gocchi Batta", "巴西烤肉, 燒肉, 西式自助餐")["sibling"] == "churrasco"
    assert gc("牛舌之檸檬", "牛舌, 燒肉, 內臟類")["sibling"] == "gyutan"
    assert gc("TEJI TOKYO", "韓國料理, 燒肉")["sibling"] == "korean"
    for name, genres in [("鶏彩", "居酒屋, 烤雞肉串, 燒肉"),
                         ("Gocchi", "巴西烤肉, 燒肉"),
                         ("檸檬", "牛舌, 燒肉"), ("TEJI", "韓國料理, 燒肉")]:
        assert not gc(name, genres)["strict_ok"]


def test_ayce_food_drink_both_separate():
    assert _ayce_info("焼肉食べ放題コース") == {"food": True, "drink": False}
    assert _ayce_info("飲み放題付き") == {"food": False, "drink": True}
    assert _ayce_info("食べ飲み放題") == {"food": True, "drink": True}
    assert _ayce_info("食べ放題・飲み放題") == {"food": True, "drink": True}
    for text in ("삼겹살 무한리필", "猪大学校无限供应", "ร้านบุฟเฟ่ต์ทะเล", "平日5小時吃到飽火鍋"):
        assert _ayce_info(text)["food"], text
    for text in ("공기밥 무한리필", "白飯無限供應", "吃到飽的青菜", "自助吧的部分青菜吃到飽"):
        assert not _ayce_info(text)["food"], text  # a side dish only
    assert _ayce_info("放題コース") == {"food": False, "drink": False}  # ambiguous
    assert not _is_ayce("飲み放題")  # drink-only is not food AYCE
    assert _is_ayce("和牛燒肉吃到飽")


def test_ayce_pill_terms():
    assert _ayce_pill({"courses": [{"name": "食べ放題コース"}]}) == "All-you-can-eat"
    assert _ayce_pill({"courses": [{"name": "飲み放題"}]}) == "All-you-can-drink"
    assert _ayce_pill({"courses": [{"name": "食べ飲み放題"}]}) == "All-you-can-eat & drink"
    assert _ayce_pill({"courses": [{"name": "通常コース"}]}) is None
    offer = _ayce_offer({"courses": [{"name": "飲み放題"}]}, None, "燒肉店")
    assert offer["food"] is False and offer["drink"] is True


import unittest


class GenreAyceTest(unittest.TestCase):
    """unittest wrapper so discover actually runs these (no pytest needed)."""

    def test_all(self):
        for name, fn in sorted(globals().items()):
            if name.startswith("test_") and callable(fn):
                with self.subTest(name=name):
                    fn()


if __name__ == "__main__":
    unittest.main()
