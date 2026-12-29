"""The search steps that plain list platforms share."""
import unittest

from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import list_workflow as flow


def place(ident, **facts):
    return {"id": ident, "name": f"Place {ident}", "url": f"https://demo.example/{ident}", **facts}


class CollectTest(unittest.TestCase):
    def collect(self, query, lists, *, pages=1, texts=("ramen",), normalize=dict):
        """`lists` holds the answer to each (text, page), two places a page."""
        self.asked = []

        def fetch(text, page):
            self.asked.append((text, page))
            return lists.get((text, page), [])
        return [row["id"] for row in flow.collect(query, texts, fetch, normalize, page_size=2, pages=pages)]

    def test_a_place_counts_once_across_pages_and_words(self):
        found = self.collect(SearchQuery(), {("ramen", 1): [place(1), place(2)], ("ramen", 2): [place(2)],
                                             ("拉麵", 1): [place(1), place(3)]}, pages=2, texts=("ramen", "拉麵"))
        self.assertEqual(found, [1, 2, 3])

    def test_reading_stops_when_there_is_enough_or_the_list_ends(self):
        full = {("ramen", page): [place(page * 10), place(page * 10 + 1)] for page in (1, 2, 3)}
        self.collect(SearchQuery(limit=2), full, pages=3, texts=("ramen", "拉麵"))
        self.assertEqual(self.asked, [("ramen", 1)])
        self.collect(SearchQuery(limit=9), {("ramen", 1): [place(1)]}, pages=3)
        self.assertEqual(self.asked, [("ramen", 1)])

    def test_an_asked_order_reads_three_times_the_limit(self):
        full = {("ramen", page): [place(page * 10), place(page * 10 + 1)] for page in (1, 2, 3, 4)}
        self.collect(SearchQuery(limit=2, sort="rating"), full, pages=4)
        self.assertEqual(len(self.asked), 3)

    def test_a_later_start_page_asks_for_that_page(self):
        self.collect(SearchQuery(start_page=3), {})
        self.assertEqual(self.asked, [("ramen", 3)])

    def test_a_place_below_the_floor_or_left_out_by_the_platform_is_dropped(self):
        rows = {("ramen", 1): [place(1, rating=3.0), place(2, rating=4.0)]}
        self.assertEqual(self.collect(SearchQuery(min_rating=3.5), rows), [2])
        self.assertEqual(self.collect(SearchQuery(), rows, normalize=lambda item: item if item["id"] == 1 else None), [1])


class ReadingTest(unittest.TestCase):
    def test_an_unrated_place_ranks_last_and_no_order_keeps_the_platforms(self):
        rows = [place(1, rating=None), place(2, rating=4.1, reviews=9), place(3, rating=4.8, reviews=3)]
        self.assertEqual([r["id"] for r in flow.ranked(rows, SearchQuery(sort="rating"))], [3, 2, 1])
        self.assertEqual([r["id"] for r in flow.ranked(rows, SearchQuery(sort="popular"))], [2, 3, 1])
        self.assertEqual([r["id"] for r in flow.ranked(rows, SearchQuery())], [1, 2, 3])

    def test_a_menu_already_read_is_reused_and_an_empty_one_is_unavailable(self):
        self.assertIsNone(flow.known_menu({"name": "x"}))
        self.assertEqual(flow.known_menu({"menu": []})["menu_status"], "unavailable")
        self.assertEqual(flow.known_menu({"menu": [{"name": "a"}]})["dishes"], [{"name": "a"}])

    def test_a_venue_without_a_way_to_look_it_up_names_what_is_missing(self):
        self.assertEqual(flow.target_of({"url": "", "id": "5"}, "url", "id"), "5")
        with self.assertRaisesRegex(ValueError, "venue must include encBizId, url, or alias"):
            flow.target_of({}, "encBizId", "url", "alias")


if __name__ == "__main__":
    unittest.main()
