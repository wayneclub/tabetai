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

INTENTS = ["preference", "seasonal", "seats_only", "waitlist", "favorites"]
NOTE_MARKERS = {  # currently supporting the US and Japan, per language
    "zh-TW": ("美國", "日本"), "zh-CN": ("美国", "日本"),
    "en": ("US", "Japan"), "ja": ("アメリカ", "日本"),
    "ko": ("미국", "일본"),
}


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
            self.assertEqual(first["note"], COPY["zh-TW"]["note"])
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
            labels = dict(copy["options"])
            self.assertIn("19:00", labels["waitlist"], lang)  # concrete detail, not general
            self.assertIn("Tabi", copy["greeting"], lang)
            # Platforms differ by country (Tabelog and friends are Japan),
            # so the greeting names none and never fixes a count.
            for name in ("Tabelog", "TableCheck", "Ikyu", "Hot Pepper"):
                self.assertNotIn(name, copy["greeting"], f"{lang}: {name}")
            # Supported-country note lives outside the greeting, in its
            # own field the host shows as one small line after the options.
            self.assertNotIn(copy["note"], copy["greeting"], lang)
            for marker in NOTE_MARKERS[lang]:
                self.assertIn(marker, copy["note"], f"{lang}: {marker}")
                self.assertNotIn(marker, copy["greeting"], f"{lang}: {marker}")

    def test_greeting_does_not_repeat_the_options(self):
        # Bullets cover automatic behavior only; the five scenarios below
        # must not be re-explained in the greeting (zh-TW pins the wording).
        greeting = COPY["zh-TW"]["greeting"]
        for repeated in ("幫你盯著", "這季節、這個地方什麼最好吃",
                         "先跟我說你不吃什麼", "只推訂得到的"):
            self.assertNotIn(repeated, greeting)
        labels = dict(COPY["zh-TW"]["options"])
        self.assertIn("不要候補", labels["seats_only"])   # book now, no waiting
        self.assertIn("背景盯著", labels["waitlist"])      # full shop, watch it
        self.assertIn("自動避開", labels["preference"])    # remembered limits
        self.assertIn("收藏", labels["favorites"])          # saved shop, nearby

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
                    self.assertNotIn(name, page, f"{lang}: {name}")
                self.assertNotIn(COPY[lang]["note"], page, lang)  # note stays out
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
