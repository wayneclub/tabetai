import argparse
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.domain.signals import _service_charge
from tabetai.providers.adapters import tabelog


class ProviderDetailTest(unittest.TestCase):
    def test_detail_command_resolves_booking_flag_from_public_page(self):
        html = '''
        <script type="application/ld+json">{"@type":"Restaurant","name":"Fixture Sukiyaki"}</script>
        <table><tr><th>Address</th><td>Osaka</td></tr>
        <tr><th>Reservations</th><td>予約可能</td></tr></table>
        '''
        url = "https://tabelog.com/en/osaka/A2701/A270107/12345678/"
        with patch.object(tabelog, "fetch", return_value=html) as fetch:
            row = tabelog.detail(argparse.Namespace(url=url, locale="en"))
        fetch.assert_called_once_with(url, "en")
        self.assertEqual(row["name"], "Fixture Sukiyaki")
        self.assertEqual(row["address"], "Osaka")
        self.assertIsNone(row["online_booking"])  # it may take them by phone only
        with patch.object(tabelog, "fetch", return_value=html + '<a class="js-show-yoyaku-modal">'):
            row = tabelog.detail(argparse.Namespace(url=url, locale="en"))
        self.assertIs(row["online_booking"], True)

    def test_the_charge_row_is_kept_apart_from_remarks(self):
        html = '''
        <script type="application/ld+json">{"@type":"Restaurant","name":"Fixture Bar"}</script>
        <table><tr><th>服務費和附加費</th><td>音樂收費 ¥700（僅限酒吧時間） 原文 MUSIC CHARGE ¥700（BAR TIMEのみ）</td></tr>
        <tr><th>備註</th><td>電話預約可用時間：17:00~24:00</td></tr></table>
        '''
        url = "https://tabelog.com/tw/tokyo/A1303/A130301/12345678/"
        with patch.object(tabelog, "fetch", return_value=html):
            row = tabelog.detail(argparse.Namespace(url=url, locale="tw"))
        self.assertEqual(row["service_charge_note"], "MUSIC CHARGE ¥700（BAR TIMEのみ）")
        self.assertEqual(row["remarks"], "電話預約可用時間：17:00~24:00")
        found = _service_charge(row)
        self.assertEqual([(i["type"], i["amount_jpy"], i["conditional"]) for i in found["items"]],
                         [("seat", 700, True)])

    def read(self, rows):
        page = "<table>" + "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in rows.items()) + "</table>"
        with patch.object(tabelog, "fetch", return_value=page):
            return tabelog.detail(argparse.Namespace(
                url="https://tabelog.com/tw/tokyo/A1303/A130301/12345678/", locale="tw"))

    def test_an_invented_translation_of_no_charge_is_not_believed(self):
        row = self.read({"服務費和附加費": "用餐時將會收取服務費，具體金額會在結帳時告知。 原文 なし "
                                  "此部分內容使用了自動翻譯。準確信息請諮詢店鋪。"})
        self.assertEqual(row["service_charge_note"], "なし")
        self.assertIs(_service_charge(row)["has_service_charge"], False)

    def test_the_facts_guests_ask_about_are_read(self):
        row = self.read({
            "包廂": "可 可容納4人", "禁煙・吸煙": "禁止吸煙", "服務費和附加費": "原文 サービス料10%",
            "服務": "提供多語言菜單（英語）, 有多語言服務人員（英語）", "關於兒童": "歡迎兒童, 可攜帶嬰兒車",
            "空間、設備": "平靜的環境, 有吧檯座位", "使用場景": "與家人/孩子 許多人推薦的用途。",
            "最大宴席可容納人數": "12人（座位）"})
        self.assertEqual(
            {key: row[key] for key in ("private_room", "non_smoking", "services", "children", "facilities",
                                       "occasions", "max_party", "dress_code")},
            {"private_room": "可 可容納4人", "non_smoking": "禁止吸煙",
             "services": "提供多語言菜單（英語）, 有多語言服務人員（英語）", "children": "歡迎兒童, 可攜帶嬰兒車",
             "facilities": "平靜的環境, 有吧檯座位", "occasions": "與家人/孩子", "max_party": "12人（座位）",
             "dress_code": None})
