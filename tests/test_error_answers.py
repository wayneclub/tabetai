"""An error tells the host what went wrong and what to do next."""
import contextlib
import io
import json
import unittest

from tabetai.application.host.host_exchange import read_reply
from tabetai.application.recommendation.retry import RecommendFailed, recommend_with_retry
from tabetai.commands.arguments import parse_args


class ErrorTest(unittest.TestCase):
    def test_a_wrong_option_is_answered_in_json(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stopped:
            parse_args(["vacancy", "--url", "u", "--date", "2020-01-01"])
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("in the past", json.loads(out.getvalue())["error"])
        self.assertNotIn("usage:", err.getvalue())

    def test_a_broken_reply_can_be_sent_again(self):
        self.assertEqual(read_reply(io.StringIO('{"summaries": {"1": "one\ntwo"}}')), {"summaries": {"1": "one\ntwo"}})
        for text in ("", '{"summaries": {"1": "a "quoted" word"}}'):
            with self.assertRaises(ValueError) as caught:
                read_reply(io.StringIO(text))
            self.assertIn("again", caught.exception.payload["next_step"])

    def test_the_next_step_survives_a_failed_search(self):
        def run():
            error = ValueError("A search needs an area")
            error.payload = {"error": "A search needs an area", "next_step": "Ask once"}
            raise error
        with self.assertRaises(RecommendFailed) as caught:
            recommend_with_retry(run)
        self.assertEqual(caught.exception.payload["next_step"], "Ask once")


if __name__ == "__main__":
    unittest.main()
