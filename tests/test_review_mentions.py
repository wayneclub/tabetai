"""Sentences from reviews answer a wish that no field holds. Fictional reviews."""
import unittest

from tabetai.domain.signals import _pref_matches, _review_pills
from tabetai.providers.adapters.tabelog import review_sentences


def review(text):
    return f'<div class="rvw-item__rvw-comment rvw-item__rvw-comment--custom">\n <p>\n {text}\n </p></div>'


class ReviewSentencesTest(unittest.TestCase):
    PAGE = review("位於淺草。<br />不受觀光客影響，能輕鬆進入。天婦羅很好吃。") + review("湯頭濃郁。") + review("常客很多！")

    def test_whole_sentences_are_kept_so_a_denial_can_be_read(self):
        self.assertEqual(review_sentences(self.PAGE, ["觀光客", "常客"]),
                         {"read": 3, "said": ["不受觀光客影響，能輕鬆進入。", "常客很多！"]})

    def test_nothing_said_still_tells_how_much_was_read(self):
        self.assertEqual(review_sentences(self.PAGE, ["樓梯"]), {"read": 3, "said": []})
        self.assertEqual(len(review_sentences("".join(review(f"第{i}位常客。") for i in range(9)), ["常客"])["said"]), 5)


class StatedPreferenceTest(unittest.TestCase):
    def matched(self, key, **info):
        return bool(_pref_matches(info, None, [key]))

    def test_a_field_of_the_page_decides_before_a_review(self):
        review = [{"excerpt": "包廂很寬敞，而且禁菸。"}]
        self.assertTrue(self.matched("private_room", private_room="可 可容納4人"))
        self.assertFalse(self.matched("private_room", private_room="不可", reviews_recent=review))
        self.assertTrue(self.matched("private_room", reviews_recent=review))
        self.assertTrue(self.matched("non_smoking", non_smoking="禁止吸煙"))
        self.assertFalse(self.matched("non_smoking", non_smoking="可以吸煙", reviews_recent=review))

    def test_facilities_and_family_fields_count(self):
        self.assertTrue(self.matched("quiet", facilities="時尚的環境, 平靜的環境"))
        self.assertTrue(self.matched("counter", facilities="有吧檯座位"))
        self.assertTrue(self.matched("child_friendly", children="歡迎兒童(歡迎嬰兒)"))
        self.assertTrue(self.matched("celebration", services="可提供慶祝・驚喜的服務"))
        self.assertFalse(self.matched("child_friendly", children="只有兒童才能享受與成人相同的套餐。"))


class TouristLabelTest(unittest.TestCase):
    def test_the_label_needs_many_and_not_a_denial(self):
        def labelled(text):
            return "Many tourists" in _review_pills({"reviews_recent": [{"excerpt": text}]})

        for text in ("店裡有不少觀光客。", "幾乎都是外國客人。", "外國遊客特別多。"):
            self.assertTrue(labelled(text), text)
        for text in ("不受觀光客影響。", "觀光客很少，很安靜。", "沒有很多觀光客。", "遇到一位外國客人。"):
            self.assertFalse(labelled(text), text)


if __name__ == "__main__":
    unittest.main()
