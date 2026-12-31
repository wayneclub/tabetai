"""Hours, prices and phone numbers of every platform reach the card in one form."""
from argparse import Namespace
from datetime import date
from unittest import TestCase

from tabetai.domain.closing_dates import closes_at_new_year, closing_dates
from tabetai.domain.dishes import extract_dishes
from tabetai.domain.values import menu_price_range, phone_number, stated_price
from tabetai.domain.week_hours import runs, week_hours
from tabetai.presentation.muse.recommendation import _booking_terms, _opening_hours, _price_range, _price_words
from tabetai.providers.adapters import naver, omakase
from tabetai.providers.clients.google_places import _week_hours

TODAY = date(2026, 11, 4)
ALL = list(range(7))
NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def read(text, market="JP"):
    return week_hours(text, market=market, today=TODAY)


class WeekHoursTest(TestCase):
    def test_phone_hours_are_not_opening_hours(self):
        days = "星期一，星期二，星期三，星期四，星期五，星期六，星期日 11:00 - 23:00"
        for note in (" 電話諮詢時間：11:00-23:00（星期日僅限12:00-23:00）", " お電話でのお問い合わせ時間(10:00~23:00)",
                     " 【4人以上團體預約說明】 僅能在開店時間（11:00/17:00）進行。"):
            self.assertEqual(week_hours(days + note, market="JP")[0], [(list(range(7)), [("11:00", "23:00")])], note)

    def test_clocks_without_minutes_and_noon_and_midnight(self):
        for text, span in (("Sun-Sat: 12noon – 2am", ("12:00", "02:00")), ("Sun-Sat: 8am – 12midnight", ("08:00", "00:00")),
                           ("Sun-Sat: 4PM - 3AM", ("16:00", "03:00"))):
            self.assertEqual(read(text, "AE")[0], [(ALL, [span])], text)

    def test_every_platform_format(self):
        lunch, dinner = ("12:00", "15:00"), ("18:30", "22:00")
        cases = {
            "openrice": (" / ".join(f"{d} 12:00–15:00, 18:30–22:00" for d in NAMES), [(ALL, [lunch, dinner])]),
            "two rows a day": (" / ".join(f"{d} 12:00–15:00 / {d} 18:30–22:00" for d in NAMES), [(ALL, [lunch, dinner])]),
            "am and pm": ("Mon 11:30 AM - 10:00 PM; Tue 11:30 AM - 11:00 PM", [([0], [("11:30", "22:00")]), ([1], [("11:30", "23:00")])]),
            "all day": (" / ".join(f"星期{d} 24小時營業" for d in "一二三四五六日"), [(ALL, [("00:00", "24:00")])]),
            "open 24 hours": ("Mon Open 24 hours; Tue closed", [([0], [("00:00", "24:00")]), ([1], [])]),
            "days by comma, then a notice": (
                "星期二，星期三 12:00 - 14:30 18:00 - 22:30 星期一，星期日 公休日 營業時間和節假日可能會發生變化，因此請在來店前與餐廳聯繫。",
                [([0, 6], []), ([1, 2], [("12:00", "14:30"), ("18:00", "22:30")])]),
            "list": (["星期一 11:30-23:00", "星期四 休息"], [([0], [("11:30", "23:00")]), ([3], [])]),
            "lines": ("星期一: 休息\n星期二: 12:00 – 14:30", [([0], []), ([1], [("12:00", "14:30")])]),
            "korean": ("수(11/4) 11:00 ~ 21:30 / 목(11/5) 휴무", [([2], [("11:00", "21:30")]), ([3], [])]),
        }
        for name, (text, rows) in cases.items():
            with self.subTest(name):
                self.assertEqual(read(text, "KR" if name == "korean" else "JP"), (rows, True))

    def test_closed_is_not_a_last_order(self):
        rows, whole = read("Mon closed / Tue 17:00-22:30")
        self.assertEqual((rows, whole), ([([0], []), ([1], [("17:00", "22:30")])], True))

    def test_a_break_splits_the_day(self):
        self.assertEqual(read("수(11/4) 11:30 ~ 22:00 14:30 ~ 18:00 브레이크타임", "KR")[0],
                         [([2], [("11:30", "14:30"), ("18:00", "22:00")])])

    def test_a_holiday_says_nothing_about_its_weekday(self):
        self.assertEqual(week_hours("금(1/1) 11:00 ~ 21:00 / 화(1/5) 11:00 ~ 21:00", market="KR", today=date(2026, 12, 30))[0],
                         [([1], [("11:00", "21:00")])])

    def test_left_out_notes_are_told(self):
        rows, whole = read("星期一，星期二 11:00 - 14:30 L.O. 14:00 星期六，節假日 17:00 - 22:00 ■ 店休日 盂蘭盆節")
        self.assertEqual(rows, [([0, 1], [("11:00", "14:30", "L.O. 14:00")]), ([5], [("17:00", "22:00")])])
        self.assertFalse(whole)

    def test_what_is_not_understood_gives_nothing(self):
        for text in (None, "", "营业中 21:30最后一份订单", "12:00～、19:00～", "祝日 11:00-15:00",
                     "Mon 11:00-15:00 members only"):
            self.assertIsNone(read(text), text)

    def test_lunch_and_dinner_sections(self):
        def meals(text, closed=None):
            return week_hours(text, closed=closed, market="JP", today=TODAY)

        early, late = ("17:30", "21:00"), ("17:30", "21:30")
        seiki = "【ランチ】 水曜～土曜 12:00 ～ 15:00 日曜 12:00 ～ 14:00 【ディナー】 平日 17:30 ～ 21:30 土祝 17:30 ～ 21:00"
        # The page says weekdays, but closes on Monday in another field.
        self.assertEqual(meals(seiki, "月曜"), ([([0], []), ([1], [late]), ([2, 3, 4], [("12:00", "15:00"), late]),
                                                 ([5], [("12:00", "15:00"), early]), ([6], [("12:00", "14:00")])], True))
        self.assertEqual(meals("平日・祝前日 昼 11:30 ～ 14:00 夜 17:00 ～ 23:00 土・日・祝日 昼 11:30 ～ 14:00 夜 16:00 ～ 23:00", "なし"),
                         ([([0, 1, 2, 3, 4], [("11:30", "14:00"), ("17:00", "23:00")]), ([5, 6], [("11:30", "14:00"), ("16:00", "23:00")])], True))
        self.assertEqual(meals("ランチ 11:30～15:00（13:30） 平日ディナー 17:00～21:00（L.O.19:00） 土日祝ディナー 17:00～21:30"),
                         ([([0, 1, 2, 3, 4], [("11:30", "15:00", "13:30"), ("17:00", "21:00", "L.O. 19:00")]),
                           ([5, 6], [("11:30", "15:00", "13:30"), ("17:00", "21:30")])], True))
        self.assertEqual(meals("昼 11:30 ～ 14:30 夜 17:00 ～ 21:00 ※前日までの予約制", "火曜日・木曜日"),
                         ([([0, 2, 4, 5, 6], [("11:30", "14:30"), ("17:00", "21:00")]), ([1, 3], [])], False))
        self.assertEqual(meals("■ディナー 【月～木／土日】 17:00 ～ 23:30 【金／祝前日】 17:00 ～ 24:00", "なし")[0],
                         [([0, 1, 2, 3, 5, 6], [("17:00", "23:30")]), ([4], [("17:00", "24:00")])])
        for text, closed in (("昼 11:30 ～ 14:30 夜 17:00 ～ 21:00", None),  # no day is named and its closing day is unknown
                             ("昼 11:30 ～ 14:30 夜 17:00 ～ 21:00", "館の休業日に準ずる"),
                             ("■和食 【昼】 11:00～15:00 ■バー 【夜】 18:00～24:00", "なし"),
                             ("昼 11:30 ～ 14:30（コース14:00 単品14:15） 夜 17:00 ～ 21:00", "なし"),
                             ("昼 11:30 ～ 14:30 夜 17:00 ～ 21:00 ※日曜は昼のみ", "なし")):
            self.assertIsNone(meals(text, closed), text)

    def test_notes_after_the_table_do_not_hide_it(self):
        table = "星期一，星期二 11:00 - 15:00 17:00 - 23:00"
        rows = [([0, 1], [("11:00", "15:00"), ("17:00", "23:00")])]
        self.assertEqual(read(table + " L.O. 料理22:30 飲品23:00"),
                         ([([0, 1], [("11:00", "15:00"), ("17:00", "23:00", "L.O. 22:30")])], True))
        for note, whole in ((" ■營業時間 【午餐】最晚入店時間 13:00 【晚餐】最晚入店時間 21:00", False),
                            (" ■店休日 2027年2月：2月7日（星期日）、11日（星期四）", True)):  # `closing_dates` tells them
            self.assertEqual(read(table + note), (rows, whole), note)
        for note in (" ■店休日 星期三", " ■店休日 每週星期三", " ■店休日 2月7日（星期日）、星期三"):
            self.assertEqual(read(table + note)[0], [*rows, ([2], [])], note)
        for note in (" ■店休日 1月3日（星期日）午餐休業", " ■營業時間 星期三 12:00 - 15:00", " ※星期三僅供午餐"):
            self.assertEqual(read(table + note), (rows, False), note)  # the card says that the page has more notes
        for note in (" 星期三 公休日 星期三為國定假日的情況下，星期四休息。", " 星期三 公休日 年末年初的營業時間如下： 31日 16:00～22:00 1日 休息"):
            self.assertEqual(read(table + note), ([*rows, ([2], [])], False), note)
        self.assertEqual(read("星期一，星期日，節假日後 24小時營業 ※自3月1日(星期六)起，營業時間將調整為24小時營業。 ■店休日 無休"),
                         ([([0, 6], [("00:00", "24:00")])], False))

    def test_holiday_hours_are_not_those_of_the_day_before(self):
        self.assertEqual(read("星期五，星期六 17:00 - 22:30 節假日 17:00 - 22:00 星期日 公休日")[0], [([4, 5], [("17:00", "22:30")]), ([6], [])])
        self.assertEqual(read("星期五，星期六 17:00 - 22:30 節假日 公休日")[0], [([4, 5], [("17:00", "22:30")])])
        self.assertEqual(read("星期六 17:00 - 00:00 L.O. 23:00 節假日 17:00 - 23:00 L.O. 22:00 節假日前 18:00 - 23:00")[0],
                         [([5], [("17:00", "00:00", "L.O. 23:00")])])
        self.assertEqual(read("星期六 17:00 - 22:30 星期日，節假日 公休日")[0], [([5], [("17:00", "22:30")]), ([6], [])])

    def test_hours_that_name_no_day_need_the_closing_day_field(self):
        for text, closed, rows in (
            ("17:30 ～ 23:00（22:30）", "日曜日", [([0, 1, 2, 3, 4, 5], [("17:30", "23:00", "22:30")]), ([6], [])]),
            ("17:00〜、20:00～", "日、月、祝 ※臨時営業または臨時休業となる場合がございます。", [([0, 6], []), ([1, 2, 3, 4, 5], [("17:00", ""), ("20:00", "")])]),
            ("平日 17:30 ～ 21:30", None, [([0, 1, 2, 3, 4], [("17:30", "21:30")])]),
        ):
            self.assertEqual(week_hours(text, closed=closed, market="JP", today=TODAY), (rows, True))

    def test_hot_pepper_rows(self):
        text = ("月～金: 11:30～14:00 （料理L.O. 13:30 ドリンクL.O. 13:30） 17:30～翌1:00 （料理L.O. 翌0:00 ドリンクL.O. 翌0:30） "
                "土、日、祝日: 14:00～23:00 （料理L.O. 22:00 ドリンクL.O. 22:00）")
        rows = [([0, 1, 2, 3, 4], [("11:30", "14:00", "L.O. 13:30"), ("17:30", "01:00", "L.O. 00:00")]), ([5, 6], [("14:00", "23:00", "L.O. 22:00")])]
        self.assertEqual(read(text), (rows, True))
        self.assertEqual(read(text + " お電話でのお問い合わせ時間(11:00~23:00)"), (rows, False))
        self.assertIsNone(read(text + " 金土祝前日は28:30閉店"))
        self.assertIsNone(read("月～金: 17:00～23:00 電話受付 11:00～23:00"))

    def test_closing_days_by_date(self):
        def dates(text):
            return list(closing_dates("星期一 11:00 - 15:00 " + text, today=date(2026, 12, 30)))

        self.assertEqual(dates("■店休日 2027年2月：2月7日（星期日）、11日（星期四） ■其他 備註"), [date(2027, 2, 7), date(2027, 2, 11)])
        self.assertEqual(dates("■店休日 12月29日、12月31日、1月2日"), [date(2026, 12, 31), date(2027, 1, 2)])
        for text in ("", "■店休日 不定休", "■店休日 1月3日（星期日）午餐休業", "■營業時間 2月7日", "■店休日 2月30日"):
            self.assertEqual(dates(text), [], text)

    def test_runs(self):
        self.assertEqual(runs([0, 1, 2, 4]), [(0, 2), (4, 4)])


class CardHoursTest(TestCase):
    def shown(self, info, lang="en", row=None):
        return _opening_hours(info, Namespace(lang=lang, market="US"), row)

    def test_the_card_groups_days_in_the_guests_language(self):
        info = {"hours": "Mon closed; " + "; ".join(f"{d} 5:00 PM - 10:00 PM" for d in NAMES[1:])}
        self.assertEqual(self.shown(info), "Mon Closed<br>Tue–Sun 17:00–22:00")
        self.assertEqual(self.shown(info, "zh-TW"), "週一 公休<br>週二–週日 17:00–22:00")

    def test_the_card_shows_meal_sections_by_day(self):
        info = {"hours": "【昼】 11:00～15:00(14:00) 【夜】 平日17:00～21:30 土休日17:00～22:00", "closed": "月曜日"}
        self.assertEqual(self.shown(info, "zh-TW"), "週一 公休<br>週二–週五 11:00–15:00 (14:00), 17:00–21:30<br>週六–週日 11:00–15:00 (14:00), 17:00–22:00")

    def test_closing_dates_are_told_under_the_week(self):
        when = date.today().replace(day=1).replace(year=date.today().year + 1)
        info = {"hours": "星期一，星期二，星期三，星期四，星期五，星期六，星期日 12:00 - 14:00 18:00 - 23:00 "
                         f"■店休日 {when.year}年{when.month}月：{when.month}月1日、2日、3日、4日、5日、6日、7日、8日、9日、10日"}
        self.assertTrue(self.shown(info, "zh-TW").startswith(f"每天 12:00–14:00, 18:00–23:00<br>另休 {when.month}/1–{when.month}/10"))

    def test_the_next_source_is_read_when_the_page_is_not_understood(self):
        page = {"hours": "■店休日 星期三 " + "備註" * 60, "google": {"hours": "Mon 11:00-15:00; Tue closed"}}
        self.assertTrue(self.shown(page).startswith("Mon 11:00–15:00<br>Tue Closed"))

    def test_google_fills_a_page_without_hours_and_unknown_days_are_said(self):
        google = {"google": {"some_hours": "Tue 17:00-22:00"}}
        self.assertEqual(self.shown(google), "Tue 17:00–22:00<br>Ask the restaurant about other days")
        self.assertEqual(self.shown({**google, "hours": "Mon 11:00-12:00, 13:00-14:00"}).count("Tue"), 0)
        self.assertIsNone(self.shown({}))


class SourceFieldsTest(TestCase):
    def test_google_needs_all_seven_days_to_state_the_week(self):
        def day(n, note=None):
            return ["", n, [2026, 11, 1 + n], [["", [[11, 30], [22]]]], 0, 1, *([["", "", note]] if note else [])]
        record = [None] * 203 + [[[day(n) for n in range(1, 8)]]]
        self.assertEqual(week_hours(_week_hours(record)["hours"])[0], [(ALL, [("11:30", "22:00")])])
        record[203] = [[day(1), day(2, note=1)]]
        self.assertEqual(_week_hours(record), {"some_hours": "Mon 11:30-22:00"})
        self.assertEqual(_week_hours([]), {})

    def test_naver_takes_breaks_out_and_doubts_a_holiday(self):
        def day(name, end="22:00", note=None):
            return {"day": name, "description": note, "businessHours": {"start": "11:00", "end": end} if end else None,
                    "breakHours": [{"start": "15:00", "end": "17:00"}]}
        names = "周一 周二 周三 周四 周五 周六".split()
        week = lambda *rows, today=date(2026, 12, 28): naver._week_hours({"newBusinessHours": [{"businessHours": [*rows]}]}, today)
        six = [*map(day, names)]
        self.assertTrue(week(*six, day("周日", None, "每周周日休息"))["hours"].endswith("Sat 11:00-15:00, 17:00-22:00 / Sun closed"))
        # A holiday does not tell the usual Sunday, but its own date is known.
        found = week(*six, day("周日", None, "元旦"))
        self.assertEqual((found["some_hours"].count("/"), "Sun" in found["some_hours"], "hours" in found), (5, False, False))
        self.assertEqual(found["dated_hours"], {"2027-01-03": {"status": "closed"}})
        self.assertNotIn("dated_hours", week(*six, day("周日", None, "元旦"), today=date(2026, 12, 29)))  # kept from yesterday
        self.assertEqual(week(*six, day("일(1/3)", "01:00", "새해"), today=date(2026, 12, 29))["dated_hours"],
                         {"2027-01-03": {"status": "special", "intervals": [[660, 900], [1020, 1500]]}})
        # Closed on Saturdays does not make a holiday on Sunday a closing day of every week.
        self.assertNotIn("Sun", week(*six[:5], day("周六", None, "每周周六休息"), day("周日", None, "元旦"))["some_hours"])
        filler = {"day": "周日", "description": None, "businessHours": {"start": "00:00", "end": "00:05"}, "breakHours": None}
        self.assertEqual({k: "Sun" in v for k, v in week(*six, filler).items()}, {"some_hours": False})
        self.assertEqual(naver._week_hours({}), {})

    def test_naver_reads_one_row_for_every_day(self):
        for label in ("매일", "每天"):
            found = naver._week_hours({"newBusinessHours": [{"businessHours": [
                {"day": label, "businessHours": {"start": "13:00", "end": "24:00"}, "breakHours": None}]}]})
            self.assertEqual(week_hours(found["hours"])[0], [(ALL, [("13:00", "24:00")])])

    def test_omakase_reads_the_shops_table(self):
        rows = {"席数": "カウンター:4席", "営業時間": "<p>12:00～、19:00～</p>", "お支払い方法": "現金、カード", "喫煙の可否": "不可",
                "最寄り駅": "銀座駅", "キャンセルポリシー": "予約時以降 5% <br>7日前からのキャンセル 30% <br>前日からのキャンセル 100%"}
        page = "".join(f"<tr><th scope='row'>{k}</th> <td>{v}</td></tr>" for k, v in rows.items())
        self.assertEqual(omakase._parse_table(page), {
            "seats": "カウンター:4席", "hours": "12:00～、19:00～", "payment_methods": "現金、カード", "non_smoking": "禁煙",
            "access": "銀座駅", "cancel_policy": "予約時以降: 5% / 7日前: 30% / 前日: 100%"})

    def test_stated_fees_replace_the_advice_to_check(self):
        args = Namespace(lang="en")
        self.assertEqual(_booking_terms({"cancel_policy": "予約時以降: 5% / 前日: 100%"}, args).count('<b class="fee">'), 2)
        self.assertNotIn("fee", _booking_terms({}, args))

    def test_prices_as_the_platform_states_them(self):
        for info, text in (({"price_range": "$401-800"}, "$401-800"), ({"price_range": "¥29,700 - 29,700"}, "¥29,700"),
                           ({"price_text": "10,000–29,999 KRW / 10,000–29,999 KRW"}, "₩10,000–29,999"),
                           ({"price_range": "501 - 1,000 baht"}, "THB 501 - 1,000"),
                           ({"google": {"price_range": "₩20,000–30,000"}}, "₩20,000–30,000"), ({}, None)):
            self.assertEqual(stated_price({}, info), text)
        self.assertEqual([_price_words(x) for x in ({"price": "1,500 KRW"}, {"price_text": "THB 594", "price": 594}, {"price": "免费"}, {})],
                         ["₩1,500", "฿594", None, None])

    def test_menu_prices_leave_out_the_cheapest_and_the_dearest(self):
        menu = [{"name": "x", "price": p} for p in ("₩1,000", "₩9,900", "₩16,000", "₩16,000", "₩18,000", "₩42,000", "₩56,000", "价格变动")]
        self.assertEqual(menu_price_range({"menu": menu}), "₩9,900–42,000")
        for other in (menu[:3], [*menu[:4], {"name": "x", "price": "$5"}], [{"name": "x", "price_jpy": 900}] * 5, []):
            self.assertIsNone(menu_price_range({"menu": other}))

    def test_the_price_line_says_that_it_is_the_menu(self):
        args, info = Namespace(lang="zh-TW"), {"menu": [{"name": "x", "price": "₩9,000"}] * 4}
        self.assertEqual(_price_range({}, info, args, None), "菜單 ₩9,000")
        self.assertEqual(_price_range({}, {**info, "price_text": "₩20,000"}, args, None), "₩20,000")

    def test_a_note_is_not_a_phone_number(self):
        self.assertIsNone(phone_number("+81-不明の為情報お待ちしております"))
        self.assertEqual(phone_number("+81-3-3342-8889"), "+81-3-3342-8889")

    def test_a_popular_shop_is_not_a_dish(self):
        self.assertEqual(extract_dishes(["あまり人気店になられては困ります"]), [])


class DetailTest(TestCase):
    def test_only_the_places_shown_have_their_own_page_read(self):
        from tempfile import TemporaryDirectory

        from tabetai.application.recommendation import recommend
        from tabetai.presentation.muse.compare import _write_compare
        from tabetai.presentation.muse.recommendation import _render_card
        from tabetai.providers.adapters.review_list import ReviewList

        class Catalog(ReviewList):
            read = []

            def search_page(self, query):
                return [{"id": str(i), "name": f"Sample {i}", "url": f"https://example.invalid/{i}/", "rating": 4.0,
                         "reviews": 500, "address": "Ginza"} for i in range(12)], False

            def search(self, query):
                return self.search_page(query)[0]

            def menus(self, *_):
                return {}

            def enrich(self, row, locale, **_):
                self.read.append(row["id"])
                if row["id"] == "1":
                    raise OSError("late")
                return {"name": "Other", "address": "Ginza 1-1", "hours": "Mon closed / Tue 17:00-22:00", "rating": 1.0}

        with TemporaryDirectory() as tmp:
            args = Namespace(area=None, keyword=None, genre=None, date=None, time=None, people=2, budget=None, meal=None, limit=2,
                             prefer=None, backup_limit=0, availability_days=1, out_dir=tmp, locale="en", lang="en")
            rows = recommend(args, catalog=Catalog(), render_card=_render_card, write_compare=_write_compare)["restaurants"]
            pages = [open(row["card_html"], encoding="utf-8").read() for row in rows]
        self.assertEqual(sorted(Catalog.read), ["0", "1"])
        self.assertEqual([(row["name"], row["rating"], row["address"]) for row in rows],
                         [("Sample 0", 4.0, "Ginza 1-1"), ("Sample 1", 4.0, "Ginza")])
        self.assertEqual(["Tue 17:00–22:00" in page for page in pages], [True, False])

    def test_details_come_in_a_form_the_card_can_use(self):
        from tabetai.providers.adapters.ifoodie import _hours_text
        from tabetai.providers.clients.wongnai import photo_url

        self.assertEqual(_hours_text(["星期一: 休息", "", "星期二: 12:00-14:00"]), "星期一: 休息 / 星期二: 12:00-14:00")
        self.assertEqual((_hours_text("12:00-14:00"), _hours_text([]), _hours_text(None)), ("12:00-14:00", None, None))
        self.assertEqual(photo_url("https://img.wongnai.com/p/_-x_/2020/03/09/a.jpg"), "https://img.wongnai.com/p/800x0/2020/03/09/a.jpg")
