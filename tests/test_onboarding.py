"""First-run guide: shown once to new users, skipped for everyone else."""
import argparse
import fnmatch
import html
import re
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.application.onboarding import COPY, onboarding

INTENTS = ["preference", "seasonal", "bookable_waitlist", "favorites", "faq"]
NOTE_MARKERS = {  # currently supporting Japan, Korea, Taiwan and the US
    "zh-TW": ("日本", "韓國", "台灣", "美國"),
    "zh-CN": ("日本", "韩国", "台湾", "美国"),
    "en": ("Japan", "Korea", "Taiwan", "US"),
    "ja": ("日本", "韓国", "台湾", "アメリカ"),
    "ko": ("일본", "한국", "대만", "미국"),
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
            self.assertIn("Q&A", labels["faq"], lang)  # permission-card help, last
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
        self.assertIn("只推現在訂得到的", labels["bookable_waitlist"])  # bookable first
        self.assertIn("候補盯位", labels["bookable_waitlist"])          # full shop, watch it
        self.assertIn("允許卡", labels["faq"])                          # first-search help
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

    def test_install_copy_list_covers_every_asset(self):
        # The greeting GIF ships as .gif.b64 under integrations/muse/assets;
        # the INSTALL copy list once named only *.svg + *.json, so installed
        # skills silently lost the GIF and greeting_widget came back null.
        # Every asset file must match a copy pattern in INSTALL.md.
        install = (ROOT / "INSTALL.md").read_text(encoding="utf-8")
        patterns = re.findall(r"assets/tabi/(\*\.[A-Za-z0-9.]+)", install)
        self.assertTrue(patterns, "no asset copy patterns in INSTALL.md")
        assets = sorted((ROOT / "integrations/muse/assets/tabi").iterdir())
        self.assertTrue(assets)
        for asset in assets:
            self.assertTrue(
                any(fnmatch.fnmatch(asset.name, p) for p in patterns),
                f"{asset.name} not covered by INSTALL copy patterns {patterns}")
        # The bundle builder is the other install path; it must carry the
        # whole assets tree too, not a pattern list that can drift.
        builder = (ROOT / "tools/build_skill_bundle.py").read_text(encoding="utf-8")
        self.assertIn('"assets"', builder)

    def test_install_shows_guide_right_after_installing(self):
        # A new user sees the guide in the install conversation itself,
        # not only after calling Tabi in a new one; existing users
        # (show: false) are not nagged.
        install = (ROOT / "INSTALL.md").read_text(encoding="utf-8")
        for marker in ("After installing: show the first-run guide",
                       "onboarding check", "onboarding seen",
                       "greeting_widget", "show: false",
                       "widget.create_html_file_widget",
                       "muse.create_options"):
            self.assertIn(marker, install, marker)

    def test_state_file_holds_no_personal_data(self):
        with tempfile.TemporaryDirectory() as d:
            run(d, "seen")
            data = json.loads(Path(d, "tabetai-onboarding.json").read_text(encoding="utf-8"))
            self.assertEqual(sorted(data), ["seen", "seen_at"])


if __name__ == "__main__":
    unittest.main()
