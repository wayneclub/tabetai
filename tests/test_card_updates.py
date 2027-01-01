"""Lifecycle tests for generated cards and the shared comparison."""
from argparse import Namespace
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.localization.card_text import ref
from tabetai.application.host.media import embed_images
from tabetai.application.host.updates import compare, update_cards
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.updates import edit_card, edit_translation_ids


class CardUpdates(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        self.card = root / "card.html"
        self.manifest = root / "recommend-summary.json"
        self.url = "https://tblg.k-img.com/meal.jpg"

        row = dict(rank=1, name="Example", rating=3.8, reviews=100, score=80,
                   card_html=str(self.card), hero_photo_url=self.url, plan="meal")
        row.update(url="https://fixture.invalid/branch",provider="tabelog")
        self.ref=ref("meal","menu_item",row=row,origin="menu")
        self.id=self.ref.key("en")[:32]
        self.card.write_text(f'<img src="{self.url}"><span data-translation-id="{self.id}">meal</span><!--rs-start--><!--rs-end-->')
        self.manifest.write_text(json.dumps(dict(stage="full", restaurants=[row])))
        (root / "strings-to-translate.json").write_text(json.dumps(
            {"strings": [{"id": self.id, **self.ref.payload()}]}))
        self.args = Namespace(summary=self.manifest, summaries=root / "reviews.json",
                              translations=root / "translations.json", lang="en", out_dir=None)
        self.args.summaries.write_text('{"1":"Fresh fish."}')
        self.args.translations.write_text(json.dumps({self.id:"Lunch"}))
        self.offline = Mock(side_effect=AssertionError("repeated download"))

    def update(self):
        with patch("tabetai.application.host.updates.save_translations", return_value=1):
            return update_cards(self.args, fetch_image=self.offline,
                                edit_card=edit_card, edit_translation_ids=edit_translation_ids, write_compare=_write_compare)

    def test_combined_batch_and_repeated_comparison_keep_images_offline(self):
        from io import BytesIO
        from PIL import Image
        photo = BytesIO()
        Image.new("RGB", (320, 180)).save(photo, "JPEG")
        embed_images(self.manifest, fetch_image=lambda _: photo.getvalue())
        for _ in range(2):
            out = self.update()
            self.assertEqual(out["injected_ranks"], [1])
            self.assertEqual(out["translations"]["remaining_pending"], [])
            self.assertIn("Lunch", self.card.read_text())
            self.assertIn("Fresh fish.", self.card.read_text())
            self.assertIn("data:image/webp", self.card.read_text())
        result = compare(self.args, write_compare=_write_compare, fetch_image=self.offline)
        self.assertIn("data:image/webp", Path(result["compare_html"]).read_text())
        report = json.loads(self.manifest.read_text())
        self.assertEqual(len(report["media"]["cards"]), 2)
        self.assertEqual(report["pick"], result["pick"])
        self.assertNotIn("base64", self.manifest.read_text())

    def test_translation_cannot_change_markup_and_does_not_cascade(self):
        protected = '<style>meal</style><script>meal</script><img src="meal">'
        result, _, _ = edit_card(protected + "meal lunch", {"meal": "lunch", "lunch": "dinner"}, None, {}, "en")
        self.assertEqual(result, protected + "lunch dinner")

    def test_preview_ignores_stale_comparison(self):
        stale = self.root / "compare-card.html"
        stale.write_text('<img src="old">')
        self.manifest.write_text('{"stage":"preview","restaurants":[]}')
        self.assertEqual(embed_images(self.manifest, fetch_image=self.offline)["cards"], [])
        self.assertEqual(stale.read_text(), '<img src="old">')

    def test_unknown_duplicate_and_wrong_language_batch_fail_before_any_update(self):
        before=self.manifest.read_bytes(),self.card.read_bytes()
        self.args.summaries=None
        for raw in ('{"meal":"Lunch"}','{"s1":"Lunch","unknown":"Bad"}','{"s1":"Lunch","s1":"Other"}',
                    '{"s1":null}','{"s1":"Lunch","extra":{}}'):
            self.args.translations.write_text(raw)
            with patch("tabetai.application.host.updates.save_translations") as save:
                with self.assertRaises(ValueError):
                    update_cards(self.args, fetch_image=self.offline, edit_card=edit_card, edit_translation_ids=edit_translation_ids, write_compare=_write_compare)
                save.assert_not_called()
            self.assertEqual((self.manifest.read_bytes(),self.card.read_bytes()),before)
        self.args.translations.write_text(json.dumps({self.id:"Lunch"}))
        (self.root/"strings-to-translate.json").write_text(json.dumps(
            {"lang":"ja","strings":[{"id":"s1","source":"meal"}]}))
        with self.assertRaisesRegex(ValueError,"language"):
            self.update()
        self.assertEqual((self.manifest.read_bytes(),self.card.read_bytes()),before)

    def test_echo_is_unresolved_and_conflicting_fallback_cannot_change_cards(self):
        self.args.summaries=None
        self.args.translations.write_text(json.dumps({self.id:"meal"}))
        with patch("tabetai.application.host.updates.save_translations",return_value=0) as save:
            result=update_cards(self.args,fetch_image=self.offline,edit_card=edit_card,edit_translation_ids=edit_translation_ids,write_compare=_write_compare)
            save.assert_called_once_with({},"en")
        self.assertEqual(result["remaining_pending"],["meal"])
        self.assertEqual(result["translated"],0)
        self.assertIn(">meal</span>",self.card.read_text())
        old={"strings":[{"id":"s1","source":"meal","fallback":"meal"},
                        {"id":"s2","source":"other","fallback":"meal"}]}
        (self.root/"strings-to-translate.json").write_text(json.dumps(old))
        self.args.translations.write_text(json.dumps({"s1":"Lunch","s2":"Dinner"}))
        result=self.update()
        self.assertEqual(result["unapplied_ids"],["s1","s2"])
        self.assertIn(">meal</span>",self.card.read_text())

    def test_empty_translation_batch_has_no_pending_error(self):
        self.args.summaries = None
        self.args.translations.write_text("{}")
        (self.root / "strings-to-translate.json").write_text('{"strings":[]}')
        self.assertEqual(self.update()["remaining_pending"], [])
