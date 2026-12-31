"""The live card audit itself, without a search: what is a fault and what is only an empty field."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import audit_cards as audit  # noqa: E402


def shop(name="A", lat=48.85, **fields):
    return {"rank": 1, "name": name, "provider": "thefork", "address": f"1 Rue {name}", "phone": "01", "photo_urls": ["a", "b"], "url": "u",
            "review_excerpts": [{}], "rating": 9.1, "hours": "Mon", "also_on": [{"provider": "google_maps"}],
            "place": {"geo": {"lat": lat, "lng": 2.35}}, "availability_7d": [{"times": ["19:00"]}], **fields}


class AuditCardsTest(TestCase):
    def faults(self, *rows, text="fine"):
        return [what for _, what in audit.problems(rows, [text] * len(rows))]

    def test_a_full_card_has_neither(self):
        self.assertEqual((self.faults(shop()), audit.gaps(shop())), ([], []))

    def test_an_empty_field_is_a_gap_and_no_fault(self):
        row = shop(phone=None, photo_urls=["a"], availability_7d=[{"times": [], "status": "unknown", "reason": "slots_not_listed"}])
        self.assertEqual((self.faults(row), audit.gaps(row)), ([], ["phone", "photos", "seats"]))

    def test_a_reason_for_no_seat_is_an_answer(self):
        for status in ("unavailable", "unsupported", "not_open_yet"):
            self.assertEqual(audit.gaps(shop(availability_7d=[{"times": [], "status": status}])), [])

    def test_faults(self):
        self.assertIn("provider_error", self.faults(shop(availability_7d=[{"times": [], "reason": "provider_error"}]))[0])
        self.assertIn("{count}", self.faults(shop(), text="{count} reviews")[0])
        self.assertIn("same place as A", self.faults(shop(), shop("B", address="1 Rue A"))[0])
        judged = {"hours": None, "open_then": {"status": "unknown", "reason": "hours_missing"}}
        self.assertIn("judged without", self.faults(shop(_week_shown=True, **judged))[0])
        self.assertEqual((self.faults(shop(**judged)), audit.gaps(shop(**judged))), ([], ["hours"]))
        self.assertTrue(all(audit.HOURS_ROW.search(f"<span>{label}</span></span>") for label in ("營業", "Hours")))
        self.assertEqual(self.faults(shop(), text="Service charge None"), [])  # English for no charge

    def test_a_place_of_another_city(self):
        near = [shop(name, 48.85 + n / 100) for n, name in enumerate("ABC")]
        self.assertEqual(self.faults(*near), [])
        self.assertIn("km from the others", self.faults(*near, shop("Lyon", 45.76))[0])

    def test_each_situation_once_in_turning_languages(self):
        todo = audit.situations(["Paris", "Lyon"], ["crêpe", "sushi"], "2099-01-05")
        self.assertEqual(len(todo), len(set(todo)))
        self.assertEqual({s[2] for s in todo}, set(audit.LANGUAGES))
        self.assertIn(8, {s[5] for s in todo})

    def test_saved_cards_are_read_and_a_fault_sets_the_exit_code(self):
        with TemporaryDirectory() as folder:
            Path(folder, "recommend-summary.json").write_text(json.dumps({"restaurants": [shop(phone=None)]}), encoding="utf-8")
            card = Path(folder, "recommend-card-1.html")
            for text, code in (("<b>A</b><style>{color}</style>", 0), ("<b>{name}</b>", 1)):
                card.write_text(text, encoding="utf-8")
                with redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(audit.main(["--read", folder]), code)
                self.assertIn("phone 1/1", out.getvalue())

    def test_a_place_found_twice_counts_once_and_keeps_what_one_search_found(self):
        with TemporaryDirectory() as base:
            folders = [Path(base, name) for name in "ab"]
            for folder, row in zip(folders, (shop(phone=None, hours=None), shop(hours=None))):
                folder.mkdir()
                (folder / "recommend-summary.json").write_text(json.dumps({"restaurants": [row]}), encoding="utf-8")
                (folder / "recommend-card-1.html").write_text("A", encoding="utf-8")
            with redirect_stdout(io.StringIO()) as out:
                audit.main(["--read", *map(str, folders)])
        self.assertIn("thefork: hours 1/1\n", out.getvalue())

    def test_a_part_of_the_week_is_no_fault_and_one_platform_alone_has_no_partner(self):
        row = shop(hours=None, also_on=[], open_then={"status": "unknown", "reason": "hours_missing"})
        summary = {"restaurants": [row], "discovery": {"coverage": {"slots": {"thefork": {}}}}}
        for note, wrong in (("every day", 1), (audit.SOME_DAYS[0], 0)):
            with TemporaryDirectory() as folder, redirect_stdout(io.StringIO()) as out:
                Path(folder, "recommend-summary.json").write_text(json.dumps(summary), encoding="utf-8")
                Path(folder, "recommend-card-1.html").write_text(f"<span>Hours</span></span>Mon 11:00–19:00<br>{note}", encoding="utf-8")
                self.assertEqual(audit.main(["--read", folder]), wrong)
            self.assertNotIn("partner", out.getvalue())

    def test_a_search_without_a_match_says_what_each_platform_gave(self):
        summary = {"restaurants": [], "discovery": {"coverage": {"slots": {"thefork": {"state": "empty", "pages": [{"received": 0}]}}}}}
        with TemporaryDirectory() as folder, redirect_stdout(io.StringIO()) as out:
            Path(folder, "recommend-summary.json").write_text(json.dumps(summary), encoding="utf-8")
            self.assertEqual(audit.main(["--read", folder]), 1)
        self.assertIn("EMPTY nothing matched. Received: thefork 0 (empty)", out.getvalue())
        self.assertIn("0 wrong, 1 empty searches", out.getvalue())

    def test_a_search_without_cards_is_a_fault(self):
        with patch.object(audit, "search", return_value=(None, "HTTP 500")), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(audit.main(["--market", "FR", "--area", "Paris", "--food", "crêpe"]), 1)
        self.assertIn("HTTP 500", out.getvalue())
