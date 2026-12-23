"""Localized text lint rules."""
import re

# ------------------------------------------------------------------ linter
_KANA_RE = re.compile(r"[ぁ-ゖァ-ヺー]")
_SIMPLIFIED = set("线车离铁桥乐难涩滨锦叶广内银东门绫学艺纲横国时这们个为来开关见长鹤绿斋云风气电"
                  "话号场区县岛湾宫馆厅楼层间点钟饭面汤烧鸡鱼虾贝猪鸭盐酱价万圆总无现实应该还进远运达边过")
_TRADITIONAL = set("綜網連結啟曆訂預綁認請論變費薦評變裡這們個為來開關見長鶴綠齋雲風氣電話號場區縣島灣宮館廳樓層間點鐘飯麵湯燒雞魚蝦貝豬鴨鹽醬價萬圓總無現實應該還進遠運達邊過線車離鐵橋樂難澀濱錦葉廣內銀東門綾學藝綱橫國時")
_MT_PATTERNS = [
    (re.compile(r"禦(?=[徒堂])"), "mt_place_prefix"),
    (re.compile(r"穀線"), "mt_line_name"),
    (re.compile(r"薰留"), "mt_place_name"),
    (re.compile(r"(車站車站|站站|線線)"), "mt_duplication"),
]
_JP_TERMS = ("煮干", "自家製", "和え玉", "豚骨", "出汁", "雰囲気", "コスパ",
             "行列", "現金のみ", "そば", "うどん", "満点", "かしわ", "中華麵",
             "蕎麥中", "SOBA", "soba", "名様", "食べ頃", "たべごろ")


def lint_text(text, lang, context="text"):
    """Generic checks, not enumeration: kana residue, simplified chars,
    machine-translation patterns, untranslated Japanese terms."""
    if not text:
        return []
    text = str(text)
    if lang == "ja":
        # Source pages are tw/en machine translation, so ja still needs a
        # Chinese-residue check (kana/counters/JP terms are fine in ja).
        issues = []
        for pat, kind in ((re.compile(r"步行|分鐘|車站"), "zh_residue"),
                          (re.compile(r"禦(?=[徒堂])|穀線|薰留"), "mt_place_name")):
            m = pat.search(text)
            if m:
                issues.append({"type": kind, "match": m.group(0),
                               "context": context, "text": text[:80]})
        return issues
    issues = []
    m = _KANA_RE.search(text)
    if m:
        issues.append({"type": "kana_residue", "match": m.group(0),
                       "context": context, "text": text[:80]})
    if lang == "zh-CN":
        bad = sorted({c for c in text if c in _TRADITIONAL})
        if bad:
            issues.append({"type": "traditional_chars", "match": "".join(bad),
                           "context": context, "text": text[:80]})
    if lang == "zh-TW":
        bad = sorted({c for c in text if c in _SIMPLIFIED})
        if bad:
            issues.append({"type": "simplified_chars", "match": "".join(bad),
                           "context": context, "text": text[:80]})
    for pat, kind in _MT_PATTERNS:
        m = pat.search(text)
        if m:
            issues.append({"type": kind, "match": m.group(0),
                           "context": context, "text": text[:80]})
    m = re.search(r"\d+\s*品", text)  # Japanese dish counter: 15品 -> 15道
    if m:
        issues.append({"type": "jp_counter", "match": m.group(0),
                       "context": context, "text": text[:80]})
    for term in _JP_TERMS:
        if term in text and not (term == "中華麵" and "中華拉麵" in text):
            issues.append({"type": "untranslated_term", "match": term,
                           "context": context, "text": text[:80]})
    return issues
