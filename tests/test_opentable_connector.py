"""Muse asks its own OpenTable connector. Tabetai proves the restaurant and names the seat state."""

import io
import json
import sys
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.integration.opentable import match, offer
from tabetai.cli import main
from tabetai.providers import registry

URL = "https://tabelog.com/tw/tokyo/A1301/A130101/13000001/"
PLACE = {"name": "見本グリル 銀座", "telephone": "+81-3-0000-1111", "address": "東京都中央区銀座1-2-3 見本ビル 6F",
         "geo": {"lat": 35.67, "lng": 139.76}, "url": URL}
HIT = {"provider_id": "opentable:900001", "name": "見本グリル 銀座", "phone": "03-0000-1111",
       "address": "中央区銀座1-2-3 見本ビル 6F", "lat": 35.67, "lng": 139.76,
       "profile_url": "https://www.opentable.jp/r/mihon-grill?lock=secret#x", "rating": {"score": 4.9}}
ASK = {"date": "2027-01-19", "time": "19:00", "people": 2}


def answer(*times, **more):
    return {"provider_id": "opentable:900001", "times": [f"2027-01-19T{t}" for t in times], **more}


def state(record, **ask):
    return offer(record, **{**ASK, **ask})["state"]


class MatchTest(TestCase):
    def test_a_proven_branch_comes_without_short_lived_links(self):
        found = match(PLACE, [{**HIT, "name": "別の店", "phone": "03-9999-9999", "lat": 34.0}, HIT], 2)
        self.assertEqual((found["state"], found["provider_id"], found["url"]),
                         ("proven", "opentable:900001", "https://www.opentable.jp/r/mihon-grill"))
        self.assertNotIn("secret", json.dumps(found))

    def test_anything_short_of_proof_is_not_a_match(self):
        name_only = {"provider_id": "opentable:900002", "name": "見本グリル 銀座"}
        self.assertEqual(match(PLACE, [name_only], 2)["state"], "possible")
        self.assertEqual(match(PLACE, [HIT, {**HIT, "provider_id": "opentable:900003"}], 2)["state"], "possible")
        self.assertEqual(match(PLACE, [{**HIT, "name": "見本グリル 新宿店", "phone": "03-0000-2222", "lat": 35.69, "lng": 139.70,
                                        "address": "新宿区新宿4-5-6 1F"}], 2)["state"], "no_match")
        self.assertEqual(match(PLACE, [], 2)["state"], "no_match")

    def test_another_restaurant_behind_a_hotel_switchboard_is_not_proven(self):
        hotel = {**PLACE, "name": "花暦 見本ホテル"}
        other = {**HIT, "name": "見本ホテル 鉄板焼 月光"}
        self.assertNotEqual(match(hotel, [other], 2)["state"], "proven")

    def test_a_party_it_cannot_book_is_refused_first(self):
        self.assertEqual(match(PLACE, [HIT], 21), {"state": "unsupported_party", "most": 20})


class OfferTest(TestCase):
    def test_times_become_the_usual_seat_states(self):
        self.assertEqual(state(answer("18:45", "19:00")), "exact_available")
        self.assertEqual(state(answer("18:45")), "nearby_available")
        self.assertEqual(state(answer("18:45"), time=None), "day_available")
        self.assertEqual(state(answer(no_availability_reasons=["NoTimesExist"])), "unavailable")
        found = offer(answer("19:00", "18:45"), **ASK)
        self.assertEqual((found["times"], found["cancellation"]), (["18:45", "19:00"], None))

    def test_an_empty_answer_without_a_reason_is_not_called_full(self):
        self.assertEqual(state(answer()), "not_checked")  # delisted places are still in the index

    def test_an_answer_for_another_visit_or_an_old_one_proves_nothing(self):
        self.assertEqual(state(answer("19:00"), date="2027-01-20"), "not_checked")
        self.assertEqual(state(answer("19:00", requested={"date": "2027-01-19", "time": "19:00", "party": 4})), "not_checked")
        old = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        self.assertEqual(state(answer("19:00", checked_at=old)), "not_checked")

    def test_a_missing_connector_and_a_failure_are_never_full(self):
        for status, expected in (("not_connected", "not_connected"), ("declined", "not_connected"), ("error", "failed")):
            self.assertEqual(offer({"status": status}, **ASK), {"provider": "opentable", "state": expected, **ASK})
        self.assertTrue(offer({"status": "rate_limited"}, **ASK)["stop"])
        for broken in ({"provider_id": "opentable:1", "times": "19:00"}, {"provider_id": "opentable:1", "times": ["soon"]}, {}):
            self.assertEqual(state(broken), "failed")

    def test_only_known_fields_pass(self):
        found = offer(answer("19:00", cancellation="24小時前免費", slot_hash="secret", booking_url="https://x/?lock=secret"), **ASK)
        self.assertEqual(found["cancellation"], "24小時前免費")
        self.assertNotIn("secret", json.dumps(found))


class CommandTest(TestCase):
    def run_main(self, argv, stdin="", place=PLACE):
        out = io.StringIO()
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {"TABETAI_CACHE_DIR": tmp}), \
                patch("tabetai.providers.adapters.tabelog.detail", return_value=dict(place)), \
                patch("sys.stdin", io.StringIO(stdin)), redirect_stdout(out):
            main(argv)
        return json.loads(out.getvalue())

    def test_both_answers_go_in_on_stdin(self):
        found = self.run_main(["opentable-match", "--url", URL, "--people", "2"], json.dumps({"candidates": [HIT]}))
        self.assertEqual(found["state"], "proven")
        found = self.run_main(["opentable-offer", "--date", ASK["date"], "--time", "19:00", "--people", "2"], json.dumps(answer("19:00")))
        self.assertEqual(found["state"], "exact_available")

    def test_the_record_keeps_what_a_change_needs(self):
        with TemporaryDirectory() as tmp:
            booking, saved = Path(tmp, "b.json"), str(Path(tmp, "all.json"))
            booking.write_text(json.dumps({"name": "見本", "date": "2027-01-19", "time": "19:00", "booking_number": "77",
                                           "provider": "opentable", "provider_id": "opentable:900001"}), encoding="utf-8")
            self.run_main(["bookings", "--file", saved, "add", "--booking-json", str(booking)])
            self.run_main(["bookings", "--file", saved, "update", "--booking-number", "77", "--time", "20:00"])
            entry = json.loads(Path(saved).read_text(encoding="utf-8"))["bookings"][0]
        self.assertEqual((entry["provider_id"], entry["time"]), ("opentable:900001", "20:00"))

    def test_comparing_platforms_leaves_opentable_to_the_connector(self):
        self.assertNotIn("opentable", registry.booking_sources("tabelog"))
        self.assertIn("opentable", registry.names("booking-check"))  # its own link still works
