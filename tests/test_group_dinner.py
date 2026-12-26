"""All-you-can-drink is a preference of its own: read from the shop's page, and it picks the course."""

import sys
from argparse import Namespace
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.dietary import evidence, needs
from tabetai.application.host.card_assist import facts_of
from tabetai.application.recommendation.plan import plan_recommendation
from tabetai.domain.course_rules import pick_course
from tabetai.domain.signals import _pref_list, _pref_matches, _review_pills
from tabetai.providers.adapters import hotpepper, tabelog

FOOD = {"name": "季節の宴会コース 8品", "price_jpy": 4000}
DRINKS = {"name": "宴会コース 8品 2時間飲み放題付き", "price_jpy": 5000}


def args(prefer="ayce_drink", **more):
    return Namespace(**{**dict(allergy=None, avoid=None, no_raw=False, prefer=prefer, genre=None), **more})


def matched(info, course=None, prefer="ayce_drink"):
    return [m["evidence"] for m in _pref_matches(info, course, _pref_list(args(prefer)))]


class GroupDinnerTest(TestCase):
    def test_the_words_people_use_name_it_and_never_mean_food(self):
        for word in ("飲み放題", "喝到飽", "暢飲", "nomihodai", "ayce_drink"):
            self.assertEqual(_pref_list(args(word)), ["ayce_drink"], word)
        self.assertEqual(_pref_list(args("吃到飽")), ["ayce"])
        self.assertEqual(matched({"courses": [{"name": "食べ放題コース"}]}), [])

    def test_the_shop_page_or_a_course_proves_it_and_a_review_does_not(self):
        self.assertEqual(matched({"drink_plans": "飲み放題 あり"}), ["飲み放題 あり"])
        self.assertEqual(matched({"courses": [DRINKS]}), [DRINKS["name"]])
        self.assertEqual(matched({"drink_plans": "なし", "courses": [DRINKS]}), [DRINKS["name"]])
        self.assertEqual(matched({"drink_plans": "なし"}), [])
        self.assertIn("無限暢飲", matched({"courses": [{"name": "和み", "summary": "精選食材" * 20 + "附120分鐘無限暢飲"}]})[0])
        self.assertEqual(matched({"reviews_recent": [{"excerpt": "可惜沒有喝到飽"}]}), [])

    def test_the_host_sees_the_wish_the_proof_and_a_stated_no(self):
        self.assertEqual(needs(args()), {"preferences": ["ayce_drink"]})
        info = {"drink_plans": "飲み放題 あり"}
        self.assertEqual(evidence({"name": "見本"}, info, None, args()), {"preferences": {"ayce_drink": "飲み放題 あり"}})
        self.assertEqual(facts_of({"drink_plans": "なし"}), {"drinks": "なし"})

    def test_the_plan_comes_with_drinks_only_when_asked_and_within_the_budget(self):
        def pick(budget=None, **more):
            return pick_course([FOOD, DRINKS], "dinner", budget, "2027-01-19", "19:00", 8, usual=4000, **more)
        self.assertEqual(pick(), FOOD)
        self.assertEqual(pick(drinks=True), DRINKS)
        self.assertEqual(pick(budget=4500, drinks=True), FOOD)

    def test_a_card_names_it_once(self):
        both = {"courses": [{"name": "食べ飲み放題コース"}]}
        pills = _review_pills(both, None, ["ayce_drink"])
        self.assertEqual([p for p in pills if p.startswith("All-you")], ["All-you-can-eat & drink"])

    def test_a_catalog_that_filters_is_asked_for_it(self):
        catalog = Namespace(accepts_preferences=True)
        options = args(limit=5, meal="dinner", time="19:00", date=None, people=8, budget=None, area="渋谷", keyword=None, locale="tw")
        query = plan_recommendation(options, catalog).discovery_query(options, catalog)
        self.assertEqual((query.ayce_drink, query.ayce_food), (True, False))

    def test_each_shop_page_states_it_in_its_own_row(self):
        head = '<script type="application/ld+json">{"@type":"Restaurant","name":"見本"}</script><table>'
        for row, stated in (("<th>飲み放題</th><td>あり</td>", "飲み放題 あり"), ("<th>飲み放題</th><td>なし</td>", "なし"),
                            ("<th>食べ放題</th><td>あり</td>", None)):
            page = hotpepper.parse_web_detail(f"{head}<tr>{row}</tr></table>", "https://www.hotpepper.jp/strJ000000001/")
            self.assertEqual(page["drink_plans"], stated)
        url = "https://tabelog.com/tw/tokyo/A1303/A130301/13000001/"
        for text, stated in (("喝到飽, 吃到飽", "喝到飽, 吃到飽"), ("吃到飽", None)):
            with patch.object(tabelog, "fetch", return_value=f"{head}<tr><th>套餐</th><td>{text}</td></tr></table>"):
                self.assertEqual(tabelog.detail(Namespace(url=url, locale="tw"))["drink_plans"], stated)
