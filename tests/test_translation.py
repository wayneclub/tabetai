"""Three-layer localization tests: structured access templates, agent batch
translation seed+overlay cache, generic linter, single-source glossary."""
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.localization import i18n
from tabetai.localization import translate as tr
from tabetai.localization.i18n import GLOSSARY, _translate_dish, _translate_text


class AccessTemplateTest(unittest.TestCase):
    def test_hibiya_not_corrupted(self):
        out = tr.render_access("東京Metro地鐵日比谷線東銀座站步行3分鐘", "zh-TW")
        self.assertIn("日比谷線", out)
        self.assertNotIn("日比穀", out)
        self.assertTrue(out.endswith("東銀座站步行3分鐘"))

    def test_mt_corruption_flagged_and_safety_netted(self):
        src = "東京Metro地鐵日比穀線東銀座站步行3分鐘 距离東銀座 199 米"
        self.assertIn("日比谷線", tr.render_access(src, "zh-TW"))
        kinds = {i["type"] for i in tr.lint_text(src, "zh-TW", "access")}
        self.assertIn("mt_line_name", kinds)
        self.assertIn("simplified_chars", kinds)

    def test_only_the_last_stop_is_a_walk_away(self):
        for source, expected in {
            "從JR長崎站乘坐電氣軌道1號係統10分鐘，從“思案橋”電車站步行1分鐘 距离思案橋 106 米": "思案橋電車站步行1分鐘",
            "東京地鐵副都心線「池袋站」C6出口步行2分鐘。或是搭乘JR山手線、埼京線，從「池袋站」西口步行6分鐘。":
                "東京地鐵副都心線池袋站（C6出口）步行2分鐘；池袋站（西口）步行6分鐘",
            "＜ＪＲ＞ ・JR「札幌車站」步行5分鐘 ＜地下鐵＞ ■從地下鐵南北線「札幌車站」步行6分鐘":
                "JR札幌站步行5分鐘；地下鐵南北線札幌站步行6分鐘",
            "從地鐵銀座站B3出口步行5分鐘。從JR新橋站銀座口徒步5分鐘": "地鐵銀座站（B3出口）步行5分鐘；JR新橋站（銀座口）步行5分鐘",
            "從新宿三丁目站步行5-8分鐘 從上野站步行30秒 從JR池袋站西口步行僅3分鐘":
                "新宿三丁目站步行8分鐘；上野站步行1分鐘；JR池袋站（西口）步行3分鐘",
            "從西鐵福岡（天神）站步行4分鐘 從京橋站出口步行5分鐘": "西鐵福岡（天神）站步行4分鐘；京橋站步行5分鐘",
            "從上野站不忍口、禦徒町站北口徒步5分鐘": "上野、御徒町站步行5分鐘",
            "○從各線澀穀站步行5分鐘 ○都營三田線禦成門站步行1分鐘": "各線澀谷站步行5分鐘；都營三田線御成門站步行1分鐘",
        }.items():
            with self.subTest(source):
                self.assertEqual(tr.render_access(source, "zh-TW"), expected)
        self.assertEqual(tr.render_access("從澀谷站15號出口步行3分鐘", "en"), "澀谷 Station (Exit 15), 3 min walk")
        self.assertEqual(tr.render_station("澀谷車站 236m", "ja"), "渋谷駅")
        self.assertEqual(tr.render_station("薄野車站", "ja"), "すすきの駅")
        self.assertNotRegex(tr.render_access("從地鐵禦堂筋線難波站14號出口步行3分鐘", "ja"), "禦|號|鐵")

    def test_hot_pepper_access_keeps_each_station_to_its_own_walk(self):
        for source, expected in {
            "西中島南方駅1番出口より徒歩30秒阪急南方駅より３分新大阪駅より徒歩10分": "西中島南方站（1番出口）步行1分鐘；新大阪站步行10分鐘",
            "泉の広場から1m/御堂筋線梅田駅 徒歩5分/東梅田駅から270m": "御堂筋線梅田站步行5分鐘",
            "ＪＲ 大塚駅 徒歩3分／荒川線 大塚駅前駅 徒歩3分": "JR大塚站步行3分鐘；荒川線大塚駅前站步行3分鐘",
            "ＪＲ常磐線各駅停車綾瀬駅東口より徒歩約2分": "JR常磐線各駅停車綾瀬站（東口）步行2分鐘",
            "三田線白金高輪駅３出口より徒歩約0分": "三田線白金高輪站（3出口）步行1分鐘",
            "JR京都駅/地下鉄烏丸線京都駅 徒歩3分": "地下鉄烏丸線京都站步行3分鐘",
            "京都駅〈八条口〉徒歩5分の好立地です♪": "京都站（八条口）步行5分鐘",
            "京阪線｢祇園四条駅｣ 徒歩2分": "京阪線祇園四条站步行2分鐘",
            "東京都新宿区新宿3-34-3 見本ビルB2 新宿駅 徒歩3分": "新宿站步行3分鐘",
        }.items():
            with self.subTest(source):
                self.assertEqual(tr.render_access(source, "zh-TW"), expected)

    def test_a_distance_over_a_kilometre_keeps_its_thousands(self):
        self.assertEqual(tr.parse_access("從祇園四條站步行14分鐘 距离祇園四條 1,075 米")["distance_m"], 1075)

    def test_a_side_is_not_a_noodle(self):
        self.assertEqual(tr.render_access("銀座方面出口正面", "zh-TW"), "銀座方面出口正面")

    def test_parse_structure(self):
        p = tr.parse_access(
            "・從東京地鐵丸之內線/銀座線/日比谷線「銀座」站（A5出口）步行6分鐘"
            " ・JR「新橋」站（汐留口）步行12分鐘 距离東銀座 253 米")
        self.assertEqual(p["distance_m"], 253)
        self.assertEqual(p["segments"][0]["stations"], ["銀座"])
        self.assertEqual(p["segments"][0]["exit"], "A5出口")
        self.assertEqual(p["segments"][0]["walk_minutes"], 6)
        self.assertIn("日比谷線", p["segments"][0]["route"])
        self.assertEqual(p["segments"][1]["route"], "JR")
        self.assertEqual(p["segments"][1]["stations"], ["新橋"])

    def test_multi_station_and_en_template(self):
        src = "[東京地鐵]東銀座車站、新富町車站步行3分鐘"
        self.assertEqual(tr.render_access(src, "zh-TW"),
                         "東京地鐵東銀座、新富町站步行3分鐘")
        self.assertIn("3 min walk", tr.render_access(src, "en"))
        self.assertNotIn("()", tr.render_access("銀座站步行3分鐘", "en"))

    def test_station_template(self):
        self.assertEqual(tr.render_station("東銀座車站 199m", "zh-TW"), "東銀座站")
        self.assertEqual(tr.render_station("銀座車站", "en"), "銀座 Station")

    def test_chinese_words_keep_their_characters(self):
        for text in ("醬汁濃郁，肉汁飽滿", "湯汁鮮甜", "上旬去的，排隊很辛苦", "蜜汁叉燒包"):
            self.assertEqual(i18n._translate_text(text, "zh-TW"), text)
        self.assertEqual(tr.translate_dish_cached("蜜汁叉燒包", "en"), "蜜汁叉燒包")
        self.assertEqual(i18n._translate_text("味噌汁", "zh-TW"), "味噌湯")
        self.assertEqual(tr.translate_dish_cached("汁", "zh-TW"), "湯汁")

    def test_short_terms_do_not_break_longer_words(self):
        for text, shown in (("鐵板會席料理", "鐵板會席料理"), ("蕎麥粉", "蕎麥粉"), ("席料550円", "席料（座位費）550円"),
                            ("刺身盛り合わせ", "生魚片拼盤"), ("握り寿司", "握壽司"), ("平日ブランチ", "平日早午餐")):
            self.assertEqual(i18n._translate_dish(text, "zh-TW"), shown)

    def test_chinese_sentences_stay_whole_for_other_readers(self):
        text = "週日烤肉品質極佳，這肉汁太好吃了，你可以把它當飲料喝掉。"
        for lang in ("en", "ko"):
            self.assertEqual(i18n._translate_text(text, lang), text)
        self.assertEqual(i18n._translate_text("肉汁", "en"), "meat juices")

    def test_genres_alone_are_not_a_station(self):
        from tabetai.providers.adapters.tabelog import _area_genre
        self.assertEqual(tr.place_label({"area_genre": _area_genre("牛排, 葡萄酒酒吧")}, "zh-CN"), "")
        for text in ("銀座站 199m / 壽司", "銀座站", "銀座 199m"):
            self.assertEqual(_area_genre(text), text)


def _fixture_ref(source,context="menu_item"):
    from tabetai.localization.card_text import ref
    return ref(source,context,row={"url":"https://translation-fixture.invalid/a","provider":"tabelog"})


class BatchCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env=patch.dict(os.environ, {"TABETAI_TRANSLATION_CACHE": str(Path(self.tmp.name)/"overlay.json"),
                                    "TABETAI_NO_CACHE":"0"})
        env.start()
        self.addCleanup(env.stop)
        tr.reload_local()

    def tearDown(self):
        tr.reload_local()
        self.tmp.cleanup()

    def test_seed_hit_first_install(self):
        # common vocabulary ships in the glossary seed: no agent tokens
        self.assertEqual(tr.lookup("煮干", "zh-TW", "menu_item"), "小魚乾")
        self.assertEqual(tr.lookup("和え玉", "zh-TW", "menu_item"), "拌麵加麵")
        pending, stats = tr.collect_pending(
            [("煮干SOBA", "course"), ("中華そば", "course")], "zh-TW")
        self.assertEqual(pending, [])
        self.assertEqual(stats["cache_hits"], 2)

    def test_pending_dedup_and_overlay_roundtrip(self):
        items = [_fixture_ref("特製濃厚つけ麺大盛り","course"),
                 _fixture_ref("特製濃厚つけ麺大盛り","menu_item")]
        pending, stats = tr.collect_pending(items, "zh-TW")
        self.assertEqual(len(pending), 2)
        self.assertEqual(stats["unique_strings"], 2)
        tr.save_translations({items[0]: "特製濃郁沾麵大份"}, "zh-TW")
        pending2, stats2 = tr.collect_pending(items, "zh-TW")
        self.assertEqual([p["context"] for p in pending2], ["menu_item"])
        self.assertEqual(stats2["cache_hits"], 1)
        self.assertEqual(tr.export_local_additions(), {})
        path=tr.cache_path()
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        tr.reload_local()
        self.assertEqual(tr.lookup("特製濃厚つけ麺大盛り", "zh-TW",reference=items[0]),"特製濃郁沾麵大份")

    def test_local_overlay_wins_over_seed(self):
        tr.save_translations({_fixture_ref("煮干"): "煮干魚乾"}, "zh-TW")
        self.assertEqual(tr.lookup("煮干", "zh-TW", reference=_fixture_ref("煮干")), "煮干魚乾")


    def test_no_cache_never_reads_or_writes_private_overlay_and_render_scope_is_ephemeral(self):
        source="Fixture private source"
        tr.save_translations({_fixture_ref(source):"Private saved text"},"en")
        before=tr.cache_path().read_bytes()
        with patch.dict(os.environ, {"TABETAI_NO_CACHE":"1"}), patch.object(tr,"_private_overlay",side_effect=AssertionError("private read")):
            self.assertIsNone(tr.lookup(source,"en",reference=_fixture_ref(source)))
            self.assertEqual(tr.lookup("煮干","zh-TW","menu_item"),"小魚乾")
            self.assertEqual(tr.save_translations({_fixture_ref(source):"Current translated text"},"en"),0)
            self.assertIsNone(tr.lookup(source,"en",reference=_fixture_ref(source)))
            with tr.preserve_labels((),{("en",_fixture_ref(source)):"Current translated text"}):
                self.assertEqual(tr.lookup(source,"en",reference=_fixture_ref(source)),"Current translated text")
            self.assertIsNone(tr.lookup(source,"en",reference=_fixture_ref(source)))
        self.assertEqual(tr.cache_path().read_bytes(),before)

    def test_unsafe_or_echo_overlay_is_never_reused_or_exported(self):
        path=tr.cache_path()
        path.write_text(json.dumps({"en":{"Fixture":"Unsafe public text"}}))
        path.chmod(0o644)
        tr.reload_local()
        self.assertIsNone(tr.lookup("Fixture","en",reference=_fixture_ref("Fixture")))
        self.assertEqual(tr.export_local_additions(),{})
        self.assertEqual(tr.save_translations({_fixture_ref("Cafe\u0301"):"Café"},"en"),0)
        self.assertEqual(path.stat().st_mode & 0o777,0o644)
        before=path.read_bytes()
        self.assertEqual(tr.save_translations({_fixture_ref("Fixture"):"New private answer"},"en"),0)
        self.assertEqual(path.read_bytes(),before)
        with patch.dict(os.environ,{"TABETAI_TRANSLATION_CACHE":str(path.with_name("fresh.json"))}):
            self.assertEqual(tr.save_translations({_fixture_ref("Fixture"):"New private answer"},"en"),1)
            self.assertEqual(tr.cache_path().stat().st_mode & 0o777,0o600)
            tr.reload_local()
            self.assertEqual(tr.lookup("Fixture","en",reference=_fixture_ref("Fixture")),"New private answer")

    def test_overlay_cache_path_change_does_not_reuse_another_owner_scope(self):
        tr.save_translations({_fixture_ref("Fixture"):"Private A"},"en")
        with patch.dict(os.environ, {"TABETAI_TRANSLATION_CACHE":str(Path(self.tmp.name)/"other.json")}):
            self.assertIsNone(tr.lookup("Fixture","en",reference=_fixture_ref("Fixture")))
            tr.save_translations({_fixture_ref("Fixture"):"Private B"},"en")
        self.assertEqual(tr.lookup("Fixture","en",reference=_fixture_ref("Fixture")),"Private A")

    def test_symlink_target_is_never_read_or_overwritten(self):
        path=tr.cache_path()
        outside=Path(self.tmp.name)/"other.json"
        outside.write_text('{"en":{"Fixture":"Secret"}}')
        outside.chmod(0o600)
        path.symlink_to(outside)
        tr.reload_local()
        self.assertIsNone(tr.lookup("Fixture","en",reference=_fixture_ref("Fixture")))
        self.assertEqual(tr.save_translations({_fixture_ref("Fixture"):"Current render"},"en"),0)
        self.assertEqual(outside.read_text(),'{"en":{"Fixture":"Secret"}}')


class LinterTest(unittest.TestCase):
    def test_kana_simplified_mt_terms(self):
        kinds = {i["type"] for i in tr.lint_text(
            "禦徒町 煮干湯頭 和え玉 心斋桥", "zh-TW")}
        self.assertTrue({"kana_residue", "simplified_chars",
                         "mt_place_prefix", "untranslated_term"} <= kinds)

    def test_clean_text_passes(self):
        self.assertEqual(tr.lint_text("小魚乾湯頭配自製細麵", "zh-TW"), [])
        self.assertEqual(tr.lint_text("中華拉麵", "zh-TW"), [])


class GlossaryTest(unittest.TestCase):
    def test_single_source_integrates_prior_fixes(self):
        by_source = {e["source"]: e for e in GLOSSARY}
        for src, zh in [("日比穀", "日比谷"), ("禦徒町", "御徒町"),
                        ("禦堂筋", "御堂筋"), ("薰留口", "汐留口"),
                        ("煮干", "小魚乾"), ("自家製", "自製"),
                        ("和え玉", "拌麵加麵"), ("豚骨", "豬骨"),
                        ("出汁", "高湯"), ("比內雞蕎麥中", "比內地雞蕎麥麵（中份）")]:
            self.assertEqual(by_source[src]["zh-TW"], zh, src)
        cats = {e["category"] for e in GLOSSARY}
        self.assertTrue({"dish", "place", "place_mt_correction",
                         "booking", "food_label", "pill_label"} <= cats)
        self.assertGreaterEqual(len(GLOSSARY), 250)

    def test_dictionary_built_from_glossary(self):
        self.assertEqual(_translate_dish("煮干SOBA", "zh-TW"), "小魚乾蕎麥麵")


if __name__ == "__main__":
    unittest.main()


class ReviewTextTest(unittest.TestCase):
    def test_a_japanese_review_is_shown_as_written(self):
        for text in ("一品一品、丁寧かつ上質なお料理でした。", "自分たちで焼くスタイルでしたが、美味しかったです。"):
            for lang in ("zh-TW", "zh-CN", "en", "ko"):
                self.assertEqual(_translate_text(text, lang), text)

    def test_japanese_words_left_in_a_chinese_review_are_still_translated(self):
        self.assertEqual(_translate_text("煮干湯頭很香，名店「にくの匠」的自家製細麵也好吃", "zh-TW"),
                         "小魚乾湯頭很香，名店「にくの匠」的自製細麵也好吃")


class LabelFilterTest(unittest.TestCase):
    def test_target_specific_whole_labels(self):
        from tabetai.localization.menu_language import displayable
        for lang, label in [('zh-TW', '雞肉套餐'), ('zh-CN', '鸡肉套餐'),
                            ('ja', '焼肉定食'), ('ko', '점심 세트'), ('en', 'Grilled chicken')]:
            self.assertEqual(displayable(label, lang), 'target', label)
        for label in ['A5', '100g', '¥3,000']:
            self.assertEqual(displayable(label, 'en'), 'neutral')
        for label in ['食事処', '海帶うどん', '焼肉定食', '鸡肉套餐', '上野駅限定套餐', 'Lunch']:
            self.assertFalse(displayable(label, 'zh-TW'), label)
        self.assertEqual(tr.translate_dish_cached('醬汁', 'zh-TW'), '醬汁')

    def test_foreign_reviews_and_render_scope(self):
        source = 'Une excellente soirée'
        pending, _ = tr.collect_pending([(source, 'review_title'), ('這家拉麵非常美味', 'review_title')], 'zh-TW')
        self.assertEqual([item['source'] for item in pending], [source])
        with tr.preserve_labels({('ja', _fixture_ref(source,'review_title'))}):
            self.assertEqual(tr.lookup(source, 'ja', reference=_fixture_ref(source,'review_title')), source)
            self.assertIsNone(tr.lookup(source, 'en', reference=_fixture_ref(source,'review_title')))
        self.assertIsNone(tr.lookup(source, 'ja', reference=_fixture_ref(source,'review_title')))
