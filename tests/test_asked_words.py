"""The words guests use for food, wishes and places, and the name they read on the card."""
from unittest import TestCase

from tabetai.application.itinerary import plan
from tabetai.application.search.dish import require_cuisine, settle
from tabetai.domain.cuisines import CUISINES, _ASKED
from tabetai.domain.labels import guest_name
from tabetai.domain.signals.preferences import preference


class AskedFoodTest(TestCase):
    def test_everyday_words_name_a_cuisine(self):
        for word, cuisine in (("烤肉", "yakiniku"), ("고깃집", "yakiniku"), ("BBQ", "yakiniku"), ("回転寿司", "conveyor_sushi"),
                              ("ラーメン屋", "ramen"), ("壽司店", "sushi"), ("한식", "korean"), ("早午餐", "cafe"), ("居酒屋", "izakaya")):
            self.assertEqual(settle(word)[0], cuisine, word)

    def test_every_word_names_a_cuisine_that_exists(self):
        self.assertEqual({cuisine for cuisine in _ASKED.values()} - set(CUISINES), set())

    def test_a_wish_given_as_a_cuisine_says_which_option_to_use(self):
        for word, option in (("素食", "--prefer vegetarian"), ("吃到飽", "--ayce only"), ("夜景餐廳", "--prefer view"), ("halal", "--prefer halal")):
            with self.assertRaises(ValueError) as caught:
                require_cuisine(*settle(word))
            self.assertIn(option, caught.exception.payload["next_step"], word)

    def test_wishes_are_read_in_every_language(self):
        for word, key in (("個室", "private_room"), ("개인실", "private_room"), ("禁煙", "non_smoking"), ("子連れ", "child_friendly"), ("비건", "vegetarian")):
            self.assertEqual(preference(word), key, word)


class GuestNameTest(TestCase):
    def test_a_translated_name_gives_way_to_the_sign(self):
        self.assertEqual(guest_name("中華麵店 喜樂", "中華麺店 喜楽", "en"), "中華麺店 喜楽")
        self.assertEqual(guest_name("中華麵店 喜樂", "中華麺店 喜楽", "zh-TW"), "中華麵店 喜樂")

    def test_latin_letters_stay_for_those_who_cannot_read_japanese(self):
        self.assertEqual(guest_name("Hayashi", "はやし", "en"), "Hayashi")
        self.assertEqual(guest_name("Hayashi", "はやし", "ja"), "はやし")
        self.assertEqual(guest_name("寿司 喜左衛門", "Sushi Kizaemon", "ko"), "Sushi Kizaemon")
        self.assertEqual(guest_name("寿司 喜左衛門", "Sushi Kizaemon", "ja"), "寿司 喜左衛門")


class TripAbroadTest(TestCase):
    def test_a_trip_outside_japan_is_refused_with_the_next_step(self):
        draft = {"title": "首爾", "dates": {"start": "2999-01-16", "end": "2999-01-16"}, "party": 2, "city": "首爾", "days": []}
        with self.assertRaises(ValueError) as caught:
            plan(draft, None)
        self.assertIn("recommend", caught.exception.payload["next_step"])
