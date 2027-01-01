import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.localization import translate as tr
from tabetai.localization.i18n import GLOSSARY, I18N, WEEKDAYS, to_simplified

LANGS = ("zh-TW", "zh-CN", "en", "ja", "ko", "es")

class LanguageTest(unittest.TestCase):
    def test_strings_complete_all_languages(self):
        base = set(I18N["en"])
        for lang in LANGS:
            self.assertEqual(set(I18N[lang]), base, lang)
            self.assertTrue(all(I18N[lang].values()), lang)
            self.assertEqual(len(WEEKDAYS[lang]), 7, lang)

    def test_zh_cn_is_simplified(self):
        self.assertEqual(to_simplified("訂位確認與取消規定"), "订位确认与取消规定")
        # A hand-written table missed these. A shared character and Japanese kana stay.
        self.assertEqual(to_simplified("海膽、滷肉、餛飩、鮭魚、蒲燒鰻、すし"), "海胆、卤肉、馄饨、鲑鱼、蒲烧鳗、すし")
        self.assertIn("预订", I18N["zh-CN"]["booking"])
        self.assertNotIn("訂", json.dumps(I18N["zh-CN"], ensure_ascii=False))

    def test_glossary_dish_en_ko_complete(self):
        for e in GLOSSARY:
            if e["category"] == "dish":
                self.assertTrue(e.get("en"), e["source"])
                self.assertTrue(e.get("ko"), e["source"])

    def test_ja_access_uses_template(self):
        out = tr.render_access("從東京車站步行5分鐘", "ja")
        self.assertIn("駅", out)
        self.assertIn("徒歩5分", out)
        self.assertNotIn("步行", out)
        self.assertEqual(tr.render_station("東京車站", "ja"), "東京駅")

    def test_ja_linter_catches_chinese_residue_only(self):
        self.assertEqual(tr.lint_text("煮干しそば 15品", "ja"), [])
        self.assertTrue(tr.lint_text("從東京車站步行5分鐘", "ja"))

    def test_zh_cn_access_and_lint(self):
        self.assertEqual(tr.render_access("ー 距離西鐵平尾 411 米", "zh-CN"), "距离西铁平尾 411 米")
        out = tr.render_access("從東京車站步行5分鐘", "zh-CN")
        self.assertIn("东京站", out)
        self.assertIn("步行5分钟", out)
        self.assertTrue(tr.lint_text("訂位確認", "zh-CN"))
        self.assertEqual(tr.lint_text("预订确认", "zh-CN"), [])

if __name__ == "__main__":
    unittest.main()
