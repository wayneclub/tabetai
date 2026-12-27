"""First-run guide: shown once to new users, skipped for everyone else."""
import argparse
import html
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.application.onboarding import COPY, onboarding

INTENTS = ["preference", "seasonal", "seats_only", "waitlist", "vpoints"]


def run(directory, cmd, lang="zh-TW"):
    args = argparse.Namespace(
        onboarding_cmd=cmd, lang=lang,
        file=os.path.join(directory, "tabetai-onboarding.json"))
    return onboarding(args)


class OnboardingTest(unittest.TestCase):
    def test_new_user_sees_guide_once(self):
        with tempfile.TemporaryDirectory() as d:
            first = run(d, "check")
            self.assertTrue(first["show"])
            self.assertEqual([o["intent"] for o in first["options"]], INTENTS)
            self.assertIn("Tabi", first["greeting"])
            run(d, "seen")
            self.assertFalse(run(d, "check")["show"])

    def test_existing_user_never_sees_guide(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "tabetai-favorites.json").write_text("{}", encoding="utf-8")
            self.assertFalse(run(d, "check")["show"])

    def test_corrupt_state_never_nags(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "tabetai-onboarding.json").write_text("not json", encoding="utf-8")
            self.assertFalse(run(d, "check")["show"])

    def test_five_languages_same_shape(self):
        self.assertEqual(sorted(COPY), ["en", "ja", "ko", "zh-CN", "zh-TW"])
        for lang, copy in COPY.items():
            self.assertEqual([i for i, _ in copy["options"]], INTENTS, lang)
            self.assertTrue(all(label.strip() for _, label in copy["options"]), lang)
            vpoints = dict(copy["options"])["vpoints"]
            self.assertIn("Tabelog", vpoints, lang)  # V points are Tabelog-only, label says so
            self.assertIn("Tabi", copy["greeting"], lang)
            for name in ("Tabelog", "TableCheck", "Ikyu", "Hot Pepper"):
                self.assertIn(name, copy["greeting"], f"{lang}: {name}")

    def test_greeting_widget_holds_whole_greeting(self):
        # One widget for the entire greeting: first line with the Tabi GIF
        # inline at text size, paragraphs and bullets inside the same file.
        # A markdown image in chat text renders as a bare link, and splitting
        # widget from text makes two bubbles, so neither may come back.
        for lang in COPY:
            with tempfile.TemporaryDirectory() as d:
                first = run(d, "check", lang)
                widget = Path(first["greeting_widget"])
                self.assertTrue(widget.exists(), lang)
                page = widget.read_text(encoding="utf-8")
                self.assertIn("data:image/gif;base64,", page, lang)
                self.assertIn("height:30px", page, lang)
                self.assertIn("vertical-align:-8px", page, lang)
                self.assertNotIn("![Tabi]", page, lang)
                for name in ("Tabelog", "TableCheck", "Ikyu", "Hot Pepper"):
                    self.assertIn(name, page, f"{lang}: {name}")
                lines = [ln.strip() for ln in COPY[lang]["greeting"].split("\n")
                         if ln.strip()]
                self.assertIn(html.escape(lines[-1]), page, lang)  # closing stays inside
                self.assertIn("<li>", page, lang)

    def test_state_file_holds_no_personal_data(self):
        with tempfile.TemporaryDirectory() as d:
            run(d, "seen")
            data = json.loads(Path(d, "tabetai-onboarding.json").read_text(encoding="utf-8"))
            self.assertEqual(sorted(data), ["seen", "seen_at"])


if __name__ == "__main__":
    unittest.main()
