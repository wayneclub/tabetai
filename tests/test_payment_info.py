"""What a place takes is read from each platform's own wording; "cash only" is never overstated."""

from unittest import TestCase

from tabetai.domain.signals import _payment_info


def read(text, name=None):
    found = _payment_info({"payment_methods": text}, None, name)
    return found["cash_only"], found["card_accepted"], found["cash_warning"]


class PaymentInfoTest(TestCase):
    def test_each_platform_says_that_cards_are_taken(self):
        for text in ("可信用卡付款 （VISA，JCB） 不接受電子貨幣 不接受二維碼支付",
                     "テーブル / レジ / VISA / Master / JCB / Amex / Diners",
                     "会計方法：テーブル カード：VISA / Master QRコード決済：不可",
                     "クレジットカード: 利用可 ：VISA､マスター / 電子マネー: 利用不可 / QRコード決済: 利用不可"):
            with self.subTest(text):
                self.assertEqual(read(text, "ラーメン見本"), (False, True, None))

    def test_a_place_that_takes_only_cash(self):
        for text in ("不接受信用卡付款 不接受電子貨幣 不接受二維碼支付",
                     "会計方法：レジ カード：カードはご利用頂けません。 QRコード決済：不可",
                     "クレジットカード: 利用不可 / 電子マネー: 利用不可 / QRコード決済: 利用不可",
                     "現金のみ"):
            with self.subTest(text):
                self.assertEqual(read(text), (True, False, "cash_only"))

    def test_no_cards_is_not_cash_only_when_the_phone_can_pay(self):
        for text in ("不接受信用卡付款 不接受電子貨幣 接受二維碼支付 （PayPay）",
                     "不接受信用卡付款 接受電子貨幣 不接受二維碼支付",
                     "カード：カードはご利用頂けません。 QRコード決済：PayPay",
                     "クレジットカード: 利用不可 / 電子マネー: 利用不可 / QRコード決済: 利用可 ：PayPay"):
            with self.subTest(text):
                self.assertEqual(read(text), (False, False, "no_cards"))

    def test_nothing_said_stays_unknown(self):
        self.assertEqual(read(None), (None, False, None))
        self.assertEqual(read(None, "ラーメン見本"), (None, False, "maybe_cash_only"))
        self.assertEqual(read("カードは使えます"), (None, False, None))
