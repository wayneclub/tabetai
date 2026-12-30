"""What a guest reads on a card: names, sentences and numbers without leftovers."""
import argparse
import json
import unittest

from tabetai.application.recommendation.publication import _shown
from tabetai.commands import arguments
from tabetai.presentation.muse.recommendation import _strip_no_online
from tabetai.domain import favorites
from tabetai.domain.ranking import printed_labels
from tabetai.presentation.muse.favorites import render_favorites
from tabetai.providers.adapters import opentable, resy, tripadvisor
from tabetai.providers.clients import openrice


class NameTest(unittest.TestCase):
    def shown(self, lang, info):
        args = argparse.Namespace(lang=lang, out_dir="/x", budget=None, time=None)
        item = ({"name": "御好燒 架空屋", "url": "u"}, info, None, None, 50.0, [], 0, 0, {}, [])
        return _shown(args, None, {"御好燒 架空屋": "一段話"}, 1, item, (info, "ok", []))

    def test_a_japanese_guest_reads_the_original_name(self):
        card = self.shown("ja", {"venue_alias": "お好み焼き 架空屋"})
        self.assertEqual((card.row["name"], card.review), ("お好み焼き 架空屋", "一段話"))

    def test_other_guests_keep_the_name_with_the_original_beside_it(self):
        self.assertEqual(self.shown("zh-TW", {"venue_alias": "お好み焼き 架空屋"}).row["name"], "御好燒 架空屋")
        self.assertEqual(self.shown("ja", {}).row["name"], "御好燒 架空屋")

    def test_a_place_glued_onto_a_name_is_dropped(self):
        self.assertEqual(tripadvisor._display_name("紐約州Sample Pizzeria", "Sample Pizzeria"), "Sample Pizzeria")
        self.assertEqual(tripadvisor._display_name("架空樓", "Sample House"), "架空樓")


class TextTest(unittest.TestCase):
    def test_a_sentence_ends_in_its_own_language(self):
        self.assertEqual(_strip_no_online("Few seats. Queues on weekends"), "Few seats. Queues on weekends.")
        self.assertEqual(_strip_no_online("座位不多"), "座位不多。")

    def test_menu_text_has_no_markup(self):
        section, flat = tripadvisor._menu_items(
            {"title": "A", "description": "One<br />two", "items": [{"title": "Pie", "description": "Hot &amp; big"}]},
            book=None, currency="USD", path=[])
        self.assertEqual((section["description"], flat[0]["desc"]), ("One two", "Hot & big"))

    def test_a_street_is_written_once(self):
        self.assertEqual(resy._format_address({"address_1": "1 Sample Ave", "address_2": "1 Sample Avenue", "locality": "NY"}),
                         "1 Sample Ave, NY")
        self.assertEqual(resy._format_address({"address_1": "1 Sample Ave", "address_2": "Floor 2"}), "1 Sample Ave, Floor 2")


class LimitTest(unittest.TestCase):
    def test_a_page_for_people_is_a_limit_and_not_broken_data(self):
        with self.assertRaises(OSError) as caught:
            openrice.api_get("/api/v2/search", opener=lambda *_: b"<html><head></head></html>")
        self.assertEqual(caught.exception.code, 429)
        self.assertEqual(openrice.api_get("/x", opener=lambda *_: json.dumps({"a": 1}).encode()), {"a": 1})


class FavoriteLanguageTest(unittest.TestCase):
    ABROAD = {"name": "Sample", "url": "u", "provider": "opentable", "market": "US", "rating": None, "source_rating": 4.8,
              "price_text": "$31-50", "station": "Sample District"}

    def test_a_place_abroad_keeps_its_rating_and_price(self):
        self.assertEqual(favorites.rating(self.ABROAD), {"rating": 4.8, "rating_from": "opentable"})
        self.assertEqual(favorites.rating({"provider": "tabelog", "rating": 3.5}), {"rating": 3.5})
        self.assertEqual(favorites.rating({"provider": "opentable"}), {"rating": None})
        page = render_favorites(argparse.Namespace(lang="en"), [self.ABROAD], {"opentable": "OpenTable"})
        self.assertIn("OpenTable ★ 4.8", page)
        self.assertIn("US$31–50", page)
        self.assertNotIn("Sample District Station", page)

    def test_a_district_with_a_slash_is_not_a_cuisine(self):
        row = {"area": "North Sample / USX", "cuisine": "Italian"}
        self.assertEqual(printed_labels({"area_genre": opentable._area_genre(row, argparse.Namespace(area="SF"))}), ["Italian"])

    def test_every_favorite_command_takes_the_chat_language(self):
        parser = argparse.ArgumentParser()
        arguments._favorite_options(parser.add_subparsers(), "favorite")
        for words in (["list"], ["share"], ["profile"], ["maps"], ["remove", "--index", "1"], ["compare"]):
            self.assertEqual(parser.parse_args(["favorite", *words, "--lang", "en"]).lang, "en")


if __name__ == "__main__":
    unittest.main()
