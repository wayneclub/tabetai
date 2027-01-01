"""Selected-menu activation preserves independently verified branch sources."""
import io
import json
import time
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, Mock

from PIL import Image

from tabetai.application.menu_muse_workflow import collect
from tabetai.cli import main, _selected_menu_detail

BRANCH = "https://inline.app/booking/sample/one"
HOME = "https://sample-kitchen.example/"
MENU = HOME + "menu"
PHOTO = "https://assets.example/menu.png"


def _row(**fields):
    return {"rank": 1, "provider": "inline", "market": "TW", "name": "Sample Kitchen", "url": BRANCH,
            "place": {"id": "one", "address": "123 Main Street, Town"}, "menu_status": "partial", **fields}


def _menu_html(name="Sample Kitchen", address="123 Main Street"):
    menu = {"@type": "Menu", "hasMenuItem": {"@type": "MenuItem", "name": "Tea",
            "inLanguage": "en", "offers": {"@type": "Offer", "price": "4.50", "priceCurrency": "USD"}}}
    return f'<html lang="en"><h1>{name}</h1><p>{address}</p><script type="application/ld+json">{json.dumps(menu)}</script></html>'


class _Provider:
    def __init__(self, detail, supplement=None):
        self.detail = Mock(return_value=detail)
        self.selected = Mock(return_value=supplement)

    def limits(self): return nullcontext()
    def supports(self, command): return command == "detail"
    def catalog(self):
        return type("Catalog", (), {"menu_detail": self.detail, "selected_menu": self.selected})()


class MenuActivationTest(TestCase):
    def test_wrong_selected_hook_never_overwrites_verified_branch_menu(self):
        original = {"id": "one", "provider": "inline", "menu": [{"name": "Tea"}], "menu_status": "loaded"}
        for supplement in ({"id": "two", "menu": [{"name": "Wrong"}]},
                           {"provider": "opentable", "menu": [{"name": "Wrong"}]},
                           {"id": "one", "link_status": "unverified", "menu": [{"name": "Wrong"}]},
                           None):
            with self.subTest(supplement=supplement):
                reader = _Provider(original, supplement)
                detail = _selected_menu_detail(_row(), reader, "en")
                self.assertEqual(detail["menu"], original["menu"])
                self.assertEqual(detail["menu_status"], "partial")
                self.assertTrue(detail["menu_assets_partial"])
                reader.detail.assert_called_once()
                reader.selected.assert_called_once()
        # A matching ID and provider still merge the selected full menu.
        good = _Provider(original, {"id": "one", "provider": "inline", "menu": [{"name": "Coffee"}]})
        self.assertEqual(_selected_menu_detail(_row(), good, "en")["menu"], [{"name": "Coffee"}])

    def test_partial_native_plus_assets_still_reads_new_explicit_official_menu(self):
        row = _row(menu_items=[{"name": "Prior tea", "price_text": "$3"}], menu_photos=[PHOTO])
        detail = {"id": "one", "provider": "inline", "menu_status": "partial", "menu": [{"name": "Provider tea"}],
                  "menu_photos": [PHOTO], "official_menu_url": MENU}
        official = Mock(return_value={"official_menu_url": MENU, "menu_status": "partial",
                                      "menu": [{"name": "Tea", "source_url": MENU, "price_text": "4.50 USD"}]})
        native, links, assets, warnings, complete, attribution = collect(row, lambda _: detail, official)
        self.assertEqual([item["name"] for item in native], ["Provider tea", "Tea"])
        self.assertEqual(native[1]["source_provider"], "official")
        self.assertEqual(official.call_args.args[0]["official_menu_url"], MENU)
        self.assertEqual(links, [PHOTO, MENU])
        self.assertEqual(assets, [PHOTO])
        self.assertFalse(complete)
        self.assertEqual(attribution[MENU]["provider"], "official")
        self.assertEqual(attribution[MENU]["branch_url"], MENU)

    def test_authoritative_image_inventory_is_not_replaced_by_partial_official_native(self):
        official = lambda _: {"official_menu_url": MENU, "menu_status": "partial", "menu": [{"name": "Tea", "source_url": MENU}]}
        native, _, assets, warnings, complete, _ = collect(_row(official_menu_url=MENU),
            lambda _: {"menu_status": "complete", "menu_photos": [PHOTO]}, official)
        self.assertEqual([row["name"] for row in native], ["Tea"])
        self.assertEqual(assets, [PHOTO])
        self.assertFalse(complete)
        self.assertTrue(warnings)

    def test_direct_asset_not_fetched_by_html_reader_and_fresh_complete_native_unchanged(self):
        official = Mock(return_value={})
        collect(_row(official_menu_url=HOME+"menu.pdf"), lambda _: {"menu_status":"partial","official_menu_url":HOME+"menu.pdf"}, official)
        official.assert_not_called()
        collect(_row(official_url=HOME, menu_items=[{"name":"Tea"}], menu_status="complete", menu_checked_at=time.time()),
                Mock(side_effect=AssertionError("fresh native must not refresh")), official)
        official.assert_not_called()

    def test_cli_direct_first_party_link_requires_exact_branch_and_preserves_native_price(self):
        for page, expected in ((_menu_html(), True), (_menu_html("Wrong Kitchen", "123 Main Street"), False),
                               (_menu_html("Sample Kitchen", "321 Main Street"), False)):
            with self.subTest(expected=expected), TemporaryDirectory() as directory:
                summary = Path(directory) / "summary.json"
                summary.write_text(json.dumps({"restaurants": [_row()]}), encoding="utf-8")
                detail = {"id":"one","provider":"inline","menu_status":"partial","menu":[{"name":"Water","source_locale":"en"}],
                          "official_menu_url":MENU}
                provider = _Provider(detail, {})
                with patch("tabetai.cli.registry.owner", return_value="inline"), patch("tabetai.cli.registry.resolve", return_value=provider), \
                     patch("tabetai.providers.transport.plain.fetch", return_value=page) as fetch, \
                     patch("tabetai.providers.transport.plain.fetch_menu_asset_response", side_effect=AssertionError("not an image")), \
                     redirect_stdout(io.StringIO()) as out:
                    main(["menu-prepare","--summary",str(summary),"--index","1","--lang","en"])
                result=json.loads(out.getvalue()); fetch.assert_called_once()
                self.assertEqual(fetch.call_args.args[0],MENU)
                rows=result["items"] if result["status"]!="translation_required" else json.loads((Path(result["run"])/"result.json").read_text())["items"]
                self.assertEqual([item["name_original"] for item in rows], ["Water", "Tea"] if expected else ["Water"])
                self.assertFalse(result["complete"])
                if expected:
                    self.assertEqual(rows[1]["price_text"], "4.50 USD")
                    self.assertEqual(rows[1]["source_provider"], "official")
                    self.assertEqual(result["source_attribution"][MENU]["branch_url"],MENU)

    def test_cli_partial_native_and_visual_asset_keep_official_supplement_separate(self):
        with TemporaryDirectory() as directory:
            summary=Path(directory)/"summary.json"
            summary.write_text(json.dumps({"restaurants":[_row()]}),encoding="utf-8")
            detail={"id":"one","provider":"inline","menu_status":"partial",
                    "menu":[{"name":"Water","source_locale":"en"}],"menu_photos":[PHOTO],"official_menu_url":MENU}
            provider=_Provider(detail,{})
            content=io.BytesIO(); Image.new("RGB",(96,64),"white").save(content,format="PNG")
            response={"status":200,"data":content.getvalue(),"etag":'"fixture"',"last_modified":None,"exact_url":True}
            with patch("tabetai.cli.registry.owner",return_value="inline"), patch("tabetai.cli.registry.resolve",return_value=provider), \
                 patch("tabetai.providers.transport.plain.fetch",return_value=_menu_html()) as fetch, \
                 patch("tabetai.providers.transport.plain.fetch_menu_asset_response",return_value=response) as asset, \
                 redirect_stdout(io.StringIO()) as out:
                main(["menu-prepare","--summary",str(summary),"--index","1","--lang","en"])
            result=json.loads(out.getvalue())
            self.assertEqual(result["status"],"review_required")
            self.assertEqual([item["name"] for item in result["native_items"]],["Water","Tea"])
            self.assertEqual([item["source_provider"] for item in result["native_items"]],["inline","official"])
            self.assertEqual(len(result["assets"]),1)
            self.assertEqual(result["request"]["assets"][0]["source_url"],PHOTO)
            self.assertFalse(result["menu_inventory_complete"])
            fetch.assert_called_once(); asset.assert_called_once()

    def test_cli_cross_host_direct_link_does_not_bypass_established_first_party_home(self):
        with TemporaryDirectory() as directory:
            summary=Path(directory)/"summary.json"
            summary.write_text(json.dumps({"restaurants":[_row(official_url=HOME)]}),encoding="utf-8")
            detail={"id":"one","provider":"inline","menu_status":"partial","menu":[{"name":"Water","source_locale":"en"}],
                    "official_menu_url":"https://unrelated.example/menu","official_url":HOME}
            with patch("tabetai.cli.registry.owner",return_value="inline"), \
                 patch("tabetai.cli.registry.resolve",return_value=_Provider(detail,{})), \
                 patch("tabetai.providers.transport.plain.fetch",return_value=_menu_html()) as fetch, \
                 redirect_stdout(io.StringIO()) as out:
                main(["menu-prepare","--summary",str(summary),"--index","1","--lang","en"])
            result=json.loads(out.getvalue()); fetch.assert_called_once()
            self.assertEqual(fetch.call_args.args[0],HOME)
            self.assertEqual([item["source_url"] for item in result["items"] if item.get("source_provider")=="official"],[HOME])
