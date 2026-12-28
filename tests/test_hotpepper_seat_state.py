"""What the Hot Pepper booking check means for a scheduled meal."""
import unittest
from unittest.mock import patch

from tabetai.providers.adapters import hotpepper

VENUE = {"url": "https://www.hotpepper.jp/strJ000000001/"}


class SeatStateTest(unittest.TestCase):
    def state(self, **answer):
        with patch.object(hotpepper, "booking_check", return_value=answer) as check:
            found = hotpepper.HotPepperCatalog().seat_state(VENUE, "2030-03-04", 3, "tw", "19:00")
        asked = check.call_args.args[0]
        self.assertEqual((VENUE["url"], "2030-03-04", 3, "19:00"), (asked.url, asked.date, asked.people, asked.time))
        return found

    def test_every_answer(self):
        for status, mark, state in (("available", "◎", "open"), ("unavailable", "×", "sold_out"), ("unavailable", "休", "no_booking_day"),
                                    ("not_open_yet", None, "not_open_yet"), ("phone_only", "TEL", "no_booking_day"),
                                    # Closed here, but another platform may sell it.
                                    ("unsupported", None, None),
                                    # The day has seats, but this time is not proven.
                                    ("date_only", "◎", None), ("request_only", "□", None), ("unknown", None, None), ("failed", None, None)):
            with self.subTest(status=status, mark=mark):
                self.assertEqual(state, self.state(availability_status=status, calendar_mark=mark))


if __name__ == "__main__":
    unittest.main()
