import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.providers.adapters import google_maps, yelp as yelp_adapter
from tabetai.providers.clients import google_reserve


def _sample_html(*, partner: str = "Yelp", party_size: int = 2) -> str:
    ds0 = [
        [1, 2, 3, 4, 5, 6],
        party_size,
        [43200, 79200],
        [37.786186, -122.4297148],
        None,
        "20270330T003824",
        None,
        None,
        [
            "gtar",
            [
                [
                    [
                        "owtSsTigDzA",
                        "Sample Spot",
                        [],
                        4.4,
                        [37.786186, -122.4297148],
                        "123 Main St, San Francisco, CA 94115, USA",
                        "(415) 555-0100",
                        None,
                        "https://maps.google.com/?cid=1",
                        [None, None, None, None, None, None, None, None, None, None, None, None, None, None, None, None, None, None, None, None, None, None, None, None, [partner]],
                        "America/Los_Angeles",
                    ]
                ]
            ],
        ],
    ]
    return f"""<!doctype html>
<html><body>
<div data-timezone-offset-millis="-28800000" data-merchant-name="Sample Spot" data-merchant-id="owtSsTigDzA">
  <img alt="{partner}" src="https://example.com/logo.png"><span class="b2p8uc">{partner}</span>
  <button aria-label="6:30\u202fPM" data-bts="1798770600"></button>
  <button aria-label="Selected: 7:00\u202fPM" data-bts="1798772400"></button>
  <button aria-label="7:00\u202fPM" data-bts="1798772400"></button>
</div>
<script>AF_initDataCallback({{key: 'ds:0', hash: '1', data:{json.dumps(ds0)}}});</script>
</body></html>"""


class GoogleReserveTests(unittest.TestCase):
    def test_booking_link_canonicalizes_and_rejects_bad_urls(self):
        self.assertEqual(
            google_reserve.booking_link(
                "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68?source=pa&opi=79508299"
            ),
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
        )
        self.assertEqual(
            google_reserve.booking_link(
                "https://www.google.com/maps/reserve/dine?c=pAKEFmq1s68&ld=20270102T190000&ps=4&source=pa"
            ),
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
        )
        self.assertEqual(
            google_reserve.booking_link(
                "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68/"
            ),
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
        )
        self.assertIsNone(google_reserve.booking_link("http://www.google.com/maps/reserve/v/dine/c/abc"))
        self.assertIsNone(google_reserve.booking_link("https://evil.example/maps/reserve/v/dine/c/abc"))
        self.assertIsNone(google_reserve.booking_link("https://user@www.google.com/maps/reserve/v/dine/c/abc"))
        self.assertIsNone(google_reserve.booking_link("https://www.google.com/maps/place/foo"))

    def test_prefilled_url_converts_local_time_to_utc_ssst(self):
        url = google_reserve.prefilled_url(
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
            date="2027-01-02",
            time="19:00",
            party_size=4,
            timezone="America/Los_Angeles",
        )
        self.assertEqual(
            url,
            "https://www.google.com/maps/reserve/dine"
            "?c=pAKEFmq1s68&ld=20270102T190000&ssst=2027-01-03T03%3A00%3A00.000Z&ps=4&hl=en&gl=us&source=pa",
        )

    def test_availability_with_date_and_timezone_uses_single_fetch(self):
        calls = []

        def fake_fetch(url, *, cache=True):
            calls.append((url, cache))
            return _sample_html(partner="Yelp", party_size=4)

        result = google_reserve.availability(
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
            date="2027-01-02",
            time="19:00",
            party_size=4,
            timezone="America/Los_Angeles",
            fetch=fake_fetch,
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(
            calls[0][0],
            "https://www.google.com/maps/reserve/dine"
            "?c=pAKEFmq1s68&ld=20270102T190000&ssst=2027-01-03T03%3A00%3A00.000Z&ps=4&hl=en&gl=us&source=pa",
        )
        self.assertFalse(calls[0][1])
        self.assertEqual(result["date"], "2027-01-02")
        self.assertEqual(result["time"], "19:00")
        self.assertEqual(result["availability_status"], "available")
        self.assertTrue(result["slot_available"])
        self.assertTrue(result["party_size_matched"])
        self.assertIn("ssst=2027-01-01T03%3A00%3A00.000Z", result["slots"][1]["form_url"])

    def test_party_size_mismatch_never_returns_fallback_slots(self):
        result = google_reserve.availability(
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
            date="2027-01-02",
            time="19:00",
            party_size=8,
            timezone="America/Los_Angeles",
            fetch=lambda url, *, cache=True: _sample_html(partner="Yelp", party_size=2),
        )
        self.assertEqual(result["slots"], [])
        self.assertFalse(result["party_size_matched"])
        self.assertEqual(result["availability_status"], "unsupported")
        self.assertEqual(result["availability_reason"], "party_size_not_supported")
        self.assertIsNone(result["slot_available"])

    def test_empty_slots_classify_max_date_unavailable_and_unknown(self):
        ds0 = json.dumps([[1, 2, 3, 4], 2, [43200, 79200], [37.7, -122.4], None, "20270330T003824"])
        no_tables = (
            '<div data-timezone-offset-millis="-28800000">'
            "There are no tables available from 5:00 PM to 9:00 PM.</div>"
            f"<script>AF_initDataCallback({{key: 'ds:0', hash: '1', data:{ds0}}});</script>"
        )
        past_max = google_reserve.availability(
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
            date="2027-06-01",
            time="19:00",
            party_size=2,
            timezone="America/Los_Angeles",
            fetch=lambda url, *, cache=True: no_tables,
        )
        self.assertEqual(past_max["availability_status"], "not_open_yet")
        self.assertEqual(past_max["availability_reason"], "after_the_last_day_on_sale")
        self.assertIsNone(past_max["slot_available"])

        closed = google_reserve.availability(
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
            date="2027-01-02",
            time="03:00",
            party_size=2,
            timezone="America/Los_Angeles",
            fetch=lambda url, *, cache=True: no_tables,
        )
        self.assertEqual(closed["availability_status"], "unavailable")
        self.assertEqual(closed["availability_reason"], "no_tables_available")
        self.assertFalse(closed["slot_available"])

        blank = google_reserve.availability(
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
            date="2027-01-02",
            time="19:00",
            party_size=2,
            timezone="America/Los_Angeles",
            fetch=lambda url, *, cache=True: "<html></html>",
        )
        self.assertEqual(blank["availability_status"], "unknown")
        self.assertEqual(blank["availability_reason"], "slots_not_listed")
        self.assertIsNone(blank["slot_available"])

    def test_invalid_time_raises_value_error(self):
        with self.assertRaises(ValueError):
            google_reserve.prefilled_url(
                "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
                date="2027-01-02",
                time="25:00",
                party_size=2,
            )

    def test_yelp_reservation_url_and_check_availability(self):
        self.assertEqual(
            yelp_adapter.reservation_url(
                "https://www.yelp.com/biz/ganji-san-francisco",
                date="2027-01-02",
                time="19:00",
                people=4,
            ),
            "https://www.yelp.com/reservations/ganji-san-francisco?source=yelp_biz&date=2027-01-02&time=1900&covers=4",
        )
        venue = {
            "alias": "ganji-san-francisco",
            "name": "Ganji",
            "address": "1740 Buchanan St, San Francisco, CA 94115",
            "telephone": "(415) 413-0717",
            "geo": {"lat": 37.786186, "lng": -122.4297366},
        }
        hit = {
            "place_id": "ChIJtest",
            "name": "Ganji",
            "address": "1740 Buchanan St, San Francisco, CA 94115",
            "telephone": "(415) 413-0717",
            "lat": 37.786186,
            "lng": -122.4297148,
            "time_zone": "America/Los_Angeles",
            "booking": ["https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68?source=pa"],
        }
        catalog = yelp_adapter.YelpCatalog()
        found = catalog.check_availability(
            venue,
            "2027-01-02",
            time="19:00",
            people=4,
            find=lambda *a, **k: [hit],
            reserve=lambda *a, **k: {
                "partner": "Yelp",
                "url": "https://www.google.com/maps/reserve/dine?c=pAKEFmq1s68",
                "timezone": "America/Los_Angeles",
                "party_sizes": [1, 2, 3, 4, 5, 6],
                "party_size_matched": True,
                "availability_status": "available",
                "slot_available": True,
                "slots": [
                    {
                        "timestamp": 1798945200,
                        "date": "2027-01-02",
                        "time": "19:00",
                        "iso": "2027-01-02T19:00:00-08:00",
                        "label": "7:00 PM",
                        "form_url": "https://www.google.com/maps/reserve/dine?c=pAKEFmq1s68&ld=20270102T190000&ps=4",
                    }
                ],
            },
        )
        self.assertEqual(found["availability_status"], "available")
        self.assertTrue(found["slot_available"])
        self.assertEqual(found["partner"], "Yelp")
        self.assertEqual(
            found["slots"][0]["yelp_reservation_url"],
            "https://www.yelp.com/reservations/ganji-san-francisco?source=yelp_biz&date=2027-01-02&time=1900&covers=4",
        )
        self.assertIn("maps/reserve/dine", found["slots"][0]["google_reserve_url"])

        # Non-Yelp partner stays unknown and never mislabels slots as Yelp.
        non_yelp = catalog.check_availability(
            venue,
            "2027-01-02",
            time="19:00",
            people=4,
            find=lambda *a, **k: [hit],
            reserve=lambda *a, **k: {"partner": "OpenTable", "slots": [{"time": "19:00"}]},
        )
        self.assertEqual(non_yelp["availability_status"], "unknown")
        self.assertEqual(non_yelp["availability_reason"], "non_yelp_partner")
        self.assertEqual(non_yelp["slots"], [])

        # Unverified place stays unknown.
        unverified = catalog.check_availability(
            venue,
            "2027-01-02",
            time="19:00",
            people=4,
            find=lambda *a, **k: [{**hit, "name": "Other Restaurant", "address": "999 Other St"}],
        )
        self.assertEqual(unverified["availability_status"], "unknown")
        self.assertEqual(unverified["availability_reason"], "place_unverified")

    def test_yelp_reservation_url_pads_single_digit_hour(self):
        self.assertEqual(
            yelp_adapter.reservation_url("ganji-san-francisco", date="2027-01-02", time="7:00", people=2),
            "https://www.yelp.com/reservations/ganji-san-francisco?source=yelp_biz&date=2027-01-02&time=0700&covers=2",
        )

    def test_check_availability_reuses_google_reserve_url_and_handles_errors(self):
        catalog = yelp_adapter.YelpCatalog()
        called_find = False

        def fail_find(*a, **k):
            nonlocal called_find
            called_find = True
            raise AssertionError("should not call find when google_reserve_url is present")

        seen_kwargs = {}

        def fake_reserve(url, **kwargs):
            seen_kwargs.update(kwargs)
            return {"partner": "Yelp", "availability_status": "available", "slot_available": True, "slots": []}

        venue = {
            "alias": "sample-toronto",
            "country": "CA",
            "time_zone": "America/Toronto",
            "google_reserve_url": "https://www.google.com/maps/reserve/v/dine/c/AbCd123",
        }
        res = catalog.check_availability(
            venue, "2027-01-02", time="19:00", people=2, find=fail_find, reserve=fake_reserve
        )
        self.assertFalse(called_find)
        self.assertEqual(seen_kwargs["country"], "ca")
        self.assertEqual(seen_kwargs["timezone"], "America/Toronto")
        self.assertEqual(res["partner"], "Yelp")

        def boom(*a, **k):
            raise OSError("network down")

        failed = catalog.check_availability(venue, "2027-01-02", time="19:00", people=2, reserve=boom)
        self.assertEqual(failed["availability_status"], "unknown")
        self.assertEqual(failed["availability_reason"], "lookup_failed")
        self.assertEqual(failed["google_reserve_url"], "https://www.google.com/maps/reserve/v/dine/c/AbCd123")

    def test_missing_timezone_on_seed_fails_closed(self):
        calls = []

        def empty_seed(url, *, cache=True):
            calls.append(url)
            return "<html></html>"

        result = google_reserve.availability(
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
            date="2027-01-02",
            time="19:00",
            party_size=2,
            fetch=empty_seed,
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["slots"], [])
        self.assertEqual(result["availability_status"], "unknown")
        self.assertEqual(result["availability_reason"], "timezone_unavailable")
        self.assertIsNone(result["slot_available"])

    def test_partner_fallback_skips_urls_and_yelp_validates_date(self):
        ds0 = json.dumps([
            [1, 2], 2, None, None, None, "20270330T003824", None, None,
            ["gtar", [[["m1", "Spot", [], 4.5, [], "", "", None, "", [["https://example.com/tos"], ["Yelp"]], "America/Los_Angeles"]]]],
        ])
        html = f"<script>AF_initDataCallback({{key: 'ds:0', hash: '1', data:{ds0}}});</script>"
        self.assertEqual(google_reserve.parse_reserve_html(html)["partner"], "Yelp")
        with self.assertRaises(ValueError):
            yelp_adapter.reservation_url("ganji-san-francisco", date="2027-99-99")

    def test_empty_html_returns_unknown_without_key_error(self):
        result = google_reserve.availability(
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
            date="2027-01-02",
            time="19:00",
            party_size=2,
            timezone="America/Los_Angeles",
            fetch=lambda url, *, cache=True: "",
        )
        self.assertEqual(result["slots"], [])
        self.assertEqual(result["availability_status"], "unknown")
        self.assertEqual(result["availability_reason"], "slots_not_listed")
        self.assertIsNone(result["slot_available"])

    def test_single_digit_hour_matches_zero_padded_slot_time(self):
        result = google_reserve.availability(
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
            date="2026-12-31",
            time="18:30",
            party_size=2,
            timezone="America/Los_Angeles",
            fetch=lambda url, *, cache=True: _sample_html(partner="Yelp", party_size=2),
        )
        self.assertTrue(result["slot_available"])

        html = _sample_html(partner="Yelp", party_size=2).replace(
            'data-bts="1798770600"', 'data-bts="1798729200"'
        )
        padded = google_reserve.availability(
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
            date="2026-12-31",
            time="7:00",
            party_size=2,
            timezone="America/Los_Angeles",
            fetch=lambda url, *, cache=True: html,
        )
        self.assertTrue(padded["slot_available"])

    def test_availability_with_date_resolves_timezone_when_omitted(self):
        calls = []

        def fake_fetch(url, *, cache=True):
            calls.append((url, cache))
            return _sample_html(partner="Yelp", party_size=2)

        google_reserve.availability(
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
            date="2027-01-02",
            time="19:00",
            party_size=2,
            fetch=fake_fetch,
        )
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[0][0].startswith("https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68?"))
        self.assertIn("ssst=2027-01-03T03%3A00%3A00.000Z", calls[1][0])

    def test_parse_reserve_html_extracts_metadata_and_slots(self):
        parsed = google_reserve.parse_reserve_html(_sample_html(partner="Yelp", party_size=4))
        self.assertEqual(parsed["merchant_id"], "owtSsTigDzA")
        self.assertEqual(parsed["merchant_name"], "Sample Spot")
        self.assertEqual(parsed["partner"], "Yelp")
        self.assertEqual(parsed["timezone"], "America/Los_Angeles")
        self.assertEqual(parsed["party_sizes"], [1, 2, 3, 4, 5, 6])
        self.assertEqual(parsed["selected_party_size"], 4)
        self.assertEqual(parsed["max_date"], "20270330T003824")
        self.assertEqual(len(parsed["slots"]), 2)
        self.assertEqual(parsed["slots"][0]["date"], "2026-12-31")
        self.assertEqual(parsed["slots"][0]["time"], "18:30")
        self.assertEqual(parsed["slots"][0]["label"], "6:30 PM")
        self.assertEqual(parsed["slots"][1]["time"], "19:00")
        self.assertEqual(parsed["slots"][1]["label"], "7:00 PM")

    def test_availability_fetches_canonical_url_with_party_size(self):
        seen = {}

        def fake_fetch(url, *, cache=True):
            seen["url"] = url
            seen["cache"] = cache
            return _sample_html(partner="Yelp", party_size=4)

        result = google_reserve.availability(
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68?source=pa&opi=123",
            party_size=4,
            lang="en",
            country="us",
            fetch=fake_fetch,
        )
        self.assertEqual(
            seen["url"],
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68?source=pa&hl=en&gl=us&ps=4",
        )
        self.assertFalse(seen["cache"])
        self.assertEqual(result["partner"], "Yelp")
        self.assertEqual(result["party_size"], 4)
        self.assertEqual(len(result["slots"]), 2)

    def test_google_maps_row_exposes_google_reserve_url(self):
        row = google_maps._row({
            "place_id": "ChIJtest",
            "name": "Sample Spot",
            "url": "https://www.google.com/maps/place/?q=place_id:ChIJtest",
            "rating": 4.4,
            "reviews": 100,
            "address": "123 Main St",
            "telephone": None,
            "lat": 37.786,
            "lng": -122.429,
            "kinds": ["Japanese restaurant"],
            "booking": ["https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68?source=pa&opi=79508299"],
        })
        self.assertEqual(
            row["google_reserve_url"],
            "https://www.google.com/maps/reserve/v/dine/c/pAKEFmq1s68",
        )


if __name__ == "__main__":
    unittest.main()
