"""Photos for a place that only the map lists: uploads of the restaurant, then a cover."""
import unittest
from unittest.mock import Mock

from tabetai.application.integration.combined import completed, with_map_photos
from tabetai.application.integration.google_facts import GoogleFacts
from tabetai.domain.google_place import match_place
from tabetai.domain.venue import similar_name
from tabetai.domain.values import restaurant_photos
from tabetai.providers import registry
from tabetai.providers.clients import google_places


class CardPhotosTest(unittest.TestCase):
    def test_a_partner_cover_comes_last(self):
        cover = {"proven": True, "provider": "yelp", "photo_url": "https://cover.example/1"}
        own = {"proven": True, "provider": "opentable", "photo_urls": ["https://own.example/1"]}
        self.assertEqual(restaurant_photos(completed({}, [cover])), ["https://cover.example/1"])
        for pages in ([cover, own], [own, cover]):
            self.assertEqual(restaurant_photos(completed({}, pages)), ["https://own.example/1"])

    def test_the_covers_of_several_platforms_stand_together(self):
        pages = [{"proven": True, "provider": name, "photo_url": url} for name, url in (
            ("yelp", "https://s3.example/bphoto/one/l.jpg"), ("tripadvisor", "https://t.example/34/8e/caption.jpg?w=300"))]
        shown = restaurant_photos(completed({}, pages), "https://s3.example/bphoto/one/90s.jpg")
        self.assertEqual(shown, ["https://s3.example/bphoto/one/90s.jpg", pages[1]["photo_url"]])
        self.assertEqual(restaurant_photos({"hero_photo_urls": [f"https://s3.example/bphoto/{n}/l.jpg" for n in "ab"]}),
                         ["https://s3.example/bphoto/a/l.jpg", "https://s3.example/bphoto/b/l.jpg"])

    def test_the_map_tells_the_restaurants_uploads_from_guests(self):
        def photo(name, tool):
            item = [None] * 22
            item[6], item[21] = [f"https://lh3.googleusercontent.com/{name}=w203-h152-k-no"], [None] * 7
            item[21][6] = [None] * 5 + [[None, None, tool]]
            return item
        record = [None] * 73
        record[72] = [[photo("review", "photos:gmm_ios_review_post"), photo("street", "launch")]]
        record[51] = [[photo("old", "photos:gmm_android"), photo("added", "photos:gmm_ios_photo_post"),
                       photo("own", "bizbuilder:gmb_ios"), photo("own", "bizbuilder:gmb_ios")]]
        at = "https://lh3.googleusercontent.com/{}=w1200".format
        self.assertEqual(google_places._photo_facts(record),
                         {"photos": [at("own")], "photo_url": at("own"), "covers": [at("added"), at("old")]})
        record[51] = [[photo("other", "photos:local_universal_mobile_review_post")]]
        self.assertEqual(google_places._photo_facts(record), {})
        door = google_places._STREET + "panoid=x&w=211&h=120&yaw=1"
        record[37] = [[[None] * 6 + [[door]]]]
        self.assertEqual(google_places._photo_facts(record), {"street_url": door.replace("w=211&h=120", "w=640&h=360")})

    def test_a_card_of_any_platform_falls_back_to_the_map(self):
        found = {"photos": ["https://own.example/1=w1200"], "covers": [f"https://cover.example/{n}=w1200" for n in range(2, 9)]}
        row = {"name": "Grill"}
        self.assertEqual(restaurant_photos(with_map_photos({}, row, found)),
                         ["https://own.example/1=w640-rj", *(f"https://cover.example/{n}=w640-rj" for n in range(2, 6))])
        self.assertEqual(restaurant_photos(with_map_photos({}, row, {"covers": found["covers"][:1]})), ["https://cover.example/2=w640-rj"])
        page = with_map_photos({}, row, {"covers": found["covers"][:1]})
        self.assertEqual(restaurant_photos(with_map_photos(page, row, {"photos": found["photos"]})),
                         ["https://own.example/1=w640-rj", "https://cover.example/2=w640-rj"])
        self.assertEqual(restaurant_photos(with_map_photos(page, row, {"street_url": "https://door.example/1"})), ["https://cover.example/2=w640-rj"])
        kept = {"hero_photo_urls": ["https://shop.example/1"]}
        filled = restaurant_photos(with_map_photos(kept, row, found))
        self.assertEqual((filled[:2], len(filled)), (["https://shop.example/1", "https://own.example/1=w640-rj"], 5))
        full = {"hero_photo_urls": [f"https://shop.example/{n}" for n in range(5)]}
        self.assertIs(with_map_photos(full, row, found), full)
        listed = {"photo_url": "https://list.example/1"}
        for info, line in ((listed, row), ({}, {"photo_url": "https://list.example/1"})):
            self.assertEqual(restaurant_photos(with_map_photos(info, line, found))[:2], ["https://list.example/1", "https://own.example/1=w640-rj"])
        self.assertIs(with_map_photos(listed, row, {"street_url": "https://door.example/1"}), listed)

    def test_the_album_is_opened_only_for_a_place_with_few_photos_and_the_door_comes_last(self):
        place = {"feature": "0x1:0x2", "lat": 1, "lng": 1, "name": "Grill"}
        for stars, album, asked, shown in (
                ({"covers": [f"https://c.example/{n}" for n in range(5)]}, {}, 0, [f"https://c.example/{n}" for n in range(5)]),
                ({"covers": ["https://c.example/1"]}, {"photos": ["https://own.example/9"]}, 1, ["https://own.example/9", "https://c.example/1"]),
                ({"street_url": "https://door.example/1"}, {"covers": ["https://c.example/2"]}, 1, ["https://c.example/2"]),
                ({"street_url": "https://door.example/1"}, {}, 1, ["https://door.example/1"])):
            read = Mock(return_value=album)
            facts = GoogleFacts(lambda *_: [], lambda *_: [], stars=lambda _: stars, album=read)
            self.addCleanup(facts.stop)
            facts._places["u"] = facts._submit(facts._find, "u", {}, place)
            info = with_map_photos({}, {}, facts.photos("u", 2))
            self.assertEqual((read.call_count, restaurant_photos(info)), (asked, shown))

    def test_a_guests_photo_in_the_list_does_not_hide_the_cover(self):
        guest = "https://postfiles.pstatic.net/blog.jpg"
        self.assertEqual(restaurant_photos({"photo_url": "https://cover.example/1"}, guest), ["https://cover.example/1"])

    def test_one_shop_may_write_its_name_with_the_characters_of_another_country(self):
        shop = {"name": "夏慕尼 新香榭鉄板燒 台中文心店", "address": "台中市西屯區文心路三段506號", "telephone": "04 2315 2268"}
        there = {"name": "夏慕尼新香榭鐵板燒 台中文心店", "address": "407臺中市西屯區何源里文心路三段506號",
                 "telephone": "04 2315 2268", "lat": 24.17, "lng": 120.66}
        self.assertEqual(match_place(shop, [there])[0], "found")
        self.assertEqual(match_place(shop, [{**there, "name": "夏慕尼新香榭鐵板燒 台中公益店", "telephone": None}])[0], "not_found")

    def test_a_branch_may_name_its_city_or_not(self):
        shop = {"name": "燒瓶子。大肆の鍋 北屯店", "address": "臺中市北屯區東山路一段320號", "telephone": "0424365522"}
        there = {"name": "燒瓶子。大肆の鍋 台中北屯店", "address": "406臺中市北屯區東山路一段320號",
                 "telephone": "04 2436 5522", "lat": 24.18, "lng": 120.7}
        self.assertEqual(match_place(shop, [there])[0], "found")
        for one, other in (("一蘭 新宿店", "一蘭 西新宿店"), ("鼎泰豐 台中車站店", "鼎泰豐 高雄車站店"),
                           ("鼎泰豐 台中店", "鼎泰豐 台中北屯店")):
            self.assertFalse(similar_name(one, other), one)

    def test_one_phone_at_one_spot_is_one_shop_even_when_a_platform_lends_the_number(self):
        def place(name, phone, lat=37.5559, **more):
            return {"name": name, "telephone": phone, "lat": lat, "lng": 126.9253, "geo": {"lat": lat, "lng": 126.9253}, **more}
        for here, there, found in (
                (place("Igane八爪魚弘大總店", "0507-1341-3801"), place("이가네쭈꾸미 홍대본점", "02-336-3801"), "found"),
                (place("교도리 홍대본점", "02-336-5540"), place("홍대 교도리", "02-336-5540"), "found"),
                (place("Peter Pane - Wien", "01 595353020"), place("PETER PANE Burgergrill & Bar", "01 595353020"), "found"),
                (place("Igane八爪魚弘大總店", "0507-1341-3801"), place("이가네쭈꾸미 홍대본점", "02-336-3802"), "unsure"),
                (place("Igane八爪魚弘大總店", "0507-1341-3801"), place("이가네쭈꾸미 홍대본점", "02-336-3801", 37.5659), "not_found")):
            self.assertEqual(match_place(here, [there])[0], found, there)

    def test_a_map_cover_comes_after_every_other_source(self):
        info = {"map_covers": ["https://map.example/1"]}
        page = {"proven": True, "provider": "yelp", "photo_url": "https://cover.example/9"}
        self.assertEqual(restaurant_photos(completed(info, [])), ["https://map.example/1"])
        self.assertEqual(restaurant_photos(completed(info, [page])), ["https://cover.example/9", "https://map.example/1"])
        own = {"map_photo_urls": ["https://map.example/2"]}
        self.assertEqual(restaurant_photos(completed(own, [])), ["https://map.example/2"])
        self.assertEqual(restaurant_photos(completed(own, [page])), ["https://cover.example/9", "https://map.example/2"])

    def test_one_picture_in_two_sizes_is_shown_once(self):
        for one, other in (("https://s.example/resize/660x370c/01fed728cae9824323e2590f8a44663f.jpg?token=a", "https://s.example/320x320_square_01fed728cae9824323e2590f8a44663f.jpg"),
                           ("https://i.example/a:b-c.jpg?w=640", "https://i.example/a:b-c.jpg")):
            self.assertEqual(restaurant_photos({"hero_photo_url": one}, other), [one])

    def test_opentable_completes_cards_wherever_it_takes_bookings(self):
        self.assertIn("opentable", registry.partners("GB"))
        self.assertNotIn("opentable", registry.partners("KR"))


if __name__ == "__main__":
    unittest.main()
