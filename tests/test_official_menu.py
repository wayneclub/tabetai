"""Restaurant pages name dishes in a few layouts. Prose, reviews and other venues never count."""
import json
from pathlib import Path
import sys
import unittest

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
