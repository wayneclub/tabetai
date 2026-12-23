"""Unit tests for single-venue cross-provider booking comparison."""
from argparse import Namespace
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.application.integration.booking_compare import compare_booking
from tabetai.application.workspace import waitlist


class _StubCatalog:
    def __init__(self, rows, details):
        self._rows = rows
        self._details = details

    def search(self, query):
        return list(self._rows)

    def detail(self, url, locale="tw"):
        return dict(self._details[url])

    def identity(self, row, locale="tw"):
        d = self._details[row["url"]]
        return {"telephone": d.get("telephone"), "geo": d.get("geo")}


class BookingCompareTest(unittest.TestCase):
    def test_compare_by_url_finds_provider_specific_slots_and_exclusive_plans(self):
        tabelog_url = "https://tabelog.com/tokyo/A1304/A130401/13000001/"
        ikyu_url = "https://restaurant.ikyu.com/156969/"
        hp_url = "https://www.hotpepper.jp/strJ003693015/"

        providers = {
            "tabelog": (
                _StubCatalog(
                    [{"name": "焼肉かなう 新宿店", "url": tabelog_url}],
                    {tabelog_url: {"name": "焼肉かなう 新宿店", "url": tabelog_url, "telephone": "03-6205-6629", "geo": {"lat": 35.6936, "lng": 139.7022}}},
                ),
                lambda a: {
                    "availability_status": "unavailable",
                    "slot_available": False,
                    "slots": ["17:00"],
                    "form_url": tabelog_url + "booking/",
                    "form": {"plans": [{"name": "通常コース", "price_jpy": 8000}]},
                },
            ),
            "ikyu": (
                _StubCatalog(
                    [{"name": "焼肉かなう 新宿店", "id": "156969", "url": ikyu_url}],
                    {ikyu_url: {"name": "焼肉かなう 新宿店", "url": ikyu_url, "telephone": "03-6205-6629", "geo": {"lat": 35.6936, "lng": 139.7022}}},
                ),
                lambda a: {
                    "availability_status": "available",
                    "slot_available": True,
                    "slots": ["19:00", "20:00"],
                    "form_url": ikyu_url,
                    "form": {"plans": [{"name": "一休限定10%OFF和牛コース", "price_jpy": 7200}], "seat_only_plans": [{"name": "席のみ"}]},
                },
            ),
            "hotpepper": (
                _StubCatalog(
                    [{"name": "別の店", "url": hp_url}],
                    {hp_url: {"name": "別の店", "url": hp_url, "telephone": "03-9999-9999", "geo": {"lat": 35.65, "lng": 139.70}}},
                ),
                lambda a: self.fail("should not check unmatched restaurant"),
            ),
        }

        res = compare_booking(
            Namespace(url=tabelog_url, date="2027-01-10", time="19:00", people=2, locale="tw", area="Shinjuku"),
            providers=providers,
            primary="tabelog",
        )
        self.assertEqual(res["venue"]["name"], "焼肉かなう 新宿店")
        self.assertEqual(res["available_providers"], ["ikyu"])
        self.assertEqual(res["providers"]["tabelog"]["slot_available"], False)
        self.assertEqual(res["providers"]["ikyu"]["slots"], ["19:00", "20:00"])
        self.assertEqual(len(res["providers"]["ikyu"]["plans"]), 2)
        self.assertEqual(res["providers"]["ikyu"]["plans"][0]["name"], "一休限定10%OFF和牛コース")
        self.assertEqual(res["providers"]["hotpepper"]["status"], "not_found")

    def test_compare_by_name_resolves_primary_and_isolates_provider_errors(self):
        tc_url = "https://www.tablecheck.com/en/shops/kanau"
        providers = {
            "tabelog": (
                _StubCatalog(
                    [{"name": "焼肉かなう 新宿店", "url": "https://tabelog.com/tokyo/A1304/A130401/13000001/"}],
                    {"https://tabelog.com/tokyo/A1304/A130401/13000001/": {
                        "name": "焼肉かなう 新宿店", "telephone": "03-6205-6629", "geo": {"lat": 35.6936, "lng": 139.7022},
                    }},
                ),
                lambda a: {"availability_status": "available", "slot_available": True, "slots": ["19:00"], "form": {"plans": []}},
            ),
            "tablecheck": (
                _StubCatalog(
                    [{"name": "焼肉かなう 新宿店", "id": "kanau", "url": tc_url, "geo": {"lat": 35.6936, "lng": 139.7022}}],
                    {tc_url: {"name": "焼肉かなう 新宿店", "geo": {"lat": 35.6936, "lng": 139.7022}}},
                ),
                lambda a: (_ for _ in ()).throw(OSError("timeout")),
            ),
        }
        res = compare_booking(
            Namespace(name="焼肉かなう", area="Shinjuku", date="2027-01-10", time="19:00", people=2, locale="tw"),
            providers=providers,
            primary="tabelog",
        )
        self.assertEqual(res["available_providers"], ["tabelog"])
        self.assertEqual(res["providers"]["tablecheck"]["status"], "error")
        self.assertIn("timeout", res["providers"]["tablecheck"]["error"])

    def test_waitlist_supports_provider_and_also_all(self):
        with tempfile.TemporaryDirectory() as tmp:
            wfile = str(Path(tmp) / "waitlist.json")
            added = waitlist(
                Namespace(
                    wait_cmd="add", file=wfile, name="焼肉かなう", url=None, area="Shinjuku",
                    provider="ikyu", also="all", date="2027-01-10", time="19:00", people=2,
                    plan=None, note=None, locale="tw",
                ),
                check_availability=lambda a: self.fail("should use check_also when also=all"),
            )
            self.assertEqual(added["added"]["provider"], "ikyu")
            self.assertEqual(added["added"]["also"], "all")

            checked = waitlist(
                Namespace(wait_cmd="check", file=wfile, index=None, locale="tw"),
                check_availability=lambda a: self.fail("should use check_also when also=all"),
                check_also=lambda entry, loc: {
                    "available_providers": ["tablecheck"],
                    "providers": {"tablecheck": {"form_url": "https://www.tablecheck.com/en/shops/kanau"}},
                },
            )
            row = checked["results"][0]
            self.assertTrue(row["available"])
            self.assertEqual(row["available_providers"], ["tablecheck"])
            self.assertEqual(row["booking_url"], "https://www.tablecheck.com/en/shops/kanau")
            self.assertEqual(row["action"], "book_immediately_then_notify")


if __name__ == "__main__":
    unittest.main()
