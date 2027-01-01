"""The homepage demo reads a request typed in any of its six languages."""
import json
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
# Today is Thursday 2026-12-31, so the next Wednesday is 6 days ahead.
RUN = """
function t(){return {dayAfter:'day after',tomorrowEve:'tomorrow',tonight:'tonight',today:'today'}}
function relDate(n){return '+'+n}
function fmtDate(d){return d+'/'}
var RealDate=Date;Date=function(){return new RealDate(2026,11,31,12)};
var asked=null,said=null;
function me(){} function setMode(){} function bot(){} function scenarioChips(){asked=null}
function startScenario(key,o){asked=[key,o.people,o.date||null,o.time||null,o.budget];said=o.whenLabel||null}
"""


@unittest.skipUnless(shutil.which("node"), "needs Node.js to run the page's script")
class DemoInputTest(unittest.TestCase):
    @staticmethod
    def read(requests, result="asked"):
        page = (ROOT / "site/index.html").read_text(encoding="utf-8")
        script = page[page.index("var WEEKDAY="):page.index("function syncLangMenu(")]
        ask = f"console.log(JSON.stringify({json.dumps(requests)}.map(function(s){{handleText(s);return {result}}})))"
        done = subprocess.run(["node", "-e", RUN + script + ask], capture_output=True, text=True, timeout=30, check=True)
        return json.loads(done.stdout)

    def check(self, cases):
        for (request, expected), found in zip(cases.items(), self.read(list(cases))):
            with self.subTest(request=request):
                self.assertEqual(found, expected)

    def test_one_request_means_the_same_in_every_language(self):
        same = ["yakiniku", 2, "+6", "20:30", 6000]
        self.check({request: same for request in (
            "新宿燒肉，兩個人，週三晚上8點半，預算6000",
            "新宿烤肉，两个人，周三晚上8点半，预算6000",
            "新宿で焼肉、二人、水曜日の夜8時半、予算6000円",
            "신주쿠 야키니쿠, 두 명, 수요일 저녁 8시 반, 예산 6000엔",
            "Shinjuku yakiniku for two, Wednesday 8:30 pm, budget 6000",
            "Shinjuku barbacoa japonesa para dos, miércoles a las 8 y media de la noche, presupuesto 6000 yenes",
        )})

    def test_the_examples_in_the_input_box(self):
        examples = [json.loads((ROOT / f"i18n/site/home-{lang}.json").read_text(encoding="utf-8"))["t"]["placeholder"]
                    for lang in ("en", "zh-TW", "zh-CN", "ja", "ko", "es")]
        self.check({example: ["yakiniku", 2, "+1", None, 0] for example in examples})

    def test_people(self):
        self.check({f"ramen {words}": ["ramen", count, None, None, 0] for words, count in {
            "4人": 4, "三位": 3, "两位": 2, "一个人": 1, "ふたり": 2, "三名": 3, "세 명": 3, "네명": 4, "혼자": 1,
            "three people": 3, "party of 5": 5, "table for 4": 4, "2 guests": 2,
            "2 personas": 2, "dos personas": 2, "mesa para 4": 4, "para dos": 2, "somos tres": 3,
            "": None}.items()})

    def test_days(self):
        self.check({f"ramen {words}": ["ramen", None, day, None, 0] for words, day in {
            "星期五": "+1", "礼拜天": "+3", "周四": "+7", "金曜": "+1", "日曜日": "+3", "일요일": "+3", "friday": "+1",
            "Tues": "+5", "明晚": "+1", "あした": "+1", "明後日": "+2", "あさって": "+2", "今晩": "+0", "오늘 저녁": "+0",
            "tomorrow": "+1", "domingo": "+3", "lunes": "+4", "miércoles": "+6", "miercoles": "+6",
            "sábado": "+2", "sabado": "+2", "mañana": "+1", "pasado mañana": "+2", "esta noche": "+0",
            "hoy": "+0"}.items()})

    def test_times(self):
        self.check({f"ramen {words}": ["ramen", None, None, clock, 0] for words, clock in {
            "19:00": "19:00", "8:30": "08:30", "晚上8:30": "20:30", "8點": "20:00", "上午11點": "11:00", "12点": "12:00",
            "19時": "19:00", "午後7時15分": "19:15", "오후 7시 30분": "19:30", "7pm": "19:00", "7:15 p.m.": "19:15",
            "11am": "11:00", "12:30 pm": "12:30", "2時間": None, "2시간": None,
            "a las 8 y media": "20:30", "8 y media de la noche": "20:30", "a las 7 de la tarde": "19:00",
            "a las 11 de la mañana": "11:00", "a las 8 de la mañana": "08:00"}.items()})

    def test_budgets(self):
        self.check({f"ramen {words}": ["ramen", None, None, None, yen] for words, yen in {
            "每人5,000": 5000, "人均5000": 5000, "8000日元": 8000, "予算は1万円": 10000, "1.5万円": 15000,
            "예산 1만엔": 10000, "¥6000": 6000, "budget 6k": 6000, "7000 yen": 7000,
            "presupuesto 6000": 6000, "6000 yenes": 6000, "presupuesto 6 mil": 6000, "6 mil yenes": 6000,
            "5000 por persona": 5000, "por persona 5000": 5000}.items()})

    def test_a_weekday_is_not_a_head_count(self):
        self.check({"拉麵 週三人均5000": ["ramen", None, "+6", None, 5000]})

    def test_the_reply_repeats_the_day_and_the_time(self):
        cases = {"ramen wednesday 8:30 pm": "+6/ 20:30", "拉麵 週三": "+6/", "拉麵 明天晚上8點": "tomorrow 20:00",
                 "拉麵 明晚": "tomorrow", "拉麵 後天19:00": "day after 19:00", "拉麵 8點": "+1/ 20:00", "拉麵": None,
                 # "tomorrow" is worded as tomorrow evening, which a lunch is not.
                 "拉麵 明天中午12點": "+1/ 12:00", "ramen tomorrow 11am": "+1/ 11:00"}
        for (request, expected), found in zip(cases.items(), self.read(list(cases), "said")):
            with self.subTest(request=request):
                self.assertEqual(found, expected)


if __name__ == "__main__":
    unittest.main()
