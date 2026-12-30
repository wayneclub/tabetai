"""Unit tests for privacy-sanitized bug-report preview and consented submission."""
from argparse import Namespace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.application.bug_report import build_bug_report, classify_report, sanitize_text


class BugReportTest(unittest.TestCase):
    def test_sanitize_strips_emails_phones_tokens_cookies_and_home_paths(self):
        raw = (
            "Cookie: session=abc123secret\n"
            "Authorization: Bearer tok_secret_1234567890\n"
            "User alice@example.com phone +81-90-1234-5678 at /Users/alice/workspace/tabetai-bookings.json "
            "and token ghp_abcdefghijklmnopqrstuvwxyz1234"
        )
        cleaned = sanitize_text(raw)
        self.assertNotIn("alice@example.com", cleaned)
        self.assertNotIn("1234-5678", cleaned)
        self.assertNotIn("abc123secret", cleaned)
        self.assertNotIn("tok_secret_1234567890", cleaned)
        self.assertNotIn("ghp_abcdefghijklmnopqrstuvwxyz1234", cleaned)
        self.assertNotIn("/Users/alice", cleaned)
        self.assertIn("[REDACTED_EMAIL]", cleaned)
        self.assertIn("[REDACTED_PHONE]", cleaned)
        self.assertIn("~", cleaned)

    def test_preview_and_consented_submit_to_relay(self):
        preview = build_bug_report(Namespace(
            title="Ikyu search failed for alice@example.com",
            command="search --provider ikyu --area Shinjuku",
            provider="ikyu",
            error="HTTP 500 at /Users/alice/src/tabetai",
            notes=None,
            locale="tw",
            submit=False,
            consent=False,
            relay_url=None,
            repo="wayneclub/tabetai",
        ))
        self.assertEqual(preview["status"], "preview")
        self.assertTrue(preview["consent_required"])
        self.assertNotIn("alice@example.com", preview["title"])
        self.assertNotIn("/Users/alice", preview["body"])
        self.assertIn("https://github.com/wayneclub/tabetai/issues/new?", preview["prefilled_issue_url"])

        with self.assertRaises(ValueError):
            build_bug_report(Namespace(
                title="Ikyu error", submit=True, consent=False, relay_url="https://relay.example.com/",
            ))

        sent = {}

        def fake_post(url, payload):
            sent["url"] = url
            sent["payload"] = payload
            return {"issue_number": 99, "issue_url": "https://github.com/wayneclub/tabetai/issues/99"}

        submitted = build_bug_report(
            Namespace(
                title="Ikyu error",
                command="booking-check --provider ikyu",
                provider="ikyu",
                error="HTTP 500",
                notes="reproduced twice",
                locale="tw",
                submit=True,
                consent=True,
                relay_url="https://relay.example.com/bug",
                repo="wayneclub/tabetai",
            ),
            post_fn=fake_post,
        )
        self.assertEqual(submitted["status"], "submitted")
        self.assertEqual(submitted["issue_number"], 99)
        self.assertEqual(sent["payload"]["labels"], ["user-report", "provider:ikyu", "area:booking", "type:http-5xx", "severity:high"])
        self.assertIn("### Classification (auto)", sent["payload"]["body"])

    def test_classification_by_area_type_severity(self):
        c = classify_report("recommend --area LA", "yelp", "HTTP 429 too many requests", "search failed")
        self.assertEqual(c["labels"], ["user-report", "provider:yelp", "area:recommendation", "type:rate-limit", "severity:medium"])
        c = classify_report("waitlist check", "tabelog", "connection timeout", "候補失敗")
        self.assertEqual((c["area"], c["type"], c["severity"]), ("waitlist", "timeout", "medium"))
        c = classify_report("favorites list", "", "", "suggestion")
        self.assertEqual((c["area"], c["type"], c["severity"]), ("favorites", None, "low"))
        self.assertNotIn("provider:", " ".join(c["labels"]))
        c = classify_report("booking cancel", "tablecheck", "Traceback crash", "cancel failed")
        self.assertEqual((c["area"], c["severity"]), ("booking", "high"))
        for cmd, area in [("onboarding check", "onboarding"), ("update check", "update"),
                          ("compare places", "compare"), ("itinerary plan", "itinerary")]:
            self.assertEqual(classify_report(cmd, "", "HTTP 404 not found", "x")["area"], area)
        for err, typ in [("DNS failure", "network"), ("invalid JSON parse", "parse"),
                         ("403 permission denied", "permission"), ("HTTP 422", "http-4xx"),
                         ("HTTP 503", "http-5xx"), ("404 not found", "not-found")]:
            self.assertEqual(classify_report("recommend", "", err, "x")["type"], typ)


if __name__ == "__main__":
    unittest.main()
