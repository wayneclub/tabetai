"""The plan shown as the meal must be one this visit can book, and it must include food."""

import unittest

from tabetai.domain.course_rules import exclusion, pick_course, shown_courses
from tabetai.domain.ranking import _is_drink_or_seat_only
from tabetai.providers.adapters.course_terms import terms
from tabetai.providers.adapters.tabelog import parse_courses

THURSDAY, SATURDAY = "2027-01-14", "2027-01-16"

BLOCK = """<div class="rstdtl-course-list"><a class="rstdtl-course-list__target" href="{url}"></a>
<p class="rstdtl-course-list__course-title-text">{name}</p>
<dl class="rstdtl-course-list__course-rule">{rule}</dl>
<p class="rstdtl-course-list__price-num"><em>{price}日圓</em></p></div>"""


def page(*courses):
    return "".join(BLOCK.format(name=n, price=p, rule=r, url="") for n, p, r in courses)


def verdict(name, day=THURSDAY, clock="18:30", people=4):
    return exclusion({"name": name, **terms(name)}, day, clock, people)


class TabelogLimitsTest(unittest.TestCase):
    def test_the_stated_party_size_and_hours_become_limits(self):
        for rule in ("人數 2 - 10 可利用時間段 17:00 - 22:00", "Number of people 2 - 10 Available time 17:00 - 22:00"):
            [course] = parse_courses(page(("套餐", "5,000", rule)))
            self.assertEqual(
                {k: course.get(k) for k in ("min_people", "max_people", "start_time", "end_time")},
                {"min_people": 2, "max_people": 10, "start_time": "17:00", "end_time": "22:00"}, rule)
            self.assertIsNone(exclusion(course, THURSDAY, "18:30", 4))
            self.assertEqual(exclusion(course, THURSDAY, "18:30", 1), "party")
            self.assertEqual(exclusion(course, THURSDAY, "12:00", 4), "hours")

    def test_a_missing_or_single_number_is_not_an_upper_limit(self):
        [course] = parse_courses(page(("套餐", "5,000", "人數 1")))
        self.assertIsNone(exclusion(course, THURSDAY, "18:30", 4))
        [course] = parse_courses(page(("套餐", "5,000", "")))
        self.assertIsNone(exclusion(course, THURSDAY, "18:30", 4))

    def test_limits_in_a_translated_title_are_read(self):
        [course] = parse_courses(page(("21時～限定！吃喝無限暢享2000日圓◆12道菜", "2,000", "")))
        self.assertEqual(exclusion(course, THURSDAY, "18:30", 4), "hours")
        self.assertIsNone(exclusion(course, THURSDAY, "21:30", 4))


class TranslatedTitleTest(unittest.TestCase):
    def test_hours(self):
        for name in ("輕食南印度料理與飲料無限暢飲計劃※20時以後限定", "【17時前來店限定】早鳥套餐",
                     "早鳥優惠/午宴●17時前入店●九州爐端套餐", "★＜3000日圓＞套餐＜5道菜＞21時起可使用◎", "二次会コース 21時からご利用可能"):
            self.assertEqual(verdict(name), "hours", name)
        self.assertIsNone(verdict("【17時前來店限定】早鳥套餐", clock="16:30"))
        for name in ("飲料暢飲附套餐（18時前預約送甜點）", "2時起鍋的關東煮套餐", "營業至21時前的宴會套餐"):
            self.assertIsNone(verdict(name), name)

    def test_english_titles(self):
        cases = {
            "[Early Bird / Weekends and Public Holidays Only] Monjayaki Course": ("weekday", None),
            "[Early Discount / Weekdays Only] Monjayaki Course": (None, "weekday"),
            "[Monday to Thursday Only! Happy Hour Course]": (None, "weekday"),
            "Limited KIBORI Course (Weekends)! 7 Dishes": (None, None),
            "Course *Additional JPY 550 on Weekends and Public Holidays*": (None, None),
        }
        for name, expected in cases.items():
            self.assertEqual((verdict(name), verdict(name, SATURDAY)), expected, name)

    def test_weekdays(self):
        cases = {
            "【週一・週四限定！】世界啤酒套餐": (None, "weekday"),
            "【週一至週三限定】套餐": ("weekday", "weekday"),
            "【週末限定】燒肉套餐": ("weekday", None),
            "【週六日及假日限定】燒肉套餐": ("weekday", None),
            "【星期五、星期六限定】套餐": ("weekday", None),
            "每週一回更換菜單的套餐": (None, None),
        }
        for name, expected in cases.items():
            self.assertEqual((verdict(name), verdict(name, SATURDAY)), expected, name)


class AllYouCanEatSearchTest(unittest.TestCase):
    def test_tabelog_filters_the_list_itself(self):
        from argparse import Namespace

        from tabetai.application.recommendation.plan import plan_recommendation
        from tabetai.providers.adapters.tabelog import _search_filters
        args = Namespace(area="難波", keyword=None, genre="yakiniku", date=None, time="19:00", people=2, locale="tw",
                         limit=5, budget=None, meal=None, ayce="only")
        query = plan_recommendation(args, object()).discovery_query(args, object())
        self.assertEqual(_search_filters(query)[1]["ChkTabehoudai"], "1")
        args.ayce = "any"
        query = plan_recommendation(args, object()).discovery_query(args, object())
        self.assertNotIn("ChkTabehoudai", _search_filters(query)[1])


class MealPlanTest(unittest.TestCase):
    def test_drinks_with_food_ordered_separately_are_not_a_meal(self):
        for name in ("■當天ok!『2H單品飲料暢飲計劃』【全50種】自豪的招牌料理等您來享受♪1800日圓(含稅)",
                     "【附生啤酒】2小時暢飲單品計劃1,980日圓《僅限預約座位》",
                     "【高級飲品暢飲】2小時暢飲3800日圓！德國啤酒8種、軟飲料任飲！",
                     "【週末限定/單點無限暢飲】90分鐘無限暢飲◆生啤酒、日本酒",
                     "Weekday Special!! Order your favorite A la carte dishes♪ All you can drink plan【2 hours】",
                     "A la Carte All-You-Can-Drink Standard Course, 40 Varieties, 2 Hours JPY 1980",
                     "【当日OK】エビス生ビール付き2H飲み放題1,980円", "クラフトビール6種含む90分飲み放題",
                     "【この日は飲みたい方へ！】飲み放題２時間　お料理はアラカルトからご注文ください！",
                     "僅預約座位（座位隨意安排）", "僅限於座位的預約"):
            self.assertTrue(_is_drink_or_seat_only(name), name)

    def test_food_that_comes_with_drinks_stays_a_meal(self):
        for name in ("【宴會計劃 18,000日圓（含無限暢飲）】", "【黑毛和牛牛腸鍋、餃子】名物 附120分鐘飲料暢飲5000日圓",
                     "【伊勢海老炭燒與黑毛和牛牛排的盛宴】+21種標準飲品無限暢飲", "21時～限定！吃喝無限暢享2000日圓◆90分鐘無限暢飲",
                     "【附90分鐘無限暢飲】《冬日和》季節懷石『竹』", "【飲み放題付】博多ざんまい",
                     "All-You-Can-Eat & Soft Drink All-You-Can-Drink for 120 Minutes Plan",
                     "特別套餐 包含握壽司及多道單品料理，共21道菜品", "用您喜愛的甜品作結的主廚套餐"):
            self.assertFalse(_is_drink_or_seat_only(name), name)

    def test_the_pick_can_be_booked_for_this_visit(self):
        courses = [
            {"name": "21時～限定！吃喝無限暢享", "price_jpy": 2000, "start_time": "21:00"},
            {"name": "吃喝無限暢享套餐", "price_jpy": 2750, "min_people": 10},
            {"name": "招牌餃子套餐", "price_jpy": 3300},
        ]
        self.assertEqual(pick_course(courses, "dinner", None, THURSDAY, "18:30", 4)["price_jpy"], 3300)
        self.assertEqual(pick_course(courses, "dinner", None, THURSDAY, "18:30", 12)["price_jpy"], 2750)
        self.assertEqual(pick_course(courses, "dinner", None, None, None, None, usual=2000)["price_jpy"], 2000)

    def test_the_card_lists_what_this_visit_can_book(self):
        late, dinner = {"name": "21時～限定", "start_time": "21:00"}, {"name": "套餐"}
        self.assertEqual(shown_courses([late, dinner], THURSDAY, "18:30", 4), [dinner])
        self.assertEqual(shown_courses([late, dinner], None, None, 4), [late, dinner])
        # Better a list of what the place sells than an empty one.
        self.assertEqual(shown_courses([late], THURSDAY, "18:30", 4), [late])

    def test_a_notice_in_the_course_list_is_no_course(self):
        notices = [{"name": "※此套餐無法預約。請致電詢問。", "price_jpy": 3000}, {"name": "※12月31日～1月7日止營業※", "price_jpy": 1},
                   {"name": "特選套餐", "price_jpy": 3000, "summary": "本方案僅限持有股東優惠券的顧客使用。"},
                   {"name": "このコースはご予約できません", "price_jpy": 3000}, {"name": "株主優待券専用コース", "price_jpy": 3000}]
        meals = [{"name": "招牌套餐", "price_jpy": 5500}, {"name": "當日無法預約的特選套餐", "price_jpy": 6000},
                 {"name": "1月1日～1月3日限定 新年套餐（1/4公休）", "price_jpy": 8000}]
        self.assertIsNone(pick_course(notices, "dinner", None, THURSDAY, "18:30", 2))
        self.assertEqual(shown_courses(notices + meals, None, None, 2), meals)
        self.assertEqual(shown_courses(notices, THURSDAY, "18:30", 2), [])

    def test_no_meal_is_named_when_only_drinks_or_other_visits_remain(self):
        drinks = [{"name": "2小時無限暢飲", "price_jpy": 1800}]
        lunch = [{"name": "【ランチ】コース", "price_jpy": 2500}]
        self.assertIsNone(pick_course(drinks, "dinner", None, THURSDAY, "18:30", 4))
        self.assertIsNone(pick_course(lunch, "dinner", None, THURSDAY, "18:30", 4))


if __name__ == "__main__":
    unittest.main()
