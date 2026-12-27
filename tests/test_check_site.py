import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("check_site", ROOT / "tools" / "check_site.py")
check_site = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_site)


class CheckSiteTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.site = Path(temp.name) / "site"
        shutil.copytree(ROOT / "site", self.site)
        self.index = self.site / "index.html"

    def edit(self, old, new):
        html = self.index.read_text(encoding="utf-8")
        self.assertIn(old, html)
        self.index.write_text(html.replace(old, new), encoding="utf-8")

    def test_current_site_passes(self):
        self.assertEqual(check_site.check(self.site), [])

    def test_lost_analytics_and_bing_tag_are_reported(self):
        self.edit("G-NLDEVXNTPS", "")
        self.edit("msvalidate.01", "")
        problems = " ".join(check_site.check(self.site))
        self.assertIn("Google Analytics tag", problems)
        self.assertIn("Bing verification tag", problems)

    def test_embedded_images_and_page_weight_are_reported(self):
        self.edit("</body>", '<img src="data:image/png;base64,' + "A" * 500_000 + '"></body>')
        problems = " ".join(check_site.check(self.site))
        self.assertIn("base64", problems)
        self.assertIn("limit", problems)

    def test_missing_files_are_reported(self):
        (self.site / "assets/cards.js").unlink()
        (self.site / "about/index.html").unlink()
        self.assertEqual(check_site.check(self.site),
                         ["missing file: assets/cards.js",
                          "sitemap.xml lists a missing page: /about/"])


if __name__ == "__main__":
    unittest.main()
