"""Generated cards can carry real raster bytes without model-facing Base64."""
import base64
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.application import media
from tabetai.providers.http import PublicHTTP

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")


class InlineMediaTest(unittest.TestCase):
    def test_inflight_prefetch_is_shared_with_final_embedding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            url = "https://tblg.k-img.com/sample.png"
            summary, card, _ = self.make_summary(root, [url])
            fetch = Mock(return_value=PNG)
            with media.ImageStore(root / "_media", fetch_image=fetch, workers=2) as store:
                store.prefetch([url, url])
                media.embed_images(summary, fetch_image=fetch, store=store)
            fetch.assert_called_once_with(url)
            self.assertIn('src="data:image/png;base64,', card.read_text())

    def make_summary(self, root, urls):
        card = root / "recommend-card-1.html"
        card.write_text("".join(f'<a href="{u}"><img src="{u}" onerror="bad()"></a>' for u in urls))
        compare = root / "compare-card.html"
        compare.write_text(f'<img src="{urls[0]}">')
        summary = root / "recommend-summary.json"
        summary.write_text(json.dumps({"restaurants": [{"card_html": str(card), "photo_urls": urls}]}))
        return summary, card, compare

    def test_deduped_downloads_are_embedded_in_cards_and_compare_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            urls = [f"https://tblg.k-img.com/{i}.png" for i in range(2)]
            summary, card, compare = self.make_summary(root, urls)
            fetch = Mock(return_value=PNG)
            result = media.embed_images(summary, fetch_image=fetch)
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(result["unique_images"], 2)
            for path in (card, compare):
                html = path.read_text()
                self.assertIn('src="data:image/png;base64,', html)
                self.assertNotIn('src="https:', html)
                self.assertNotIn("onerror", html)
            self.assertNotIn("base64", summary.read_text())
            self.assertNotIn("base64", json.dumps(result))
            self.assertIn(f'href="{urls[0]}"', card.read_text())
            # Regenerating compare must reuse downloaded bytes on the final pass.
            compare.write_text(f'<img src="{urls[0]}">')
            media.embed_images(summary, fetch_image=Mock(side_effect=AssertionError("download repeated")))
            self.assertIn('src="data:image/png;base64,', compare.read_text())

    def test_background_photos_are_embedded_and_keep_the_hero_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good, bad = "https://tblg.k-img.com/good.png", "https://tblg.k-img.com/bad.png"
            summary, card, compare = self.make_summary(root, [good])
            compare.unlink()

            def page(hero, thumb):
                return (f'<div class="hero" style="height:168px;background-image:url(\'{hero}\')">'
                        f'<a href="{hero}" aria-label="photo"></a><b>#1</b></div>'
                        f'<a href="{thumb}"><div role="img" style="background-image:url(\'{thumb}\')"></div></a>')

            def fetch(url):
                if url == bad:
                    raise OSError("timeout")
                return PNG

            card.write_text(page(good, bad))
            self.assertEqual(media.embed_images(summary, fetch_image=fetch)["cards"][0]["embedded"], 1)
            document = card.read_text()
            self.assertIn("background-image:url('data:image/png;base64,", document)
            self.assertIn(f'<a href="{good}" aria-label="photo"></a>', document)
            self.assertNotIn(bad, document)

            card.write_text(page(bad, good))
            media.embed_images(summary, fetch_image=fetch)
            document = card.read_text()
            self.assertIn("background-image:none", document)
            self.assertIn("<b>#1</b>", document)
            self.assertEqual(document.count("data:image/png"), 1)

    def test_bad_and_failed_images_are_omitted_instead_of_remote_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary, card, _ = self.make_summary(Path(tmp), ["https://tblg.k-img.com/bad", "https://tblg.k-img.com/fail"])
            result = media.embed_images(summary, fetch_image=Mock(side_effect=[b"<html>Denied</html>", OSError("timeout")]))
            self.assertEqual(result["failed_images"], 2)
            self.assertNotIn("<img", card.read_text())

    def test_download_count_and_html_size_are_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary, card, _ = self.make_summary(Path(tmp), [f"https://tblg.k-img.com/{i}" for i in range(12)])
            fetch = Mock(return_value=PNG)
            with patch.object(media, "MAX_CARD_BYTES", 2 * len(PNG)):
                result = media.embed_images(summary, fetch_image=fetch)
            self.assertEqual(fetch.call_count, 5)
            self.assertLessEqual(card.read_text().count("<img"), 1)
            self.assertGreater(result["cards"][0]["omitted"], 0)

    def test_image_transport_rejects_non_image_hosts_before_network(self):
        client = PublicHTTP(allowed_hosts={"tblg.k-img.com"}, binary=True,
                            factory=Mock(side_effect=AssertionError("network called")))
        for url in ("http://tblg.k-img.com/a.jpg", "https://127.0.0.1/a.jpg",
                    "https://tblg.k-img.com.evil.invalid/a.jpg", "https://tabelog.com/"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                client.fetch(url, {})
        client.close()

    def test_existing_svg_data_is_not_preserved_and_large_downloads_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary, card, compare = self.make_summary(Path(tmp), ["https://tblg.k-img.com/large"])
            card.write_text('<img src="data:image/svg+xml;base64,PHN2Zz4=">' + card.read_text())
            result = media.embed_images(summary, fetch_image=Mock(return_value=b"x" * (media.MAX_IMAGE_BYTES + 1)))
            self.assertEqual(result["failed_images"], 1)
            self.assertNotIn("<img", card.read_text())
            self.assertNotIn("<img", compare.read_text())
