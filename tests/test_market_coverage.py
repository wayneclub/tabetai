"""Every country a platform declares is routed, or its absence has a recorded reason."""
from argparse import Namespace
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.search.availability import vacancy
from tabetai.providers import markets, registry
from tabetai.providers.adapters.chope import ChopeCatalog
from tabetai.providers.adapters.resy import ResyCatalog
from tabetai.providers.adapters.thefork import TheForkCatalog
from tabetai.providers.adapters.tripadvisor import TripadvisorCatalog
from tabetai.providers.adapters.yelp import YelpCatalog
from tabetai.providers.clients import eatigo, thefork
from tabetai.providers.markets import route, select_provider
from tabetai.providers.profiles import PROFILES
from tabetai.providers.transport.cooldown import Cooldown
from tabetai.ports.catalog import SearchQuery

# Declared for explicit use only. Remove a line when its market joins a route.
NOT_ROUTED = {
    ("inline", "JP"): "Japan's route has no Google place id for an exact match",
    ("chope", "CN"): "listing rows carry no rating or address to rank or match by",
    ("opentable", "KR"): "Seoul returned a distant namesake only",
}


class DeclaredMarketsTest(TestCase):
    def test_every_declared_market_is_routed_or_explained(self):
        tasks = ("discover", "name", "compare", "partners", "seats")
        for profile in PROFILES:
            for market in profile.markets or ():
                routed = any(profile.name in route(market, task).direct for task in tasks)
                with self.subTest(provider=profile.name, market=market):
                    self.assertNotEqual(routed, (profile.name, market) in NOT_ROUTED)

    def test_routes_only_name_platforms_that_cover_the_market(self):
        for market in markets._ROUTES:
            for task in ("discover", "name", "compare", "partners", "seats"):
                for name in route(market, task).direct:
                    self.assertTrue(markets.covers(name, market), (market, task, name))

    def test_measured_platforms_join_their_countries(self):
        for name, found in (("thefork", "FR ES IT GB DE NL BE CH PT AT SE PL"), ("yelp", "US CA GB AU FR IT ES DE NL"),
                            ("resy", "US CA"), ("eatigo", "SG HK TH MY PH")):
            for market in found.split():
                self.assertIn(name, route(market, "discover").direct, market)
        for market in ("SG", "HK", "TW"):
            self.assertIn("inline", route(market, "partners").direct)
            self.assertNotIn("yelp", route(market, "discover").direct)


class CityScopeTest(TestCase):
    def test_thefork_never_substitutes_another_city(self):
        self.assertEqual(thefork.resolve_city_point("Venice, Italy"), thefork.CITY_POINTS["venice"])
        for market, area in (("FR", "Paris"), ("FR", "Nice, France"), ("IT", "威尼斯"), ("PT", "Lisbon")):
            self.assertTrue(TheForkCatalog().supports_area(market, area), area)
        for market, area in (("FR", "Reims"), ("GB", "Rome"), ("GB", "Soho, London"), ("US", "Paris")):
            self.assertFalse(TheForkCatalog().supports_area(market, area), area)
            self.assertEqual(TheForkCatalog().listing(SearchQuery(area=area, market=market)), [])

    def test_resy_and_tripadvisor_cities(self):
        for market, area in (("CA", "Toronto"), ("CA", "Montréal"), ("CA", "溫哥華"), ("US", "Chicago"), ("US", "舊金山")):
            self.assertTrue(ResyCatalog.supports_area(market, area), area)
        self.assertFalse(ResyCatalog.supports_area("US", "Toronto"))
        for market, area in (("DE", "Berlin"), ("NL", "Amsterdam"), ("PT", "里斯本"), ("ES", "Madrid"), ("VN", "胡志明市"),
                             ("TW", "高雄"), ("TH", "Chiang Mai"), ("JP", "京都"), ("CA", "Vancouver"), ("AU", "Melbourne")):
            self.assertTrue(TripadvisorCatalog.supports_area(market, area), area)
        self.assertFalse(TripadvisorCatalog.supports_area("DE", "Vienna"))

    def test_eatigo_regions_beyond_the_first_three_countries(self):
        for market, area, region in (("MY", "Kuala Lumpur", 23), ("MY", "新山", 140), ("PH", "Manila", 24),
                                     ("PH", "宿霧", 25), ("PH", "Davao", 26)):
            self.assertEqual(eatigo.resolve_region(market, area), region)
        for market, area in (("MY", "Penang"), ("PH", "Baguio")):
            self.assertIsNone(eatigo.resolve_region(market, area))
            self.assertFalse(registry.resolve("eatigo").module.create_catalog().supports_area(market, area))

    def test_yelp_names_the_country_of_an_ambiguous_city(self):
        for market, area, asked in (("ES", "Valencia", "Valencia, Spain"), ("GB", "Birmingham, United Kingdom", "Birmingham, United Kingdom"),
                                    ("US", "New York", "New York")):
            with patch("tabetai.providers.clients.yelp.search_businesses", return_value=[]) as search, \
                    patch.object(YelpCatalog, "_suggest_search", return_value=[]):
                YelpCatalog().search(SearchQuery(area=area, market=market))
            self.assertEqual(search.call_args.args[1], asked)


class OtherCityTest(TestCase):
    """A platform without the asked city stays out. It never answers with the main city of the country."""

    def supports(self, name, market, area):
        return registry.resolve(name).module.create_catalog().supports_area(market, area)

    def test_thai_and_indonesian_cities_do_not_become_the_capital(self):
        for name in ("eatigo", "hungry_hub", "chope"):
            for area in ("Krabi", "甲米", "Koh Samui", "Chiang Rai", "Koh Phangan"):
                self.assertFalse(self.supports(name, "TH", area), (name, area))
            for area in ("Bangkok", "曼谷", "Sukhumvit", "Thonglor, Bangkok", "Sathorn", "素坤逸"):
                self.assertTrue(self.supports(name, "TH", area), (name, area))
        self.assertFalse(self.supports("chope", "TH", "Pattaya"))
        for area in ("Bandung", "Surabaya", "萬隆"):
            self.assertFalse(self.supports("chope", "ID", area), area)
        from tabetai.providers.clients import chope
        for area, city in (("Ubud", "bali"), ("水明漾", "bali"), ("Senopati", "jakarta"), ("Jakarta", "jakarta")):
            self.assertEqual(chope.resolve_city("ID", area), city)

    def test_inline_stays_out_of_cities_it_has_no_code_for(self):
        self.assertTrue(self.supports("inline", "TW", "台北"))
        for market, area in (("TW", "墾丁"), ("SG", "Singapore")):
            self.assertFalse(self.supports("inline", market, area))

    def test_tripadvisor_covers_the_cities_with_a_checked_id(self):
        for market, area in (("IT", "佛羅倫斯"), ("IT", "Venezia"), ("ES", "Sevilla"), ("DE", "München"), ("PT", "Porto"), ("FR", "Lyon"),
                             ("TH", "普吉島"), ("TH", "Krabi"), ("MY", "檳城"), ("PH", "宿霧"), ("VN", "峴港"), ("US", "Las Vegas"),
                             ("CA", "Montreal"), ("AU", "Perth"), ("TW", "台南"), ("KR", "濟州"), ("JP", "福岡")):
            self.assertTrue(TripadvisorCatalog.supports_area(market, area), area)

    def test_chope_keeps_a_bali_district_to_itself(self):
        from tabetai.providers.adapters import chope
        rows = [{"name": area, "address": area} for area in ("Ubud", "Seminyak")]
        with patch.object(chope.client, "search_restaurants", return_value={"items": rows}), \
                patch.object(chope, "_normalize_card", side_effect=lambda item, *_: {**item, "url": "https://www.chope.co/" + item["name"]}):
            def names(area):
                return [row["name"] for row in chope.ChopeCatalog().search(SearchQuery(area=area, market="ID"))]
            self.assertEqual(names("烏布"), ["Ubud"])
            self.assertEqual(names("Bali"), ["Ubud", "Seminyak"])

    def test_resy_and_manila_cover_the_measured_places(self):
        from tabetai.providers.adapters.resy import _CENTERS
        for area in ("Las Vegas", "西雅圖", "Boston, MA", "Dallas", "Honolulu"):
            self.assertIn(("US", area.casefold()), _CENTERS)
        for area in ("Makati", "BGC", "Bonifacio Global City, Taguig"):
            self.assertTrue(self.supports("eatigo", "PH", area), area)
        self.assertFalse(self.supports("eatigo", "PH", "Boracay"))

    def test_thefork_rows_carry_the_facts_that_match_a_place_across_platforms(self):
        from tabetai.providers.adapters.thefork import normalize_seo_row
        self.assertIn("geolocation", thefork.QUERY_SEO_LIST)
        row = normalize_seo_row({"legacyId": 1, "name": "Demo", "servesCuisine": "Tuscan",
                                 "geolocation": {"latitude": 43.7, "longitude": 11.2},
                                 "address": {"street": "Via Demo, 5r", "zipCode": "50122", "locality": "Firenze", "country": "Italy"}})
        self.assertEqual(row["geo"], {"lat": 43.7, "lng": 11.2})
        self.assertEqual(row["address"], "Via Demo, 5r, 50122, Firenze, Italy")


class WiderListTest(TestCase):
    def test_taitung_alone_is_the_city_in_taiwan(self):
        from tabetai.providers.markets import resolve_destination
        for area in ("台東", "台东", "台東市", "台東, 台灣"):
            found = resolve_destination(area)
            self.assertEqual((found["market"], found["timezone"]), ("TW", "Asia/Taipei"), area)
        self.assertEqual(resolve_destination("台東", "JP")["market"], "JP")
        for area in ("台東区", "東京都台東区", "上野", "渋谷区", "大阪市", "福岡市", "横浜市"):
            self.assertEqual(resolve_destination(area)["market"], "JP", area)
        for area in ("板橋市", "松山區", "台中市", "高雄市"):
            from tabetai.providers.geography.tabelog_areas import area_path
            self.assertIsNone(area_path(area), area)

    def test_thefork_reads_on_past_the_nearest_twenty(self):
        catalog = TheForkCatalog()
        asked = []

        def seo(*_, exclude_uuids=None, **__):
            asked.append(list(exclude_uuids or []))
            start = len(exclude_uuids or [])
            rows = [{"restaurant": {"id": f"u{i}", "legacyId": i + 1, "name": f"Demo {i}", "servesCuisine": "Italian"}}
                    for i in range(start, min(start + 20, 45))]
            return {"SeoCrossSellRestaurants": {"seoCrossSellRestaurants": {"list": rows}}}

        query = SearchQuery(area="Florence", market="IT")
        with patch.object(catalog._client, "fetch_seo_list", side_effect=seo):
            pages = [catalog.listing_page(query, page) for page in (1, 2, 3)]
        self.assertEqual([len(rows) for rows, _ in pages], [20, 20, 5])
        self.assertEqual([last for _, last in pages], [2, 3, 3])
        self.assertEqual(len({row["name"] for rows, _ in pages for row in rows}), 45)
        self.assertEqual(len(asked[-1]), 40)

    def test_thefork_covers_the_measured_cities(self):
        for market, area in (("BE", "Antwerp"), ("BE", "安特衛普"), ("PL", "Krakow"), ("ES", "Málaga"), ("DE", "漢堡"), ("SE", "Göteborg"),
                             ("GB", "Edinburgh, Scotland"), ("IT", "波隆那"), ("NL", "鹿特丹")):
            self.assertTrue(TheForkCatalog().supports_area(market, area), area)

    def test_kakao_asks_for_several_kinds_when_no_food_is_named(self):
        from tabetai.providers.adapters import kakao
        asked = []

        def rows(text, **_):
            asked.append(text)
            if "일식" in text:
                raise OSError("late")
            return [{"id": str(10000 + len(text)), "name": text, "rating": 4.5, "reviews": 10}, {"id": "99999", "name": "Same", "rating": 4.6, "reviews": 9}]

        with patch.object(kakao.client, "list_restaurants", side_effect=rows):
            found = kakao.KakaoCatalog().listing(SearchQuery(area="서울", market="KR"))
            self.assertGreater(len(asked), 3)
            self.assertEqual(sum(row["name"] == "Same" for row in found), 1)

    def test_opentable_names_the_country_when_it_looks_up_a_city_abroad(self):
        from tabetai.providers.adapters import opentable
        asked = []

        def locate(text, **_):
            asked.append(text)
            return [{"lat": 51.2, "lng": 4.4}] if text == "Antwerp, Belgium" else []
        self.assertEqual(opentable._area_center("Antwerp", "BE", locate), {"lat": 51.2, "lng": 4.4})

    def test_opentable_searches_a_city_abroad_by_its_english_name(self):
        from tabetai.providers.adapters import opentable
        asked = []
        with patch.object(opentable.google_places, "search", return_value=[{"lat": 32.78, "lng": -96.8, "name": "Dallas"}]), \
                patch.object(opentable.OpenTableCatalog, "_listing_payload", side_effect=lambda variables, site: asked.append(variables)):
            for area in ("達拉斯", "Dallas"):
                with self.assertRaises(OSError):
                    opentable.OpenTableCatalog().listing(SearchQuery(area=area, market="US"))
        self.assertEqual([variables["originalTerm"] for variables in asked], ["Dallas", "Dallas"])

    def test_tripadvisor_reads_a_city_written_with_its_state(self):
        for area in ("Dallas", "達拉斯", "Portland, OR", "New Orleans"):
            self.assertTrue(TripadvisorCatalog.supports_area("US", area), area)
        for area in ("台東", "Taitung", "嘉義", "宜蘭"):
            self.assertTrue(TripadvisorCatalog.supports_area("TW", area), area)


class TenPointRatingTest(TestCase):
    def test_a_score_out_of_ten_is_read_and_shown_as_one(self):
        from tabetai.domain.platforms import five_point, meets
        from tabetai.domain.signals import _quality_tags
        from tabetai.presentation.muse.ratings import Rating
        self.assertEqual(five_point("thefork", 9.4), 4.7)
        self.assertEqual(five_point("yelp", 4.5), 4.5)
        self.assertNotIn("excellent", _quality_tags({"provider": "thefork", "rating": 6.0}))
        self.assertIn("excellent", _quality_tags({"provider": "thefork", "rating": 9.0}))
        self.assertTrue(meets("thefork", 9.0, 4.5))
        self.assertFalse(meets("thefork", 8.0, 4.5))
        self.assertFalse(meets("thefork", 8.0, 9))
        self.assertEqual(Rating("TheFork", 9.4, 10, "thefork").text, "9.4/10")
        self.assertEqual(Rating("Yelp", 4.5, 10, "yelp").text, "4.50")

    def test_the_average_price_of_thefork_is_the_price_of_the_place(self):
        from tabetai.domain.spend import normalize_price
        from tabetai.providers.adapters.thefork import normalize_seo_row
        money = {"value": 5000, "currency": {"isoCurrency": "EUR", "decimalPosition": 2}}
        row = normalize_seo_row({"legacyId": 1, "name": "Demo", "avgPrice": money})
        spend = normalize_price({**row, "market": "FR"}, "FR", "dinner", "thefork")
        self.assertEqual((spend.kind, spend.low, spend.high, row["price_text"]), ("amount", 50, 50, "€50"))

    def test_a_ward_that_several_cities_have_is_asked_about(self):
        from tabetai.providers.geography.tabelog_areas import area_path, same_name
        for area in ("中央区", "港区"):
            choices = same_name(area)
            self.assertGreater(len(choices), 1)
            for choice in choices:
                self.assertTrue(area_path(choice), choice)
        self.assertEqual(same_name("東京都港区"), ())
        self.assertEqual(same_name("中央區"), ())

    def test_kakao_asks_the_districts_of_a_whole_city_for_one_food(self):
        from tabetai.providers.adapters import kakao
        for area, more in (("首爾", True), ("釜山", True), ("弘大", False)):
            asked = []
            with patch.object(kakao.client, "list_restaurants", side_effect=lambda text, **_: asked.append(text) or []):
                kakao.KakaoCatalog().listing(SearchQuery(area=area, market="KR", genre="ramen"))
            self.assertEqual(len(asked) > 1, more, asked)
            self.assertTrue(all("라멘" in text for text in asked), asked)


class CombinedSearchTest(TestCase):
    def test_thefork_rows_reach_the_combined_list(self):
        from tabetai.application.integration.combined import OtherSources
        listed = {"legacyId": 1, "name": "Demo", "slug": "demo", "servesCuisine": "German",
                  "aggregateRatings": {"thefork": {"ratingValue": 9.1, "reviewCount": 300}}}
        answer = {"SeoCrossSellRestaurants": {"seoCrossSellRestaurants": {"list": [{"restaurant": listed}]}}}
        catalog = TheForkCatalog()
        with patch.object(catalog._client, "fetch_seo_list", return_value=answer):
            sources = OtherSources({"thefork": catalog}, SearchQuery(area="Berlin", market="DE"))
            self.assertTrue(sources.wait_pages(5))
        self.assertEqual(sources.report()["thefork"], "ok")
        self.assertEqual([row["name"] for row in sources._rows["thefork"]], ["Demo"])

    def test_every_source_takes_the_options_the_recommendation_passes(self):
        import inspect
        from tabetai.providers.markets import _ROUTES
        names = {name for tasks in _ROUTES.values() for task in ("discover", "name") if task in tasks for name in tasks[task].direct}
        for name in sorted(names):
            catalog = registry.resolve(name).module.create_catalog()
            for method, options in (("enrich", {"include_gallery": False}), ("enrich", {"include_gallery": True, "menu_mode": "quick"}),
                                    ("enrich_shortlist", {"on_photos": None})):
                with self.subTest(provider=name, method=method, options=options):
                    inspect.signature(getattr(catalog, method)).bind({}, "tw", **options)

    def test_a_thefork_page_gives_the_card_its_menu(self):
        from tabetai.providers.adapters import thefork as adapter
        dish = {"name": "Ribollita", "price": 12.0, "currency": "EUR", "price_text": "€12"}
        with patch.object(adapter, "_extract_menu", return_value=([{"name": "Primi", "items": [dish]}], [], [])):
            info = adapter.normalize_detail_bundle("1", {"RestaurantDetail": {"restaurant": {"legacyId": 1, "name": "Demo"}}})
        self.assertEqual([item["name"] for item in info["menu"]], ["Ribollita"])
        self.assertEqual(info["menu_status"], "loaded")

    def test_every_paged_list_says_how_many_pages_it_has(self):
        import inspect
        for profile in PROFILES:
            paged = getattr(registry.resolve(profile.name).module.create_catalog(), "listing_page", None)
            if callable(paged):
                with self.subTest(provider=profile.name):
                    self.assertIn("tuple", str(inspect.signature(paged).return_annotation))


class SeatsAbroadTest(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict("os.environ", TABETAI_PAUSE_DIR=folder))

    def test_a_country_with_seat_readers_picks_one(self):
        for market, name in (("SG", "chope"), ("ID", "chope"), ("TH", "hungry_hub"), ("MY", "hungry_hub"), ("VN", "hungry_hub")):
            self.assertEqual(select_provider(market, None, command="vacancy"), (market, name))
        Cooldown("chope").start(60)
        self.assertEqual(select_provider("SG", None, command="vacancy"), ("SG", "hungry_hub"))
        with self.assertRaises(ValueError):
            select_provider("PH", "Manila", command="vacancy")

    def test_chope_slots_are_clock_times(self):
        with patch("tabetai.providers.clients.chope.get_times", return_value=[{"time": "19:00", "label": "7:00 pm"}]):
            slots = ChopeCatalog().availability_slots(
                {"url": "https://www.chope.co/singapore-restaurants/restaurant/demo", "rid": "x"}, "2027-02-01")
        self.assertEqual(slots, ["19:00"])

    def test_times_without_the_party_size_are_not_a_free_table(self):
        catalog = TheForkCatalog()
        url = "https://www.thefork.com/restaurant/demo-r4712"
        with patch.object(catalog, "availability_slots", return_value=["19:00"]), \
                patch.object(catalog, "detail", return_value={"name": "Demo"}), patch.object(catalog, "search", return_value=[]):
            found = vacancy(Namespace(name=None, url=url, id=None, area="Paris", date="2027-02-01", time="19:00",
                                      people=6, locale="en"), catalog=catalog)
        self.assertFalse(found["available"])
        self.assertEqual(found["availability_reason"], "party_size_not_checked")
        self.assertEqual(found["matches"][0]["available_times"], ["19:00"])
        self.assertIn("not checked for 6 people", found["note"])

    def test_a_link_or_a_name_reaches_the_platform_with_seats(self):
        from tabetai.cli import _Commands
        place = {"provider": "hungry_hub", "name": "Demo", "url": "https://web.hungryhub.com/restaurants/demo"}
        options = Namespace(cmd="vacancy", name="Demo", url=None, id=None, area="Singapore", market="SG", provider=None,
                            explicit_provider=False, destination=None, date="2027-02-01", time="19:00", people=2, days=1, locale="en")
        with patch("tabetai.application.search.by_name.find", return_value={"found": True, "places": [place], "possible": []}) as find, \
                patch("tabetai.application.search.availability.vacancy", return_value={"available": True}) as check:
            self.assertEqual(_Commands().check_availability(options), {"available": True, "provider": "hungry_hub", "name": "Demo"})
        self.assertEqual(set(find.call_args.args[2]), {"chope", "hungry_hub"})
        self.assertEqual(check.call_args.args[0].url, place["url"])

    def test_a_chain_names_the_branch_that_was_checked(self):
        from tabetai.cli import _Commands
        places = [{"provider": "inline", "name": f"Demo {branch}", "url": f"https://inline.app/booking/-Sample/-Branch{branch}"}
                  for branch in ("East", "West")]
        options = Namespace(cmd="vacancy", name="Demo", url=None, id=None, area="Taipei", market="TW", provider=None,
                            destination=None, date="2027-02-01", time="19:00", people=2, days=1, locale="en")
        with patch("tabetai.application.search.by_name.find", return_value={"found": True, "places": places, "possible": []}), \
                patch("tabetai.application.search.availability.vacancy",
                      side_effect=lambda asked, catalog: {"name": asked.name, "available": asked.url.endswith("West")}):
            found = _Commands().check_availability(options)
        self.assertEqual((found["name"], found["other_places"]), ("Demo West", ["Demo East"]))

    def test_a_paused_platform_does_not_hide_the_next_one(self):
        from tabetai.cli import _Commands
        places = [{"provider": "chope", "name": "Demo", "url": "https://www.chope.co/singapore-restaurants/restaurant/demo"},
                  {"provider": "hungry_hub", "name": "Demo", "url": "https://web.hungryhub.com/restaurants/demo"}]
        options = Namespace(cmd="vacancy", name="Demo", url=None, id=None, area="Singapore", market="SG", provider=None,
                            destination=None, date="2027-02-01", time="19:00", people=2, days=1, locale="en")

        def pause(*_, **__):
            Cooldown("chope").start(60)
            return {"found": True, "places": places, "possible": []}
        with patch("tabetai.application.search.by_name.find", side_effect=pause), \
                patch("tabetai.application.search.availability.vacancy", return_value={"available": True}):
            self.assertEqual(_Commands().check_availability(options)["provider"], "hungry_hub")

    def test_thefork_rows_name_their_cuisine(self):
        from tabetai.providers.adapters.thefork import normalize_seo_row
        row = normalize_seo_row({"legacyId": 1, "name": "Demo", "servesCuisine": "French",
                                 "attributes": {"formattedShortAddress": "75004, Paris"}})
        self.assertEqual((row["cuisine"], row["area_genre"]), ("French", "75004, Paris / French"))
