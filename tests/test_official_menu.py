"""Restaurant pages name dishes in a few layouts. Prose, reviews and other venues never count."""
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / part) for part in ("src", "tools")]
import check_official_menus
from tabetai.providers import menu_evidence
from tabetai.providers.adapters import opentable
from tabetai.providers.official_menu import parse_items


def names(html, *layout):
    return [item["name"] for item in parse_items(html, *layout)]


def ld(value):
    return f'<script type="application/ld+json">{json.dumps(value)}</script>'


MENU = {"@type": "Menu", "hasMenuSection": [{"name": "Mains", "hasMenuItem": [
    {"@type": "MenuItem", "name": "Rib Steak"}, {"@type": "Offer", "name": "Gift card"}]}]}


class OfficialMenuTest(unittest.TestCase):
    def test_structured_menu_follows_menu_relationships_only(self):
        for kind in ("Restaurant", ["LocalBusiness", "Restaurant"]):
            venue = {"@type": kind, "name": "House", "hasMenu": MENU, "review": {"name": "Best burger"}}
            self.assertEqual(names(ld(venue)), ["Rib Steak"])
            self.assertEqual(names(ld([venue, dict(venue, name="Nearby")])), [])
        graph = {"@graph": [{"@type": "Restaurant", "hasMenu": {"@id": "#m"}}, dict(MENU, **{"@id": "#m"})]}
        self.assertEqual(names(ld(graph)), ["Rib Steak"])

    def test_cycles_and_broken_scripts_are_harmless(self):
        loop = {"@graph": [{"@type": "Menu", "@id": "#m", "hasMenuSection": {"@id": "#m"},
                            "hasMenuItem": {"name": "Pie"}}]}
        self.assertEqual(names('<script type="application/ld+json">{oops</script>' + ld(loop)), ["Pie"])
        self.assertEqual(parse_items(None), [])

    def test_disjoint_restaurants_and_unrelated_nodes(self):
        place = {"@type": "Restaurant", "hasMenu": MENU}
        self.assertEqual(names(ld(place) + ld({"@type": "Restaurant", "name": "Other"})), [])
        self.assertEqual(names(ld({**place, "hasMenu": {**MENU, "@type": "Review"}})), [])

    def test_title_does_not_match_other_dishes(self):
        self.assertTrue(check_official_menus.matches_title("Wings", "8 wings 19"))
        self.assertFalse(check_official_menus.matches_title("Wings", "boneless wings"))
        self.assertFalse(check_official_menus.matches_title("Rib Steak", "rib steak sandwich"))

    def test_page_layouts_are_opt_in(self):
        titles = '<div class="menu-item-title">PORTERHOUSE</div><p>served with fries</p>'
        listed = "<li>12 oz. Hanger Steak &#8211; 52</li><li>Contact</li>"
        heading = "<h4><strong>STEAK-FRITES * | 42 | 59</strong></h4><h4>Dinner</h4>"
        for html, layout, expected in ((titles, "titles", "PORTERHOUSE"),
                                       (listed, "priced_list", "12 oz. Hanger Steak"),
                                       (heading, "priced_heading", "STEAK-FRITES")):
            self.assertEqual(names(html, layout), [expected])
            self.assertEqual(names(html), [])

    def test_opentable_uses_the_structured_menu_when_its_own_is_empty(self):
        info = opentable.parse_menus(ld({"@type": "Restaurant", "hasMenu": MENU}))
        self.assertEqual([row["name"] for row in info["menu"]], ["Rib Steak"])
        self.assertEqual(info["menu_status"], "loaded")
        self.assertEqual(opentable.parse_menus("<html></html>")["menu_status"], "unavailable")

    def test_reviewed_catalog_source_requires_exact_branch_and_live_address(self):
        from tabetai.providers.official_menu import read_catalog_site
        row = {"provider": "opentable", "id": "1017331", "name": "Brooklyn Chop House - Downtown",
               "address": "150 Nassau St, New York, NY", "market": "US"}
        link = "http://www.brooklynchophouse.com/"
        html = "Brooklyn Chop House FIDI, 150 Nassau Street, New York <li>Steak – 52</li>"
        fetch = mock.Mock(return_value=html)
        result = read_catalog_site(row, link, fetch)
        self.assertEqual(result["menu"][0]["name"], "Steak")
        self.assertEqual(result["menu_status"], "partial")
        for bad in (dict(row, address="200 Nassau St, New York"), dict(row, id="999"), dict(row, market="JP")):
            self.assertFalse(read_catalog_site(bad, link, fetch))
        self.assertFalse(read_catalog_site(row, "https://other.example/menu", fetch))
        fetch.return_value = html.replace("150 Nassau", "200 Nassau")
        self.assertFalse(read_catalog_site(row, link, fetch))

    def test_verified_site_multiple_menus_and_assets_preserve_source(self):
        from tabetai.providers.official_menu import read_site
        row = {"provider": "google_maps", "id": "abc", "name": "Sample Kitchen",
               "address": "123 Main Street", "official_url": "https://restaurant.example/"}
        home = "Sample Kitchen 123 Main Street " + '<a href="/lunch">Lunch menu</a><a href="/dinner">Dinner menu</a><a href="/menu.pdf">Menu</a><a href="https://other.example/menu">Menu</a>'
        def fetch(url, **kwargs):
            if url.endswith("/"):
                return home
            if url.endswith("/lunch"):
                return "Sample Kitchen 123 Main Street " + ld({"@type":"Menu", "hasMenuItem":{"name":"Soup"}})
            return "Sample Kitchen 321 Main Street " + ld({"@type":"Menu", "hasMenuItem":{"name":"Wrong"}})
        result = read_site(row, fetch)
        self.assertEqual(result["menu"], [{"name": "Soup", "source_url": "https://restaurant.example/lunch"}])
        self.assertEqual(result["menu_files"], ["https://restaurant.example/menu.pdf"])
        self.assertEqual(len(result["menu_links"]), 3)
        self.assertEqual(result["menu_status"], "partial")

    def test_structured_fields_preserve_verbatim_notes_and_multiple_offers(self):
        item = {"@type": "MenuItem", "name": "辛味ラーメン", "description": "Spicy broth, optional egg",
                "suitableForDiet": "https://schema.org/VegetarianDiet",
                "offers": [{"@type":"Offer", "name":"Small", "price":"950", "priceCurrency":"JPY"},
                           {"@type":"Offer", "name":"Large", "price":"1200", "priceCurrency":"JPY"}]}
        book = {"@type":"Menu", "name":"Dinner", "hasMenuSection": {"@type":"MenuSection", "name":"Noodles",
                  "hasMenuItem":item}}
        [row] = parse_items(ld(book))
        self.assertEqual((row["name"], row["menu"], row["section"]), ("辛味ラーメン", "Dinner", "Noodles"))
        self.assertEqual(row["notes"], ["VegetarianDiet"])
        self.assertEqual(row["description"], "Spicy broth, optional egg")
        self.assertEqual([r["price_text"] for r in row["variations"]], ["950 JPY", "1200 JPY"])
        self.assertNotIn("price_text", row)

    def test_price_html_sections_and_missing_currency_are_preserved(self):
        page = ('<h2 class="elementor-heading-title">Small plates</h2><li>Spicy Beans – 24</li>'
                '<h2 class="elementor-heading-title">Entrées</h2><li>Spicy Beans – $30</li>')
        rows = parse_items(page, "priced_list")
        self.assertEqual([(r["section"], r["price_text"], r["price_currency_status"]) for r in rows],
                         [("Small plates", "24", "not_stated"), ("Entrées", "$30", "symbol_only")])
        self.assertTrue(all("currency" not in row for row in rows))
        title_page = ('<div class="menu-section-title">Mains</div><div class="menu-item-title">Curry</div>'
                      '<div class="menu-item-price">EUR 12</div><div class="menu-item-description">Mild, contains milk</div>')
        [row] = parse_items(title_page, "titles")
        self.assertEqual((row["section"], row["price_text"], row["currency"], row["description"]),
                         ("Mains", "EUR 12", "EUR", "Mild, contains milk"))

    def test_every_layout_belongs_to_a_cited_page(self):
        pages = menu_evidence.official_titles()
        self.assertEqual(pages.keys(), menu_evidence.OFFICIAL_LAYOUTS.keys())
        page = ("https://example.org", ("titles", ["Rib Steak", "Gone"]))
        html = '<h3 class="food-item-title">Rib Steak (14 oz)</h3>'
        self.assertEqual(check_official_menus.check(page, lambda url: html)[1:], (1, ["Gone"], None))

        def refuse(url):
            raise OSError("403")
        self.assertEqual(check_official_menus.check(page, refuse)[2], ["Rib Steak", "Gone"])


if __name__ == "__main__":
    unittest.main()
