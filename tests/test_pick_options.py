"""The program lists the options under every batch of cards, so none is forgotten."""
from argparse import Namespace
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest import TestCase
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_host_latency as base
from tabetai import cli
from tabetai.application.host.host_exchange import await_file, finish, next_cards
from tabetai.application.host.updates import compare
from tabetai.localization.i18n import I18N
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.options import pick_options
from tabetai.providers.adapters import tabelog

os.environ["TABETAI_GOOGLE"] = "0"  # no test may reach Google

ROOT = Path(__file__).resolve().parents[1]


def rows(first, count):
    return [{"rank": first + i, "name": f"店 {first + i}", "rating": 3.6, "reviews": 200} for i in range(count)]


class PickOptionsTest(TestCase):
    def options(self, shown, more=0, lang="zh-TW"):
        return pick_options(Namespace(lang=lang), shown, more)

    def test_first_five_offer_the_next_ranks(self):
        self.assertEqual(self.options(rows(1, 5), 5), [
            "店 1 ★3.6", "店 2 ★3.6", "店 3 ★3.6", "店 4 ★3.6", "店 5 ★3.6",
            "比較這幾間", "幫我選", "看第 6–10 名", "都不要，重新找"])
        self.assertIn("看第 6–7 名", self.options(rows(1, 5), 2))
        self.assertIn("看第 6 名", self.options(rows(1, 5), 1))

    def test_ranks_six_to_ten_can_be_compared_too(self):
        self.assertEqual(self.options(rows(6, 5))[5:], ["比較這幾間", "幫我選", "都不要，重新找"])

    def test_one_place_is_not_compared_and_a_missing_rating_is_left_out(self):
        self.assertEqual(self.options([{"rank": 1, "name": "店", "rating": None}]), ["店", "都不要，重新找"])

    def test_every_language_has_its_own_words(self):
        for lang in I18N:
            self.assertEqual(len(self.options(rows(1, 5), 5, lang)), 9)
        self.assertEqual(self.options(rows(6, 5), 0, "en")[5], "Compare these")

    def test_the_skill_uses_the_printed_options(self):
        skill = " ".join((ROOT / "integrations/muse/SKILL.md").read_text(encoding="utf-8").split())
        self.assertIn("every entry of the printed `options`", skill)
        self.assertIn('"See ranks 6-10", show those cards with their own `options`', skill)
        self.assertIn('User taps "None of these, search again"', skill)

    def test_the_ordinary_command_can_compare_ranks_six_to_ten(self):
        with TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "recommend-summary.json"
            manifest.write_text(json.dumps({"restaurants": rows(1, 5), "more_restaurants": rows(6, 5)}), encoding="utf-8")
            before = manifest.read_text(encoding="utf-8")
            out = compare(Namespace(summary=str(manifest), out_dir=None, summaries=None, lang="zh-TW", more=True),
                          write_compare=_write_compare, fetch_image=None)
            self.assertEqual([r["rank"] for r in out["restaurants"]], [6, 7, 8, 9, 10])
            html = Path(out["compare_html"]).read_text(encoding="utf-8")
            self.assertIn("店 6", html)
            self.assertNotIn("店 1<", html)
            self.assertEqual(manifest.read_text(encoding="utf-8"), before)


class WholeRunTest(TestCase):
    """The real command with invented restaurants, answered as Muse answers it."""

    def run_command(self, root, *options):
        def detail(args, *_, **__):
            return base.OverlapTest.detail(args)

        def search(args):
            return {"results": [base.row(i) for i in range(1, 21)], "has_next": False}

        def answer():
            decision = await_file(root / "host", "decision", timeout=20)
            ids = [c["id"] for c in decision["candidates"]][:decision["count"]]
            read = {c["id"] for c in decision["candidates"] if c.get("reviews_sample")}
            asked = finish(root / "host", {"selection": ids, "translations": {}, "summaries": {
                str(i): "好吃" for i in ids[:decision["show"]] if i in read}})
            while asked.get("stage") == "text":
                asked = finish(root / "host", {"summaries": {k: "好吃" for k in asked["summaries"]}, "translations": {}})
            self.first = asked
            if asked["more"]:
                later = next_cards(root / "host")
                self.later = finish(root / "host", {
                    "summaries": {k: "好吃" for k in later["summaries"]}, "translations": {}})

        muse = Thread(target=answer)
        muse.start()
        argv = ["tabelog.py", "recommend", "--area", "上野", "--genre", "ramen", "--lang", "zh-TW", "--regional-alternatives",
                "--muse-once", "--next-batch", "--muse-assist", str(root / "host"), "--out-dir", str(root / "cards"), *options]
        with patch.object(tabelog, "search", side_effect=search), patch.object(tabelog, "detail", side_effect=detail), \
                patch.object(tabelog.TabelogCatalog, "menus", side_effect=base.OverlapTest.menus), \
                patch.object(tabelog.TabelogCatalog, "recommendation_photos", return_value={}), \
                patch.object(tabelog.TabelogCatalog, "reviews_on", side_effect=OSError("offline")), \
                patch("tabetai.providers.transport.images.fetch_image", side_effect=OSError("offline")), \
                patch("urllib.request.urlopen", side_effect=OSError("offline")), \
                patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
            cli.main()
        muse.join(20)
        return self.first, self.later

    def test_slow_sixth_does_not_let_seventh_jump_the_queue(self):
        release = Event()
        original, wait = base.OverlapTest.detail, await_file
        reads = []

        def delayed(args):
            reads.append(args.url)
            if args.url.endswith("00000006/"):
                release.wait(5)
            return original(args)

        def decision(*args, **kwargs):
            result = wait(*args, **kwargs)
            release.set()
            return result

        with TemporaryDirectory() as tmp, patch.object(base.OverlapTest, "detail", delayed), \
                patch(__name__ + ".await_file", decision):
            first, later = self.run_command(Path(tmp))
        self.assertEqual([r["name"] for r in first["restaurants"] + later["restaurants"]],
                         [f"Shop {i}" for i in range(1, 11)])
        self.assertEqual(len(set(reads)), 10)
        self.assertLessEqual(len(reads), 12)  # two backups can be read in both batches

    def test_both_batches_can_be_compared_and_a_new_search_skips_them(self):
        with TemporaryDirectory() as tmp:
            one, two = Path(tmp) / "one", Path(tmp) / "two"
            one.mkdir(), two.mkdir()
            first, later = self.run_command(one)
            self.assertEqual(first["options"][5:], ["比較這幾間", "幫我選", "看第 6–10 名", "都不要，重新找"])
            self.assertEqual(later["options"][5:], ["比較這幾間", "幫我選", "都不要，重新找"])
            out = compare(Namespace(summary=later["summary"], out_dir=None, summaries=None, lang="zh-TW"),
                          write_compare=_write_compare, fetch_image=Mock(side_effect=OSError("offline")))
            self.assertEqual([r["rank"] for r in out["restaurants"]], [6, 7, 8, 9, 10])
            again, _ = self.run_command(two, "--skip-shown", str(one / "host"), "--skip-shown", str(one / "host/next"))
            shown = {r["name"] for r in first["restaurants"] + later["restaurants"]}
            self.assertEqual(len(shown), 10)
            self.assertFalse(shown & {r["name"] for r in again["restaurants"]})
