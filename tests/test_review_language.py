"""Cards show guests' reviews in the language of the chat."""
import unittest
from unittest.mock import patch

from tabetai.localization.i18n import readable, reviews_to_show
from tabetai.providers.adapters import tabelog

CHINESE = "這家餐廳的服務非常親切，壽司也很好吃。"
JAPANESE = "とても美味しくて、また行きたいと思いました。"
ENGLISH = "The sushi was wonderful and the staff were kind."
KOREAN = "초밥이 정말 맛있고 직원분들도 친절했습니다."


class ReviewLanguageTest(unittest.TestCase):
    def test_each_language_reads_its_own_reviews(self):
        own = {"zh-TW": CHINESE, "zh-CN": CHINESE, "ja": JAPANESE, "en": ENGLISH, "ko": KOREAN}
        for lang, text in own.items():
            for other in {CHINESE, JAPANESE, ENGLISH, KOREAN}:
                self.assertEqual(readable(other, lang), other == text, (lang, other))
        self.assertTrue(readable("在中洲川端的「鮨 さかい」享用了午餐，非常滿意", "zh-TW"))  # a quoted Japanese name

    def test_reviews_nobody_can_read_give_way(self):
        both = [{"excerpt": CHINESE}, {"text": ENGLISH}]
        self.assertEqual(reviews_to_show(both, "en"), both[1:])
        self.assertEqual(reviews_to_show([{"excerpt": JAPANESE}], "en"), [{"excerpt": JAPANESE}])  # better than none
        self.assertEqual(reviews_to_show([{"excerpt": CHINESE}], "ja"), [])  # a translation of a Japanese original
        self.assertEqual(reviews_to_show([{"excerpt": ENGLISH}], "ja"), [{"excerpt": ENGLISH}])

    def test_tabelog_is_asked_for_english_and_korean(self):
        asked = []
        with patch.object(tabelog, "fetch", side_effect=lambda url, locale: asked.append((url, locale)) or ""):
            for lang in ("en", "ko", "ja", "zh-TW"):
                tabelog.TabelogCatalog.reviews_in({"url": "https://tabelog.com/tw/tokyo/A1301/A130101/13000000/"}, lang)
        self.assertEqual(asked, [(f"https://tabelog.com/{x}/tokyo/A1301/A130101/13000000/dtlrvwlst/", x) for x in ("en", "kr")])


if __name__ == "__main__":
    unittest.main()
