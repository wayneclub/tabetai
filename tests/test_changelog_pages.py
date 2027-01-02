"""The website lists each published version in six languages, and nothing that is not published."""
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import changelog_pages  # noqa: E402
from tabetai.application.update_check import NOTICE  # noqa: E402


def entry(version, day):
    lines = "\n".join(f"Summary ({lang}): {version} <{lang}>" for lang in NOTICE)
    return f"## [{version}] - {day}\n\n{lines}\n\n### Fixed\n\n- A bug.\n\n"


CHANGELOG = ("# Changelog\n\n## [Unreleased]\n\n- Secret plan.\n\n"
             + entry("1.10.0", "2027-02-03") + entry("1.9.0", "2027-01-02"))


class ChangelogPagesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.site = Path(folder.name) / "site"
        shutil.copytree(ROOT / "site" / "about", self.site / "about")

    def build(self, *tags):
        changelog_pages.build(self.site, CHANGELOG, tags)
        return {lang: (self.site / "changelog" / folder / "index.html").read_text(encoding="utf-8")
                for lang, folder in changelog_pages.FOLDERS.items()}

    def test_every_language_shows_its_own_summary_newest_first(self):
        pages = self.build("v1.9.0", "v1.10.0")
        self.assertEqual(set(pages), set(NOTICE))
        for lang, html in pages.items():
            self.assertEqual(re.findall(r"<p>(1\.\S+ &lt;.*?&gt;)", html),
                             [f"1.10.0 &lt;{lang}&gt;", f"1.9.0 &lt;{lang}&gt;"])
            self.assertIn('<time datetime="2027-02-03">', html)
            self.assertIn("/releases/tag/v1.10.0", html)

    def test_each_entry_shows_group_counts_and_the_full_notes(self):
        pages = self.build("v1.9.0")
        self.assertIn("<span>修正 1</span>", pages["zh-TW"])
        self.assertIn("<span>Fixed 1</span>", pages["en"])
        for html in pages.values():
            self.assertIn('<details class="cl-details">', html)
            self.assertIn("<li>A bug.</li>", html)

    def test_a_version_without_a_release_stays_hidden(self):
        html = self.build("v1.9.0")["en"]
        self.assertNotIn("1.10.0", html)
        self.assertNotIn("Secret plan", html)

    def test_before_the_first_release_the_page_says_so(self):
        for lang, html in self.build().items():
            self.assertIn(changelog_pages.TEXT[lang]["empty"], html)
            self.assertNotIn("<time", html)

    def test_a_release_missing_from_the_changelog_stops_the_build(self):
        with self.assertRaises(ValueError):
            self.build("v9.9.9")

    def test_links_and_metadata_belong_to_this_page(self):
        for lang, html in self.build("v1.9.0").items():
            folder = changelog_pages.FOLDERS[lang]
            path = f"/changelog/{folder}"
            self.assertIn(f'<link rel="canonical" href="https://tabetai.wayneclub.com{path}">', html)
            self.assertEqual(html.count(f"<title>{changelog_pages.TEXT[lang]['title']}"), 1)
            self.assertNotIn("wayneclub.com/about/", html)
            self.assertNotIn('href="#faq"', html)
            self.assertIn(f'href="/about/{folder}#faq"', html)
            self.assertIn(f'href="/privacy/{folder or "zh-tw/"}"', html)
            self.assertIn('class="lang-dd"', html)
            self.assertNotIn('href="/#privacy"', html)
            self.assertRegex(html, rf'<a href="{path}" lang="[^"]+" hreflang="[^"]+" aria-current="page">')
            self.assertIn(f'<a href="{path}" aria-current="page">', html.split("<footer>")[1])

    def test_the_site_links_to_the_page_in_every_language(self):
        # Homepage strings (including the footer links) live in the generated i18n.js.
        home = ((ROOT / "site/index.html").read_text(encoding="utf-8")
                + (ROOT / "site/assets/i18n.js").read_text(encoding="utf-8"))
        for folder in changelog_pages.FOLDERS.values():
            link = f'<a href="/changelog/{folder}">'
            self.assertTrue(link in home or link.replace('"', '\\"') in home, link)
            self.assertIn(link, (ROOT / "site/about" / folder / "index.html").read_text(encoding="utf-8"))

    def test_a_release_updates_the_website(self):
        release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        self.assertLess(release.index("gh release create"), release.index("gh workflow run pages.yml"))
        self.assertIn("actions: write", release)
        self.assertIn("tools/changelog_pages.py", (ROOT / ".github/workflows/pages.yml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
