"""Extra charges a platform states are shown, with their conditions, instead of "confirm at booking"."""

from argparse import Namespace
from unittest import TestCase

from tabetai.domain.signals import _service_charge
from tabetai.presentation.muse.common import _service_charge_note, _service_charge_text
from tabetai.providers.adapters.ikyu import _charge_note


def read(note):
    found = _service_charge({"service_charge_note": note})
    return found["has_service_charge"], [(i["type"], i["percent"] or i["amount_jpy"], i["conditional"]) for i in found["items"]]


class ServiceChargeTest(TestCase):
    def test_the_charges_a_page_states(self):
        for note, expected in {
            "サービス料：10％ チャージ：なし": [("service", 10, False)],
            "サービス料：10％（ランチ、ディナー共に） チャージ：なし ※1部屋5500円": [("service", 10, False)],
            "サービス料：ディナータイムのみ10％ チャージ：なし": [("service", 10, True)],
            "サービス料：なし チャージ：お1人様600円(税込) ※コース料金には含まれています。": [("seat", 600, True)],
            "サービス料：なし チャージ：お通し代539円（税込）": [("otoshi", 539, False)],
            "サービス料：10％ チャージ：550円（ディナーのみ）": [("service", 10, False), ("seat", 550, True)],
            "サービス料：10％ チャージ：個室利用料別途有り": [("service", 10, False), ("seat", None, True)],
            "お通し代：165円(税込)": [("otoshi", 165, False)],
            "チャージ料526円(税込)/22-翌5時まで深夜料金徴収（会計の10%）": [("seat", 526, False)],
            "音樂收費 ¥700（僅限酒吧時間） 原文 MUSIC CHARGE ¥700（BAR TIMEのみ）": [("seat", 700, True)],
            "サービス料10％ チャージ1,650円(税込 お通し2品付)": [("service", 10, False), ("seat", 1650, False)],
            "お席代としてお一人様660円（税込）いただいております。": [("seat", 660, False)],
            "消費税10%、お通し500円": [("otoshi", 500, False)],
            "夜・サービス料としてお通し550円": [("otoshi", 550, True)],
            "お通し700円(コース利用時はなし)": [("otoshi", 700, True)],
            "※お一人様ドリンク1杯以上でテーブルチャージ（300円）不要。お通し無し": [("seat", 300, True)],
            "MUSIC & SERVICECHARGE ￥700": [("seat", 700, False)],
        }.items():
            with self.subTest(note):
                self.assertEqual(read(note), (True, expected))

    def test_none_needs_the_page_to_say_so_about_service(self):
        self.assertEqual(read("サービス料：なし チャージ：なし"), (False, []))
        for note in ("チャージ料金ございません。", "お気軽にお問い合わせください", "－", None):
            with self.subTest(note):
                self.assertEqual(read(note), (None, []))

    def test_a_price_that_includes_service_is_not_an_extra(self):
        course = {"name": "甜點拼盤（各1,669日圓[含稅及服務費]）"}
        self.assertIsNone(_service_charge({}, course)["has_service_charge"])
        course = {"name": "每位￥46000起（含稅，服務費另計）"}
        self.assertTrue(_service_charge({}, course)["has_service_charge"])

    def test_the_card_says_when_a_charge_is_not_for_everyone(self):
        found = _service_charge({"service_charge_note": "サービス料：夜のみ：10％ チャージ：なし"})
        self.assertEqual(_service_charge_text(Namespace(lang="en"), found), "10% (in some cases)")

    def test_a_note_names_each_charge_once(self):
        for note, expected in (("サービス料：10％ チャージ：なし", "服務費 10%"),
                               ("サービス料：なし チャージ：お通し代539円（税込）", "小菜費 ¥539"),
                               ("サービス料：10％ チャージ：550円", "服務費 10%；席位費 ¥550")):
            found = _service_charge({"service_charge_note": note})
            self.assertEqual(_service_charge_note(Namespace(lang="zh-TW"), found), expected)

    def test_a_field_that_says_there_is_no_charge_adds_none(self):
        for note, verdict in {"なし": False, "サービス料、チャージ料無し": False, "サービス料は頂戴致しません。": False,
                              "サービス料はいただいておりません": False, "チャージ料なし": None, "頂いておりません。": False,
                              "ノーチャージ ノータックス": None, "サービス料・チャージなし": False}.items():
            with self.subTest(note):
                self.assertEqual(read(note), (verdict, []))
        self.assertEqual(read("サービス料なし、お通し代 500円"), (True, [("otoshi", 500, False)]))
        self.assertEqual(read("※1月2日・3日はサービス料10％を頂戴いたします。"), (True, [("service", 10, True)]))

    def test_a_minimum_spend_is_not_a_seat_fee(self):
        found = _service_charge({"service_charge_note": "ミニマムチャージ有（ご利用最低料金）女性:1500円/男性:3000円"})
        self.assertIsNone(found["has_service_charge"])
        self.assertEqual(found["items"], [])

    def test_a_table_charge_on_the_food_menu_is_a_seat_fee(self):
        found = _service_charge({"menu": [
            {"name": "シェアチャージ", "price_jpy": 1200},
            {"name": "テーブルチャージ", "price_jpy": 550},
        ]})
        self.assertEqual([(i["type"], i["amount_jpy"]) for i in found["items"]], [("seat", 550)])
        self.assertEqual(_service_charge_text(Namespace(lang="zh-TW"), found), "席位費 ¥550")

    def test_both_ikyu_sources_give_the_same_note(self):
        self.assertEqual(_charge_note("10％", "なし"), "サービス料：10％ チャージ：なし")
        self.assertEqual(_charge_note("", "なし"), "チャージ：なし")
        self.assertIsNone(_charge_note(None, ""))
