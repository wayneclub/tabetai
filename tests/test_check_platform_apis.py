"""The live check itself, without a network: what counts as changed and what as blocked."""
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import check_platform_apis as live  # noqa: E402

from tabetai.providers.registry import names  # noqa: E402
from tabetai.providers.transport.errors import status_error  # noqa: E402

GOOD = {"name": "A", "url": "https://yelp.com/biz/a", "rating": 4.5, "reviews": 9}


class CheckPlatformApisTest(TestCase):
    def check(self, *searches, detail=None):
        """The result, and how many searches it took. Each search gives rows or raises."""
        replies = list(searches)

        def search(query):
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        catalog = SimpleNamespace(search=search, detail=lambda url, locale: {"name": "A"} if detail is None else detail)
        with patch.object(live, "RETRY_AFTER", 0):
            result = live.check(SimpleNamespace(name="yelp", catalog=lambda: catalog))
        return result, len(searches) - len(replies)

    def test_every_platform_has_a_probe(self):
        self.assertEqual(set(names()) - set(live.PROBES), set())

    def test_a_good_reply_is_ok(self):
        self.assertEqual(self.check([GOOD]), (("ok", ""), 1))

    def test_a_field_missing_from_every_row_is_a_change(self):
        rows = [{**GOOD, "rating": None}]
        self.assertEqual(self.check(rows, rows), (("changed", "search lost rating"), 2))
        self.assertEqual(self.check([*rows, GOOD]), (("ok", ""), 1))

    def test_empty_lists_crashes_and_nameless_pages_are_changes(self):
        self.assertEqual(self.check([], [])[0], ("changed", "search found nothing"))
        self.assertEqual(self.check(KeyError("x"), KeyError("x"))[0], ("changed", "KeyError: 'x'"))
        self.assertEqual(self.check([GOOD], [GOOD], detail={})[0][0], "changed")

    def test_one_passing_failure_is_forgiven(self):
        self.assertEqual(self.check(TimeoutError(), [GOOD]), (("ok", ""), 2))

    def test_timeout_retries_without_reporting_schema_change(self):
        self.assertEqual(self.check(TimeoutError(), TimeoutError())[0][0], "timeout")
        self.assertEqual(self.check(TimeoutError(), [GOOD]), (("ok", ""), 2))
        self.assertEqual(self.check(TimeoutError(), [])[0][0], "changed")

    def test_a_refusal_is_blocked_and_not_repeated(self):
        self.assertEqual(self.check(status_error("", 403, "no")), (("blocked", "HTTP 403"), 1))
