"""Deterministic local menu visual preparation without an OCR/model/network."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))
from tabetai.application.menu_muse_assets import prepare_menu_muse_assets, continue_menu_muse_assets


def source(path, source_id="a", url="https://example.invalid/menu.png?locale=zh-TW"):
    return {"path": str(path), "source_id": source_id, "source_url": url}


def make_image(path, size=(2500, 3400)):
    im = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(im)
    # Distinct regions make coverage and dedup behavior deterministic.
    for y in range(0, size[1], 90):
        for x in range(0, size[0], 100):
            draw.rectangle((x, y, min(x+80, size[0]-1), min(y+60, size[1]-1)),
                           fill=((x//100*13)%255, (y//90*7)%255, (x+y)%255))
    im.save(path)


class MenuMuseAssetsTest(unittest.TestCase):
    def test_batch_geometry_continuation_and_provenance(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            path, alias = base/"menu.png", base/"copy.png"
            make_image(path)
            alias.write_bytes(path.read_bytes())
            root = base/"run"
            urls = ["https://example.invalid/menu?a=1", "https://example.invalid/another#menu"]
            first = prepare_menu_muse_assets([source(path, "a", urls[0]), source(alias, "b", urls[1])], root, batch_size=4)
            self.assertEqual(len(first["assets"]), 4)
            self.assertEqual(first["total_assets"], 9)
            self.assertFalse(first["auto_publish"])
            self.assertFalse(first["complete"])
            self.assertEqual(len(first["source_groups"]), 1)
            self.assertEqual(len(first["page_hashes"][first["source_groups"][0]["content_sha256"]]), 1)
            self.assertEqual(first["page_hashes"][first["source_groups"][0]["content_sha256"]][0]["page"], 1)
            second = continue_menu_muse_assets(root, first["continuation"])
            third = continue_menu_muse_assets(root, second["continuation"])
            self.assertEqual([len(b["assets"]) for b in (first, second, third)], [4,4,1])
            self.assertIsNone(third["continuation"])
            self.assertEqual(first["page_hashes"], third["page_hashes"])
            repeated = prepare_menu_muse_assets([source(path, "new", "https://example.invalid/new")], base/"repeat")
            self.assertEqual(first["page_hashes"], repeated["page_hashes"])
            tiles = [a for b in (first, second, third) for a in b["assets"]]
            self.assertEqual(len({a["content_sha256"] for a in tiles}), 9)
            regions = [a["evidence"][0]["region"] for a in tiles]
            self.assertEqual((regions[0]["x"], regions[0]["y"]), (0,0))
            self.assertAlmostEqual(regions[-1]["x"]+regions[-1]["width"], 1)
            self.assertAlmostEqual(regions[-1]["y"]+regions[-1]["height"], 1)
            self.assertLess(regions[1]["x"], regions[0]["x"]+regions[0]["width"])
            for asset in tiles:
                with Image.open(asset["path"]) as im:
                    self.assertLessEqual(im.width, 1200)
                    self.assertLessEqual(im.height, 1600)
                self.assertEqual([s["source_url"] for s in asset["evidence"][0]["sources"]], urls)
                self.assertEqual([s["source_order"] for s in asset["evidence"][0]["sources"]], [1,2])

    def test_identical_visual_pixels_dedup_even_with_different_original_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            a, b = base/"a.png", base/"b.png"
            im = Image.new("RGB", (100,100), "white")
            im.save(a, compress_level=0)
            im.save(b, compress_level=9)
            result = prepare_menu_muse_assets([source(a,"a"),source(b,"b")], base/"run")
            self.assertEqual(len(result["source_groups"]), 2)
            self.assertEqual(result["total_assets"], 1)
            self.assertEqual([e["sources"][0]["source_id"] for e in result["assets"][0]["evidence"]], ["a","b"])

    def test_reject_invalid_source_and_existing_run_and_tampered_continuation(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            image = base/"menu.png"
            make_image(image)
            for url in ("http://example.invalid/menu", "https://user:password@example.invalid/menu", "https://example.invalid/\nmenu"):
                with self.assertRaises(ValueError):
                    prepare_menu_muse_assets([source(image, url=url)], base/"bad")
            self.assertFalse((base/"bad").exists())
            root = base/"run"
            first = prepare_menu_muse_assets([source(image)], root, batch_size=1)
            with self.assertRaises(ValueError):
                prepare_menu_muse_assets([source(image)], root)
            with self.assertRaises(ValueError):
                continue_menu_muse_assets(root, {**first["continuation"], "run_id":"fake"})
            (root/"asset-0002.png").write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                continue_menu_muse_assets(root, first["continuation"])
            manifest = json.loads((root/"manifest.json").read_bytes())
            manifest["assets"][1]["filename"] = "../outside.png"
            (root/"manifest.json").write_text(json.dumps(manifest))
            with self.assertRaises(ValueError):
                continue_menu_muse_assets(root, first["continuation"])

    def test_native_pdf_first_and_visual_representation_without_ocr(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            pdf = base/"menu.pdf"
            pdf.write_bytes(b"%PDF-fake-fixture")
            calls = []
            xml = (b'<html><body><page width="1000" height="1000"><block>'
                   b'<line xMin="100" yMin="200" xMax="400" yMax="230"><word>Soup $8</word></line>'
                   b'</block></page></body></html>')
            def command(args):
                calls.append(args[0])
                if args[0] == "pdftotext":
                    return xml
                if args[0] == "pdfinfo":
                    return b"Pages: 1\n"
                if args[0] == "pdftoppm":
                    Image.new("RGB", (500,800), "white").save(Path(args[-1]).with_suffix(".png"))
                    return b""
                raise AssertionError(args)
            with patch("tabetai.application.menu_muse_assets.shutil.which", return_value="/opt/local/bin/poppler"), patch(
                    "tabetai.application.menu_muse_assets._command", side_effect=command):
                result = prepare_menu_muse_assets([source(pdf)], base/"run")
            self.assertEqual(calls, ["pdftotext", "pdfinfo", "pdftoppm"])
            self.assertEqual(result["source_groups"][0]["native_text"]["items"][0]["name_original"], "Soup")
            self.assertEqual(result["total_assets"], 1)
            self.assertEqual(result["assets"][0]["evidence"][0]["page"], 1)

    def test_pdf_dependencies_missing_or_visual_bound_explicit(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            pdf = base/"menu.pdf"
            pdf.write_bytes(b"%PDF-fake-fixture")
            with patch("tabetai.application.menu_muse_assets.shutil.which", return_value=None):
                unavailable = prepare_menu_muse_assets([source(pdf)], base/"run")
            self.assertEqual(unavailable["total_assets"], 0)
            self.assertIn("pdftotext_unavailable", unavailable["source_groups"][0]["limitations"])
            self.assertTrue(unavailable["unprepared_sources"])
            image = base/"menu.png"
            make_image(image)
            with patch("tabetai.application.menu_muse_assets.MAX_VISUAL_ASSETS", 2):
                bounded = prepare_menu_muse_assets([source(image)], base/"bounded")
            self.assertEqual(bounded["total_assets"], 2)
            self.assertEqual(bounded["source_groups"][0]["unprepared_pages"], [1])
            self.assertEqual(bounded["page_hashes"][bounded["source_groups"][0]["content_sha256"]], [])
            self.assertIn("visual_asset_bound_reached", bounded["source_groups"][0]["limitations"])


if __name__ == "__main__":
    unittest.main()
