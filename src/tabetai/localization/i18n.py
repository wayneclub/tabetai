"""Tabetai i18n."""

import json
import re
from pathlib import Path

_LOCALE = Path(__file__).with_name("locale")
_STRINGS = json.loads((_LOCALE / "strings.json").read_text(encoding="utf-8"))
# Single-source glossary (locale/glossary.json): common-confusables seed
# vocabulary integrating every accumulated correction (dish names, place
# machine-translation fixes, food/pill labels, booking terms). Program
# fallback, seed cache and agent batch-translation hints all read this one
# file -- never maintain a second copy. It is a seed, not exhaustive
# correction; new terms arrive via local overlay + export-translations PR.
GLOSSARY = json.loads((_LOCALE / "glossary.json").read_text(encoding="utf-8"))["entries"]



# Traditional -> simplified script conversion (zh-CN) with OpenCC's character table, which
# tools/import_opencc.py writes. Script only: wording differences (訂位/预订) are handled in the zh-CN strings.
_T2S_PAIRS = "".join(line for line in (_LOCALE / "traditional-simplified.txt").read_text(encoding="utf-8").splitlines()
                     if not line.startswith("#"))
_T2S = str.maketrans(dict(zip(_T2S_PAIRS[::2], _T2S_PAIRS[1::2], strict=True)))


def to_simplified(text):
    return text.translate(_T2S) if text else text


def _common(char):
    """Whether this is one of the 5401 characters in everyday Traditional Chinese (Big5 level 1)."""
    try:
        return 0xA4 <= char.encode("big5")[0] <= 0xC6
    except UnicodeEncodeError:
        return False


# Simplified -> traditional. A character that Traditional Chinese uses too (里, 面, 松) stays as it is, since
# one character cannot tell. Of several traditional forms the common one wins, or the one named here.
_S2T = {}
for _trad, _simp in zip(_T2S_PAIRS[::2], _T2S_PAIRS[1::2], strict=True):
    if not _common(_simp) and (ord(_simp) not in _S2T or _common(_trad) and not _common(_S2T[ord(_simp)])):
        _S2T[ord(_simp)] = _trad
_S2T.update(str.maketrans("尽当历纤恶复钟鸡须汇签发脏线苏", "盡當歷纖惡復鐘雞須匯籤發髒線蘇"))
_NOODLES_RE = re.compile(r"(?<=[冷拉汤湯炒酱醬拌凉涼泡麦麥冬龙龍削肉吞])面(?![包积積前条條])|面(?=[条條馆館])")


# These characters are written in Traditional Chinese too, so only the word around them can tell.
_S2T_WORDS = [(re.compile(pattern), to) for pattern, to in (
    # A Traditional text writes these too, in names or in another sense, so each one names its neighbours.
    (r"里(?=[面頭外邊])(?<![公鄰英萬海]里)|(?<=[這那哪心夜家城店嘴屋房鍋碗湯口肚])里", "裡"),
    (r"(?<=[然之以最今前日午稍飯餐隨背完場])后|(?<=[一二兩三四五六七八九十幾\d]天)后|(?<![皇王太天影歌神])后(?![里羿冠豐妃土海宮])", "後"), (r"于", "於"), (r"云(?!亦)", "雲"),
    (r"(?<=[輕放寬蓬])松", "鬆"), (r"(?<=老)板", "闆"), (r"(?<=[計規企])划", "劃"), (r"采(?=[用取購光摘訪])", "採"), (r"推荐", "推薦"),
    (r"(?<=[特定炒烤腌自手秘調精研])制|制(?=[作成造])", "製"), (r"丰(?=[富盛滿厚])", "豐"), (r"朴(?=[實素])", "樸"),
    (r"(?<=[多其剩])余|余(?=[韻味溫])", "餘"), (r"意大利面|意面", "義大利麵"), (r"意大利", "義大利"), (r"面(?=包)|(?<=千層)面", "麵"),
    (r"游(?=[客玩覽戲樂記])|(?<=[旅導郊出暢漫周環夜遨])游", "遊"), (r"復(?=[合雜數製制印])|(?<=重)復", "複"), (r"愿", "願"),
    (r"(?<=[詞語字])匯", "彙"), (r"雜志", "雜誌"), (r"盡(?=[管量快早可])", "儘"), (r"(?<=[精雅別細])致", "緻"), (r"(?<=合)并", "併"), (r"并", "並"),
    (r"咸(?=[魚蛋甜香粥豬肉湯鮮味淡])|(?<=[偏微太鮮甜])咸", "鹹"), (r"谷(?=物)|(?<=五)谷", "穀"), (r"卷(?=餅)|(?<=[春蛋])卷", "捲"),
    (r"干(?=[杯淨燥鍋拌煎煸])|(?<=[餅肉萄晾烘風])干", "乾"), (r"(?<=[一兩二三四五六七八九十幾每半])只(?=[雞蝦蟹鴨鵝魚貓狗])", "隻"),
    (r"(?<!茶)几(?=[個種次家樣天年位道款何乎])|(?<=好)几", "幾"), (r"(?<![舞吧柜櫃平後])台風(?![格味])", "颱風"), (r"郁金香", "鬱金香"), (r"鐘路", "鍾路"))]


def in_traditional_script(value):
    """The same record with its Simplified Chinese text in Traditional characters. A line in Japanese stays."""
    if isinstance(value, dict):
        return {key: item if "url" in str(key) else in_traditional_script(item) for key, item in value.items()}
    if isinstance(value, list):
        return [in_traditional_script(item) for item in value]
    if not isinstance(value, str):
        return value
    return "\n".join(line if re.search(r"[\u3040-\u30ff]", line) else _traditional(line) for line in value.split("\n"))


def _traditional(line):
    line = _NOODLES_RE.sub("麵", line).translate(_S2T)
    for pattern, to in _S2T_WORDS:
        line = pattern.sub(to, line)
    return line


DEFAULT_LANG = "en"  # UI fallback; agents pass --lang from the user's chat language.


def _glossary_pairs(categories):
    out = {}
    for e in GLOSSARY:
        if e["category"] not in categories:
            continue
        for lang in ("zh-TW", "en", "ko"):
            if e.get(lang) and e[lang] != e["source"]:
                out.setdefault(lang, []).append([e["source"], e[lang]])
        # zh-CN derives from the zh-TW value by script conversion, except
        # place_mt_correction whose source is already simplified/mistranslated
        # Chinese: there the correction itself converts (東京 -> 东京).
        if e.get("zh-TW"):
            cn = to_simplified(e["zh-TW"])
            if cn != e["source"]:
                out.setdefault("zh-CN", []).append([e["source"], cn])
    return out


# Dish/course/menu fallback dictionary, built from the glossary.
DISH_I18N = _glossary_pairs({"dish", "booking"})

# Place-name safety net (last resort only; structured template rendering in
# translate.py is the primary path): Tabelog's localized pages mistranslate
# station/line names (日比谷線 -> 日比穀線, 御徒町 -> 禦徒町) and leak
# simplified forms. Addresses/restaurant names never pass through here.
PLACE_I18N = _glossary_pairs({"place_mt_correction"})


def _normalize_place(text, lang):
    if not text or lang == "ja": return text
    out = text
    for wrong, right in sorted(PLACE_I18N.get(lang or DEFAULT_LANG, []),
                               key=lambda e: len(e[0]), reverse=True):
        out = out.replace(wrong, right)
    return out


def _counter(text, lang):
    """Japanese counters are not Chinese: N品 (dishes) -> N道 / N items /
    N가지. Pattern, not enumeration; 単品 (single item) has no digit and
    is untouched."""
    unit = {"zh-TW": " 道", "zh-CN": " 道", "en": " items", "ko": "가지"}.get(lang)
    if not unit:
        return text
    return re.sub(r"(\d+)\s*品", r"\1" + unit, text)


# These are Chinese characters too: 醬汁, 上旬 and 辛苦 are whole words, and only the character alone is the Japanese term.
_ALONE = {"汁", "旬", "辛"}
_NOT_BEFORE = {"席料": "理", "蕎麥": "粉"}  # 會席料理 is a cuisine and 蕎麥粉 is flour
_HAN = r"[々㐀-鿿ぁ-ヿ]"


def _swap_words(text, lang):
    """Glossary terms in `text` in the reader's language, the longest first."""
    for ja, tr in sorted(DISH_I18N.get(lang or DEFAULT_LANG, []), key=lambda e: len(e[0]), reverse=True):
        if ja in _ALONE:
            text = re.sub(f"(?<!{_HAN}){ja}(?!{_HAN})", lambda _: tr, text)
        elif ja in _NOT_BEFORE:
            text = re.sub(f"{ja}(?!{_NOT_BEFORE[ja]})", lambda _: tr, text)
        else:
            text = text.replace(ja, tr)
    return text


def _translate_dish(name, lang):
    """Translate a course/dish name fully into the user language.

    Tabelog's localized pages half-translate names (e.g. 比內雞蕎麥中,
    煮干SOBA), so the dictionary covers Japanese originals and those
    mangled mixed forms alike, longest match first. The card shows the
    translated name only — no original in parentheses, which would put
    the untranslated text right back on the card; the summary keeps the
    original course name for booking. No dictionary hit keeps the
    original, never invented."""
    if not name or lang == "ja": return name
    out = _swap_words(name, lang)
    out = _counter(out, lang)
    out = re.sub(r"^[）)]\s*", "", out).strip()
    out = out.replace("蕎麥麵麵", "蕎麥麵").replace("麵麵", "麵").replace("丼飯飯", "丼飯")
    out = re.sub(r"[がを]$", "", out).strip()
    return out or name


def _japanese_prose(text):
    """Whole sentences in Japanese. Chinese reviews quote Japanese names, so a little hiragana is not enough."""
    letters = len(re.findall(r"[^\W\d_]", text))
    return len(re.findall(r"[ぁ-ゖ]", text)) * 4 >= letters > 0


def _chinese_prose(text):
    """Whole sentences in Chinese, not a dish or a list of dishes."""
    return len(re.findall(r"[㐀-鿿]", text)) >= 12 and bool(re.search(r"[，。！？]", text))


def readable(text, lang):
    """Whether a guest who chats in `lang` can read this review."""
    letters = len(re.findall(r"[^\W\d_]", text or ""))
    if not letters:
        return True
    if lang == "ja":
        return _japanese_prose(text)
    if lang == "ko":
        return len(re.findall(r"[가-힣]", text)) * 2 >= letters
    if lang in ("zh-TW", "zh-CN"):
        return len(re.findall(r"[㐀-鿿]", text)) * 2 >= letters and not _japanese_prose(text)
    return len(re.findall(r"[A-Za-zÀ-ɏ]", text)) * 2 >= letters


def reviews_to_show(reviews, lang):
    """The ones the guest can read, else all. Tabelog's Chinese translations of Japanese reviews help no Japanese reader."""
    found = [x for x in reviews if readable(x.get("excerpt") or x.get("text") or x.get("title"), lang)]
    if not found and lang == "ja":
        return [x for x in reviews if not readable(x.get("excerpt") or x.get("text") or x.get("title"), "zh-TW")]
    return found or list(reviews)


def _translate_text(text, lang):
    """Translate descriptive prose (review summary, compare reason, review
    excerpt) with the same fixed dictionary. Agent-written summaries and
    Tabelog's half-translated excerpts leak Japanese terms into otherwise
    Chinese text (煮干湯頭, 自家製細麵, 中華麵, 和え玉); those are not
    Chinese and must not reach the card — 煮干 becomes 小魚乾, 自家製
    becomes 自製. Prose-safe: no name-only trimming, **good** / !!caution!!
    markup is preserved. Restaurant names are never passed through here.

    Japanese sentences stay as written: swapping words inside them turns
    丁寧かつ上質 into 丁寧Cutlet上質, which nobody can read."""
    if not text or lang == "ja" or _japanese_prose(text): return text
    if not str(lang or DEFAULT_LANG).startswith("zh") and _chinese_prose(text): return text  # 這肉汁 is not "這meat juices"
    out = _swap_words(text, lang)
    out = out.replace("蕎麥麵麵", "蕎麥麵").replace("麵麵", "麵").replace("丼飯飯", "丼飯")
    out = _normalize_place(_counter(out, lang), lang)
    return to_simplified(out) if lang == "zh-CN" else out


# Fixed UI-text i18n dictionaries (saves tokens: the agent never re-translates
# fixed text). Restaurant/course names stay original; the agent writes review
# summaries in the user's language. --lang selects the dictionary.

I18N = _STRINGS["I18N"]


# Food labels for allergy / avoided-ingredient warnings, keyed by canonical key.

FOOD_I18N = {e["key"]: {k: e[k] for k in ("zh-TW", "en", "ja", "ko") if e.get(k)} | ({"zh-CN": to_simplified(e["zh-TW"])} if e.get("zh-TW") else {})
             for e in GLOSSARY if e["category"] == "food_label"}


def _food_label(args, key, fallback=None):
    return FOOD_I18N.get(key, {}).get(_lang(args)) or fallback or key



PILL_I18N = {e["key"]: {k: e[k] for k in ("zh-TW", "en", "ja", "ko") if e.get(k)} | ({"zh-CN": to_simplified(e["zh-TW"])} if e.get("zh-TW") else {})
             for e in GLOSSARY if e["category"] == "pill_label"}


def _lang(args):
    lang = getattr(args, "lang", None) or DEFAULT_LANG
    return lang if lang in I18N else DEFAULT_LANG


def _t(args, key, **kw):
    return I18N[_lang(args)][key].format(**kw)



WEEKDAYS = _STRINGS["WEEKDAYS"]


def weekday_name(args, day):
    """A weekday, 0 for Monday, as it stands alone in a line of text."""
    name = WEEKDAYS[_lang(args)][day]
    return {"zh-TW": "週", "zh-CN": "周"}.get(_lang(args), "") + name


def _weekday(args, iso_date):
    import datetime
    return WEEKDAYS[_lang(args)][datetime.date.fromisoformat(iso_date).weekday()]


def _pill_text(args, pill):
    return PILL_I18N.get(pill, {}).get(_lang(args), pill)


def food_alternative_label(args, row):
    """Distinguish documented regional associations from nearby similar food."""
    key = "regional_" + row["regional_dish"]
    if (row.get("food_evidence") or {}).get("source") and key in I18N[_lang(args)]:
        return _t(args, key)
    return _t(args, "nearby_food", dish=row["category_evidence"])
