"""Per-branch reuse, evidence levels and public menu navigation."""
import os
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from tabetai.application.recommendation import branch_menus as menus
from tabetai.providers.official_menu import menu_link, read_site, site_url


class BranchMenus(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, TABETAI_CACHE_DIR=folder.name, TABETAI_NO_CACHE="0")
        env.start()
        self.addCleanup(env.stop)
        self.site = "https://restaurant.example/"
        self.link = dict(provider="opentable", url="https://example.org/r/sample")
        self.row = dict(provider="google_maps", id="branch", name="Sample Kitchen",
                        address="123 Main Street, City", also_on=[self.link], official_url=self.site)
        self.food = {"menu": [{"name": "Pizza Bianca", "price": 9}]}

    def apply(self, info, pages, reader=None, market="US"):
        return menus.supplement(self.row, info, pages, market, "en", "pizza", reader)

    def test_accepted_menu_without_network_and_no_price_transfer(self):
        info = {"menu": [{"name": "Tea"}]}
        read = Mock()
        self.apply(info, [dict(self.link, **self.food)], read)
        read.assert_not_called()
        self.assertEqual(info["_branch_match"]["provider"], "opentable")
        self.assertEqual(info["menu"], [{"name": "Tea"}])
        warm = {}
        self.apply(warm, [self.link], read)
        read.assert_not_called()
        self.assertEqual(warm["_branch_match"]["item"], "Pizza Bianca")
        self.assertNotIn("price", warm["_branch_match"])
        self.row["also_on"] = []
        unknown = {}
        self.apply(unknown, [dict(self.link, **self.food)])
        self.assertFalse(unknown)

    def test_existing_item_survives_primary_section_and_partner_menu(self):
        self.row["food_match"] = {"basis": "menu", "item": "Pizza Margherita"}
        info = {"menu": [{"name": "Bianca", "section": "Pizza"}]}
        read = Mock()
        self.apply(info, [dict(self.link, **self.food)], read)
        self.assertNotIn("_branch_match", info)
        read.assert_not_called()

    def test_cache_isolated_by_market_address_and_ttl(self):
        self.apply({}, [self.link], Mock(return_value=self.food))
        info = {}
        self.apply(info, [self.link], market="GB")
        with patch.object(menus, "TTL", 0):
            self.apply(info, [self.link])
        self.row["address"] = "124 Main Street"
        self.apply(info, [self.link])
        self.assertFalse(info)

    def test_reject_mismatched_responses_and_non_dining_channels(self):
        for source in ("delivery", "pickup", "option", "review", "dish_hint"):
            info = {}
            self.apply(info, [dict(self.link, menu=[dict(name="Pizza",source=source)])])
            self.assertFalse(info)
        info = {}
        self.apply(info, [self.link], Mock(return_value=dict(self.food, provider="yelp")))
        self.assertFalse(info)

    def test_link_is_not_menu_content(self):
        info = {}
        self.apply(info, [], Mock(return_value={"official_menu_url": self.site+"menu"}))
        self.assertEqual(info, {"official_menu_url": self.site+"menu"})
        warm = {}
        self.apply(warm, [])
        self.assertEqual(warm, info)

    def test_verified_source_specific_assets_survive_warm_cache(self):
        info = {}
        first = self.site+"lunch"
        dinner = self.site+"dinner"
        pdf = self.site+"menu.pdf"
        material = {"official_menu_url": first, "menu": [{"name": "Pizza", "source_url": dinner, "section": "Mains", "price_text": "12 USD", "currency": "USD", "notes": ["Spicy"]}],
                    "menu_files": [pdf, "https://other.example/menu.pdf"]}
        self.apply(info, [], Mock(return_value=material))
        self.assertEqual(info["_branch_match"]["source"], dinner)
        self.assertEqual(info["menu_files"], [pdf])
        self.assertEqual(info["menu"][0]["price_text"], "12 USD")
        self.assertEqual(info["menu"][0]["notes"], ["Spicy"])
        warm = {}
        self.apply(warm, [])
        self.assertEqual(warm, info)

    def test_ambiguous_links_and_mismatched_address(self):
        self.assertIsNone(site_url("https://user@example.org/"))
        self.assertIsNone(site_url("https://www.instagram.com/shop"))
        self.assertIsNone(menu_link(self.site, '<a href="https://other.example/menu">Menu</a>'))
        self.assertIsNone(menu_link(self.site, '<a href="/a">Menu</a><a href="/b">Menu</a>'))
        wrong = Mock(return_value='Sample Kitchen 1234 Main Street <a href="/menu">Menu</a>')
        self.assertEqual(read_site(self.row, wrong), {})
        wrong.assert_called_once()

    def test_same_host_and_numbered_address(self):
        head = "Sample Kitchen 123 Main Street "
        fetch = Mock(side_effect=[head+'<a href="/menu">Menu</a>', head+
            '<script type="application/ld+json">{"@type":"Menu","hasMenuItem":{"name":"Pizza"}}</script>'])
        result = read_site(self.row, fetch)
        self.assertEqual(result["menu"], [{"name":"Pizza", "source_url": self.site+"menu"}])
        self.assertEqual(result["official_menu_url"], self.site+"menu")


class MenuRecognition(TestCase):
    def evidence(self, dish, name, section="", **fields):
        match = menus.listing_matcher(dish, "TW", for_menu=True)
        page = {"menu": [dict(name=name, section=section, **fields)]}
        return menus.menu_evidence(match, page, sections=True)

    def test_card_menu_forms_do_not_change_listing_or_ranking_matches(self):
        for dish, name in [("burger", "泰式青檸炸雞堡"), ("漢堡", "朝日玉子牛肉堡"),
                           ("sushi", "Nigiri Chalaco"), ("sushi", "Mix de Nigiris")]:
            with self.subTest(name=name):
                self.assertEqual(self.evidence(dish, name)["basis"], "menu")
                match = menus.listing_matcher(dish, "TW")
                self.assertFalse(match({"name": name}))
                self.assertIsNone(menus.menu_evidence(match, {"menu": [{"name": name}]}))
        self.assertEqual(self.evidence("pizza", "Funghi", "PIZZE BIANCHE")["basis"], "section")

    def test_unrelated_food_and_wine_are_not_dish_matches(self):
        for name in ("Onigiri", "Sashimi", "Chicken Spring Roll", "Nigiri sauce",
                     "Cuvée sushi rosé 2022 (lieblich)"):
            self.assertIsNone(self.evidence("sushi", name))
        self.assertIsNone(self.evidence("sushi", "Sushi Special", "White Wine"))
        self.assertIsNone(self.evidence("burger", "牛肉堡醬"))
        for source in ("delivery", "pickup", "option", "review", "dish_hint"):
            self.assertIsNone(self.evidence("sushi", "Nigiri", source=source))

    def test_beverage_only_menu_is_available_to_drink_queries(self):
        drinks = {"menu": [{"name": "Coffee"}, {"name": "Half a bottle of water"},
                           {"name": "Brut", "section": "Sparkling / Champagne"}]}
        self.assertEqual(menus.titles(drinks), [])
        self.assertEqual(len(menus.titles(drinks, include_drinks=True)), 3)
        drinks["menu"].append({"name": "Coffee cake"})
        self.assertEqual(len(menus.titles(drinks)), 4)


class SushiEvidence(TestCase):
    def test_additional_categories_are_card_only(self):
        from tabetai.application.recommendation.publication import _food_match
        from tabetai.providers.adapters.google_maps import _row

        place = dict(name="Cafe", place_id="test", url="https://example.org", rating=None,
                     reviews=None, telephone=None, address=None, lat=1, lng=2,
                     kinds=["Japanese restaurant", "Restaurant", "Bar", "Sushi restaurant"])
        row = _row(place)
        match = menus.listing_matcher("sushi", "BR")
        self.assertFalse(match(row))
        self.assertEqual(_food_match(match, row, {})["food_match"]["basis"], "listing")
        row["_map_categories"] = ["Sushi takeaway"]
        self.assertEqual(_food_match(match, row, {})["food_match"]["basis"], "unverified")
        for text in ("No sushi", "Serving sushi rice", "Formerly serving sushi.", "Offering poke"):
            self.assertFalse(match(dict(row, description=text, _card_listing=True)))
        self.assertTrue(match(dict(row, description="Serving sushi, tempura and tea", _card_listing=True)))

    def test_menu_variants_and_negative_controls(self):
        match = menus.listing_matcher("sushi", "US")
        def hit(title):
            return menus.menu_evidence(match, {"menu": [{"name": title}]}, sections=True)
        for title in ("鮨盛り合わせ", "스시", "سوشي", "握壽司", "Salmon hosomaki", "California roll", "Суши"):
            self.assertTrue(hit(title), title)
        for title in ("Sushi rice", "壽司醋", "Poke", "Sashimi", "Maki House", "Spring rolls", "Onigiri"):
            self.assertFalse(hit(title), title)

    def test_reversed_street_requires_city_and_priced_title(self):
        row = dict(provider="google_maps", id="sample", name="Example Kitchen",
                   official_url="https://restaurant.example/", address="37 Sample St, Yerevan 0010")
        html = ('Example Kitchen. Sample 37, Yerevan'
                '<div class="lte-item"><h6 class="lte-header lte-title">Sushi set</h6>'
                '<h6 class="lte-header lte-price">900AMD</h6></div>')
        def read(page):
            return read_site(row, fetch=lambda *a, **kw: page)
        self.assertEqual(read(html)["menu"], [{"name": "Sushi set", "source_url": "https://restaurant.example/",
                                         "price_original": "900AMD", "price_text": "900AMD", "currency": "AMD"}])
        for changed in ("Sample 38, Yerevan", "Sample 37, London", "Sample 370, Yerevan"):
            self.assertFalse(read(html.replace("Sample 37, Yerevan", changed)))
        self.assertFalse(read(html.replace("900AMD", "ask")))
