"""Which platform failures stop a release. The replies are given, so nothing is asked."""
from pathlib import Path
import sys
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import compare_platforms as compare  # noqa: E402

LAST = Path("last")


class ComparePlatformsTest(TestCase):
    def worse(self, new, old=None, again=None, known=("yelp", "naver")):
        """The platforms that stop the release, and which code was asked for what."""
        replies, asked = {compare.ROOT: [new, again], LAST: [old]}, []

        def ask(source, platforms):
            asked.append((source, platforms))
            return {name: [state, state] for name, state in replies[source].pop(0).items()}

        return set(compare.worse(LAST, ask=ask, names=lambda source: set(known))), asked

    def test_nothing_more_is_asked_when_every_platform_works_or_refuses(self):
        self.assertEqual(self.worse({"yelp": "ok", "naver": "blocked"}), (set(), [(compare.ROOT, [])]))

    def test_a_platform_that_fails_only_with_the_new_code_stops_the_release(self):
        stopped, asked = self.worse({"yelp": "changed", "naver": "ok"}, {"yelp": "ok"}, {"yelp": "changed"})
        self.assertEqual((stopped, asked), ({"yelp"}, [(compare.ROOT, []), (LAST, ["yelp"]), (compare.ROOT, ["yelp"])]))

    def test_a_platform_that_fails_with_both_does_not(self):
        self.assertEqual(self.worse({"yelp": "changed"}, {"yelp": "changed"})[0], set())

    def test_a_passing_failure_does_not(self):
        self.assertEqual(self.worse({"yelp": "changed"}, {"yelp": "ok"}, {"yelp": "ok"})[0], set())

    def test_a_new_platform_must_work(self):
        stopped, asked = self.worse({"zomato": "changed"}, again={"zomato": "changed"})
        self.assertEqual((stopped, len(asked)), ({"zomato"}, 2))


    def test_repeated_timeout_only_in_new_code_stops_release(self):
        stopped, asked = self.worse({"yelp":"timeout"}, {"yelp":"ok"}, {"yelp":"timeout"})
        self.assertEqual(stopped,{"yelp"})
        self.assertEqual(asked,[(compare.ROOT,[]),(LAST,["yelp"]),(compare.ROOT,["yelp"])])

    def test_same_timeout_or_refusal_does_not_claim_a_regression(self):
        for state in ("timeout","blocked","changed"):
            self.assertEqual(self.worse({"yelp":"timeout"},{"yelp":state})[0],set())
        self.assertEqual(self.worse({"yelp":"timeout"},{"yelp":"ok"},{"yelp":"ok"})[0],set())
