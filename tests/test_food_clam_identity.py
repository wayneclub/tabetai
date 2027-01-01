"""Preserve the distinct Japanese miso soup and Korean clam in authoring."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "src")]
from sync_food_names import compile_names
from tabetai.storage.food_catalog import names_index


class ClamIdentityTest(unittest.TestCase):
    def test_pre_parallel_lexical_authority_not_wrong_korean_dish(self):
        # The source correction is effective before any new lexical
        # admissions. Preserve all Japanese, English and Chinese labels;
        # no unsupported Korean translation substitutes for the bad one.
        names = compile_names(ROOT, include_parallel=False)["entities"]
        soup = names["dish_variant:shijimi_jiru"]
        self.assertEqual(soup["labels"], {
            "ja": "しじみ汁", "en": "Freshwater clam miso soup",
            "zh-TW": "蜆仔味噌湯", "zh-CN": "蚬仔味噌汤",
        })
        self.assertEqual(soup["aliases"]["ja"], ["しじみの味噌汁", "しじみ味噌汁"])
        self.assertNotIn("ko", soup["labels"])
        self.assertEqual(soup["aliases"].get("ko", []), [])
        self.assertEqual(names["ingredient:shijimi"]["labels"]["ko"], "재첩")
        index = names_index(names)
        def found(term):
            return {hit["id"] for hit in index.resolve(term)}
        self.assertEqual(found("しじみ汁"), {"dish_variant:shijimi_jiru"})
        self.assertEqual(found("재첩"), {"ingredient:shijimi"})
        self.assertNotIn("dish_variant:shijimi_jiru", found("재첩국"))


if __name__ == "__main__":
    unittest.main()
