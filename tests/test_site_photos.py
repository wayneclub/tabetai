"""Photos for a place that only the map lists: other platforms, its own site, then a cover."""
import unittest
from unittest.mock import patch

from tabetai.application.integration.combined import OtherSources, completed
from tabetai.domain.values import restaurant_photos
from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.adapters import site_photos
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
