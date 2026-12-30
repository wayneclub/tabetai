"""Other platforms compete for the five cards in an ordinary combined run."""

import sys
import time
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.integration.combined import OtherSources, Routed
from tabetai.application.recommendation import enrichment, recommend
from tabetai.ports.catalog import SearchQuery
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.recommendation import _render_card
from tabetai.providers.adapters import tabelog
from tabetai.providers.transport.errors import status_error

DAY = "2027-01-15"


def main_row(i, times=()):
    return {
        "id": str(13000000 + i),
        "name": f"本店舗{i}",
        "url": f"https://tabelog.com/tw/tokyo/A1301/A130101/{13000000 + i}/",
        "area_genre": "銀座 / 鮨",
        "rating": 3.6 + i / 100,
        "reviews": 200,
        "available_times": list(times),
    }


class Seller:
    def __init__(self, count, times=(), error=None, delay=0):
        self.delay = delay
        self.count, self.times, self.error, self.slot_reads = count, list(times), error, 0

    def listing(self, query):
        return [
            {
                "id": f"s{i}",
                "name": f"別館{i}",
                "url": f"https://seller.example/{i}",
                "area_genre": "銀座 / 天ぷら",
                "rating": 4.0 + i / 10,
                "reviews": 900,
            }
            for i in range(self.count)
        ]

    def enrich_shortlist(self, row, locale, **_):
        if self.error:
            raise self.error
        return {"name": row["name"], "url": row["url"], "online_booking": True}

    def availability_slots(self, *_):
        self.slot_reads += 1
        time.sleep(self.delay)
        return self.times


class CombinedRankingTest(TestCase):
    def setUp(self):
        super().setUp()
        seats = patch.object(tabelog.TabelogCatalog, "batch_availability_status", return_value={})
        seats.start()
        self.addCleanup(seats.stop)

    def run_with(self, seller, rows, calendar=lambda venue: ["19:00"], page=lambda row: {}, **overrides):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        args = Namespace(
            **{
                **dict(area="銀座", genre=None, keyword=None, limit=5, lang="zh-TW", locale="tw"),
                **dict(date=None, time=None, people=2, meal=None, budget=None, out_dir=tmp.name),
                **dict(with_compare=False, search_pages=1, availability_days=1),
                **overrides,
            }
        )
        main = tabelog.TabelogCatalog(search_fn=lambda q: {"results": rows, "has_next": False})
        catalogs = {"seller": seller}
        others = OtherSources(catalogs, SearchQuery())
        with (
            patch.object(main, "enrich_shortlist",
                         side_effect=lambda row, *_, **__: {"online_booking": True, **page(row)}),
            patch.object(main, "menus", return_value={}),
            patch.object(main, "recommendation_photos", return_value={}),
            patch.object(main, "availability_slots", side_effect=lambda venue, *_: calendar(venue)),
        ):
            return recommend(
                args,
                catalog=Routed(main, catalogs),
                others=others,
                render_card=_render_card,
                write_compare=_write_compare,
            )["restaurants"]

    def test_a_confirmed_time_elsewhere_can_take_a_card(self):
        rows = [main_row(i, ["19:00"]) for i in range(10)]
        for times, shown in ((["19:00"], True), ([], False), (["21:00"], False)):
            seller = Seller(8, times)
            found = self.run_with(seller, rows, date=DAY, time="19:00")
            self.assertEqual(len(found), 5)
            self.assertEqual("seller" in {r["provider"] for r in found}, shown, times)
            self.assertLessEqual(seller.slot_reads, 2)

    def test_an_izakaya_that_also_sells_the_dish_only_fills_a_short_list(self):
        class Lists(Seller):
            def listing(self, query):
                return [{**row, "area_genre": "銀座 / 居酒屋", "genre_listed": True, "name": name}
                        for row, name in zip(super().listing(query), ("居酒屋 見本", "鮨処 見本"))]

        found = self.run_with(Lists(2), [main_row(i) for i in range(10)], genre="sushi")
        self.assertNotIn("居酒屋 見本", [r["name"] for r in found])
        self.assertIn("鮨処 見本", [r["name"] for r in found])  # its name says sushi
        found = self.run_with(Lists(2), [main_row(i) for i in range(3)], genre="sushi")
        self.assertEqual(found[-1]["name"], "居酒屋 見本")

    def test_a_place_read_last_is_looked_for_elsewhere_before_the_final_order(self):
        asked, before = [], []
        matches, distinct = OtherSources.matches, enrichment.distinct

        def looked(sources, row, *args, **kwargs):
            asked.append(row["name"])
            return matches(sources, row, *args, **kwargs)

        def ordered(items, **kwargs):
            time.sleep(0.1)  # the searches start in other threads
            before.append(list(asked))
            return distinct(items, **kwargs)

        rows = [main_row(i, ["19:00"]) for i in range(10)]
        with patch.object(OtherSources, "matches", looked), patch.object(enrichment, "distinct", ordered):
            found = self.run_with(Seller(8, ["19:00"]), rows, date=DAY, time="19:00")
        self.assertIn(next(r["name"] for r in found if r["provider"] == "seller"), before[-1])
        self.assertEqual((len(before[-1]), len(asked)), (5, len(set(asked))))

    def test_the_place_that_replaces_a_repeated_one_is_read_while_seats_load(self):
        door = {"venue_alias": "本店舗9", "geo": {"lat": 35.67, "lng": 139.76}, "telephone": "03-0000-0000"}
        read, seats = [], []

        class Twin(Seller):
            def enrich_shortlist(self, row, locale, **_):
                return {**super().enrich_shortlist(row, locale), **door}

        def page(row):
            read.append((row["name"], time.monotonic()))
            return door if row["name"] == door["venue_alias"] else {}

        def calendar(venue):
            time.sleep(0.4)
            seats.append(time.monotonic())
            return ["19:00"]

        rows = [main_row(i, ["19:00"]) for i in range(10)]
        found = self.run_with(Twin(1, ["19:00"]), rows, calendar, page, date=DAY, time="19:00")
        self.assertEqual(len(found), 5)
        names = [name for name, _ in read]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(names[5:], ["本店舗4"])
        self.assertLess(read[5][1], min(seats))

    def test_a_slow_calendar_does_not_hold_the_cards(self):
        rows = [main_row(i, ["19:00"]) for i in range(10)]
        started = time.monotonic()
        with patch("tabetai.application.recommendation.enrichment.SLOT_WAIT_S", 0.1):
            found = self.run_with(Seller(8, ["19:00"], delay=1.5), rows, date=DAY, time="19:00")
        self.assertLess(time.monotonic() - started, 1.2)
        self.assertEqual({r["provider"] for r in found}, {"tabelog"})

    def test_the_seat_calendar_corrects_the_list_before_ranking(self):
        rows = [main_row(i, ["19:00"]) for i in range(10)]
        best = rows[9]["id"]

        def calendar(venue):
            return ["18:00"] if venue["id"] == best else ["19:00"]

        for elsewhere in (0, 8):
            found = self.run_with(Seller(elsewhere), rows, calendar, date=DAY, time="19:00")
            order = [r["name"] for r in found]
            self.assertNotEqual(order[0], rows[9]["name"])
            self.assertTrue(all(r["requested_slot"] == "available" for r in found[:4]), elsewhere)

    def test_a_refused_page_gives_its_card_to_the_next_place(self):
        found = self.run_with(Seller(8, error=status_error("", 403, "no", None)), [main_row(i) for i in range(10)])
        self.assertEqual([r["provider"] for r in found], ["tabelog"] * 5)
        self.assertFalse(any(r["enrich_failed"] for r in found))

    def test_a_readable_page_keeps_its_card(self):
        found = self.run_with(Seller(8), [main_row(i) for i in range(10)])
        self.assertIn("seller", {r["provider"] for r in found})
