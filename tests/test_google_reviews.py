"""Offline tests for Google Maps review envelope validation and aggregation.

All fixtures are completely fictional. No network calls, cookies, or real review text.
"""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai import cli
from tabetai.domain.google_reviews import (
    MAX_ENVELOPE_BYTES,
    MAX_REVIEWS,
    ReviewEnvelopeError,
    parse_review_envelope,
    relative_time_bucket,
)


def make_review(
    rating=5,
    relative_time_text="2 個月前",
    text="架空のコメントです。",
    **more,
):
    return {
        "rating": rating,
        "relative_time_text": relative_time_text,
        "edited": False,
        "text": text,
        "text_truncated": False,
        "expanded": True,
        "translated": False,
        **more,
    }


def make_envelope(reviews=None, **more):
    base = {
        "source": "google_maps",
        "purpose": "reviews_deep_read",
        "page_url": "https://www.google.com/maps/place/Fictional+Bar",
        "place": {"name": "架空バー", "rating": 4.5, "review_count": 120},
        "captured_at": "2026-12-27T00:00:00Z",
        "login_state": "signed_in",
        "scroll_rounds": 2,
        "reviews": reviews if reviews is not None else [make_review(text=f"架空の投稿 {i}") for i in range(20)],
        "completeness": {"target": 20, "reached_end": False},
    }
    base.update(more)
    return base


class RelativeTimeBucket(unittest.TestCase):
    def test_buckets_across_languages_and_edited_prefix(self):
        cases = [
            ("剛剛", "1m"),
            ("3 天前", "1m"),
            ("2 週間前", "1m"),
            ("1 month ago", "1m"),
            ("2 個月前", "3m"),
            ("上次編輯：3 個月前", "3m"),
            ("Edited 5 months ago", "1y"),
            ("1 年前", "1y"),
            ("2 years ago", "older"),
            ("3년 전", "older"),
            ("不詳的時間", "unknown"),
            ("", "unknown"),
        ]
        for label, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(relative_time_bucket(label), expected)


class Validation(unittest.TestCase):
    def test_rejects_bad_source_purpose_host_and_oversize(self):
        with self.assertRaises(ReviewEnvelopeError) as ctx:
            parse_review_envelope(json.dumps(make_envelope(source="other")))
        self.assertEqual(ctx.exception.code, "envelope_invalid_source")

        with self.assertRaises(ReviewEnvelopeError) as ctx:
            parse_review_envelope(json.dumps(make_envelope(purpose="wrong")))
        self.assertEqual(ctx.exception.code, "envelope_invalid_purpose")

        with self.assertRaises(ReviewEnvelopeError) as ctx:
            parse_review_envelope(json.dumps(make_envelope(page_url="https://evil.example/maps")))
        self.assertEqual(ctx.exception.code, "envelope_host_rejected")

        with self.assertRaises(ReviewEnvelopeError) as ctx:
            parse_review_envelope(json.dumps(make_envelope(page_url="http://www.google.com/maps")))
        self.assertEqual(ctx.exception.code, "envelope_host_rejected")

        with self.assertRaises(ReviewEnvelopeError) as ctx:
            parse_review_envelope("{" + ("a" * MAX_ENVELOPE_BYTES) + "}")
        self.assertEqual(ctx.exception.code, "envelope_too_large")

    def test_drops_secrets_and_pii_and_never_echoes_raw_text(self):
        env = make_envelope(
            cookie="SECRET_COOKIE=abc",
            token="SECRET_TOKEN=xyz",
            reviews=[
                make_review(
                    text=f"FICTIONAL_RAW_TEXT_{i}",
                    author="SECRET_AUTHOR",
                    avatar_url="https://example.invalid/avatar.png",
                    profile_url="https://example.invalid/profile",
                    subratings={"food": 5, "service": 4, "atmosphere": 5},
                )
                for i in range(20)
            ],
        )
        result = parse_review_envelope(json.dumps(env))
        dumped = json.dumps(result, ensure_ascii=False)
        for forbidden in ("SECRET_COOKIE", "SECRET_TOKEN", "SECRET_AUTHOR", "avatar.png", "FICTIONAL_RAW_TEXT"):
            self.assertNotIn(forbidden, dumped)
        self.assertFalse(result["raw_envelope_stored"])
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["deep_read_complete"])


class Aggregation(unittest.TestCase):
    def test_deduplicates_and_caps_at_thirty(self):
        dup = make_review(rating=4, relative_time_text="1 週間前", text="同じ架空レビュー")
        reviews = [dup, dup] + [make_review(text=f"別レビュー {i}") for i in range(40)]
        result = parse_review_envelope(json.dumps(make_envelope(reviews=reviews)))
        self.assertEqual(result["completeness"]["duplicates_removed"], 1)
        self.assertEqual(result["completeness"]["collected"], MAX_REVIEWS)
        self.assertEqual(result["completeness"]["stop_reason"], "max_reached")

    def test_degrades_truncated_and_translated_without_original(self):
        reviews = [
            make_review(text="水果調酒很好喝", text_truncated=True, expanded=False),
            make_review(text="水果調酒很推薦", translated=True, original_text=""),
            make_review(
                text="翻譯內容",
                translated=True,
                original_text="フルーツカクテルとカレーが美味しい",
                subratings={"food": 5, "service": 3, "atmosphere": 4},
            ),
        ] + [make_review(text=f"普通評論 {i}", relative_time_text="1 週間前") for i in range(17)]
        result = parse_review_envelope(json.dumps(make_envelope(reviews=reviews)))
        comp = result["completeness"]
        self.assertEqual(comp["truncated_unexpanded_count"], 1)
        self.assertEqual(comp["translated_without_original_count"], 1)
        self.assertEqual(comp["original_count"], 1)
        self.assertEqual(result["aggregates"]["subratings_avg"]["food"], {"avg": 5.0, "count": 1})
        self.assertEqual(result["aggregates"]["subratings_avg"]["service"], {"avg": 3.0, "count": 1})
        self.assertIn("recent_rating_avg", result["aggregates"])

    def test_failure_and_partial_states(self):
        signed_out = make_envelope(
            login_state="signed_out",
            reviews=[make_review(text=f"short {i}") for i in range(5)],
        )
        r_out = parse_review_envelope(json.dumps(signed_out))
        self.assertEqual(r_out["status"], "login_required")
        self.assertFalse(r_out["deep_read_complete"])

        partial = make_envelope(
            reviews=[make_review(text=f"p {i}") for i in range(10)],
            completeness={"target": 20, "reached_end": False},
        )
        r_partial = parse_review_envelope(json.dumps(partial))
        self.assertEqual(r_partial["status"], "partial")
        self.assertFalse(r_partial["deep_read_complete"])

        small_end = make_envelope(
            reviews=[make_review(text=f"s {i}") for i in range(8)],
            completeness={"target": 20, "reached_end": True},
        )
        r_end = parse_review_envelope(json.dumps(small_end))
        self.assertEqual(r_end["status"], "ok")
        self.assertEqual(r_end["completeness"]["stop_reason"], "reached_end")

        for state in ("login_declined", "blocked", "layout_changed"):
            res = parse_review_envelope(json.dumps(make_envelope(stop_reason=state, reviews=[])))
            self.assertEqual(res["status"], state)


class CliAndStrings(unittest.TestCase):
    def test_cli_google_reviews_envelope_stdin(self):
        payload = json.dumps(make_envelope())
        buf = io.StringIO()
        with patch.object(sys, "stdin", io.StringIO(payload)), redirect_stdout(buf):
            cli.main(["google-reviews", "--envelope-stdin", "--target", "20"])
        out = json.loads(buf.getvalue())
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["completeness"]["collected"], 20)
        self.assertFalse(out["raw_envelope_stored"])

    def test_five_language_prompts_have_no_technical_jargon(self):
        strings = json.loads((ROOT / "src/tabetai/localization/locale/strings.json").read_text(encoding="utf-8"))
        for lang in ("zh-TW", "zh-CN", "en", "ja", "ko"):
            pack = strings["I18N"][lang]
            for key in ("google_reviews_login_prompt", "google_reviews_login_yes", "google_reviews_login_no", "google_reviews_read_note"):
                val = pack.get(key, "")
                self.assertTrue(val, f"missing {key} for {lang}")
                for jargon in ("cookie", "session", "connector", "api", "crawler", "爬蟲", "爬虫"):
                    self.assertNotIn(jargon, val.lower())

    def test_card_shows_google_review_read_note_only_when_deep_read_complete(self):
        import argparse
        from tabetai.presentation.muse.recommendation import _render_card

        row = {"name": "架空亭", "url": "https://example.invalid/", "rating": 3.61, "reviews": 120}
        args = argparse.Namespace(lang="zh-TW", date=None, time=None, people=None, budget=None, meal="dinner")
        base_google = {
            "url": "https://www.google.com/maps/search/?api=1&query=x",
            "rating": 4.5,
            "reviews": 386,
        }
        deep = {**base_google, "deep_read_complete": True, "completeness": {"collected": 28}}
        html_deep = _render_card(1, row, {"google": deep}, None, args, "", None, [])
        self.assertIn("參考最近 28 則 Google 評論", html_deep)
        html_basic = _render_card(1, row, {"google": {**base_google, "deep_read_complete": False}}, None, args, "", None, [])
        self.assertNotIn("參考最近", html_basic)


if __name__ == "__main__":
    unittest.main()
