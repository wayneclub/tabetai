"""Generated cards can carry real raster bytes without model-facing Base64."""
import base64
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.providers.transport.errors import status_error
from tabetai.application.host import media
from tabetai.domain.values import card_photos
from tabetai.providers.transport import images
from tabetai.providers.transport.http import PublicHTTP

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")


class CardPhotoTest(unittest.TestCase):
    def test_tripadvisor_uses_full_width_then_recovers_a_missing_derivative(self):
        from tabetai.domain.values import photo_link
        base = "https://dynamic-media-cdn.tripadvisor.com/media/photo.jpg?"
        hero = base + "w=800&h=500&s=1"
        self.assertEqual(photo_link(hero), base + "w=1600&h=1000&s=1")
        fetch = Mock(side_effect=[OSError(), PNG])
        with tempfile.TemporaryDirectory() as folder:
            card = Path(folder) / "card.html"
            card.write_text(f'<img src="{hero}">')
            media.inline_files(Path(folder), [card], fetch_image=fetch)
            self.assertIn("data:image/webp", card.read_text())
            self.assertEqual([call.args[0] for call in fetch.call_args_list],
                             [hero, base + "w=300&h=300&s=1"])

    def test_all_full_width_slides_keep_the_source_size(self):
        base = "https://tblg.k-img.com/restaurant/images/Rvw/1/{}_{}aaaaaaaaaaaaaaaa.jpg"
        info = {"hero_photo_urls": [base.format("640x640_rect", i) for i in range(6)]}
        self.assertEqual(card_photos(info), info["hero_photo_urls"][:5])
        other = {"hero_photo_urls": ["https://example.com/a.jpg", "https://example.com/640x640_rect_b.jpg"]}
        self.assertEqual(card_photos(other), other["hero_photo_urls"])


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
            self.assertIn('src="data:image/webp;base64,', card.read_text())

    def test_photos_of_places_not_chosen_never_use_up_the_room_of_a_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary, _, _ = self.make_summary(root, ["https://tblg.k-img.com/chosen.png"])
            fetch = Mock(return_value=PNG)
            with media.ImageStore(root / "_media", fetch_image=fetch) as store:
                store.prefetch([f"https://tblg.k-img.com/{n}.png" for n in range(media.MAX_IMAGES + 5)])
                result = media.embed_images(summary, fetch_image=fetch, store=store)
            self.assertEqual((result["failed_images"], fetch.call_count), (0, media.MAX_IMAGES + 1))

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
                self.assertIn('src="data:image/webp;base64,', html)
                self.assertNotIn('src="https:', html)
                self.assertNotIn("onerror", html)
            self.assertNotIn("base64", summary.read_text())
            self.assertNotIn("base64", json.dumps(result))
            self.assertIn(f'href="{urls[0]}"', card.read_text())
            # Regenerating compare must reuse downloaded bytes on the final pass.
            compare.write_text(f'<img src="{urls[0]}">')
            media.embed_images(summary, fetch_image=Mock(side_effect=AssertionError("download repeated")))
            self.assertIn('src="data:image/webp;base64,', compare.read_text())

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
            self.assertIn("background-image:url('data:image/webp;base64,", document)
            self.assertIn(f'<a href="{good}" aria-label="photo"></a>', document)
            self.assertNotIn(bad, document)

            card.write_text(page(bad, good))
            media.embed_images(summary, fetch_image=fetch)
            document = card.read_text()
            self.assertIn("background-image:none", document)
            self.assertIn("<b>#1</b>", document)
            self.assertEqual(document.count("data:image/webp"), 1)

    def test_muse_default_keeps_multiple_slides_across_providers(self):
        from argparse import Namespace
        import shlex
        from tabetai.presentation.muse.recommendation import _render_card

        skill = Path(__file__).resolve().parents[1] / "integrations/muse/SKILL.md"
        command = shlex.split(next(line for line in skill.read_text().splitlines() if " recommend --detach" in line))
        limit = int(command[command.index("--photos") + 1])
        args = Namespace(lang="en", date=None, time=None, people=None, budget=None)
        urls = [f"https://tblg.k-img.com/640x640_rect_{i}.png" for i in range(5)]
        from tabetai.domain.platforms import PLATFORMS
        for provider in PLATFORMS:
            with self.subTest(provider=provider), tempfile.TemporaryDirectory() as tmp:
                row = {"name": "Shop", "url": "https://shop.example/", "provider": provider}
                card = Path(tmp) / "card.html"
                card.write_text(_render_card(1, row, {"hero_photo_urls": urls}, None, args, ""))
                fetch = Mock(return_value=PNG)
                media.inline_files(Path(tmp), [card], photos=limit, fetch_image=fetch)
                self.assertCountEqual([call.args[0] for call in fetch.call_args_list], urls)
                self.assertEqual(card.read_text().count('aria-label="photo '), 5)

    def test_every_slide_of_a_real_card_is_embedded_or_removed(self):
        from argparse import Namespace
        from tabetai.presentation.muse.recommendation import _render_card

        urls = [f"https://tblg.k-img.com/{i}.png" for i in range(4)]
        args = Namespace(lang="en", date=None, time=None, people=None, budget=None)
        course = {"name": "Course", "price_jpy": 5000, "photo_url": "https://tblg.k-img.com/course.png"}
        html = _render_card(1, {"name": "Shop", "url": "https://shop.example/", "provider": "tabelog"},
                            {"hero_photo_urls": urls, "courses": [course]}, course, args, "")
        for limit, failed, slides in ((5, None, 4), (5, urls[2], 3), (1, None, 1), (1, urls[0], 1)):
            with self.subTest(limit=limit, failed=failed), tempfile.TemporaryDirectory() as tmp:
                card = Path(tmp) / "card.html"
                card.write_text(html, encoding="utf-8")
                media.inline_files(Path(tmp), [card], photos=limit, fetch_image=lambda url: b"" if url == failed else PNG)
                shown = card.read_text(encoding="utf-8")
                self.assertNotIn("background-image:url('https:", shown)
                self.assertEqual(shown.count('aria-label="photo '), slides)
                self.assertEqual('aria-label="Course"' in shown, limit == 5)

    def test_embedded_logos_count_towards_the_card_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            card = Path(tmp) / "card.html"
            logo = "data:image/webp;base64," + "A" * media.MAX_CARD_BYTES
            card.write_text(f"<span style=\"background-image:url('{logo}')\"></span>"
                            "<div role=\"img\" style=\"background-image:url('https://tblg.k-img.com/a.png')\"></div>")
            report = media.inline_files(Path(tmp), [card], fetch_image=Mock(return_value=PNG))["cards"][0]
            self.assertEqual((report["embedded"], report["omitted"]), (0, 1))

    def test_bad_and_failed_images_are_omitted_instead_of_remote_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary, card, _ = self.make_summary(Path(tmp), ["https://tblg.k-img.com/bad", "https://tblg.k-img.com/fail"])
            result = media.embed_images(summary, fetch_image=Mock(side_effect=lambda url: b"<html>Denied</html>" if url.endswith("bad") else b""))
            self.assertEqual(result["failed_images"], 2)
            self.assertNotIn("<img", card.read_text())

    def test_a_card_whose_first_photo_fails_shows_the_next_one(self):
        first, second = "https://tblg.k-img.com/1", "https://tblg.k-img.com/2"
        for files, embedded in (({second: PNG}, 1), ({}, 0)):
            with tempfile.TemporaryDirectory() as tmp:
                summary, card, _ = self.make_summary(Path(tmp), [first, second])

                def fetch(url):
                    if url not in files:
                        raise OSError("timeout")
                    return files[url]
                result = media.embed_images(summary, fetch_image=fetch, photos=1)
                self.assertEqual(result["cards"][0]["embedded"], embedded)
                self.assertEqual(card.read_text().count("data:image/webp"), embedded)

    def test_the_only_photo_is_asked_for_once_more(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary, card, _ = self.make_summary(Path(tmp), ["https://tblg.k-img.com/1"])
            media.embed_images(summary, fetch_image=Mock(side_effect=[OSError("timeout"), PNG]), photos=1)
            self.assertEqual(card.read_text().count("data:image/webp"), 1)

    def test_download_count_and_html_size_are_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary, card, _ = self.make_summary(Path(tmp), [f"https://tblg.k-img.com/{i}" for i in range(12)])
            fetch = Mock(return_value=PNG)
            with patch.object(media, "MAX_CARD_BYTES", 2 * len(PNG)):
                result = media.embed_images(summary, fetch_image=fetch)
            self.assertEqual(fetch.call_count, 5)
            self.assertLessEqual(card.read_text().count("<img"), 1)
            self.assertGreater(result["cards"][0]["omitted"], 0)

    def test_whole_card_file_stays_under_the_host_limit(self):
        # The chat host refuses a widget of about 1 MiB, markup included.
        jpeg = b"\xff\xd8\xff" + b"x" * 200_000 + b"\xff\xd9"
        with tempfile.TemporaryDirectory() as tmp:
            summary, card, _ = self.make_summary(Path(tmp), [f"https://tblg.k-img.com/{i}.jpg" for i in range(5)])
            card.write_text("<p>" + "m" * 200_000 + "</p>" + card.read_text())
            with patch.object(media, "card_webp", return_value=b"RIFF0000WEBPVP8L" + b"x" * 200_000):
                result = media.embed_images(summary, fetch_image=Mock(return_value=jpeg))
            self.assertLess(card.stat().st_size, 1_000_000)
            self.assertEqual(result["cards"][0]["embedded"], 2)
            self.assertEqual(result["cards"][0]["omitted"], 3)
            # A second pass must not count the embedded photos twice.
            before = card.read_text()
            media.embed_images(summary, fetch_image=Mock(return_value=jpeg))
            self.assertEqual(card.read_text(), before)

    def test_missing_small_photo_uses_the_large_one_but_a_refusal_stops(self):
        base = "https://tblg.k-img.com/restaurant/images/Rvw/1/{}_rect_aaaaaaaaaaaaaaaa.jpg"
        small, large = base.format("320x320"), base.format("640x640")
        client = Mock()
        client.fetch.side_effect = [status_error(small, 404, "gone", None), PNG]
        with patch.object(images, "image_client", client):
            self.assertEqual(images.fetch_image(small), PNG)
            self.assertEqual([c.args[0] for c in client.fetch.call_args_list], [small, large])
            for status in (403, 429):
                client.fetch.reset_mock()
                client.fetch.side_effect = status_error(small, status, "no", None)
                with self.assertRaises(HTTPError):
                    images.fetch_image(small)
                self.assertEqual(client.fetch.call_count, 1)

    def test_a_photo_with_a_chinese_file_name_is_fetched(self):
        client = Mock()
        client.fetch.return_value = PNG
        with patch.object(images, "image_client", client):
            images.fetch_image("https://inline.imgix.net/a:b_\u5927\u66dc7.jpg?w=640")
            images.fetch_image("https://img.example/a%20b.jpg?x=1&y=(2)")
        self.assertEqual([c.args[0] for c in client.fetch.call_args_list],
                         ["https://inline.imgix.net/a:b_%E5%A4%A7%E6%9B%9C7.jpg?w=640", "https://img.example/a%20b.jpg?x=1&y=(2)"])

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


class LosslessCardTest(unittest.TestCase):
    def test_distinct_photos_encode_together_and_reuse_the_cache(self):
        from io import BytesIO
        from threading import Barrier
        from PIL import Image
        from tabetai.application.host.card_image import card_webp

        gate = Barrier(2, timeout=5)
        def encode(data, **options):
            gate.wait()
            return card_webp(data, **options)

        def fetch(url):
            buf = BytesIO()
            Image.new("RGB", (10, 10), url.rsplit("/", 1)[1]).save(buf, "PNG")
            return buf.getvalue()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "card.html"
            original = '<img src="https://example.org/red"><img src="https://example.org/blue">'
            path.write_text(original)
            with patch.object(media, "card_webp", side_effect=encode) as encoder:
                media.inline_files(root, [path], fetch_image=fetch)
                self.assertEqual(encoder.call_count, 2)
                encoded = path.read_text()
                for piece, color in zip(encoded.split("base64,")[1:], [(255, 0, 0), (0, 0, 255)], strict=True):
                    payload = base64.b64decode(piece.split('"')[0])
                    self.assertEqual(payload[12:16], b"VP8L")
                    with Image.open(BytesIO(payload)) as decoded:
                        self.assertEqual(decoded.getpixel((0, 0)), color)
                path.write_text(original)
                media.inline_files(root, [path], fetch_image=Mock(side_effect=AssertionError("repeat")))
                self.assertEqual(path.read_text(), encoded)
                self.assertEqual(encoder.call_count, 2)

    def test_camera_trailer_is_removed_before_embedding(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "card.html"
            path.write_text('<img src="https://ugc-images.catchtable.co.kr/shop/manager/images/x">')
            media.inline_files(folder, [path], fetch_image=lambda _: PNG + b"extra metadata" + b"SEFT")
            self.assertIn("data:image/webp", path.read_text())
            self.assertEqual(next((folder / "_media").glob("*.img")).read_bytes(), PNG)
