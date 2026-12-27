"""Unified facility signals from platform-structured fields.

Each platform already curates facility data (Tabelog 設備・サービス,
Hot Pepper 設備， Ikyu/TableCheck tags). Map every platform's field
names onto one signal vocabulary here; pills and scoring read only
this layer. Adding a platform = adding rows to the table, no new logic.
Review extraction only supplements what platforms do not structure
(atmosphere signals like 觀光客多 / 在地人愛去）.
"""
import re

# signal -> (positive patterns, negative patterns) matched against
# platform field names/values in ja/zh/en.
_SIGNALS = {
    "private_room": (r"個室|包廂|包厢|private room", r"個室なし|無包廂"),
    "parking": (r"駐車場|停車|停车|parking", r"駐車場なし|無停車"),
    "wifi": (r"wi-?fi|無線lan", r"wi-?fiなし"),
    "barrier_free": (r"バリアフリー|無障礙|无障碍|barrier.?free|車椅子", None),
    "terrace": (r"テラス|露台|terrace|オープンテラス", None),
    "counter": (r"カウンター|吧台|counter", None),
    "sofa": (r"ソファ|沙發|sofa", None),
    "kids_ok": (r"お子様|子供可|兒童|儿童|kids|ベビーカー", r"お子様不可|兒童不可"),
    "pets_ok": (r"ペット可|寵物|宠物|pets? (ok|allowed)", r"ペット不可"),
    "charter": (r"貸切|包場|包场|charter", r"貸切不可"),
    "english_menu": (r"英語メニュー|英文菜單|english menu|外国語メニュー", None),
    "card_ok": (r"カード可|信用卡|credit card|カード利用可", r"カード不可|現金のみ|只收現金"),
    "e_money": (r"電子マネー|電子支付|qrコード決済|paypay", None),
}


def facility_signals(info):
    """{signal: True/False} from a shop info dict's structured fields.
    Unknown stays absent — never guessed."""
    if not info:
        return {}
    text = " ".join(str(v) for v in info.values() if isinstance(v, (str, int)))
    out = {}
    for signal, (pos, neg) in _SIGNALS.items():
        if neg and re.search(neg, text, re.I):
            out[signal] = False
        elif re.search(pos, text, re.I):
            out[signal] = True
    return out
