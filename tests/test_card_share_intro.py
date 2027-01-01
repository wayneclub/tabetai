"""Share links that work in the widget, and introductions in the reader's language."""
import os
import tempfile
from argparse import Namespace
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.host.card_assist import visible_items
from tabetai.localization import translate
from tabetai.presentation.muse.common import COPY_SCRIPT, share_button
from tabetai.presentation.muse.recommendation import _render_card

ARGS = Namespace(lang="zh-TW", date=None, time=None, people=2, budget=None, meal=None)
INTRO = "A cosy North Indian restaurant serving tandoori chicken and rich curries."


class ShareTest(TestCase):
    def test_share_opens_plain_links_not_the_blocked_share_sheet(self):
        html = share_button(ARGS, "Shop", "Shop · ★4.8", "https://shop.example/")
        for shown in ("share-menu", "lineit/share", "wa.me", "mailto:", "複製文字"):
            self.assertIn(shown, html)
        self.assertNotIn("navigator.share", COPY_SCRIPT)
        self.assertIn("share-menu", COPY_SCRIPT)


class IntroTest(TestCase):
    def test_the_introduction_is_asked_for_translation(self):
        items = visible_items([({"name": "Shop", "description": INTRO}, {}, None)])
        self.assertIn((INTRO, "description"), items)
        pending, _ = translate.collect_pending(items, "zh-TW")
        self.assertEqual([p["source"] for p in pending], ["Shop", INTRO])

    def test_the_card_shows_the_translated_introduction(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = os.path.join(tmp, "translations.json")
            with patch.dict(os.environ, {"TABETAI_TRANSLATION_CACHE": cache}):
                translate.reload_local()
                from tabetai.localization.card_text import ref
                row={"url":"https://shop.example/","provider":"tripadvisor"}
                translate.save_translations(
                    {ref(INTRO,"description",row=row,origin="venue"): "溫馨的北印度餐廳，供應坦都裡烤雞與濃郁咖哩。"}, "zh-TW")
                card = _render_card(1, {"name": "Shop", "url": "https://shop.example/",
                                        "provider": "tripadvisor", "description": INTRO},
                                    {}, None, ARGS, "", None, [])
                translate.reload_local()
        self.assertIn("溫馨的北印度餐廳", card)
        self.assertNotIn("cosy North Indian", card)

    def test_card_width_and_no_internal_scroll(self):
        from tabetai.presentation.muse.assets import CARD_CSS
        self.assertIn("max-width:420px", CARD_CSS)
        self.assertIn("max-height:none", CARD_CSS)
        self.assertNotIn("overflow:auto", CARD_CSS)
        self.assertNotIn("overflow-y:auto", CARD_CSS)
