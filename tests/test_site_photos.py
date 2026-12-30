"""Photos for a place that only the map lists: other platforms, its own site, then a cover."""
import unittest
from unittest.mock import patch

from tabetai.application.integration.combined import OtherSources, completed, with_map_photos
from tabetai.domain.google_place import match_place
from tabetai.domain.values import restaurant_photos
from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.adapters import site_photos
from tabetai.providers.clients import google_places
from tabetai.providers.transport import images

SITE = "https://grill.example/menu/"
PAGE = """<meta property="og:image" content="/files/Logo.jpg"><meta content='../room.jpg#x' property='og:image'>
<script type="application/ld+json">{"@type": "Restaurant", "image": ["https:\\/\\/cdn.example\\/dish.webp"]}</script>
<img src="/a.jpg" srcset="/a-300.jpg 300w, /a-1800.jpg 1800w, /a-768.jpg 768w"><img class="site-logo" srcset="/b.jpg 900w">
<img src="/small.jpg">"""
PHOTO = b"\xff\xd8\xff" + b"0" * 20_000


class SitePhotosTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(images._kept.clear)

    def test_the_site_says_which_pictures_are_its_photos(self):
        self.assertEqual(site_photos.photo_links(PAGE, SITE),
                         ["https://grill.example/room.jpg", "https://cdn.example/dish.webp", "https://grill.example/a-768.jpg"])

    def test_only_files_that_are_photos_are_kept_and_not_read_twice(self):
        files = {"https://grill.example/room.jpg": PHOTO, "https://cdn.example/dish.webp": b"<html>" + b"0" * 20_000,
                 "https://grill.example/a-768.jpg": PHOTO[:900]}
        with (patch.object(site_photos.plain, "fetch", return_value=PAGE),
              patch.object(site_photos.plain, "read", side_effect=lambda url, **_: files[url])):
            found = site_photos.SitePhotos().counterpart({"name": "Grill", "official_url": SITE}, "AT")
        self.assertEqual(found, {"photo_urls": ["https://grill.example/room.jpg"]})
        self.assertEqual(images.fetch_image("https://grill.example/room.jpg"), PHOTO)

    def test_no_request_without_a_site_of_its_own_or_with_photos_already(self):
        with patch.object(site_photos.plain, "fetch", side_effect=AssertionError("no request")):
            for place in ({}, {"official_url": "https://www.facebook.com/grill"}, {"official_url": "https://www.opentable.com/r/grill"},
                          {"official_url": SITE, "own_photos": True}):
                self.assertIsNone(site_photos.SitePhotos().counterpart(place, "AT"))

    def test_a_private_address_is_never_read(self):
        for link in ("http://127.0.0.1/a.jpg", "http://10.0.0.8/a.jpg", "file:///etc/hosts"):
            self.assertIsNone(site_photos._file(link))

    def test_a_partner_cover_comes_last(self):
        cover = {"proven": True, "provider": "yelp", "photo_url": "https://cover.example/1"}
        own = {"proven": True, "provider": "official_site", "photo_urls": ["https://own.example/1"]}
        self.assertEqual(restaurant_photos(completed({}, [cover])), ["https://cover.example/1"])
        for pages in ([cover, own], [own, cover]):
            self.assertEqual(restaurant_photos(completed({}, pages)), ["https://own.example/1"])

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
        self.assertEqual(google_places._place_photos(record), ([at("own")], at("added")))
        record[51] = [[photo("other", "photos:local_universal_mobile_review_post")]]
        self.assertEqual(google_places._place_photos(record), ([], None))

    def test_a_card_of_any_platform_falls_back_to_the_map(self):
        found = {"photos": ["https://own.example/1=w1200"], "cover_url": "https://cover.example/1=w1200"}
        row = {"name": "Grill"}
        self.assertEqual(restaurant_photos(with_map_photos({}, row, found)), ["https://own.example/1=w640-rj"])
        self.assertEqual(restaurant_photos(with_map_photos({}, row, {**found, "photos": []})), ["https://cover.example/1=w640-rj"])
        kept = {"hero_photo_urls": ["https://shop.example/1"]}
        self.assertIs(with_map_photos(kept, row, found), kept)
        listed = {"photo_url": "https://list.example/1"}
        self.assertEqual(restaurant_photos(with_map_photos(listed, row, found)), ["https://own.example/1=w640-rj"])
        self.assertIs(with_map_photos(listed, row, {**found, "photos": []}), listed)

    def test_a_guests_photo_in_the_list_does_not_hide_the_cover(self):
        guest = "https://postfiles.pstatic.net/blog.jpg"
        self.assertEqual(restaurant_photos({"photo_url": "https://cover.example/1"}, guest), ["https://cover.example/1"])

    def test_one_shop_may_write_its_name_with_the_characters_of_another_country(self):
        shop = {"name": "夏慕尼 新香榭鉄板燒 台中文心店", "address": "台中市西屯區文心路三段506號", "telephone": "04 2315 2268"}
        there = {"name": "夏慕尼新香榭鐵板燒 台中文心店", "address": "407臺中市西屯區何源里文心路三段506號",
                 "telephone": "04 2315 2268", "lat": 24.17, "lng": 120.66}
        self.assertEqual(match_place(shop, [there])[0], "found")
        self.assertEqual(match_place(shop, [{**there, "name": "夏慕尼新香榭鐵板燒 台中公益店", "telephone": None}])[0], "not_found")

    def test_a_map_cover_comes_after_every_other_source(self):
        info = {"map_cover_url": "https://map.example/1"}
        page = {"proven": True, "provider": "yelp", "photo_url": "https://cover.example/1"}
        self.assertEqual(restaurant_photos(completed(info, [])), ["https://map.example/1"])
        self.assertEqual(restaurant_photos(completed(info, [page])), ["https://cover.example/1"])

    def test_a_site_is_never_listed_as_a_booking_page(self):
        class Site:
            official_lookup = True

            def counterpart(self, *_):
                return {"photo_urls": ["https://own.example/1"]}
        others = OtherSources({}, SearchQuery(area="Vienna", market="AT"), partners={"official_site": Site()})
        row = {"name": "Grill", "url": "https://maps.example/1", "provider": "google_maps", "official_url": SITE}
        self.assertEqual(others.matches(row, row, "en")[0]["photo_urls"], ["https://own.example/1"])
        self.assertEqual(others.also_on(row, row, "en"), [])

    def test_every_country_beside_japan_and_korea_has_a_source_of_own_photos(self):
        for market in ("AT", "MO", "MY", "GB", "SG", "TH", "HK", "US", "TW"):
            self.assertIn("official_site", registry.partners(market), market)
        self.assertIn("opentable", registry.partners("GB"))
        self.assertNotIn("official_site", registry.partners("KR"))


if __name__ == "__main__":
    unittest.main()
