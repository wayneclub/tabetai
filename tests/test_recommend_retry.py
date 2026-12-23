"""Recommendation retry cap: at most 3 attempts, then report the reason."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.providers.transport.errors import status_error
from tabetai.application.recommendation import (MAX_RECOMMEND_ATTEMPTS,
                                                RecommendFailed,
                                                recommend_with_retry)

NO_SLEEP = lambda _: None


def http_error(code):
    return status_error("https://tabelog.com/", code, "failed", None)


class RecommendRetryTest(unittest.TestCase):
    def test_succeeds_after_transient_failure(self):
        calls = []

        def run():
            calls.append(1)
            if len(calls) < 3:
                raise OSError("connection reset")
            return {"ok": True}

        self.assertEqual(recommend_with_retry(run, sleep=NO_SLEEP), {"ok": True})
        self.assertEqual(len(calls), 3)

    def test_stops_at_three_attempts_and_reports_reason(self):
        calls = []

        def run():
            calls.append(1)
            raise TimeoutError("timed out")

        with self.assertRaises(RecommendFailed) as ctx:
            recommend_with_retry(run, sleep=NO_SLEEP)
        self.assertEqual(len(calls), MAX_RECOMMEND_ATTEMPTS)
        payload = ctx.exception.payload
        self.assertEqual(payload["attempts"], 3)
        self.assertEqual(payload["max_attempts"], 3)
        self.assertTrue(payload["retry_exhausted"])
        self.assertEqual(payload["failure_reason"], "timed out")
        self.assertEqual(len(payload["errors"]), 3)

    def test_http_5xx_retried_but_403_429_hard_stop(self):
        for code, expected_calls in ((503, 3), (403, 1), (429, 1), (401, 1)):
            calls = []

            def run(code=code):
                calls.append(1)
                raise http_error(code)

            with self.assertRaises(RecommendFailed) as ctx:
                recommend_with_retry(run, sleep=NO_SLEEP)
            self.assertEqual(len(calls), expected_calls, code)
            self.assertEqual(ctx.exception.payload["attempts"], expected_calls)

    def test_validation_error_not_retried(self):
        calls = []

        def run():
            calls.append(1)
            raise ValueError("bad area")

        with self.assertRaises(RecommendFailed) as ctx:
            recommend_with_retry(run, sleep=NO_SLEEP)
        self.assertEqual(len(calls), 1)
        self.assertFalse(ctx.exception.payload["retry_exhausted"])
        self.assertEqual(ctx.exception.payload["failure_reason"], "bad area")

    def test_attempt_cap_cannot_be_raised(self):
        calls = []

        def run():
            calls.append(1)
            raise OSError("down")

        with self.assertRaises(RecommendFailed):
            recommend_with_retry(run, max_attempts=99, sleep=NO_SLEEP)
        self.assertEqual(len(calls), 3)


if __name__ == "__main__":
    unittest.main()
