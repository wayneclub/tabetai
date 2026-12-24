"""Plans a restaurant does not sell on the asked day, and names a list shows only in translation."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from tabetai.application.integration.venue_lookup import TRANSLATED_READS, confirmed_match
from tabetai.domain.course_rules import exclusion
from tabetai.domain.venue import same_place
from tabetai.domain.venue_data import combine
from tabetai.providers.adapters import ikyu
from tabetai.providers.adapters.hotpepper_terms import terms

FRIDAY, WEDNESDAY, HOLIDAY = "2027-01-15", "2027-01-13", "2027-01-01"  # all in January


def verdict(name, day=FRIDAY, clock="19:00", people=2, summary=None):
    return exclusion({"name": name, **terms(name, summary)}, day, clock, people)


class HotPepperTermsTest(unittest.TestCase):
    def test_stated_season_weekday_and_hours_exclude_other_visits(self):
        cases = {
            "【11～12月／120分飲放題付】おまかせコース": "date",
            "【12月限定！】ロティサリーチキン": "date",
            "≪12月24.25日限定≫ディナーコース": "date",
            "特典付★日～木・WEB予約限定★ゆったりコース": "weekday",
            "特別コース 土日祝限定DELUXE ver.": "weekday",
            "12:00~15:00限定●120分制●食べ飲み放題": "hours",
            "★21時以降限定★＜二次会コース＞": "hours",
        }
        for name, reason in cases.items():
            with self.subTest(name):
                self.assertEqual(verdict(name), reason)
        self.assertIsNone(verdict("特典付★日～木・WEB予約限定★ゆったりコース", WEDNESDAY))
        self.assertIsNone(verdict("★21時以降限定★＜二次会コース＞", clock="21:30"))
        self.assertIsNone(verdict("特別コース 土日祝限定DELUXE ver.", HOLIDAY))

    def test_words_that_do_not_limit_the_visit_keep_the_plan(self):
        for name in (
            "【1～2月／120分飲放題付】おまかせコース",
            "特典付★1人500円OFF＆日-木,祝は3H飲放★前日迄のWEB予約限定忘新年会コース",
            "【１日１組限定の完全貸し切り】飲み放題",
            "【ホットペッパー限定で生ビール付き】単品プラン",
            "【当日＆金土OK!!】単品飲み放題",
            "【平日・土日限定なし】コース",
            "【3時間飲み放題付】全8品",
        ):
            with self.subTest(name):
                self.assertIsNone(verdict(name))

    def test_party_size_comes_from_its_own_field(self):
        self.assertEqual(terms("a", "コース品数：8品／利用人数：4～50名"), {"min_people": 4, "max_people": 50})
        self.assertEqual(terms("a", "利用人数：2名～"), {"min_people": 2})
        self.assertEqual(terms("a", "利用人数：2名"), {"min_people": 2, "max_people": 2})

    def test_a_season_can_run_over_the_new_year(self):
        self.assertEqual(terms("【11～2月】鍋コース")["months"], [1, 2, 11, 12])


class ChristmasTest(unittest.TestCase):
    def test_christmas_plans_without_a_period_are_not_sold_in_january(self):
        for name in ("【NATALE 2026】クリスマスランチ", "【X’mas限定】プレート付", "2026 Xmas DINNER COURSE"):
            with self.subTest(name):
                self.assertEqual(exclusion({"name": name}, FRIDAY, None, 2), "date")
                self.assertIsNone(exclusion({"name": name}, "2026-12-24", None, 2))
        stated = {"name": "Christmas in July", "date_ranges": [("2027-01-10", "2027-01-20")]}
        self.assertIsNone(exclusion(stated, FRIDAY, None, 2))


class IkyuVisitTest(unittest.TestCase):
    def check(self, *, time="19:00", plan_id=None):
        self.asked = []

        def graphql(query, variables, restaurant_id=None):
            if "GetTimes" in query:
                return {"data": {"restaurant": {"reservableTimes": ["19:00"]}}}
            self.asked.append(variables["searchInput"])
            plans = [{"plan": {"planId": pid, "price": 9500}} for pid in ("11", "12")]
            course = {"course": {"courseId": "1", "name": "Dinner"}, "plans": plans}
            return {"data": {"restaurant": {"searchPlans": {"courses": [course], "seatOnlyPlans": []}}}}

        args = SimpleNamespace(id="100001", date=FRIDAY, time=time, people=2, plan_id=plan_id)
        return ikyu.booking_check(args, catalog=ikyu.IkyuCatalog(graphql_fn=graphql))

    def test_plans_are_asked_for_the_visit(self):
        self.check()
        self.assertEqual(self.asked, [{"visitDate": FRIDAY, "visitTime": "19:00", "visitorsCount": 2}])
        self.check(time="21:00")
        self.assertEqual(self.asked, [{"visitDate": FRIDAY, "visitorsCount": 2}])

    def test_a_chosen_plan_that_is_not_sold_then_is_not_available(self):
        self.assertTrue(self.check(plan_id="12")["slot_available"])
        gone = self.check(plan_id="99")
        self.assertEqual((gone["slot_available"], gone["reason"], gone["slots"]), (False, "plan_not_sold", []))


class TranslatedListTest(unittest.TestCase):
    TARGET = {"name": "海鮮農場 博多駅前通り店", "telephone": "092-000-0000", "address": "福岡市博多区博多駅前3-26-5",
              "geo": {"lat": 33.5892, "lng": 130.4165}}

    def match(self, rows, page, **kwargs):
        catalog = Mock(spec=["identity"], identity=Mock(return_value=page))
        for key, value in kwargs.items():
            setattr(catalog, key, value)
        return confirmed_match(self.TARGET, rows, catalog, "tw", identity_limit=5), catalog.identity.call_count

    def test_a_translated_branch_is_checked_on_its_page(self):
        row = {"name": "海鮮農場 博多站前通店", "url": "u"}
        page = {**self.TARGET, "name": row["name"], "venue_alias": self.TARGET["name"]}
        self.assertEqual(self.match([row], page, list_names_translated=True)[0]["url"], "u")
        self.assertEqual(self.match([row], page), (None, 0))

    def test_unrelated_translated_rows_cost_few_reads_and_never_match(self):
        rows = [{"name": f"別的店{n}", "url": str(n)} for n in range(5)]
        page = {"name": "別の店", "telephone": "092-111-1111"}
        self.assertEqual(self.match(rows, page, list_names_translated=True), (None, TRANSLATED_READS))

    def test_a_joined_name_also_stands_for_its_other_half(self):
        joined = {"name": "SAMPLE / RISTORANTE サンプル / リストランテ", "name_ja": "SAMPLE / RISTORANTE",
                  "telephone": "03-0000-0000", "geo": {"lat": 35.67167, "lng": 139.76403}}
        other = {"name": "サンプル / リストランテ", "telephone": "050-0000-0000", "geo": {"lat": 35.67168, "lng": 139.76397}}
        self.assertIs(same_place(joined, other), True)
        self.assertIsNot(same_place(joined, {**other, "name": "サンプル / バー"}), True)

    def test_other_spellings_of_one_fact_are_not_conflicts(self):
        main = {**self.TARGET, "provider": "hotpepper", "url": "a"}
        other = {**self.TARGET, "provider": "tabelog", "url": "b", "name": "海鮮農場 博多站前通店",
                 "venue_alias": main["name"], "telephone": "+81-92-000-0000", "geo": {"lat": 33.58921, "lng": 130.41651}}
        found = combine(main, [other])
        self.assertEqual((list(found["sources"]), found["conflicts"]), (["hotpepper", "tabelog"], []))


if __name__ == "__main__":
    unittest.main()
