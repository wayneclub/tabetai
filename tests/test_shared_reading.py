"""What platform clients share: one way to send a request, and one way to read a listing."""
import re
import unittest
import urllib.request
from email.message import Message
from unittest.mock import patch
from urllib.error import HTTPError

from tabetai.providers.clients import listing
from tabetai.providers.transport import reading

REQUEST = urllib.request.Request("https://demo.example/list")


class SendTest(unittest.TestCase):
    def test_a_refusal_keeps_its_status_and_the_wait_the_server_asked_for(self):
        headers = Message()
        headers["Retry-After"] = "77"

        def refuse(request, timeout):
            raise HTTPError(request.full_url, 429, "Too Many", headers, None)

        with self.assertRaises(HTTPError) as caught:
            reading.send(REQUEST, 5, refuse, "Demo", 10)
        self.assertEqual((caught.exception.code, caught.exception.msg), (429, "Demo HTTP 429"))
        self.assertEqual(caught.exception.headers["Retry-After"], "77")

    def test_an_answer_over_the_limit_is_refused_and_one_at_the_limit_is_kept(self):
        self.assertEqual(reading.send(REQUEST, 5, lambda *_: b"x" * 10, "Demo", 10), b"x" * 10)
        with self.assertRaisesRegex(ValueError, "Demo response exceeded 10 bytes"):
            reading.send(REQUEST, 5, lambda *_: b"x" * 11, "Demo", 10)

    def test_the_usual_opener_takes_the_platforms_turn_and_reads_one_byte_past_the_limit(self):
        with patch.object(reading.web, "urlopen") as urlopen:
            response = urlopen.return_value.__enter__.return_value
            reading.reader("demo", 10)(REQUEST, 5)
        urlopen.assert_called_once_with(REQUEST, 5, "demo")
        response.read.assert_called_once_with(11)

    def test_a_web_page_is_a_check_only_when_the_request_wanted_data_alone(self):
        page = b"<!DOCTYPE html><html><h1>Demo</h1></html>"
        with patch.object(reading.web, "urlopen") as urlopen, patch.object(reading, "Cooldown") as pause:
            response = urlopen.return_value.__enter__.return_value
            response.read.return_value, response.headers = page, {}
            pause.return_value.remaining.return_value = 0
            ask = reading.reader("demo", 100)
            for accept in ("text/html", "application/json, text/html, */*"):
                self.assertEqual(ask(urllib.request.Request(REQUEST.full_url, headers={"Accept": accept}), 5), page)
            pause.return_value.start.assert_not_called()
            with self.assertRaises(HTTPError) as caught:
                ask(urllib.request.Request(REQUEST.full_url, headers={"Accept": "application/json"}), 5)
            self.assertEqual(caught.exception.code, 429)
            pause.return_value.start.assert_called_once_with()


class ListingTest(unittest.TestCase):
    def test_a_place_id_comes_only_from_the_platforms_own_addresses(self):
        def ident(value):
            return listing.place_id(value, bare=re.compile(r"\d{5}").fullmatch, path=re.compile(r"/r(\d{5})").search,
                                    owns=lambda host: host == "demo.example")
        for value in ("12345", " 12345 ", "/r12345", "r12345", "https://demo.example/r12345", "https://DEMO.example/r12345"):
            self.assertEqual(ident(value), "12345", value)
        for value in (None, "", 12345, "https://evil.example/r12345", "https://u:p@demo.example/r12345", "http://[bad"):
            self.assertIsNone(ident(value), value)

    def test_an_unrated_place_never_passes_a_rating_floor(self):
        self.assertTrue(listing.passes_rating({}, None))
        self.assertFalse(listing.passes_rating({"rating": None}, 3.5))
        self.assertTrue(listing.passes_rating({"rating": 3.5}, 3.5))


if __name__ == "__main__":
    unittest.main()
