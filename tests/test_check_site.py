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

    def test_lost_layout_shift_guard_is_reported(self):
        self.edit("html[data-theme] #introExtra>p{display:none}", "")
        problems = " ".join(check_site.check(self.site))
        self.assertIn("no-JavaScript copy hidden on phones", problems)

    def test_missing_files_are_reported(self):
        (self.site / "assets/cards.js").unlink()
        (self.site / "about/index.html").unlink()
        problems = check_site.check(self.site)
        self.assertIn("missing file: assets/cards.js", problems)
        self.assertIn("sitemap.xml lists a missing page: /about/", problems)

    def test_broken_internal_link_is_reported(self):
        self.edit('href="/about/"', 'href="/about-gone/"')
        problems = check_site.check(self.site)
        self.assertTrue(any("missing path: /about-gone/" in p for p in problems),
                        problems)

    def test_missing_preview_image_is_reported(self):
        self.edit("social-preview-v3-1280x640.png", "social-preview-gone.png")
        problems = check_site.check(self.site)
        self.assertTrue(any("social-preview-gone.png" in p for p in problems),
                        problems)

    def test_social_preview_wordmark_is_outlined(self):
        # The deploy runner has no CJK font; live <text> in the social
        # preview SVG renders there as tofu boxes. Keep it outlined.
        svg = (ROOT / "site/assets/brand/social-preview-1280x640.svg").read_text(
            encoding="utf-8")
        self.assertNotIn("<text ", svg)

    def test_sitemap_lists_changelog_pages(self):
        # Changelog pages are deploy-generated and absent here, but listed
        # in sitemap.xml (2026-12-30) so crawlers find all six languages.
        sitemap = (self.site / "sitemap.xml").read_text(encoding="utf-8")
        for path in ("changelog/", "changelog/zh-cn/", "changelog/en/",
                     "changelog/ja/", "changelog/ko/",
                     "changelog/es/"):
            self.assertIn(f"<loc>https://tabetai.wayneclub.com/{path}</loc>",
                          sitemap)
        self.assertEqual(check_site.check(self.site), [])

    def test_privacy_routes_and_metadata_are_checked_before_publish(self):
        page = self.site / "privacy" / "en" / "index.html"
        html = page.read_text(encoding="utf-8")
        page.write_text(html.replace('<link rel="canonical" href="https://tabetai.wayneclub.com/privacy/en/">', ""), encoding="utf-8")
        self.assertIn("/privacy/en/ lost: localized canonical URL", check_site.check(self.site))
        page.unlink()
        self.assertIn("missing privacy page: /privacy/en/", check_site.check(self.site))

    def test_missing_localized_privacy_href_in_js_is_checked(self):
        path = self.site / "assets/i18n.js"
        js = path.read_text(encoding="utf-8")
        path.write_text(js.replace('"privacyHref": "/privacy/ja/"', '"privacyHref": "/#privacy"'), encoding="utf-8")
        self.assertIn("assets/i18n.js lost: localized privacy links", check_site.check(self.site))

    def test_privacy_gateway_and_fixed_urls_are_checked(self):
        gateway = self.site / "privacy" / "index.html"
        text = gateway.read_text(encoding="utf-8")
        gateway.write_text(text.replace('data-privacy-gateway', ""), encoding="utf-8")
        self.assertIn("/privacy/ lost: locale gateway with static fallback", check_site.check(self.site))
        fixed = self.site / "privacy" / "zh-tw" / "index.html"
        text = fixed.read_text(encoding="utf-8")
        fixed.write_text(text.replace("</body>", '<details class="lang-dd"></details></body>'), encoding="utf-8")
        self.assertIn("/privacy/zh-tw/ contains privacy locale controls", check_site.check(self.site))

    def test_deploy_generated_paths_are_not_broken_links(self):
        # favicon.ico, the logo PNGs, the social preview and /changelog/ are
        # written during the deploy, so their absence here is not a 404.
        self.assertFalse((self.site / "favicon.ico").exists())
        self.assertFalse((self.site / "changelog").exists())
        self.assertEqual(check_site.broken_links(self.site), [])


if __name__ == "__main__":
    unittest.main()
