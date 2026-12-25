"""A named restaurant is looked for on every platform, whatever its rating."""
import unittest

from tabetai.application.search.by_name import find


class Catalog:
    def __init__(self, rows=(), error=None, matches=False):
        self.rows, self.error, self.asked = list(rows), error, []
        self.search_matches_names = matches

    def search(self, query):
        self.asked.append(query)
        if self.error:
            raise self.error
        return self.rows


def row(name, number=1, **more):
    return {"name": name, "url": f"https://example.test/{number}", **more}


def failing(**fields):
    error = ValueError("no")
    for key, value in fields.items():
        setattr(error, key, value)
    return error


class FindByNameTest(unittest.TestCase):
    def test_a_low_rating_does_not_hide_the_place(self):
        found = find("一蘭", "新宿", {"tabelog": Catalog([row("一蘭 新宿中央東口店", rating=3.22)])})
        self.assertTrue(found["found"])
        self.assertEqual(found["places"][0]["rating"], 3.22)
        self.assertNotIn("next_step", found)

    def test_unrelated_places_are_not_an_answer(self):
        found = find("見本亭", "銀座", {"ikyu": Catalog([row("XEX WEST")])})
        self.assertFalse(found["found"])
        self.assertEqual(found["possible"], [])
        self.assertIn("web", found["next_step"])

    def test_a_translated_name_is_offered_as_possible_only(self):
        found = find("人形町今半", "新宿", {"tablecheck": Catalog([row("Ningyocho Imahan")], matches=True)})
        self.assertFalse(found["found"])
        self.assertEqual(found["possible"][0]["provider"], "tablecheck")
        self.assertTrue(found["next_step"].startswith("Check `possible` first"))

    def test_the_prefecture_is_asked_too_and_marked(self):
        class ByArea(Catalog):
            def search(self, query):
                super().search(query)
                return [row("久兵衛 本店", 2)] if query.area == "tokyo" else []
        catalog = ByArea()
        found = find("久兵衛", "銀座", {"tabelog": catalog}, wider="tokyo")
        self.assertEqual(sorted(q.area for q in catalog.asked), ["tokyo", "銀座"])
        self.assertTrue(found["places"][0]["outside_area"])

    def test_a_site_that_ignores_the_area_is_marked(self):
        catalog = Catalog([row("銀座 久兵衛 帝国ホテル大阪店")])
        catalog.names_anywhere = True
        self.assertTrue(find("久兵衛", "銀座", {"ikyu": catalog})["places"][0]["area_unchecked"])

    def test_a_platform_that_could_not_answer_is_named(self):
        found = find("久兵衛", "銀座", {"tabelog": Catalog(error=failing(code=429)), "ikyu": Catalog()},
                     states={"hotpepper": "refused"})
        self.assertEqual(found["sources"], {"hotpepper": "refused", "tabelog": "paused", "ikyu": "ok"})
        self.assertIn("Not checked: hotpepper, tabelog", found["next_step"])

    def test_without_an_area_some_platforms_cannot_be_asked(self):
        found = find("久兵衛", None, {"hotpepper": Catalog(error=failing(payload={"reason": "no_area"}))})
        self.assertEqual(found["sources"], {"hotpepper": "needs_area"})


if __name__ == "__main__":
    unittest.main()
