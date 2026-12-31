"""Closed dates in the free notes of a page reach the card, its calendar and the choice of a visit."""
from argparse import Namespace
from datetime import date, timedelta
import re
from unittest import TestCase

from tabetai.domain.closing_dates import closes_at_new_year, closing_dates
from tabetai.domain.food_hours import restaurant_visit, visit_window
from tabetai.domain.shop_closing import closes_without_dates, shop_closing_dates
from tabetai.presentation.muse.recommendation import _availability_section, _opening_hours

TODAY = date(2026, 12, 30)


def days(first, last):
    return tuple(first + timedelta(days=n) for n in range((last - first).days + 1))


class ClosingDatesTest(TestCase):
    def test_notes_as_the_pages_write_them(self):
        new_year = days(date(2026, 12, 31), date(2027, 1, 4))
        for text, expected in {
            "■店休日 年末年初（12/31～1/4）": new_year,
            "17:00 - 22:00 《年末年初休業：2026年12月31日～2027年1月4日》": new_year,
            "晚餐 17:00～22:00 12月31日至1月4日休業。": new_year,
            "※營業時間可能會有所變更。 12月29日至1月3日將暫停營業，敬請見諒。": days(TODAY, date(2027, 1, 3)),
            "■店休日 12月31日、1月1日及1月2日休息。 1月3日17:00開始營業。": new_year[:3],
            "12/31~1/3休業、1/4より通常営業": new_year[:4],
            "年末年始:12月31日(木)~1月3日(日)休み": new_year[:4],
            "金(1/1) 휴무 / 토(1/2) 11:00 ~ 21:00": (date(2027, 1, 1),),
        }.items():
            self.assertEqual(closing_dates(text, today=TODAY), expected, text)
        self.assertEqual(closing_dates("館に準ずる（元日・点検日）", field=True, today=TODAY), (date(2027, 1, 1),))

    def test_other_dates_close_nothing(self):
        for text in ("※2025年12月31日至2026年1月2日為店休日。",  # last year's notice
                     "1月3日（星期六）休業",  # that day is a Sunday this time
                     "1月2日ランチ休業", "年末年初：12/31 11:00～19:00。其他日期照常營業。", "12/31から休業", "1/3まで休業",
                     "1月1日は通常営業", "8月13日休業", "元日を除く無休", "2月30日休業", "", None):
            self.assertEqual(closing_dates(text, today=TODAY), (), text)

    def test_a_new_year_closing_without_dates_is_said_only_near_it(self):
        self.assertTrue(closes_at_new_year("17:00 - 22:00 ■店休日 跨年期間", today=TODAY))
        self.assertTrue(closes_at_new_year("なし(年末年始休みあり)", field=True, today=TODAY))
        self.assertFalse(closes_at_new_year("■店休日 跨年期間", today=date(2026, 6, 1)))
        self.assertFalse(closes_at_new_year("■店休日 年末年初（12/31～1/4）", today=TODAY))
        self.assertFalse(closes_at_new_year("跨年期間 營業時間通知", today=TODAY))

    def test_google_and_the_page_are_read_together(self):
        info = {"hours": "■店休日 12/31", "google": {"dated_hours": {"2027-01-01": {"status": "closed"}, "2027-01-02": {"status": "uncertain"}}}}
        self.assertEqual(shop_closing_dates(info, today=TODAY), [date(2026, 12, 31), date(2027, 1, 1)])
        self.assertFalse(closes_without_dates({**info, "closed": "年末年始"}, today=TODAY))

    def test_a_shop_that_closed_for_good_is_never_open(self):
        gone = {"hours": "■ 營業時間 2023年12月31日閉店 ■ 店休日 全年無休"}
        for day, clock in ((None, None), ("2027-01-12", "19:00")):
            self.assertEqual(restaurant_visit({}, gone, day, clock, "JP")["reason"], "closed_down")
        self.assertIsNone(restaurant_visit({}, {"hours": "2099年12月31日閉店"}, None, None, "JP"))
        self.assertIsNone(restaurant_visit({}, {"hours": "17:00～23:00閉店"}, None, None, "JP"))

    def test_a_visit_on_a_closed_date_is_refused(self):
        hours = "星期一，星期二，星期三，星期四，星期五，星期六，星期日 17:00 - 23:00 ■店休日 年末年初（12/31～1/4）"
        special = {"google": {"dated_hours": {"2027-01-02": {"status": "special", "intervals": [[1020, 1380]]}}}}
        self.assertEqual(restaurant_visit({}, {"hours": hours, **special}, "2027-01-02", "19:00", "JP")["status"], "closed")
        self.assertEqual(restaurant_visit({}, {"hours": hours}, "2027-01-12", "19:00", "JP")["status"], "open")
        self.assertEqual(visit_window("17:00-23:00", "12/31～1/4", "2027-01-02", "19:00")["status"], "closed")


class CardTest(TestCase):
    def setUp(self):
        self.first = date.today() + timedelta(days=1)
        last = self.first + timedelta(days=2)
        self.info = {"hours": "星期一，星期二，星期三，星期四，星期五，星期六，星期日 17:00 - 23:00 "
                              f"■店休日 {self.first:%Y年%m月%d日}至{last:%Y年%m月%d日}"}
        self.args = Namespace(lang="zh-TW", market="JP", date=self.first.isoformat(), time="19:00")

    def day(self, offset):
        return (self.first + timedelta(days=offset)).isoformat()

    def test_the_calendar_and_the_hours_say_closed(self):
        read = [{"date": self.day(0), "times": []}, {"date": self.day(3), "times": ["19:00"]}]
        page = _availability_section(None, read, self.args, {"name": "Sample", "day_states": {self.day(1): "full"}}, self.info)
        page = re.sub(r"<script>.*?</script>", "", page, flags=re.S)
        for offset in range(3):
            self.assertIn(f'data-day="{self.day(offset)}"', page)
        self.assertEqual(page.count('<span class="sr-only">休息</span>'), 3)
        self.assertEqual(len(re.findall('<span class="avnone"><svg.*?</svg><span>休息</span>', page)), 3)
        self.assertEqual(page.count('viewBox="0 0 24 24" fill="currentColor"'), 4)  # three days and the legend
        self.assertNotIn("已滿", page)
        self.assertRegex(_opening_hours(self.info, self.args), f'^<b style="color:var\\(--c-bad\\)">{self.first.month}/{self.first.day} 休息</b><br>每天 17:00–23:00<br>另休 ')
        self.args.date = self.day(5)
        self.assertRegex(_opening_hours(self.info, self.args), "^每天 17:00–23:00<br>另休 ")

    def test_a_time_on_sale_says_more_than_a_notice(self):
        page = _availability_section(None, [{"date": self.day(0), "times": ["19:00"]}], self.args, {"name": "Sample"}, self.info)
        self.assertEqual(page.count('<span class="sr-only">休息</span>'), 2)


class SpecialHoursTest(TestCase):
    def test_a_holiday_week_shows_the_hours_of_its_dates(self):
        first = date.today() + timedelta(days=1)
        dates = {(first + timedelta(days=n)).isoformat(): {"status": "special", "intervals": [[480, 960]]} for n in (1, 2)}
        info = {"google": {"dated_hours": {first.isoformat(): {"status": "closed"}, **dates}}}
        start, end = first + timedelta(days=1), first + timedelta(days=2)
        said = f"特別營業 {start.month}/{start.day}–{end.month}/{end.day} 08:00–16:00"
        args = Namespace(lang="zh-TW", date=None)
        self.assertEqual(_opening_hours(info, args), f"{said}<br>另休 {first.month}/{first.day}")
        week = " / ".join(f"{day} 09:00-17:00" for day in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"))
        info["google"]["hours"] = week
        self.assertNotIn("特別營業", _opening_hours(info, args))  # the ordinary week is known
