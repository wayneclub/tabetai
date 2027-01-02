"""What the user cannot or will not eat. Evidence for the host, never a verdict."""
from functools import lru_cache
import json
import re
import unicodedata

from tabetai.domain import food_policy
from tabetai.domain.signals.diet import confirmation_fields
from tabetai.domain.food_policy import whole_word
from tabetai.domain.ranking import _genre_tokens
from tabetai.domain.signals import (_ALLERGENS, _PREF_ALIASES, _RAW_WORDS, _allergy_list, _allergy_warnings,
                                    _avoid_info, _avoid_list, _avoid_words, _no_raw, _pref_list, _pref_matches,
                                    _raw_info, _word_hit, meat_kitchen, names_meat, says_vegetarian)
from tabetai.domain.venue import names
from tabetai.localization.i18n import GLOSSARY
from tabetai.storage.food_catalog import dish_names, drink_names, ingredient_names

SELF = {"", "self", "user", "me", "本人", "自己", "我"}
SHOWN = ("type", "ingredient", "scope", "person", "severity", "stated_at")


def _entries(data):
    if isinstance(data, dict):
        lists = [value for value in data.values() if isinstance(value, list)]
        data = lists[0] if len(lists) == 1 else None
    if not isinstance(data, list) or not all(isinstance(entry, dict) for entry in data):
        raise ValueError("Unexpected dietary memory")
    return [entry for entry in data if entry.get("status", "active") == "active"]


def apply_memory(args, path):
    """Add the user's own standing entries to the options. Pass on the rest unjudged."""
    args.saved_needs = []
    try:
        path = path.expanduser()
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "schema_version" in data:
            from tabetai.application.food.memory import Preferences
            entries = Preferences(path).dietary(None)
        else:
            entries = _entries(data)
    except FileNotFoundError:
        return
    except (OSError, ValueError, KeyError, TypeError):
        # Silence here could look like "no allergies".
        args.saved_needs = [{"error": "Dietary memory could not be read"}]
        return
    for entry in entries:
        kind, ingredient = entry.get("type"), str(entry.get("ingredient") or "").strip()
        if kind == "religious_ethical":  # 吃素, 清真 or 不吃牛, in the words of the person
            ingredient = {"no_pork": "pork"}.get(food_policy.diet(ingredient), food_policy.diet(ingredient))
        own = str(entry.get("person") or "").strip().lower() in SELF and entry.get("scope") != "meal"
        if own and kind == "no_raw":
            args.no_raw = True
        elif own and kind == "religious_ethical" and ingredient == "no_raw":
            args.no_raw = True
        elif own and ingredient and kind == "allergy":
            args.allergy = ",".join(filter(None, (args.allergy, ingredient)))
        elif own and _PREF_ALIASES.get(ingredient.lower()) == "vegetarian":
            args.prefer_vegetarian = True
            if ingredient == "vegan":  # No search looks for egg and milk, so the shop has to say.
                args.saved_needs.append({k: entry[k] for k in SHOWN if entry.get(k)})
        elif own and _PREF_ALIASES.get(ingredient.lower()) == "halal":
            # It is food to look for. As a refused food it would remove the halal places.
            args.prefer = ",".join(filter(None, (getattr(args, "prefer", None), "halal")))
            args.avoid = ",".join(filter(None, (args.avoid, "pork")))
        elif own and ingredient and kind in ("dislike", "religious_ethical") and ingredient not in food_policy.RESTRICTIONS:
            args.avoid = ",".join(filter(None, (args.avoid, ingredient)))
        else:
            args.saved_needs.append({k: entry[k] for k in SHOWN if entry.get(k)})


def request_confirmation_fields(args, stored=None):
    """For an early failure, read only the specified local memory if it was not yet applied."""
    path = getattr(args, "dietary_memory", None)
    if path and not hasattr(args, "saved_needs"):
        from copy import copy
        args = copy(args)
        apply_memory(args, path)
    return confirmation_fields(args, stored)


def needs(args):
    """The user's conditions, or an empty dict when none were given."""
    found = {"allergy": _allergy_list(args), "avoid": _avoid_list(args), "no_raw": _no_raw(args),
             "preferences": _pref_list(args), "saved": getattr(args, "saved_needs", None)}
    return {key: value for key, value in found.items() if value}


def evidence(row, info, course, args):
    """Words found for each condition. A missing key means nothing was found."""
    raw = _raw_info(row, info, course)
    found = {
        "allergy": [{k: w[k] for k in ("allergen", "level", "evidence")}
                    for w in _allergy_warnings(info, course, _allergy_list(args))],
        "avoid": [{k: w[k] for k in ("food", "level", "evidence")}
                  for w in _avoid_info(row, info, course, _avoid_list(args)) if w["level"] != "none"],
        "raw": raw if _no_raw(args) and raw["level"] != "none" else None,
        "preferences": {m["key"]: m["evidence"] for m in _pref_matches(info, course, _pref_list(args))},
    }
    return {key: value for key, value in found.items() if value}


# The glossary's dish group also holds dining words that are not food.
_NOT_FOOD = set("""食券 餐券 店內 午餐 晚餐 排隊 預約 特製 限定 濃郁 濃厚 清爽 氛圍 服務 性價比 份量 大份 中份
    小份 普通份 配料 鮮味 套餐 和食
    あっさり こってり コスパ コース セット ディナー ランチ ドリンク ボリューム満点 ボリューム満点の たべごろ 食べ頃
    並ぶ 行列 予約 接客 店内 雰囲気 売り切れ 現金のみ 食券 限定 特製 特選 単品 具材 旬 全部のせ 全部乗せ 並盛り 中盛 中盛り
    大盛 大盛り 小盛 小盛り 盛り 盛り付け 替え玉無料 麺の硬さ 脂の量 濃さ 濃厚 辛さ 辛い 旨味 塩味 厚切り 自家製 焼き 炙り
    食べ放題 飲み放題 食べ飲み放題 ビール ワイン かつ
    african american arabic asian australian belgian british californian cantonese catalan chinese european french fujianese german greek
    hunan hungarian international irish israeli italian japanese korean malaysian mediterranean mexican mongolian moroccan pakistani persian
    portuguese russian scandinavian shanghainese sichuan sicilian spanish swiss szechuan thai tunisian tuscan ukrainian uzbek neapolitan
    halal kosher vegan all-you-can-eat all-you-can-drink atmosphere beer course dinner drink grill grilled house-made kanto kappo large light
    limited lunch medium nan osteria plating premium queue reservation rich richness roast roasts salt savory savoury seared seasonal service
    small special spiciness spicy thick-cut toppings umami value wine""".split())


@lru_cache(maxsize=1)
def _known_dishes():
    """Dish names in the page languages, longest first."""
    names = {unicodedata.normalize("NFKC", name) for name in dish_names() if len(name) > 1}
    names |= {entry[key] for entry in GLOSSARY if entry["category"] == "dish"
              for key in ("source", "zh-TW", "en") if len(entry.get(key) or "") > 1}
    return sorted((name for name in names if name.lower() not in _NOT_FOOD), key=len, reverse=True)


# Menus write one dish in either kana or either 麺: カツオのたたき, かつおのタタキ, つけ麵. Some type 力 for カ.
_ONE_KANA = {code: code - 96 for code in range(ord("ァ"), ord("ヶ") + 1)} | {ord("麵"): "麺", ord("力"): "か"}
_ONE_KANA |= {code: code + 32 for code in range(ord("A"), ord("Z") + 1)}  # English reviews write pizza, not Pizza.

_KATAKANA = {code: code + 96 for code in range(ord("ぁ"), ord("ゖ") + 1)}


# Ordinary words that hide a dish name inside them (ライス, きつね), as any longer name does.
_NOT_A_DISH = {"スライス", "きつね色", "肉汁", "スムース", "ラグーン", "コンポートメント", "サンドラ", "タブレット", "サブレット", "薄茶色"}

# Endings a menu often drops (塩焼き → 塩焼), and words it writes in more than one way.
_SPELLINGS = ((("焼き", "焼"), ("揚げ", "揚"), ("盛り", "盛"), ("漬け", "漬"), ("巻き", "巻"), ("煮付け", "煮付"), ("合わせ", "合せ")),
              (("鍋", "なべ"),), (("卵", "玉子"),), (("玉子", "たまご"),), (("卵", "たまご"),), (("玉子", "卵"),),
              (("味噌", "みそ"), ("茶碗", "茶わん"), ("蒸し", "むし"), ("揚げ", "あげ")), (("豆腐", "とうふ"), ("揚げ", "あげ")),
              (("盛り合わせ", "盛合わせ"), ("ご飯", "御飯"), ("茶漬け", "茶づけ")), (("豆腐", "豆富"),), (("鳥", "とり"),), (("鶏", "とり"),), (("山芋", "やまいも"),), (("漬け", "づけ"),), (("海老", "えび"),),
              (("南蛮", "南ばん"),), (("南蛮", "なんばん"),), (("漬物", "つけもの"),), (("漬物", "漬け物"),), (("雑煮", "ぞうに"),),
              (("雑炊", "ぞうすい"),), (("炒め", "いため"),), (("だし", "出汁"),), (("出汁", "だし"),), (("寿司", "ずし"),), (("寿司", "すし"),),
              (("寿司", "鮨"),), (("そば", "蕎麦"),), (("ねぎ", "葱"),), (("ネギ", "葱"),), (("にんにく", "ガーリック"),), (("軟骨", "なんこつ"),))


@lru_cache(maxsize=1)
def _dish_keys():
    """(name, whether only this spelling counts, kana-folded name), longest first.

    A name of three kana or fewer is too easily part of ordinary hiragana prose.
    """
    names = set(_known_dishes()) | _NOT_A_DISH
    for group in _SPELLINGS:
        for name in _known_dishes():
            for full, short in group:
                name = name.replace(full, short)
            if len(name) > 2:
                names.add(name)
    drinks = _known_drinks()
    return [(name, len(name) < 3 or name.isascii() or bool(re.fullmatch("[ぁ-ー]{3}", name)), name.translate(_ONE_KANA), name in drinks)
            for name in sorted(names | drinks, key=lambda name: (-len(name), name))]


@lru_cache(maxsize=1)
def _known_drinks():
    # The dish list also holds some drinks: 珍珠奶茶, ミルクシェイク.
    listed = {name for name in dish_names() if re.search("(?:奶茶|奶昔|鮮奶|鲜奶|ミルクティー|シェイク|ラッシー|スムージー|밀크티)$", name)}
    names = {unicodedata.normalize("NFKC", name) for name in drink_names() | listed}
    return {name for name in names if len(name) > 1} - {"お水", "生水", "생수"}


@lru_cache(maxsize=1)
def _built_drink():
    """A drink named after its flavour: 紅茶奶茶, 檸檬沙瓦, ゆずサワー."""
    flavours = _known_drinks() | ingredient_names("ja", "zh-TW", "zh-CN")
    flavours = "|".join(sorted((re.escape(name) for name in flavours if len(name) > 1 and not name.isascii()), key=len, reverse=True))
    return re.compile(rf"(?:{flavours}){{1,2}}(?:鮮奶茶|鲜奶茶|奶茶|拿鐵|拿铁|沙瓦|冰沙|奶昔|氣泡水|气泡水|綠茶|绿茶|青茶|高球"
                      r"|(?:ミルクティー|ティー|ラテ|サワー|ハイボール|ソーダ|スムージー|ジュース|シェイク|モヒート|カクテル|ラッシー|フロート)(?![ァ-ー]))")


# A bowl or burger is named after a place, a size or a letter as often as after its topping: 函館丼, G上丼.
_BOWL = "[A-Za-zＡ-Ｚァ-ヶー一-鿿0-9０-９]{1,10}(?:丼|バーガー)"
# Tofu is named after what flavours it or how it is made: 鶏だし豆腐, 手作り豆腐.
_TOFU = "(?!高級|毎日|今日|本日)(?:手作り|できたて|出来たて|[ァ-ヶー一-鿿]{1,8}(?:だし)?)(?:豆腐|豆富|とうふ)(?![一-鿿])"

# Plain names for a cut: 牛の肩肉, 豚の胃腸.
_CUT = "[牛豚鶏]の(?!お|新|良|美|上|生)[ぁ-ん一-鿿]{1,3}(?:肉|臓|腸)(?![一-鿿])"

# Menus build most names from an ingredient and a way to cook it, in either order: メカジキのソテー,
# 牛肉とナスの炒め物, 焼き帆立, 骨付きラム.
_COOKED_FIRST = "生|活|(?<!の)上|特上|特選|極上|自家製|釜揚げ|焼き?|煮|干し|炙り|あぶり|蒸し|揚げ|茹で|ゆで|骨付き|スモーク|ロースト"
_COOKED = ("串焼き?|串揚げ?|煮浸し|包み焼き?|炒めもの|炒め物?|丼|どんぶり|握り|にぎり|軍艦|巻き?|刺身|刺し(?![方てた])|お造り|造り|たたき|ソテー|グリル|ロースト|ポワレ|フライ|カツ|"
           "天ぷら|天丼|天|唐揚げ?|から揚げ?|揚げ出し|揚げ?|あんかけ|おろし|焼き?(?!肉)|煮込み|煮付け?|煮こごり|煮|蒸し|炙り(?:焼き?)?|盛り?合わ?せ|盛り?(?![付上だつりる一-鿿])|スモーク|しゃぶしゃぶ|しゃぶ|"
           "鍋|なべ|和え物?|ぬた|漬け?(?:焼き?)?|串|卵とじ|バター|タルタル|干し|椀|雑炊|ぞうすい|せんべい|田楽|ステーキ|パスタ|サラダ|スープ|リゾット|カレー|茶漬け|ポン酢|ご飯|御飯|ごはん|めし|飯|重(?![一-鿿いくさね])|汁|麺|ラーメン|そば|うどん|肉詰め|詰め|包み|チップス|定食|御膳|"
           "タタキ|さらだ|やき(?!も)|にこみ|水炊き|水たき|寿司|すし|鮨|佃煮|南蛮|酢の物|お?浸し|おひたし|昆布締め|昆布〆|そぼろ|とろろ|しんじょう?|つみれ|"
           "コロッケ|メンチ|春巻き?|餃子|しゅうまい|シュウマイ|焼売|グラタン|ピザ|フリット|アヒージョ|カルパッチョ|マリネ|ムニエル|コンフィ|テリーヌ|"
           "ナムル|キムチ|チャーハン|炒飯|刺(?![一-鿿さしすせっ])|[0-9一二三四五六七八九十]+[種点品]の?盛り?(?:合わ?せ)?|塩ゆで|塩茹で|の開き|おつくり|玉(?![ねぎ一-鿿])|餅(?![つ屋一-鿿])|ぶつ(?![ぁ-ん])")


# What a menu calls its meat or fish when it needs no full ingredient name: 豚の角煮, 鴨ロースト.
_PLAIN_FOODS = {"豚", "牛", "鶏", "鳥", "鴨", "馬", "羊", "魚", "貝", "肉", "卵", "玉子", "野菜", "ねぎ", "ネギ", "きのこ", "海鮮", "地鶏", "若鶏", "若どり", "大山どり", "黒豚", "和牛",
                # Dishes in their own right that other dishes are made from: 砂肝の唐揚げ, 餅ピザ.
                "あん肝", "うなぎ", "鰻", "かまぼこ", "からすみ", "ささみ", "さつま揚げ", "ししとう", "ししゃも", "せせり", "そら豆", "空豆", "たらこ",
                "つくね", "つぶ貝", "とびっこ", "どじょう", "なまこ", "ほっき貝", "もずく", "もつ", "餅", "カルビ", "カンパチ", "サーロイン", "ズワイガニ",
                "タラバガニ", "トリ貝", "ハツ", "ハマチ", "ハラミ", "ベーコン", "ホッケ", "ミノ", "レバー", "ソーセージ", "ウインナー", "フォアグラ",
                "万願寺とうがらし", "厚揚げ", "手羽先", "手羽元", "数の子", "枝豆", "毛ガニ", "海老芋", "牛すじ", "牛タン", "甘海老", "生ハム", "平目",
                "白魚", "真鯛", "砂肝", "胡瓜", "きゅうり", "自然薯", "豚トロ", "豚バラ", "豚足", "賀茂茄子", "赤貝", "車海老", "酒盗", "里芋", "銀杏",
                "長芋", "高野豆腐", "鶏皮", "ひじき", "干物", "猪", "イノシシ"}


@lru_cache(maxsize=1)
def _composed():
    names = ingredient_names() | _PLAIN_FOODS
    # Either kana will do for a name long enough not to hide in ordinary words: ヒラメ, ひらめ.
    names |= {name.translate(table) for name in names if re.fullmatch("[ぁ-ー]{3,}", name) for table in (_ONE_KANA, _KATAKANA)}
    foods = "|".join(sorted(map(re.escape, names), key=len, reverse=True))
    seasoning = "(?:[ァ-ヶー一-鿿]|しそ|みそ|たれ|おろし|だし|ごま|ねぎ|ゆず|わさび|しょうが|にんにく|混ぜ|炊き込み|柔らか|やわらか|やわ|すり身|切り|X[.]?O){0,12}?"
    # 岩魚塩焼き is char, not just any fish.
    return re.compile(rf"(?:(?<![一-鿿])(?=[魚貝鳥])|(?![魚貝鳥]))(?:(?<![ァ-ヶー一-鿿])(?:{_COOKED_FIRST}))?[牛豚鶏]?(?:{foods})(?:\s?[と・]\s?(?:{foods}|[ァ-ヶー一-鿿]{{1,6}}))*\s?の?{seasoning}(?:{_COOKED})(?![ァ-ヶー])"
                      rf"|(?<![ァ-ヶー一-鿿])(?:{_COOKED_FIRST})(?:{foods})(?![ァ-ヶー])|{_BOWL}|{_TOFU}|{_CUT}")


@lru_cache(maxsize=1)
def _chinese_composed():
    """Chinese names a soup or congee after what is in it, and a dish after how it is cooked: 牛肉湯, 魚片粥, 香煎鮭魚."""
    names = {name for name in ingredient_names("zh-TW", "zh-CN") if re.fullmatch("[一-鿿]{2,}", name)}
    foods = "|".join(sorted(names | set("雞 鸡 魚 鱼 鴨 鸭 排骨 蔬菜 番茄 魚片 鱼片 魚丸 鱼丸".split()), key=len, reverse=True))
    return re.compile(rf"(?:清燉|清炖|紅燒|红烧|麻辣|酸辣)?(?:{foods}){{1,2}}(?:湯麵|汤面|湯|汤|粥)(?![包底頭头匙])"
                      rf"|(?:香煎|乾煎|干煎|炭烤|鹽烤|盐烤|清蒸|酥炸|紅燒|红烧|白酒|奶油煎)(?:{foods})[麵面]?(?![麵面湯汤粥飯饭])")


def _mentioned(texts):
    """Dishes named in reviews."""
    return _named(texts)[0]


def _named(texts):
    """(dishes, drinks) named in reviews. A longer name of either hides the shorter ones inside it."""
    found, drinks = [], []
    for text in texts:
        text = unicodedata.normalize("NFKC", text)  # ﾎﾟﾃﾄｻﾗﾀﾞ, Ａ丼
        if not re.search("[ぁ-ヶ]", text):
            text = re.sub("和(?=[紅红]茶)", " ", text)  # 草莓和紅茶 is "strawberry and black tea"
        whole, folded = text, text.translate(_ONE_KANA)
        # A sentence without kana is Chinese, where 豚骨拉麵和天婦羅 or 推薦丼飯 would read as one name.
        built = (sorted((match.span() for match in _composed().finditer(text)), key=lambda span: span[0] - span[1])
                 if re.search("[ぁ-ヶ]", text) or _composed().fullmatch(text) else
                 sorted((match.span() for match in _chinese_composed().finditer(text)), key=lambda span: span[0] - span[1]))
        for start, end in [match.span() for match in _built_drink().finditer(text)]:
            drinks.append(text[start:end])
            text, folded = (value[:start] + " " * (end - start) + value[end:] for value in (text, folded))
        for name, fixed, plain, drink in _dish_keys():
            while built and built[0][1] - built[0][0] > len(name):
                start, end = built.pop(0)
                if text[start:end] == whole[start:end]:
                    found.append(text[start:end])
                    text, folded = (value[:start] + " " * (end - start) + value[end:] for value in (text, folded))
            if plain not in folded:
                continue
            exact = fixed and not name.isascii()
            if exact and name not in text:
                continue
            if name.isascii() or exact and len(name) < 3:
                hit = whole_word(plain, folded) if name.isascii() else whole_word(name, text)
                if not hit:
                    continue
                at = hit.start()
            else:
                at = folded.find(plain)
                # サワークリーム is no サワー, チャイナ no チャイ.
                if drink and re.match("[ァ-ー]", name[-1]) and re.match("[ァ-ー]", text[at + len(name):]):
                    continue
            (drinks if drink else found).append(name if fixed else text[at:at + len(name)])
            # Same-length blanks keep both spellings aligned.
            blank = " " * len(name)
            while at >= 0:
                text, folded = (value[:at] + blank + value[at + len(name):] for value in (text, folded))
                at = folded.find(plain)
        # What is left is shorter than every known name: 蟹丼.
        found.extend(text[start:end] for start, end in built if text[start:end] == whole[start:end])
    return [name for name in dict.fromkeys(found) if name not in _NOT_A_DISH], list(dict.fromkeys(drinks))


@lru_cache(maxsize=1)
def _food_words():
    # Names of plain kana or one character are too easily part of ordinary words.
    names = [name for name in ingredient_names("ja", "zh-TW", "zh-CN") if len(name) > 1 and re.search("[ァ-ヶ一-鿿]", name)]
    kana = "|".join(sorted((name for name in names if re.fullmatch("[ァ-ヶー]+", name)), key=len, reverse=True))
    other = "|".join(sorted((name for name in names if not re.fullmatch("[ァ-ヶー]+", name)), key=len, reverse=True))
    return re.compile(f"{other}|(?<![ァ-ヶー])(?:{kana})(?![ァ-ヶー])")


def load_names():
    """Build what `dishes` compares with. It takes up to a second, so it can start while pages load."""
    for load in (_dish_keys, _built_drink, _composed, _chinese_composed, _food_words):
        load()


def _ingredients(texts):
    """Ingredients named in reviews, in a known dish or not."""
    return list(dict.fromkeys(word for text in texts for word in _food_words().findall(text)))


def dishes(info, args, most=12):
    """What the place serves, split by the words that conflict with the user's needs.

    One place sells many dishes, so the split shows how much is left to eat.
    """
    items = [item for key in ("courses", "menu", "lunch_menu") for item in info.get(key) or []]
    names = [item.get("name") for item in items]
    listed = {}  # a course often names its dishes only in its text
    for item in items:
        listed.setdefault(item.get("name"), []).extend(filter(None, (item.get("summary"), item.get("summary_original"))))
    reviews = (info.get("reviews_recent") or [])[:3]
    titles = [r["title"] for r in reviews if r.get("title")]
    texts = titles + [r["excerpt"] for r in reviews if r.get("excerpt")]
    named, drinks = _named(texts)
    drinks = [item["name"] for item in info.get("drink_menu") or []] + drinks
    names += named
    words = {key: _ALLERGENS[key][2] if key in _ALLERGENS else (key,) for key in _allergy_list(args)}
    words.update({key: _avoid_words(key)[1] for key in _avoid_list(args)})
    if _no_raw(args):
        words["raw"] = _RAW_WORDS
    vegetarian = "vegetarian" in _pref_list(args)
    conflict, other = {}, []
    drinks = list(dict.fromkeys(filter(None, drinks)))
    for name in dict.fromkeys(filter(None, names + drinks)):
        hits = [key for key, known in words.items() if _word_hit([name, *listed.get(name, ())], known)]
        if vegetarian and names_meat(" ".join([name, *listed.get(name, ())])):
            hits.append("vegetarian")
        if hits:
            conflict[name] = hits
        elif name not in drinks:
            other.append(name)
    # An ingredient outside every known dish only matters when the user must not eat it.
    for name in _ingredients(texts):
        hits = [key for key, known in words.items() if _word_hit([name], known)]
        if hits and not any(name in dish for dish in named):
            conflict[name] = hits
    found = {"no_conflict_found": other[:most], "conflict": dict(list(conflict.items())[:most]),
             "totals": [len(other), len(conflict)], "review_titles": titles,
             "drinks": [name for name in drinks if name not in conflict][:most]}
    return {key: value for key, value in found.items() if value}


# These labels cover several meats, so they never settle a dislike of one.
_MIXED = ("焼肉", "燒肉", "焼き肉", "yakiniku", "しゃぶ", "涮涮")


def built_around(row, args):
    """True when every label, or the name and the first label, is food the user cannot or will not eat."""
    labels = _genre_tokens(row)
    if labels and not getattr(args, "genre", None) and "vegetarian" in _pref_list(args) and not says_vegetarian(row):
        if meat_kitchen(labels[0]):  # the first label is the main one, and a cuisine the user named says otherwise
            return True
        if any(map(meat_kitchen, labels)) and any(map(meat_kitchen, names(row))):  # an eel shop filed under Japanese food
            return True
        if len(labels) > 2 and all(map(meat_kitchen, labels[1:])):  # a tavern whose other labels are all crab and seafood
            return True
    excluded = [_avoid_words(key)[0] for key in dict.fromkeys(_allergy_list(args) + _avoid_list(args))]

    def refused(text):
        return not _word_hit([text], _MIXED) and any(_word_hit([text], words) for words in excluded)

    if not labels or not excluded:
        return False
    return all(map(refused, labels)) or refused(labels[0]) and any(map(refused, names(row)))
