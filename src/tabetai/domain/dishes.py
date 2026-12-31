"""Recommended dish/drink extraction — a first-class signal.

Design:
- Sources, strongest first: review titles/excerpts (what diners actually
  praise), the host review summary, shop intro/course text.
- A dish counts only with explicit praise wording next to it
  (招牌/名物/看板/人気/おすすめ/必點/受好評). Never invent a signature.
- Each dish carries: name, mentions (how many separate texts praise it),
  strength (2 = signature wording, 1 = praised), so conclusions and
  preference matching can weigh evidence instead of guessing.
- match_dishes() ranks a place's dishes against the user's wish and
  dietary limits: wish keywords boost, avoided ingredients drop out.
"""
import re
from itertools import zip_longest

_SIGNATURE = [
    re.compile(r"([\w\u4e00-\u9fffぁ-んァ-ヶー・]{2,16}?)(?:是|為)?(?:招牌|名物|看板メニュー|看板|必點|必吃|必点)"),
    re.compile(r"(?:招牌|名物|看板|おすすめ|人気メニュー)(?:是|為|は|：|:)\s*([\w\u4e00-\u9fffぁ-んァ-ヶー・]{2,16})"),
    re.compile(r"[「『]([^」』]{2,20})[」』](?:が|は)?(?:人気|おすすめ|名物|看板)"),
]
_PRAISED = [
    re.compile(r"([\w\u4e00-\u9fffぁ-んァ-ヶー・]{2,16}?)(?:受好評|大受好評|好評|人気|大人気)(?!の?(?:お店|店))"),
]
_STOP = ("氛圍", "氣氛", "服務", "店內", "這間", "這家", "世界", "冠軍", "調酒師",
         "老字號", "隱藏", "正宗", "新鮮", "季節", "當季", "特別", "非常",
         "ここ", "そこ", "あそこ", "こちら", "これ", "それ", "あれ", "みんな",
         "場所", "お店", "店内", "料理", "メニュー", "サービス", "値段", "価格", "コスパ",
         "あまり", "とても", "かなり", "すごく", "いつも", "やはり", "さすが", "今", "一番")
# Portion, spice, and option words that machine translation often flattens to
# "普通" (looking like a lukewarm/negative verdict when it only names a size
# or default option such as 普通盛り / 並盛り).
_PORTION_TERMS = re.compile(
    r"^(?:普通盛[り]?|並盛[り]?|大盛[り]?|特盛[り]?|小盛[り]?|"
    r"普通サイズ|普通量|普通份|普通版|普通|一般|通常)$"
)
_DISAMBIG_CONTEXT = re.compile(
    r"(?:普通|並|通常)\s*(?:盛[り]?|サイズ|量|份|碗|杯|皿|プレート|麺|硬さ|固さ|辛さ|濃さ|油|脂|甘さ|氷|冰|糖|辣|鹹|甜)"
    r"|(?:麺|硬さ|固さ|辛さ|濃さ|油|脂|甘さ|氷|冰|糖|量|サイズ|份|辣度|甜度|冰塊|飯)\s*[はがをに：:\s]*(?:普通|並|通常)"
)


def is_neutral_option_term(text):
    """True when a captured phrase is a portion/option word, not a dish or verdict."""
    return bool(_PORTION_TERMS.match((text or "").strip(" 、，。・")))


def count_disambiguated_ordinary(texts):
    """Count occurrences of 普通/並 that refer to portion/option specs, not sentiment."""
    return sum(1 for text in texts or [] if text and _DISAMBIG_CONTEXT.search(str(text)))


# Praise often follows a whole clause ("這次我點了…必點"). A piece of a sentence is not the name of a dish.
_SENTENCE = re.compile(r"[我你您他她佢咗嘅哋啲係這這那呢邊個們們了嗎吧啊呀很]|今次|每次|下次|朋友|分別|部分|不同|當然|絕對|終於|使用|品嚐|品嘗|推薦|推介"
                       r"|点了|幾款|兩款|[的之和與及是在]$|^(?:的|但|而|就|也|都|還|只|先|再|被|讓|把|從|點)|(?:控|迷|星)$|[ァ-ヶー]+で[一-龥]+$|です|ます|でし|まし|ました|ない|たい|から|ので|けど")
_FOOD = re.compile(r"[麵麺面飯饭粥粉菜湯汤鍋锅肉魚鱼鮨寿壽蝦虾海蟹蠔牡貝贝蛤鰻鳗鮑鲍鮪鮭鯛鯖鯵鰤鰹鱈鱒烏魷章鴨鸭雞鸡鷄鶏鵝鹅牛豬猪豚羊腸肠肝腿翅排骨筋舌蛋卵餅饼包餃饺餛飩焼燒烧烤炸揚煎炒煮蒸燉滷燴漬丼串茶酒奶乳酪糕糖冰氷果瓜桃莓橙橘柚檸柿栗芋薯豆腐筍笋菇蔥葱蒜薑姜椒辣咖啡派塔捲卷巻膾刺身天婦羅味噌鹽塩醬酱醋甜點汁露凍膏"
                   r"盛]|おでん|なべ|やき|しゃぶ|そば|うどん|すし|おにぎり|たれ|つけ|たまご|だし|もち|[ァ-ヶー]{3,}|[a-z]{4,}", re.I)
_NOT_FOOD = re.compile(r"^(?:カウンター|スタッフ|ランチ|ディナー|コース|サービス|メニュー|ボリューム|デート|オススメ|(?:泰國|泰国|日本|韓國|韩国|中國|中国|台灣|法國|義大利)[菜]|甜點|甜品|壓軸甜品|小食|追加小食|主食)$|西門|夜市")


def _names_food(dish):
    return bool(_FOOD.search(dish)) and not _SENTENCE.search(dish) and not _NOT_FOOD.search(dish)


def _clean(dish):
    dish = re.sub(r"(特別|非常|十分|很)$", "", dish.strip(" 、，。・"))
    dish = re.sub(r"[がはもをのにで]$", "", dish)
    return dish


GOOD_REVIEW = 3.5  # of 5. Platforms with half points give this to a good meal; whole stars start at 4.


def _count_rating(row, rating):
    """Whether the review that names the dish rated the visit well. The rating is of the visit, not of the dish."""
    if isinstance(rating, (int, float)) and rating > 0:
        for key in ("positive", "mixed"):
            row.setdefault(key, 0)
        row["positive" if rating >= GOOD_REVIEW else "mixed"] += 1


def merge_dishes(rows):
    """One row per dish name, with its mentions and rated reviews added up."""
    found = {}
    for row in rows:
        kept = found.setdefault(row["name"], {"name": row["name"]})
        for key in ("mentions", "positive", "mixed"):
            if key in row:
                kept[key] = kept.get(key, 0) + row[key]
    return sorted(found.values(), key=lambda row: -row.get("mentions", 1))


def extract_dishes(texts, ratings=()):
    """[{name, mentions, strength}] sorted by evidence, strongest first.

    With the rating of each text, a dish also has how many of those reviews were `positive` or `mixed`."""
    found = {}
    for text, rating in zip_longest(texts or [], ratings):
        if not text:
            continue
        seen_here = set()
        for strength, patterns in ((2, _SIGNATURE), (1, _PRAISED)):
            for pat in patterns:
                for m in pat.finditer(str(text)):
                    dish = _clean(m.group(1))
                    if len(dish) < 2 or is_neutral_option_term(dish) or not _names_food(dish):
                        continue
                    if any(dish.startswith(s) and len(dish) <= len(s) + 2 for s in _STOP):
                        continue
                    row = found.setdefault(dish, {"name": dish, "mentions": 0, "strength": 0})
                    row["strength"] = max(row["strength"], strength)
                    if dish not in seen_here:
                        row["mentions"] += 1
                        _count_rating(row, rating)
                        seen_here.add(dish)
    for d in found.values():
        # Dish score: signature wording beats praise, repeated praise
        # across separate reviews compounds (log-ish via sqrt cap).
        d["score"] = round(d["strength"] * 3 + min(d["mentions"], 5) ** 0.5 * 2, 2)
    return sorted(found.values(), key=lambda d: (-d["score"], d["name"]))


def recommended_dishes(texts, limit=3):
    """Names only, for summary fields and cards."""
    return [d["name"] for d in extract_dishes(texts)[:limit]]


def match_dishes(dishes, wish=None, avoid=(), topology=None, season=None, city=None):
    """Rank extracted dishes for this user: wish keywords first,
    avoided ingredients removed. Returns names, best first."""
    avoid = [a for a in (avoid or ()) if a]
    wish = wish or ""
    scored = []
    for d in dishes or []:
        name = d["name"] if isinstance(d, dict) else str(d)
        if any(a in name for a in avoid):
            continue
        score = d.get("score", 1) if isinstance(d, dict) else 1
        if wish and any(w in name for w in re.split(r"[\s、,，]+", wish) if len(w) >= 2):
            score += 5
        score += knowledge_boost(name, topology, season=season, city=city)
        scored.append((-score, name))
    return [name for _, name in sorted(scored)]


def knowledge_boost(name, topology, season=None, city=None):
    """Boost from Wayne's food topology: a praised dish that is also a
    local specialty or in season ranks higher; avoid_when lowers it.
    Matches dish/ingredient node labels in any language."""
    if not topology:
        return 0.0
    labels = {}
    for node in topology.get("nodes") or []:
        if node.get("type") in ("dish", "ingredient"):
            for label in (node.get("label") or {}).values():
                if label and label in name:
                    labels[node["id"]] = True
    boost = 0.0
    for edge in topology.get("edges") or []:
        if edge.get("from") not in labels:
            continue
        rel, to, w = edge.get("rel"), edge.get("to", ""), edge.get("weight", 1.0)
        if rel == "specialty_of" and city and city in to:
            boost += 2.0 * w
        elif rel == "in_season" and season and season in to:
            boost += 1.5 * w
        elif rel == "avoid_when":
            boost -= 1.0 * w
    return round(boost, 2)

_FRUITS = {
    "西瓜": ("西瓜", "スイカ", "すいか"), "草莓": ("草莓", "いちご", "イチゴ"),
    "番茄": ("番茄", "トマト"), "百香果": ("百香果", "パッションフルーツ"),
    "芒果": ("芒果", "マンゴー"), "桃": ("水蜜桃", "桃", "もも", "モモ"),
    "葡萄": ("葡萄", "ぶどう", "ブドウ", "マスカット"), "梨": ("梨", "なし", "ナシ", "洋梨"),
    "蘋果": ("蘋果", "りんご", "リンゴ"), "柑橘": ("柑橘", "みかん", "ミカン", "橙", "オレンジ"),
    "檸檬": ("檸檬", "レモン"), "柚子": ("柚子", "ゆず", "ユズ"),
    "哈密瓜": ("哈密瓜", "メロン"), "鳳梨": ("鳳梨", "パイナップル", "パイン"),
    "奇異果": ("奇異果", "キウイ"), "櫻桃": ("櫻桃", "さくらんぼ", "チェリー"),
    "柿": ("柿子", "柿", "かき"), "無花果": ("無花果", "いちじく", "イチジク"),
    "石榴": ("石榴", "ざくろ", "ザクロ"), "荔枝": ("荔枝", "ライチ"),
    "椰子": ("椰子", "ココナッツ"), "香蕉": ("香蕉", "バナナ"),
    "藍莓": ("藍莓", "ブルーベリー"), "覆盆子": ("覆盆子", "ラズベリー"),
}


def fruit_signals(texts, ratings=()):
    """Which fruits diners actually mention drinking, counted per text.
    Only counts a fruit near drink wording (調酒/雞尾酒/カクテル/酒)."""
    counts, rated = {}, {}
    for text, rating in zip_longest(texts or [], ratings):
        if not text:
            continue
        for fruit, aliases in _FRUITS.items():
            for alias in aliases:
                for m in re.finditer(re.escape(alias), str(text)):
                    window = str(text)[max(0, m.start() - 12):m.end() + 12]
                    if any(w in window for w in ("調酒", "雞尾酒", "カクテル", "酒", "ドリンク")):
                        counts[fruit] = counts.get(fruit, 0) + 1
                        _count_rating(rated.setdefault(fruit, {}), rating)
                        break
                else:
                    continue
                break
    return [{"name": f"{fruit}調酒", "mentions": n, "strength": 1,
             "score": round(3 + min(n, 5) ** 0.5 * 2, 2), **rated[fruit]}
            for fruit, n in sorted(counts.items(), key=lambda kv: -kv[1])]
