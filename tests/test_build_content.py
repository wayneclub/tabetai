"""README, about pages, llms.txt and homepage strings come from single sources.

Edit content/facts.json, content/readme/, i18n/readme/ or i18n/site/, then run
python3 tools/build_content.py. These tests fail when a generated file was
hand-edited, a translation lost a key, or a shared fact drifted between
surfaces.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import build_content  # noqa: E402


class GeneratedContentTest(unittest.TestCase):
    def test_generated_files_are_up_to_date(self):
        self.assertEqual(build_content.check(), [],
                         "run python3 tools/build_content.py")

    def test_every_readme_has_every_section(self):
        for lang, name in build_content.README_FILES.items():
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertEqual(text.count("\n## "), 6, name)
            self.assertIn(build_content.facts()["install_command"][lang], text, name)
            for other in build_content.README_FILES.values():
                if other != name:
                    self.assertIn(f'href="{other}"', text, name)

    def test_missing_translation_key_fails(self):
        english = build_content.readme_texts("en")
        broken = dict(build_content.readme_texts("ja"))
        del broken["why"]
        with self.assertRaises(ValueError):
            build_content.require_same_keys("readme ja", english, broken)

    def test_facts_reach_every_surface(self):
        data = build_content.facts()
        llms = (ROOT / "site/llms.txt").read_text(encoding="utf-8")
        for country in data["countries"]:
            self.assertIn(country["names"]["en"].replace("United States", "the US"), llms)
            for group in country["platforms"]:
                for name in group["names"]:
                    self.assertIn(name, llms)
        for lang in build_content.LANGS:
            folder = build_content.ABOUT_META[lang][0]
            about = (ROOT / f"site/about/{folder}index.html").read_text(encoding="utf-8")
            self.assertIn(data["install_command"][lang], about, lang)
            for country in data["countries"]:
                self.assertIn(country["names"][lang], about, lang)

    def test_install_box_hint_stays_one_line_without_stats(self):
        home = (ROOT / "site/assets/i18n.js").read_text(encoding="utf-8")
        for lang in build_content.LANGS:
            self.assertIn(build_content.facts()["install_hint"][lang], home, lang)
            self.assertIn(build_content.facts()["install_command"][lang], home, lang)


if __name__ == "__main__":
    unittest.main()
