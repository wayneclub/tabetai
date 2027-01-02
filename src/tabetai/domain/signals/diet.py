"""Restaurant evidence for diet."""
import re

from tabetai.domain.cuisines import CUISINES
from tabetai.domain.labels import in_traditional

from .allergen_words import ABROAD, gluten_pattern, without_lookalikes, without_wheat_lookalikes
from .preferences import _HALAL_WORDS, _VEG_WORDS, _pref_list
from .text import _info_blob, _word_hit

# Allergy warnings: if the user is allergic to shrimp, a seafood restaurant
# must be flagged. Passed via --allergy shrimp,peanut (aliases in several
# languages accepted); the card warns on a direct hit in cuisine/menu/courses
# or a category risk (e.g. seafood restaurant). Labels localize via FOOD_I18N.
# key: (English label, Japanese label, detection words, category-risk words or None)
_ALLERGENS = {
 "shrimp": ("shrimp", "えび", ("海老", "えび", "エビ", "蝦", "shrimp", "prawn", "車海老", "甘えび", "桜えび", "伊勢海老"), ("海鮮", "魚介", "寿司", "鮨", "壽司", "seafood", "sushi")),
 "crab": ("crab", "かに", ("蟹", "かに", "カニ", "crab", "ズワイ", "タラバ"), ("海鮮", "魚介", "寿司", "鮨", "壽司", "seafood", "sushi")),
 "shellfish": ("shellfish", "貝類", ("貝", "貝類", "牡蠣", "かき", "カキ", "あさり", "しじみ", "はまぐり", "ホタテ", "帆立", "shellfish", "oyster", "scallop", "clam"), ("海鮮", "魚介", "寿司", "鮨", "壽司", "seafood", "sushi")),
 "fish": ("fish", "魚", ("魚", "さかな", "刺身", "生魚片", "fish", "sashimi", "鮪", "まぐろ", "サーモン", "鮭"), ("海鮮", "魚介", "寿司", "鮨", "壽司", "seafood", "sushi")),
 "peanut": ("peanut", "落花生", ("落花生", "ピーナッツ", "花生", "peanut"), None),
 "egg": ("egg", "卵", ("卵", "玉子", "たまご", "雞蛋", "蛋", "egg"), None),
 "milk": ("milk", "乳", ("牛乳", "ミルク", "乳製品", "チーズ", "牛奶", "起司", "milk", "cheese", "dairy"), None),
 "wheat": ("wheat", "小麦", ("小麦", "小麥", "うどん", "麺", "麵", "パン", "wheat"), None),
 # Named grains are positive evidence; generic bread/noodles need confirmation.
 "gluten": ("gluten", "グルテン", ("麩質", "麸质", "グルテン", "글루텐", "gluten",
                                      "小麥", "小麦", "wheat", "밀가루", "大麥", "大麦", "barley", "보리",
                                      "黑麥", "黑麦", "ライ麦", "rye", "호밀"), None),
 "soy": ("soy", "大豆", ("大豆", "豆腐", "醤油", "醬油", "soy", "tofu"), None),
 "sesame": ("sesame", "ごま", ("ごま", "ゴマ", "胡麻", "芝麻", "sesame"), None),
 "nuts": ("nuts", "ナッツ", ("ナッツ", "くるみ", "アーモンド", "堅果", "核桃", "杏仁", "almond", "walnut", "cashew"), None),
 "beef": ("beef", "牛肉", ("牛肉", "和牛", "牛タン", "beef", "wagyu"), ("焼肉", "燒肉", "焼き肉", "yakiniku", "ステーキ", "牛排")),
 "pork": ("pork", "豚肉", ("豚肉", "豚", "豬肉", "猪肉", "pork", "とんかつ", "豚骨"), None),
 "chicken": ("chicken", "鶏肉", ("鶏肉", "鶏", "雞肉", "鸡肉", "chicken", "焼鳥", "燒鳥"), None),
 "buckwheat": ("buckwheat", "そば", ("そば", "蕎麦", "蕎麥", "荞麦", "ソバ", "ガレット", "buckwheat", "soba"), None),
}
for _key, _words in ABROAD.items():
    if _key in _ALLERGENS:
        _en, _ja, _known, _kitchens = _ALLERGENS[_key]
        _ALLERGENS[_key] = (_en, _ja, tuple(dict.fromkeys((*_known, *_words))), _kitchens)
# "Seafood" and "crustacean" are how people state these allergies.
_ALLERGENS["crustacean"] = ("crustacean", "甲殻類", (*_ALLERGENS["shrimp"][2], *_ALLERGENS["crab"][2], "甲殻類", "甲殼類", "シャコ", "ロブスター", "lobster", *ABROAD["crustacean"]),
                            _ALLERGENS["shrimp"][3])
_ALLERGENS["seafood"] = ("seafood", "魚介類", (*_ALLERGENS["crustacean"][2], *_ALLERGENS["shellfish"][2], *_ALLERGENS["fish"][2],
                         "イカ", "いか", "烏賊", "タコ", "たこ", "蛸", "octopus", "squid",
                         "うに", "ウニ", "雲丹", "いくら", "イクラ", "海鮮", "魚介", "seafood", *ABROAD["seafood"]), _ALLERGENS["shrimp"][3])


_ALLERGY_ALIASES = {"蝦": "shrimp", "虾": "shrimp", "海老": "shrimp", "shrimp": "shrimp", "prawn": "shrimp",
 "蟹": "crab", "螃蟹": "crab", "crab": "crab", "貝": "shellfish", "貝類": "shellfish", "贝类": "shellfish", "shellfish": "shellfish",
 "魚": "fish", "鱼": "fish", "fish": "fish", "花生": "peanut", "peanut": "peanut",
 "蛋": "egg", "雞蛋": "egg", "egg": "egg", "牛奶": "milk", "乳": "milk", "milk": "milk", "dairy": "milk",
 "小麥": "wheat", "小麦": "wheat", "wheat": "wheat", "麩質": "gluten", "gluten": "gluten",
 "大豆": "soy", "soy": "soy", "芝麻": "sesame", "sesame": "sesame",
 "堅果": "nuts", "nuts": "nuts", "nut": "nuts", "牛肉": "beef", "beef": "beef",
 "豬肉": "pork", "猪肉": "pork", "pork": "pork", "雞肉": "chicken", "鸡肉": "chicken", "chicken": "chicken"}
_ALLERGY_ALIASES.update({alias: key for key, aliases in {
    "shrimp": "えび エビ 蝦子 虾子 鮮蝦 새우 shrimps prawns", "crab": "かに カニ 게 꽃게 crabs",
    "crustacean": "甲殻類 甲殼類 甲壳类 갑각류 crustacean crustaceans",
    "seafood": "海鮮 海鲜 魚介 魚介類 해산물 seafood",
    "shellfish": "조개 조개류 패류", "fish": "魚類 鱼类 さかな 생선",
    "peanut": "落花生 ピーナッツ 땅콩 peanuts", "egg": "卵 玉子 たまご 鸡蛋 계란 달걀 eggs",
    "milk": "牛乳 乳製品 乳制品 奶製品 奶 우유 유제품", "wheat": "麵粉 面粉 밀 밀가루", "gluten": "麸质 グルテン 글루텐",
    "soy": "黃豆 黄豆 콩 대두 soybean soybeans", "sesame": "ごま ゴマ 胡麻 참깨 깨",
    "nuts": "ナッツ 坚果 견과 견과류", "beef": "소고기 쇠고기", "pork": "豚肉 돼지고기", "chicken": "鶏肉 닭고기",
    "lamb": "羊 羊肉 ラム ラム肉 マトン 양고기 lamb mutton",
    "buckwheat": "蕎麥 荞麦 蕎麦 そば ソバ 메밀 buckwheat soba"}.items() for alias in aliases.split()})


def _allergy_list(args):
    """User allergen list from --allergy. Not mentioned = not detected, never assumed."""
    out = []
    for tok in re.split(r"[,，、/ ]+", (getattr(args, "allergy", None) or "").strip()):
        key = _ALLERGY_ALIASES.get(tok.lower()) or _ALLERGY_ALIASES.get(tok)
        if key and key not in out: out.append(key)
        elif tok and tok not in out: out.append(tok)  # unknown ingredient: detect it as-is
    return out


def _allergy_warnings(info, course, allergies):
    """Returns [{allergen,label,label_ja,level:direct|category,evidence}].
    direct = menu/courses/cuisine contain the ingredient; category = category
    risk such as a seafood/sushi restaurant for a shrimp allergy."""
    if not allergies: return []
    texts = [without_lookalikes(text) for text in _info_blob(info, course)]
    out = []
    for key in allergies:
        if key in _ALLERGENS:
            label, label_ja, words, cat_words = _ALLERGENS[key]
        else:
            label, label_ja, words, cat_words = key, key, (key,), None
        grain_texts = [without_wheat_lookalikes(t) for t in texts] if key in {"wheat", "gluten"} else texts
        if key == "gluten":
            ev = next((t[max(0, m.start()-20):m.end()+20].strip()
                       for t in grain_texts for word in words
                       if (m := re.search(gluten_pattern(word), t, re.I))), None)
        else:
            ev = _word_hit(grain_texts, words)
        if ev:
            out.append({"allergen": key, "label": label, "label_ja": label_ja,
                        "level": "direct", "evidence": ev})
        elif cat_words:
            ev = _word_hit(texts, cat_words)
            if ev:
                out.append({"allergen": key, "label": label, "label_ja": label_ja,
                            "level": "category", "evidence": ev})
    return out


def _allergy_booking_note_ja(allergies):
    """Japanese booking note for allergies; shown verbatim at final confirmation."""
    if not allergies: return None
    labels = [_ALLERGENS[k][1] if k in _ALLERGENS else k for k in allergies]
    return ("アレルギーのため、" + "・".join(labels) +
            "を含む料理は提供しないでください。交差汚染にもご配慮いただけますと幸いです。")


# No raw food: when the user does not eat raw food, raw-focused places
# (sushi/sashimi) must not be recommended first even if they rank high.
# Passed via --no-raw or --prefer no-raw; not mentioned = no penalty, never assumed.
_RAW_PRIMARY_WORDS = ("寿司", "鮨", "壽司", "sushi", "刺身", "さしみ", "生魚片", "海鮮丼", "海鮮飯", "回転寿司", "迴轉壽司", "立ち食い寿司")


_RAW_WORDS = ("刺身", "さしみ", "生魚片", "sashimi", "生牡蠣", "生かき", "生海老", "生えび", "生うに", "生雲丹", "ユッケ", "生肉", "タルタル", "カルパッチョ", "carpaccio", "生もの", "生食")


_COOKED_WORDS = ("焼", "燒", "烤", "揚", "炸", "天ぷら", "天婦羅", "煮", "蒸", "炊", "鍋", "しゃぶ", "すき焼", "うなぎ", "鰻", "とんかつ", "唐揚", "炒", "grill", "fried", "tempura")


def _no_raw(args):
    if getattr(args, "no_raw", False): return True
    raw = (getattr(args, "prefer", None) or "").lower()
    return any(w in raw for w in ("不吃生食", "不吃生的", "no_raw", "no-raw", "no raw", "cooked_only", "熟食"))


def _head(r, info):
    """What the place calls itself, with its labels also in the language of the word lists."""
    kinds = (r.get("area_genre") or "").partition("/")[2]
    return " ".join(x for x in (r.get("name"), r.get("area_genre"), info.get("name"), info.get("cuisine"),
                                in_traditional(kinds), in_traditional(info.get("cuisine"))) if x)


def _raw_info(r, info=None, course=None):
    """Raw-food level: primary = sushi/sashimi-focused, present = menu/courses
    contain raw items, none = not detected."""
    r = r or {}; info = info or {}
    head = _head(r, info)
    ev = _word_hit([head], _RAW_PRIMARY_WORDS) if head else None
    if ev: return {"level": "primary", "evidence": ev}
    ev = _word_hit(_info_blob(info, course), _RAW_WORDS)
    if ev: return {"level": "present", "evidence": ev}
    return {"level": "none", "evidence": None}


def _raw_penalty(r, info, course, args):
    """No-raw penalty: raw-focused -25 (not recommended first), contains-raw -8;
    a cooked recommended course softens it (primary -15, present -3).
    Not mentioned = 0."""
    if not _no_raw(args): return 0, _raw_info(r, info, course)
    ri = _raw_info(r, info, course)
    if ri["level"] == "none": return 0, ri
    course_text = " ".join(x for x in ((course or {}).get("name"), (course or {}).get("summary")) if x)
    cooked_course = bool(course_text) and any(w in course_text for w in _COOKED_WORDS) \
        and not any(w in course_text for w in _RAW_WORDS + _RAW_PRIMARY_WORDS)
    pen = (15 if cooked_course else 25) if ri["level"] == "primary" else (3 if cooked_course else 8)
    return pen, ri


def _no_raw_booking_note_ja(args):
    return "生ものは食べられません。加熱した料理でお願いいたします。" if _no_raw(args) else None


# Avoided ingredients (dislike, not allergy, not raw-food): when the user does
# not eat beef/lamb/pork/fish etc., restaurants built around that ingredient
# are penalized and flagged, and courses avoiding it are preferred.
# Passed via --avoid beef,lamb; not mentioned = no penalty, never assumed.
# Distinct from allergy (warning only, no ranking penalty) and from no-raw
# (cooked-vs-raw); all three can combine.
# key: (English label, Japanese label, focus words (name/cuisine), contains words (menu/courses))
_AVOID_FOODS = {
 "beef": ("beef", "牛肉", ("焼肉", "燒肉", "焼き肉", "yakiniku", "ステーキ", "牛排", "牛タン", "牛舌", "和牛", "すき焼", "壽喜燒", "しゃぶしゃぶ"),
          ("牛肉", "和牛", "牛タン", "牛たん", "牛舌", "牛排", "ステーキ", "beef", "wagyu", "牛丼", "ローストビーフ", "牛すじ",
           "牛筋", "牛雜", "牛雑", "牛腸", "牛もつ", "もつ鍋", "牛カツ", "牛かつ", "すき焼", "壽喜燒", "ハンバーグ", "漢堡排")),
 "lamb": ("lamb", "羊肉", ("ジンギスカン", "成吉思汗", "羊肉", "ラム", "羊排", "lamb", "mutton"),
          ("羊肉", "ラム", "羊排", "ジンギスカン", "成吉思汗", "lamb", "mutton", "マトン")),
 "pork": ("pork", "豚肉", ("豚骨", "とんかつ", "豬排", "豚しゃぶ", "豚肉", "チャーシュー", "叉燒", "pork"),
          ("豚肉", "豚", "豬肉", "猪肉", "とんかつ", "豚骨", "チャーシュー", "叉燒", "pork", "ベーコン", "培根", "ハム", "火腿", "ソーセージ", "香腸")),
 "fish": ("fish", "魚", ("寿司", "鮨", "壽司", "海鮮", "魚介", "刺身", "魚料理", "seafood", "sushi", "うなぎ", "鰻"),
          ("魚", "刺身", "生魚片", "海鮮", "魚介", "鮪", "まぐろ", "サーモン", "鮭", "うなぎ", "鰻", "fish", "sashimi", "焼き魚", "烤魚")),
 "chicken": ("chicken", "鶏肉", ("焼鳥", "燒鳥", "鶏肉", "唐揚", "yakitori", "chicken"),
             ("鶏肉", "鶏", "雞肉", "鸡肉", "焼鳥", "燒鳥", "唐揚", "炸雞", "chicken")),
 "shrimp": ("shrimp", "えび", ("海老", "えび", "エビ", "蝦", "shrimp"),
            ("海老", "えび", "エビ", "蝦", "shrimp", "prawn", "車海老", "甘えび", "桜えび", "伊勢海老")),
}

for _key, (_en, _ja, _focus, _contains) in list(_AVOID_FOODS.items()):
    _AVOID_FOODS[_key] = (_en, _ja, _focus, tuple(dict.fromkeys((*_contains, *ABROAD.get(_key, ())))))
_AVOID_FOODS["seafood"] = ("seafood", "魚介類", tuple(dict.fromkeys((*_AVOID_FOODS["fish"][2], *_AVOID_FOODS["shrimp"][2], "蟹", "かに", "カニ", "crab"))),
                           tuple(dict.fromkeys((*_AVOID_FOODS["fish"][3], *_ALLERGENS["seafood"][2]))))
_ALLERGENS["lamb"] = ("lamb", "羊肉", _AVOID_FOODS["lamb"][3], _AVOID_FOODS["lamb"][2])

# Cuisines built around the food, so every name a provider prints for them counts.
_BUILT_AROUND = {
    "beef": ("yakiniku", "gyutan", "churrasco", "steak", "shabu", "sukiyaki", "motsunabe", "horumon", "hamburg_steak", "hamburger"),
    "lamb": ("jingisukan",),
    "pork": ("tonkatsu", "gyoza"),
    "fish": ("sushi", "conveyor_sushi", "seafood", "sashimi", "kaisendon", "unagi", "anago", "fugu"),
    "seafood": ("sushi", "conveyor_sushi", "seafood", "sashimi", "kaisendon", "unagi", "anago", "fugu"),
    "chicken": ("yakitori", "karaage", "mizutaki"),
}
_ALSO_NAMED = {"beef": ("牛雜", "牛雑", "牛腸", "牛カツ", "牛かつ", "牛丼", "牛肉", "內臟"), "chicken": ("雞翅", "手羽先", "雞肉"), "fish": ("鰻魚",)}
for _food, _cuisines in _BUILT_AROUND.items():
    _label, _label_ja, _focus, _contains = _AVOID_FOODS[_food]
    # A short Latin word hides inside others: "eel" in "feel".
    _names = [w for c in _cuisines for w in CUISINES[c] if not (w.isascii() and len(w) < 5)]
    _AVOID_FOODS[_food] = (_label, _label_ja, tuple(dict.fromkeys((*_focus, *_ALSO_NAMED.get(_food, ()), *_names))), _contains)
    if _food in _ALLERGENS:  # the same kitchens are a risk to someone allergic to it
        *_known, _kitchens = _ALLERGENS[_food]
        _ALLERGENS[_food] = (*_known, tuple(dict.fromkeys((*(_kitchens or ()), *_AVOID_FOODS[_food][2]))))


_AVOID_ALIASES = {"牛": "beef", "牛肉": "beef", "beef": "beef", "wagyu": "beef",
 "羊": "lamb", "羊肉": "lamb", "lamb": "lamb", "mutton": "lamb",
 "豬": "pork", "猪": "pork", "豬肉": "pork", "猪肉": "pork", "pork": "pork",
 "魚": "fish", "鱼": "fish", "魚肉": "fish", "fish": "fish",
 "海鮮": "seafood", "海鲜": "seafood", "魚介": "seafood", "魚介類": "seafood", "해산물": "seafood", "seafood": "seafood",
 "雞": "chicken", "鸡": "chicken", "雞肉": "chicken", "鸡肉": "chicken", "chicken": "chicken",
 "蝦": "shrimp", "虾": "shrimp", "shrimp": "shrimp"}


def _avoid_list(args):
    """User avoided-ingredient list from --avoid. Not mentioned = no penalty, never assumed."""
    out = []
    for tok in re.split(r"[,，、/ ]+", (getattr(args, "avoid", None) or "").strip()):
        t = tok[3:] if tok.startswith("不吃") else tok
        key = _AVOID_ALIASES.get(t.lower()) or _AVOID_ALIASES.get(t)
        if key and key not in out: out.append(key)
        elif t and t not in out: out.append(t)  # unknown ingredient: detect it as-is
    return out


# Foods people often leave out that are neither a meat above nor an allergen. The first word is the Japanese one.
_DISLIKED = (
    ("ホルモン", "モツ", "もつ鍋", "もつ煮", "もつ焼", "レバー", "內臟", "内臓", "内脏", "牛雜", "牛腸", "肥腸", "豬肝", "tripe", "offal", "내장", "곱창"),
    ("パクチー", "コリアンダー", "香菜", "芫荽", "coriander", "cilantro", "고수"),
    ("にんにく", "ニンニク", "ガーリック", "大蒜", "蒜頭", "garlic", "마늘"),
    ("うなぎ", "ウナギ", "鰻", "鳗", "unagi", "장어"),
    ("牡蠣", "牡蛎", "カキフライ", "オイスター", "生蠔", "生蚝", "蚵仔", "oyster"),
    ("納豆", "纳豆", "natto", "낫토"),
    ("チーズ", "起司", "芝士", "乳酪", "奶酪", "cheese", "치즈"),
    ("きのこ", "キノコ", "椎茸", "しいたけ", "松茸", "香菇", "蘑菇", "菇類", "mushroom", "버섯"),
    ("トマト", "番茄", "蕃茄", "tomato", "토마토"),
)
_DISLIKED_AS = {word.lower(): words for words in _DISLIKED for word in words}
# Words that are safe to ask with but not to look for: "deliver" holds liver, and もつ is also a verb.
_DISLIKED_AS.update({asked: _DISLIKED_AS[word] for word, others in {
    "うなぎ": ("鰻魚", "鳗鱼", "eel"), "ホルモン": ("もつ", "liver"), "牡蠣": ("굴",)}.items() for asked in others})


def _avoid_entry(key):
    """(label, Japanese label, words that name the place, words on a menu). The label stays the user's own word."""
    if key in _AVOID_FOODS:
        return _AVOID_FOODS[key]
    allergen = _ALLERGY_ALIASES.get(key.lower())
    if allergen in _AVOID_FOODS:
        return (key, *_AVOID_FOODS[allergen][1:])
    if allergen:
        _, label_ja, words, _ = _ALLERGENS[allergen]
        return key, label_ja, words, words
    words = _DISLIKED_AS.get(key.lower())
    return (key, words[0], words, words) if words else (key, key, (key,), (key,))


def _avoid_words(key):
    return _avoid_entry(key)[2:]


def _avoid_course_hit(text, avoid):
    """Whether course/menu text contains an avoided ingredient (course picking)."""
    t = (text or "").lower()
    return any(w.lower() in t for key in (avoid or ()) for w in _avoid_words(key)[1])


_MEATS = ("beef", "pork", "chicken", "lamb", "fish", "shrimp", "crab", "shellfish")


def names_meat(text):
    """Whether a dish or label names meat or fish, unless it says that it is vegetarian."""
    return not _word_hit([text], _VEG_WORDS) and ("肉" in text or _avoid_course_hit(text, _MEATS))


def meat_kitchen(label):
    """A cuisine made of meat or fish, such as a grill or sushi."""
    return bool(_word_hit([label], [word for key in _MEATS for word in _avoid_words(key)[0]]))


_SWEETS = ("甜甜圈", "ドーナツ", "doughnut", "donut", "麵包", "パン", "bakery", "蛋糕", "ケーキ", "cake", "甜點", "スイーツ",
           "冰淇淋", "アイス", "gelato", "巧克力", "チョコレート", "和菓子")


def sells_sweets(row):
    """The main label is bread or sweets, which make no lunch or dinner."""
    return bool(_word_hit([(row.get("area_genre") or "").partition("/")[2].split(",")[0]], _SWEETS))


# Names and labels of such places in the listing languages. In a menu or a review they would prove nothing.
_VEG_LABELS = (*_VEG_WORDS, "蔬菜料理", "vegetable dishes", "精进料理", "shojin")


def says_vegetarian(row):
    """The place calls itself vegetarian. A text search also returns shops that do not."""
    return bool(_word_hit([row.get("name") or "", row.get("area_genre") or ""], _VEG_LABELS))


def says_diet(row, diet):
    """The place calls itself vegetarian or halal."""
    if diet == "vegetarian":
        return says_vegetarian(row)
    return bool(_word_hit([row.get("name") or "", row.get("area_genre") or ""], _HALAL_WORDS))


def plan_fit(text, allergy=(), avoid=(), no_raw=False, vegetarian=False):
    """How well a plan suits what the user eats: 0 best, None when its own text names refused food.

    Text that names nothing refused proves nothing, so the card still asks the user to check."""
    if _avoid_course_hit(text, avoid) or _avoid_course_hit(text, allergy):
        return None
    if any(key in _ALLERGENS and _word_hit([text], _ALLERGENS[key][2]) for key in allergy):
        return None
    worse = 0
    if no_raw and _word_hit([text], _RAW_WORDS + _RAW_PRIMARY_WORDS):
        if not _word_hit([text], _COOKED_WORDS):
            return None
        worse += 1
    if vegetarian and not _word_hit([text], _VEG_WORDS):
        worse += 2 if names_meat(text) else 1
    return worse


# "This shop uses no pork" names pork and says the opposite. Only a plain denial counts, and only for a dislike or a
# diet: an allergy warning keeps every mention.
_DENIED = re.compile(r"(?:完全|絕對|绝对|一律|都)?(?:不使用|沒有使用|没有使用|不含|未使用)(?:任何)?[^、，,。.!！\s]{1,12}"
                     r"|[^、，,。.!！\s]{1,10}(?:は|を)?(?:一切|全く)?(?:不使用(?=[、。.!！\s]|$)|使用してい?(?:ません|ない)|使っていない|使っていません)"
                     r"|\b(?:no|without) \w+|\b\w+[- ]free\b", re.I)


def _avoid_info(r, info, course, avoid):
    """Per-ingredient level: primary = built around it, present = menu/courses
    contain it, none = not detected. Returns [{food,label,label_ja,level,
    evidence,penalty}]; penalty includes the course-avoids softening and the
    total is capped at 30."""
    if not avoid: return []
    r = r or {}; info = info or {}
    head = _head(r, info)
    course_text = " ".join(x for x in ((course or {}).get("name"), (course or {}).get("summary")) if x)
    out, total = [], 0
    for key in avoid:
        label, label_ja, primary_words, present_words = _avoid_entry(key)
        ev = _word_hit([head], primary_words) if head else None
        level = "primary" if ev else None
        if not ev:
            ev = _word_hit([_DENIED.sub(" ", t) for t in _info_blob(info, course)], present_words)
            level = "present" if ev else "none"
        # a recommended course that avoids the ingredient softens it (primary -12, present -2)
        course_avoids = bool(course_text) and not _avoid_course_hit(course_text, [key])
        pen = (12 if course_avoids else 20) if level == "primary" else (2 if course_avoids else 6) if level == "present" else 0
        pen = min(pen, max(0, 30 - total)); total += pen
        out.append({"food": key, "label": label, "label_ja": label_ja,
                    "level": level, "evidence": ev, "penalty": pen})
    return out


def _avoid_penalty(r, info, course, args):
    return sum(x["penalty"] for x in _avoid_info(r, info, course, _avoid_list(args)))


def _avoid_booking_note_ja(args):
    avoid = _avoid_list(args)
    if not avoid: return None
    labels = [_avoid_entry(k)[1] for k in avoid]
    return "・".join(labels) + "は食べられません。ほかの食材の料理でお願いいたします。"


def dietary_confirmation(args, stored=None):
    """Typed request-level caution, never a verified diet or ingredient claim.

    Unresolved active companion/meal conditions require confirmation as well;
    no detected ingredient and a missing menu never clear them. A stored cue
    survives display/compare, and a generic restriction cannot downgrade one
    that explicitly concerns an allergy.
    """
    saved = [entry for entry in (getattr(args, "saved_needs", None) or ())
             if isinstance(entry, dict) and entry.get("status", "active") == "active"]
    remembered_allergy = any(e.get("type") == "allergy" for e in saved)
    remembered_restriction = any(e.get("type") in ("religious_ethical", "no_raw", "dislike")
                                  or e.get("error") for e in saved)
    valid_stored = (isinstance(stored, dict) and stored.get("dietary_status") == "unverified"
                    and stored.get("requires_restaurant_confirmation") is True)
    # Kosher is not a search/ranking preference in this version. An explicitly
    # typed request still needs confirmation, not a silently dropped condition.
    kosher = "kosher" in re.split(r"[,，、/ ]+", (getattr(args, "prefer", None) or "").lower().strip())
    if _allergy_list(args) or remembered_allergy or (valid_stored and stored.get("kind") == "allergy"):
        kind = "allergy"
    elif (_avoid_list(args) or _no_raw(args) or kosher or remembered_restriction
          or set(_pref_list(args)) & {"vegetarian", "halal", "vegan"}
          or (valid_stored and stored.get("kind") == "restriction")):
        kind = "restriction"
    else:
        return None
    return dict(dietary_status="unverified", requires_restaurant_confirmation=True, kind=kind)


def confirmation_fields(args, stored=None):
    """One canonical DTO and legacy-friendly presence marker, with no personal details."""
    cue = dietary_confirmation(args, stored)
    if not cue:
        return {}
    return {"dietary_confirmation": cue,
            **({"allergy_confirmation": True} if cue["kind"] == "allergy" else {})}
