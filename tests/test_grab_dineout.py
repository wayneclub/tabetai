"""Offline unit tests for the Grab Dine Out pure HTTP client and adapter (SG, MY, TH, ID, PH, VN)."""

from pathlib import Path
from unittest import TestCase

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.adapters.grab_dineout import GrabDineOutCatalog, booking_link, restaurant_id
from tabetai.providers.clients import grab_dineout as client

FIXTURES = Path(__file__).parent / "fixtures" / "grab_dineout"


class GrabDineOutClientTest(TestCase):
    def test_all_six_markets_supported_with_areas_and_cuisines(self):
        self.assertEqual(client.MARKETS, ("SG", "MY", "TH", "ID", "PH", "VN"))
        for market in client.MARKETS:
            self.assertTrue(client.MARKET_AREAS[market], market)
            self.assertTrue(client.MARKET_CUISINES[market], market)
            self.assertIsNotNone(client.default_area_slug(market), market)
        self.assertEqual(client.resolve_area_slug("SG", "烏節路"), "orchard")
        self.assertEqual(client.resolve_area_slug("MY", "武吉免登"), "bukit-bintang")
        self.assertEqual(client.resolve_area_slug("TH", "Thonglor"), "ekkamai-thonglor")
        self.assertEqual(client.resolve_area_slug("ID", "Senopati"), "senopati")
        self.assertEqual(client.resolve_area_slug("PH", "Bonifacio Global City"), "bgc")
        self.assertEqual(client.resolve_area_slug("VN", "第一郡"), "district-1")
        self.assertEqual(client.resolve_cuisine_slug("SG", "拉麵"), "japanese-restaurants")
        self.assertEqual(client.resolve_cuisine_slug("TH", "buffet"), "buffet-restaurants")
        self.assertEqual(client.resolve_cuisine_slug("PH", "Filipino"), "filipino-restaurants")

    def test_supports_area_prevents_silent_wrong_city_fallback(self):
        for market, ok_area, bad_area in (
            ("SG", "Singapore", None),
            ("MY", "Kuala Lumpur", "Penang"),
            ("TH", "Bangkok", "Chiang Mai"),
            ("ID", "Jakarta", "Bali"),
            ("PH", "Metro Manila", "Cebu"),
            ("VN", "Ho Chi Minh City", "Hanoi"),
        ):
            self.assertTrue(client.supports_area(market, ok_area), f"{market}: {ok_area}")
            if bad_area:
                self.assertFalse(client.supports_area(market, bad_area), f"{market}: {bad_area}")
        self.assertTrue(client.supports_area("TH", "Thonglor"))
        self.assertFalse(client.supports_area("JP", "Tokyo"))

    def test_restaurant_id_and_url_validation_across_country_prefixes(self):
        sg_url = "https://dineout.grab.com/sg/en/restaurants/sample-sushi-orchard-singapore--4-SAMPLESUSHI01"
        my_url = "https://dineout.grab.com/my/en/restaurants/sample-cafe-kl--1-SAMPLEKL0001"
        th_url = "https://dineout.grab.com/th/en/restaurants/sample-thai-bkk--3-SAMPLETH0001"
        id_url = "https://dineout.grab.com/id/en/restaurants/sample-bali--6-SAMPLEID0001"
        ph_url = "https://dineout.grab.com/ph/en/restaurants/sample-manila--2-SAMPLEPH0001"
        vn_url = "https://dineout.grab.com/vn/en/restaurants/sample-hcm--5-SAMPLEVN0001"
        self.assertEqual(restaurant_id(sg_url), "4-SAMPLESUSHI01")
        self.assertEqual(restaurant_id(my_url), "1-SAMPLEKL0001")
        self.assertEqual(restaurant_id(th_url), "3-SAMPLETH0001")
        self.assertEqual(restaurant_id(id_url), "6-SAMPLEID0001")
        self.assertEqual(restaurant_id(ph_url), "2-SAMPLEPH0001")
        self.assertEqual(restaurant_id(vn_url), "5-SAMPLEVN0001")
        self.assertIsNone(restaurant_id("https://user:pass@dineout.grab.com/sg/en/restaurants/x--4-SAMPLESUSHI01"))
        self.assertIsNone(restaurant_id("https://evil.example/sg/en/restaurants/x--4-SAMPLESUSHI01"))
        self.assertEqual(booking_link(sg_url), sg_url)

    def test_photo_url_unwraps_proxy_and_validates_host(self):
        direct = "https://huawei-food-cms.grab.com/compressed_webp/merchants/4-SAMPLESUSHI01/dineinhero/hero.webp"
        self.assertEqual(client.photo_url(direct), direct)
        proxied = "/api/image-proxy?url=https%3A%2F%2Fhuawei-food-cms.grab.com%2Fcompressed_webp%2Fsample.webp&w=384"
        self.assertEqual(client.photo_url(proxied), "https://huawei-food-cms.grab.com/compressed_webp/sample.webp")
        self.assertIsNone(client.photo_url("https://evil.example/photo.jpg"))

    def test_list_url_uses_public_page_paths(self):
        url = client.list_url("MY", area_slug="bukit-bintang", page=2, lang="en")
        self.assertEqual(url, "https://dineout.grab.com/my/en/areas/bukit-bintang?page=2")
        self.assertNotIn("/api/", url)
        self.assertNotIn("/_next/data/", url)
        self.assertNotIn("/search", url)

    def test_registry_resolves_grab_dineout_url_and_markets(self):
        provider = registry.resolve(url="https://dineout.grab.com/vn/en/restaurants/sample-hcm--5-SAMPLEVN0001")
        self.assertEqual(provider.name, "grab_dineout")
        self.assertEqual(provider.profile.markets, ("SG", "MY", "TH", "ID", "PH", "VN"))


class GrabDineOutAdapterTest(TestCase):
    def _opener(self):
        list_bytes = (FIXTURES / "list_sg.html").read_bytes()
        detail_bytes = (FIXTURES / "detail_sg.html").read_bytes()
        calls = []

        def open_url(request, timeout=15):
            url = request.full_url
            calls.append(url)
            if "/restaurants/" in url:
                return detail_bytes
            return list_bytes

        return open_url, calls

    def test_combined_page_contract_across_markets(self):
        from unittest.mock import patch
        for market in client.MARKETS:
            with self.subTest(market=market):
                rows = [{"name": f"Shop {i}", "id": f"4-SAMPLESHOP0{i}",
                         "_url": f"https://dineout.grab.com/{market.lower()}/en/restaurants/shop--4-SAMPLESHOP0{i}",
                         "priceTag": "$$$$"} for i in range(3)]
                with patch.object(client, "fetch_list", return_value=rows):
                    items, last = GrabDineOutCatalog().listing_page(
                        SearchQuery(area="", market=market, budget_max=2))
                self.assertEqual(last, 1)
                self.assertEqual([r["market"] for r in items], [market] * 3)

    def test_search_sort_and_filter_by_rating_price_and_keyword(self):
        opener, calls = self._opener()
        catalog = GrabDineOutCatalog(opener=opener)

        by_rating = catalog.search(SearchQuery(area="Orchard", market="SG", genre="Japanese", sort="rating", limit=5))
        self.assertEqual([r["id"] for r in by_rating], ["4-SAMPLESUSHI01", "4-SAMPLEIZAKA03", "4-SAMPLERAMEN02"])
        self.assertTrue(calls[0].endswith("/sg/en/cuisines/japanese-restaurants"))

        filtered = catalog.search(SearchQuery(area="Orchard", market="SG", genre="Japanese", min_rating=4.5, limit=5))
        self.assertEqual([r["id"] for r in filtered], ["4-SAMPLESUSHI01", "4-SAMPLEIZAKA03"])

        by_reviews = catalog.search(SearchQuery(area="Orchard", market="SG", genre="Japanese", sort="reviews", limit=5))
        self.assertEqual([r["id"] for r in by_reviews], ["4-SAMPLERAMEN02", "4-SAMPLESUSHI01", "4-SAMPLEIZAKA03"])

        by_deals = catalog.search(SearchQuery(area="Orchard", market="SG", genre="Japanese", sort="discount", limit=5))
        self.assertEqual(by_deals[0]["id"], "4-SAMPLESUSHI01")

    def test_detail_menu_gallery_and_enrich(self):
        opener, _ = self._opener()
        catalog = GrabDineOutCatalog(opener=opener)
        url = "https://dineout.grab.com/sg/en/restaurants/sample-sushi-orchard-singapore--4-SAMPLESUSHI01"

        info = catalog.detail(url)
        self.assertEqual(info["provider"], "grab_dineout")
        self.assertEqual(info["name"], "Sample Sushi - Orchard")
        self.assertEqual(info["rating"], 4.8)
        self.assertEqual(info["reviews"], 120)
        self.assertEqual(info["telephone"], "+6560001234")
        self.assertEqual(info["address"], "10 Orchard Road, Singapore 238801")
        self.assertEqual(info["geo"], {"lat": 1.3048, "lng": 103.8318})
        self.assertIn("Mon 11:30-14:30 18:00-22:00", info["opening_hours"])
        self.assertIn("Tue Closed", info["opening_hours"])
        self.assertEqual(info["menu_status"], "partial")
        self.assertEqual(info["menu"], [])
        self.assertEqual(len(info["menu_links"]), 2)
        self.assertEqual(info["menu_scope"], "menu_link")
        self.assertEqual(len(info["menu_files"]), 2)
        self.assertEqual(info["menu_url"], info["menu_files"][0])
        self.assertEqual(info["hours"], info["opening_hours"])
        self.assertEqual(info["booking_url"], url)
        self.assertEqual(len(info["photos"]), 3)
        self.assertEqual(info["reviews_recent"][0]["author"], "GuestOne")
        self.assertTrue(info["accepts_reservations"])
        self.assertEqual(info["chope_merchant_id"], "samplesushisg")

        menu_res = catalog.menu(info)
        self.assertEqual(menu_res["menu_status"], "partial")
        self.assertEqual(menu_res["menu_url"], info["menu_files"][0])
        self.assertEqual(len(menu_res["menu_files"]), 2)
        self.assertEqual(menu_res["menu"], [])
        self.assertEqual(menu_res["menu_scope"], "menu_link")
        self.assertEqual(catalog.menus({"url": url}, info=info)["menu_url"], info["menu_files"][0])

        gallery_res = catalog.gallery({"url": url})
        self.assertEqual(len(gallery_res["photos"]), 3)

        enriched = catalog.enrich({"id": "4-SAMPLESUSHI01", "url": url}, include_gallery=False)
        self.assertEqual(enriched["name"], "Sample Sushi - Orchard")
        self.assertEqual(enriched["menu_status"], "partial")
        self.assertNotIn("photos", enriched)

        enriched_legacy = catalog.enrich({"id": "4-SAMPLESUSHI01", "url": url}, want_gallery=False)
        self.assertNotIn("photos", enriched_legacy)

        def failing_opener(request, timeout=15):
            raise OSError("temporary network issue")

        fallback = GrabDineOutCatalog(opener=failing_opener).enrich({"id": "4-SAMPLESUSHI01", "url": url, "name": "Keep Me"})
        self.assertEqual(fallback["name"], "Keep Me")

    def test_unsupported_market_returns_empty(self):
        opener, calls = self._opener()
        catalog = GrabDineOutCatalog(opener=opener)
        self.assertEqual(catalog.search(SearchQuery(area="Tokyo", market="JP", keyword="sushi")), [])
        self.assertEqual(catalog.search(SearchQuery(area="Chiang Mai", market="TH", keyword="thai")), [])
        self.assertEqual(catalog.listing_page(SearchQuery(area="Bali", market="ID")), ([], 0))
        self.assertEqual(calls, [])

    def test_dish_keyword_filters_within_cuisine_list(self):
        opener, calls = self._opener()
        catalog = GrabDineOutCatalog(opener=opener)

        ramen = catalog.search(SearchQuery(area="Orchard", market="SG", keyword="ramen", limit=5))
        self.assertTrue(calls[0].endswith("/sg/en/cuisines/japanese-restaurants"))
        self.assertEqual([r["id"] for r in ramen], ["4-SAMPLERAMEN02"])

        page_rows, last = catalog.listing_page(SearchQuery(area="Orchard", market="SG", keyword="ramen", limit=5))
        self.assertEqual(last, 1)
        self.assertEqual([r["id"] for r in page_rows], ["4-SAMPLERAMEN02"])

        listed = catalog.listing(SearchQuery(area="Orchard", market="SG", keyword="ramen", limit=5))
        self.assertEqual([r["id"] for r in listed], ["4-SAMPLERAMEN02"])
        self.assertEqual(listed[0]["market"], "SG")
        self.assertEqual(listed[0]["cuisine"], "Japanese")

    def test_detail_follows_same_host_next_redirect_and_keeps_deals_summary(self):
        redirect_html = (
            '<html><script>self.__next_f.push([1,"22:E{\\"digest\\":\\"NEXT_REDIRECT;replace;'
            '/sg/en/restaurants/sample-sushi-orchard--4-SAMPLESUSHI01;308;\\"}"])</script></html>'
        ).encode("utf-8")
        detail_html = (FIXTURES / "detail_sg.html").read_bytes().replace(
            b'\\"chope_merchant_id\\":\\"samplesushisg\\"',
            b'\\"chope_merchant_id\\":\\"samplesushisg\\",\\"deals_summary_title\\":\\"Bill discounts - Up to 15% off\\"',
        )
        calls = []

        def open_url(request, timeout=15):
            calls.append(request.full_url)
            if request.full_url.endswith("sample-sushi-orchard-singapore--4-SAMPLESUSHI01"):
                return redirect_html
            return detail_html

        catalog = GrabDineOutCatalog(opener=open_url)
        info = catalog.detail("https://dineout.grab.com/sg/en/restaurants/sample-sushi-orchard-singapore--4-SAMPLESUSHI01")
        self.assertEqual(len(calls), 2)
        self.assertEqual(info["url"], "https://dineout.grab.com/sg/en/restaurants/sample-sushi-orchard--4-SAMPLESUSHI01")
        self.assertEqual(info["name"], "Sample Sushi - Orchard")
        self.assertEqual(info["deal_badge"], "Bill discounts - Up to 15% off")
        self.assertEqual(info["menu_status"], "partial")

    def test_next_redirect_rejects_non_restaurant_or_external_paths(self):
        self.assertIsNone(client.extract_next_redirect("NEXT_REDIRECT;replace;https://evil.example/sg/en/restaurants/x--4-AAA;308;"))
        self.assertIsNone(client.extract_next_redirect("NEXT_REDIRECT;replace;/api/secret;308;"))

    def test_multilingual_locale_resolution_and_url_rewriting(self):
        self.assertEqual(client.resolve_lang("SG", "ms-SG"), "ms")
        self.assertEqual(client.resolve_lang("MY", "bm"), "ms")
        self.assertEqual(client.resolve_lang("TH", "th-TH"), "th")
        self.assertEqual(client.resolve_lang("ID", "id-ID"), "id")
        self.assertEqual(client.resolve_lang("ID", "in"), "id")
        self.assertEqual(client.resolve_lang("VN", "vi-VN"), "vi")
        self.assertEqual(client.resolve_lang("VN", "vn"), "vi")
        self.assertEqual(client.resolve_lang("PH", "th"), "en")
        self.assertEqual(client.resolve_lang("SG", "tw"), "en")

        base = "https://dineout.grab.com/th/en/restaurants/sample-thai--3-SAMPLETH0001"
        self.assertEqual(
            booking_link(base, locale="th"),
            "https://dineout.grab.com/th/th/restaurants/sample-thai--3-SAMPLETH0001",
        )
        self.assertEqual(
            booking_link(base, locale="tw"),
            "https://dineout.grab.com/th/en/restaurants/sample-thai--3-SAMPLETH0001",
        )

        # Unsupported locale preserves the original URL language instead of rewriting to an invalid path.
        sg_ms = "https://dineout.grab.com/sg/ms/restaurants/sample-sushi--4-SAMPLESUSHI01"
        self.assertEqual(booking_link(sg_ms), sg_ms)

        self.assertEqual(client.resolve_cuisine_slug("TH", "บุฟเฟ่ต์"), "buffet-restaurants")
        self.assertEqual(client.resolve_cuisine_slug("VN", "lẩu"), "hotpot-restaurants")
        self.assertEqual(client.resolve_cuisine_slug("ID", "makanan laut"), "seafood-restaurants")
        self.assertEqual(client.resolve_cuisine_slug("MY", "kafe"), "cafes-brunch-restaurants")
        self.assertEqual(client.resolve_cuisine_slug("SG", "ラーメン"), "japanese-restaurants")
        self.assertEqual(client.resolve_cuisine_slug("TH", "삼겹살"), "korean-bbq-restaurants")
        self.assertEqual(client.resolve_area_slug("TH", "สุขุมวิท"), "sukhumvit")
        self.assertEqual(client.resolve_area_slug("TH", "ทองหล่อ"), "ekkamai-thonglor")
        self.assertEqual(client.resolve_area_slug("VN", "quận 1"), "district-1")
        self.assertEqual(client.resolve_area_slug("VN", "thảo điền"), "thao-dien")
        self.assertTrue(client.supports_area("TH", "กรุงเทพ"))
        self.assertTrue(client.supports_area("VN", "Hồ Chí Minh"))

    def test_detail_sends_locale_url_and_accept_language_header(self):
        seen = []
        detail_bytes = (FIXTURES / "detail_sg.html").read_bytes()

        def open_url(request, timeout=15):
            seen.append((request.full_url, request.get_header("Accept-language")))
            return detail_bytes

        catalog = GrabDineOutCatalog(opener=open_url)
        catalog.detail("https://dineout.grab.com/sg/en/restaurants/sample-sushi-orchard--4-SAMPLESUSHI01", locale="ms")
        self.assertEqual(seen[0][0], "https://dineout.grab.com/sg/ms/restaurants/sample-sushi-orchard--4-SAMPLESUSHI01")
        self.assertTrue((seen[0][1] or "").startswith("ms-MY"))
