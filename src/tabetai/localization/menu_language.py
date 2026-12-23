"""Conservative, whole-label checks. Script alone cannot identify a Han language."""
from functools import lru_cache
import re
import unicodedata

from tabetai.localization.i18n import GLOSSARY, to_simplified

# Units need a number. A bare Latin word may be a foreign dish or a review.
_MEASURE = re.compile(r"(?<![A-Za-z])\d+(?:[.,]\d+)*(?:\s*(?:kg|mg|g|ml|cl|l|oz|%|℃))?(?![A-Za-z])", re.I)
_GRADE = re.compile(r"(?<![A-Za-z0-9])(?:A[1-5]|BMS\s*\d+|JPY\s*[\d,]+)(?![A-Za-z0-9])")
# Each entry is already displayable in that language. Mixed or unknown
# fragments must be reviewed even when the rest of the label is familiar.
_WORDS = {
    "zh-TW": """午餐 晚餐 套餐 雙人 單人 兒童 精選 招牌 推薦 限定 豪華 特選 綜合
        超值 優惠 經典 高級 拼盤 肉類 海鮮 蔬菜 白飯 炒飯 飯糰 拌飯 湯飯 湯品
        拉麵 叉燒麵 替麵 烏龍麵 蕎麥麵 涼麵 冷麵 熱麵 咖哩 咖哩飯 牛排 沙朗
        和牛 國產牛 黑毛和牛 牛肉 牛舌 牛骨 牛肋骨 豬肉 雞肉 雞腿 雞胸肉 雞翅
        雞翅根 嫩雞 腿肉 胸肉 梅花肉 豬排 炸雞 壽喜燒 涮涮鍋 日式 韓式 韓式大骨湯
        溫麵 湯麵 炒麵 沾麵 餛飩麵 豆芽 叉燒 擔擔麵 擔擔沾麵 排骨 涼拌 鹽拉麵
        醬油 醬油拉麵 牛骨湯 奢華 牛肉湯 牛肉麵 生肉拌飯 串燒 蔬菜沙拉
        海蝦 烤雞 玉米 玉米串 豆腐 山藥 蛋花 海帶 蕎麥餅 溫泉蛋 溏心蛋
        蕎麥 鄉村 山藥泥 蘿蔔泥 手打 冷蕎麥 熱蕎麥 天婦羅 柿葉壽司 十五穀粥
        厚切 鹽燒 燉飯 燉煮 麻婆豆腐 肉丸 香腸 可樂餅 便當 三種 各種 松露
        雞柳 雞皮 雞心 雞肝 雞軟骨 雞肉串 雞肉丸 雞腿肉 雞翅膀 雞胗
        牛五花 牛小排 牛肋條 牛腩 牛筋 豬五花 豬肋排 豬里肌 培根 羊肉
        奶油 起司 香菇 洋蔥 鮭魚 鮪魚 鰻魚 蝦仁 干貝 鮮蝦 海膽 茶碗蒸
        醬汁 鹽味 味噌 大份 小份 大碗 小碗 人份 特上 極上 燒肉 壽司 生魚片
        餃子 水餃 煎餃 玉子燒 飲料 啤酒 無酒精飲料 甜點 冰淇淋 吃到飽 喝到飽""",
    "zh-CN": """午餐 晚餐 套餐 双人 单人 儿童 精选 招牌 推荐 限定 豪华 综合 优惠
        拼盘 海鲜 蔬菜 米饭 炒饭 饭团 拌饭 汤饭 拉面 乌冬面 荞麦面 咖喱 牛排 和牛
        牛肉 牛舌 牛骨 猪肉 鸡肉 鸡胸肉 炸鸡 寿喜烧 涮涮锅 日式 韩式 酱汁
        大份 小份 烤肉 寿司 生鱼片 饺子 饮料 啤酒 甜点 冰淇淋""",
    "en": """lunch dinner breakfast menu special set course meal platter assorted
        grilled fried steamed chicken beef pork fish rice noodles soup salad
        curry steak sushi ramen soba udon tempura seafood dessert ice cream tea coffee
        omakase seasonal vegetable vegetables seafood chef tasting sashimi
        beer drinks small medium large premium regular with and or""",
    "ko": """점심 저녁 메뉴 세트 정식 코스 모둠 추천 특선 돼지고기 소고기 닭고기
        스테이크 초밥 라멘 우동 메밀국수 튀김 덮밥 볶음밥 맥주 음료 디저트""",
    "ja": """ランチ ディナー コース セット 定食 盛り合わせ おすすめ 特選 食べ放題
        飲み放題 焼肉 寿司 和牛 鶏肉 牛肉 豚肉 刺身 天ぷら 唐揚げ 生ビール
        ラーメン そば うどん しゃぶしゃぶ すき焼き ご飯 大盛り 並盛り 小盛り""",
}


@lru_cache(maxsize=5)
def _terms(lang):
    words = set(_WORDS[lang].split())
    for entry in GLOSSARY:
        label = entry.get(lang)
        if entry["category"] == "dish" and label and len(label) >= 2 and label.isalpha():
            words.add(label)
    return frozenset(word.casefold() for word in words)


def _covered(part, words):
    # Avoid ambiguous substring matches and exponential regex backtracking.
    if len(part) > 64:
        return False
    ends = {0}
    for i in range(len(part)):
        if i in ends:
            ends.update(j for j in range(i + 1, len(part) + 1) if part[i:j] in words)
    return len(part) in ends


def displayable(text, lang):
    value = unicodedata.normalize("NFKC", text)
    # Consume only complete quantity expressions with a matching script.
    if lang in ("zh-TW", "zh-CN"):
        counters = "個份人串片杯碗根隻" if lang == "zh-TW" else "个份人串片杯碗根只"
        value = re.sub(r"(?<![A-Za-z0-9])[0-9]+\s*(?:人份|[" + counters + r"])", " ", value)
    value = _MEASURE.sub(" ", _GRADE.sub(" ", value))
    if lang in ("zh-TW", "zh-CN"):
        size = "大中小冷熱" if lang == "zh-TW" else "大中小冷热"
        value = re.sub(r"[(][" + size + r"][)]", " ", value)
    parts = re.split(r"[\s.,:;!?、。・()\[\]【】〈〉「」~〜+/×&|%¥$★☆◆●-]+", value)
    parts = [p.casefold() for p in parts if p]
    if not parts:
        return "neutral"
    if lang not in _WORDS:
        return None
    words = _terms(lang)
    if all(p in words if lang == "en" else _covered(p, words) for p in parts):
        return "target"
    return None

# Prose requires positive language evidence. Never use these cues to exempt
# arbitrary menu names or mixed-language labels. Doubt goes to the host.
_JP = re.compile(r"[駅麺丼焼豚鶏栄広沢辺気単価発鉄乗込売専囲円働両戻帰薬歩鮨]|定食|放題|大盛|日替|御膳|一人前|名物|刺身|食事|和食|一品|大根|酒場|生姜")
_TW = re.compile(r"這家|這間|來過|喜歡|這次|讓人|品嚐|享用|店鋪|隱藏|第一次|位於|附近|必訪|體驗|滑順|美味的|非常|盡情|預約|的味道|有名的|令人|吃到|熱騰騰")
_CN = re.compile(r"这家|这间|来过|喜欢|这次|让人|品尝|店铺|隐藏|位于|必访|体验|滑顺|尽情|预约|热腾腾")
_FOREIGN = re.compile(r"[^一-鿿0-9 ？！!?、。…「」【】~·・,.()♪♡★－+／:：-]")


def localized_prose(text, lang):
    value = unicodedata.normalize("NFKC", text)
    if lang == "en":
        return (bool(re.fullmatch(r"[a-zA-Z0-9 ,.!?'-]+", value))
                and bool(re.search(r"(?i)\b(i had|this is|one of the|in the|with the|the best|it was|i love)\b", value)))
    if lang == "ko":
        return (bool(re.fullmatch(r"[가-힣0-9 ,.!?]+", value))
                and bool(re.search(r"(?:입니다|했어요|좋아요|습니다|맛있어요)[.!? ]*$", value)))
    if lang not in ("zh-TW", "zh-CN") or _FOREIGN.search(value) or _JP.search(value):
        return False
    if lang == "zh-CN":
        return bool(_CN.search(value)) and to_simplified(value) == value
    return bool(_TW.search(value)) and not _CN.search(value) and to_simplified(value) != value


# The /tw pages are already Chinese, with occasional untranslated leftovers.
# Accept a label only on forms Japanese does not normally write. Plain Han such
# as "岩魚" proves nothing and stays with the host.
_ZH_FORMS = re.compile(r"[麵雞鹽燒醬國產氣壽豬廣澤單價發專圓戰歸藥鹹蔥蝦滷燉餡餅醃煎與僅讓您們這個很]"
                       r"|(?<![格統般])的|套餐|拼盤|烏龍|米飯|筍|豆芽|外帶|迷你|兒童|暢飲|吃到飽|牛排|蔬菜|[蛋份]")
_LEFTOVER = re.compile(r"師走|砂肝|出汁|塔拉巴|掛烏冬|肉增|囲|[(\s]並(?:$|[)\s])|[附僅供](?:$|[\s(])")
# A reading in brackets repeats its kanji, as in 極(きわみ). Katakana, common foods and
# words written only in Chinese are excluded: there the brackets may add meaning.
_READING = re.compile(r"(?:(?<=[^一-鿿])|^)([一-鿿]{1,5})(?:\(([ぁ-ゖー]{2,})\)|[~〜]([ぁ-ゖー]{2,})[~〜])")
_KANA_FOOD = frozenset("""うに いくら もつ かに えび いか たこ ふぐ あなご うなぎ まぐろ さば あじ いわし さんま
    ほっけ ほたて あわび かき はまぐり しじみ あさり すっぽん あんこう くじら たらこ めんたいこ しらす なまこ ほや
    つけ そば うどん すし おでん すき しゃぶ しゃぶしゃぶ すきやき おまかせ たたき なめろう つくね かしわ せせり
    ささみ ねぎま はつ ればー ほるもん みの ちまき ぎょうざ おにぎり ごはん おかゆ ぞうすい だし ゆず わさび しそ
    ごま きのこ まつたけ しいたけ たけのこ なす ねぎ とうふ ゆば わかめ のり もち だんご おはぎ あんみつ
    いわな あゆ やまめ たい ぶり かんぱち ひらめ かれい きす はも くえ のどぐろ きんき きんめ さわら かつお
    さけ ます うなじゅう いせえび くるまえび ずわいがに たらばがに けがに あんきも ふかひれ なべ どんぶり""".split())
_OTHER_SCRIPT = re.compile(r"[ぁ-ゖァ-ヺ가-힣Ѐ-ӿ฀-๿]")


def without_readings(text):
    """Drop kana that only repeats the kanji before it. Doubtful brackets stay."""
    def drop(match):
        word, reading = match[1], match[2] or match[3]
        repeats = (len(reading) * 2 >= len(word) * 3 and reading not in _KANA_FOOD
                   and not _ZH_FORMS.search(word))
        return word if repeats else match[0]
    return _READING.sub(drop, unicodedata.normalize("NFKC", text))


def localized_source(text, lang):
    """True when provider text is demonstrably Chinese, not merely Han."""
    if lang not in ("zh-TW", "zh-CN"):
        return False
    value = unicodedata.normalize("NFKC", text).replace("丼", "")  # also everyday Taiwanese usage
    if _OTHER_SCRIPT.search(value) or _JP.search(value) or _LEFTOVER.search(value):
        return False
    latin = len(re.findall(r"[^\W\d_一-鿿]", value))
    return latin <= len(re.findall(r"[一-鿿]", value)) and bool(_ZH_FORMS.search(value))
