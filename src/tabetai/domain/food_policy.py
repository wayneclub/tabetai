"""Pure evidence, preference, restriction and scoring rules for food reasoning.

Unknown is always its own outcome. A missing ingredient never proves
absence, and general dish knowledge never becomes a fact about one venue.
"""

from datetime import datetime
import re
import unicodedata

from tabetai.domain.food import parse_instant
from tabetai.domain.signals.allergen_words import gluten_pattern, without_lookalikes, without_wheat_lookalikes
from tabetai.domain.signals.diet import (
    _ALLERGENS,
    _ALLERGY_ALIASES,
    _AVOID_ALIASES,
    _avoid_entry,
    _AVOID_FOODS,
    _RAW_PRIMARY_WORDS,
    _RAW_WORDS,
)

POLICY_VERSION = "food-rank-v2"
DIMENSIONS = (
    "sweetness",
    "saltiness",
    "sourness",
    "bitterness",
    "umami",
    "chili_heat",
    "numbing",
    "fat_coating",
    "body",
    "portion",
    "satiety",
)
RESTRICTIONS = (
    "no_raw",
    "no_pork",
    "halal",
    "vegetarian",
    "vegan",
    "no_alliums",
    "no_alcohol",
    "child_policy",
    "pregnancy_guidance",
)
STRENGTH = {"weak": 1.0, "moderate": 2.0, "strong": 3.0}
SCORE_GROUPS = {
    "preference_fit": 0.45,
    "practical_fit": 0.20,
    "value_fit": 0.15,
    "quality_prior": 0.15,
    "requested_discovery_fit": 0.05,
}
DIVERSITY_PENALTY = 0.10
_PORK = (*_AVOID_FOODS["pork"][3], "とんこつ", "ラード", "角煮")
_MEAT = tuple(w for k in ("beef", "lamb", "pork", "chicken") for w in _AVOID_FOODS[k][3])
_FISH = (
    *_AVOID_FOODS["fish"][3],
    *_AVOID_FOODS["shrimp"][3],
    *_ALLERGENS["crab"][2],
    "牡蠣",
    "帆立",
    "鰹",
    "寿司",
    "鮨",
    "壽司",
)
_DRINKS = (
    "日本酒",
    "清酒",
    "ワイン",
    "ビール",
    "焼酎",
    "ウイスキー",
    "ハイボール",
    "サワー",
    "カクテル",
    "リキュール",
    "シャンパン",
    "梅酒",
    "果実酒",
    "水果酒",
    "ゆず酒",
    "柚子酒",
    "桃酒",
    "もも酒",
    "みかん酒",
    "りんご酒",
    "いちご酒",
    "あんず酒",
    "杏酒",
    "啤酒",
    "葡萄酒",
    "燒酒",
    "燒酎",
    "雞尾酒",
    "調酒",
    "アルコール",
    "酒精",
    "알코올",
    "매실주",
    "과실주",
    "umeshu",
    "sake",
    "wine",
    "beer",
    "liqueur",
    "whisky",
    "cocktail",
    "alcohol",
)
_ALCOHOL = ("飲み放題", "酒蒸し", *_DRINKS)
# Only the named drink is cleared; the rest of the text is still checked.
_ALCOHOL_FREE = re.compile(
    r"(?:ノンアルコール|ノンアル|無酒精|无酒精|non-?alcoholic|alcohol-free|무알코올|アルコールフリー)\s*の?\s*(?:"
    + "|".join(_DRINKS)
    + r"|モヒート|香[檳槟]|ハイボール|맥주|와인|하이볼|サングリア|シャンパン|mojito|gin)?",
    re.I,
)
_ANIMAL = (*_ALLERGENS["egg"][2], *_ALLERGENS["milk"][2])
_ALLIUMS = (
    "ねぎ",
    "ネギ",
    "葱",
    "玉ねぎ",
    "にんにく",
    "ニンニク",
    "ガーリック",
    "大蒜",
    "にら",
    "ニラ",
    "garlic",
    "onion",
)
# Only a particle may sit between the food and its negation: in
# "shrimp, no sesame" the shrimp must still count as present.
_NEGATED = re.compile(
    r"^\s*[はをがもの]?\s*(?:不使用|抜き|なし|無し|フリー(?!ドリンク|フロー)|使わ(?:ない|ず)|使用して(?:いません|おりません)"
    r"|含みません|入っていません|-?free(?![\s-]*(?:flow|drink|refill)))",
    re.I,
)


def plain(text):
    return unicodedata.normalize("NFKC", str(text or "")).casefold()


def whole_word(name, text):
    """Where a short or Latin name stands alone: スパイス is no パイ, "piece" no pie, もちろん no もち."""
    letter = "[ぁ-ー]" if re.fullmatch("[ぁ-ん]+", name) else "[A-Za-zァ-ー]"
    before = f"(?<!{letter})" if re.match(letter, name[0]) else ""
    after = f"(?!{letter})" if re.match(letter, name[-1]) else ""
    if name.isascii():
        after = "(?:e?s)?" + after  # burgers, sandwiches
    return re.search(before + re.escape(name) + after, text)


def word_hit(text, words, *, gluten=False):
    """Return (snippet, stated_exclusion) for the first affirmative mention."""
    value, excluded = plain(without_lookalikes(text or "")), None
    for word in words:
        needle = plain(word)
        if not needle:
            continue
        for match in re.finditer(gluten_pattern(needle) if gluten else re.escape(needle), value):
            snippet = value[max(0, match.start() - 20) : match.end() + 20].strip()
            if _NEGATED.match(value[match.end() :]):
                excluded = excluded or snippet
            else:
                return snippet, False
    return (excluded, True) if excluded else (None, False)


# ---------- constraints: allergy / religious_ethical / no_raw / dislike ----------


# A diet is kept in the words that the person used.
_DIETS = {plain(word): key for key, words in {
    "vegetarian": "素食 吃素 蔬食 素 素食者 蛋奶素 奶素 蛋素 五辛素 鍋邊素 锅边素 ベジタリアン 菜食 채식 채식주의 veggie",
    "vegan": "全素 純素 纯素 全素食 純素食 ヴィーガン ビーガン 비건 plant-based",
    "halal": "清真 ハラール ハラル 할랄 muslim 穆斯林",
    "no_pork": "豬 猪 豬肉 猪肉 豚肉 pork 돼지고기",
    "no_alcohol": "酒 酒精 喝酒 アルコール お酒 alcohol 알코올 술",
    "no_alliums": "五辛 葷辛 alliums",
    "no_raw": "生食 生的 生魚片 生もの raw 날것",
}.items() for word in words.split()}
_NOT = re.compile(r"^(?:不吃|不喝|不能吃|不碰|戒|無|无|no[ _-]+)\s*")


def diet(text):
    """The restriction or the food that a diet names: 吃素, 清真 or 不吃牛. Unknown words stay as they are."""
    word = plain(text).strip()
    if word in RESTRICTIONS:
        return word
    bare = _NOT.sub("", word)
    return _DIETS.get(word) or _DIETS.get(bare) or _AVOID_ALIASES.get(bare) or text


def constraint(kind, key, *, source, person="user", names=(), label_ja=None, path=None):
    """Typed restriction with detection words; detection can only find hits."""
    primary, risk = (), ()
    if kind not in ("allergy", "dislike"):
        key = diet(key)
    if kind == "allergy":
        canon = _ALLERGY_ALIASES.get(plain(key), plain(key))
        row = _ALLERGENS.get(canon)
        words = row[2] if row else (key,)
        risk = (row[3] or ()) if row else ()
        label_ja = label_ja or (row[1] if row else None)
        key = canon
    elif kind == "dislike":
        canon = _AVOID_ALIASES.get(plain(key), plain(key))
        _, known_ja, primary, words = _avoid_entry(canon)
        label_ja = label_ja or (known_ja if words != (canon,) else None)
        key = canon
    elif key == "no_raw":
        words, primary = _RAW_WORDS, _RAW_PRIMARY_WORDS
    elif key == "no_pork":
        words = _PORK
    elif key == "halal":
        words = (*_PORK, *_ALCOHOL)
    elif key in {"no_alcohol", "pregnancy_guidance"}:
        words = (*_DRINKS, "酒蒸し")
    elif key == "vegetarian":
        words = (*_MEAT, *_FISH)
    elif key == "vegan":
        words = (*_MEAT, *_FISH, *_ANIMAL)
    elif key == "no_alliums":
        words = _ALLIUMS
    elif key in _AVOID_FOODS:  # such as 不吃牛 for religious reasons
        _, label, primary, words = _AVOID_FOODS[key]
        label_ja = label_ja or label
    else:
        words = ()
    return {
        "type": kind,
        "key": key,
        "source": source,
        "person": person,
        "path": path,
        "label_ja": label_ja,
        "hard": kind != "dislike",
        "words": tuple(dict.fromkeys([*words, *names])),
        "primary_words": tuple(primary),
        "risk_words": tuple(risk),
    }


_SEASON_MONTHS = {"春": {3, 4, 5}, "夏": {6, 7, 8, 9}, "秋": {9, 10, 11}, "冬": {12, 1, 2}}


def limited_period(text, month):
    """'out_of_season', 'limited' or None for menu text such as 夏季限定."""
    seasons = re.findall(r"([春夏秋冬])[季期の]?\s*限定", text)
    if seasons and month and not any(month in _SEASON_MONTHS[s] for s in seasons):
        return "out_of_season"
    return (
        "limited"
        if seasons or re.search(r"(?:期間|季節)限定|(?:至|[~〜～])\s*\d{1,2}月\d{1,2}日|\d日まで", text)
        else None
    )


# Words that merely contain a food word: shaved ice is not oyster (かき).
_LOOKALIKES = {
    "shellfish": re.compile(r"かき(?:氷|揚|あげ|混ぜ)"),
    "seafood": re.compile(r"かき(?:氷|揚|あげ|混ぜ)|ように|いか(?:が|に)|いくらでも|したこと"),
    "no_raw": re.compile(r"いなり寿司|稲荷寿司|稻荷壽司|稻荷寿司|豆皮壽司|豆皮寿司|inari sushi"),
    "lamb": re.compile(r"ラム(?:ネ|酒|レーズン)"),
    "nuts": re.compile(r"ココナッツ"),
    "milk": re.compile(r"ココナッツミルク|アーモンドミルク|オーツミルク"),
}
_NOT_ALCOHOL = re.compile(r"サワー(?:クリーム|ドウ)|(?:シュリンプ|フルーツ)カクテル|사케동|スコッチエッグ|(?<!hard )\broot beer float\b")


# Most drinks are named by a pattern (杏子酒, 緑茶割り); the rest are drinks no pattern covers.
# Left out on purpose, because menus use the word for food too: マルガリータ (pizza), 黒龍, 山崎 (names).
_ALCOHOL_NAME = re.compile(
    r"(?:のお|(?<![甘居禁飲饮料お御])(?<=[一-鿿ぁ-ヶー]))酒"
    r"(?![粕精店家楼樓場场館馆屋蔵藏吧席肴種饅蒸鬼]|まん|に合|の肴|のつま|のあて|のお供|が進|がすす)"
    r"|吟[醸釀酿]|本[醸釀酿]造|[焼燒烧]酎|[焼燒烧]酒|(?:チュー|チュウ|酎|茶|ジャスミン|コーク|トマト|ウーロン)ハイ|茶割|角ハイ|沙瓦"
    r"|熱燗|ぬる燗|泡盛|どぶろく|ひやおろし|ホッピー|マッコル?リ|ソジュ|チャミスル|パイチュウ|茅台|金門高粱"
    r"|(?<![ァ-ヶー])(?:ジン(?=$|[^ァ-ヶー]|トニック|バック|フィズ|ライム|リッキー|ソーダ|ベース)|キール|ロゼ(?![ァ-ヶー]))|クラフトジン|ドライジン"
    r"|ウ[ォオ]ッカ|テキーラ|メスカル|ラム(?:酒|コーク)|ブランデー|コニャック|カルヴァドス|グラッパ|バーボン|スコッチ(?!エッグ)|シングルモルト"
    r"|シャンパ|シャンペ|プロセッコ|カヴァ(?![ァ-ヶー])|シェリー(?!ビネガー)|(?:ベ|ヴェ)ルモット|シードル|サングリア|アブサン|リモンチェッロ|アマレット"
    r"|シャルドネ|カベルネ|メルロー|ピノ・?ノワール|ソーヴィニヨン|リースリング|シャブリ|キャンティ|ヴァンナチュール"
    r"|カシス(?:オレンジ|ソーダ|ウーロン|グレープ|ミルク)|カンパリ|スプモーニ|ファジーネーブル|ピーチ(?:フィズ|ウーロン)|カルーアミルク|カルアミルク"
    r"|モスコー?ミュール|ソルティー?ドッグ|スクリュードライバー|キューバリブレ|モヒート|ダイキリ|マティー?ニ|ネグローニ|スプリッツ|アペロール"
    r"|ギムレット|ブラッディ・?(?:マリー|メアリー)|ピニャコラーダ|ロングアイランド|オールドファッションド(?!ーナツ)|ディタ|チャイナブルー"
    r"|シャンディ|パナシェ|レッドアイ|スーパードライ|一番搾り|黒ラベル|プレミアムモルツ|プレモル|ハイネケン|バドワイザー|カールスバーグ|海尼根|ギネス|スタウト|ヴァイツェン|ペールエール"
    r"|竹鶴|角瓶|獺祭|獭祭|八海山|十四代|[飛飞]露喜|〆[張张][鶴鹤]|[鳳凤]凰美田|九平次|越乃寒梅|久保田[千萬万]寿|[黒赤白]霧島|黑霧島|黑雾岛|森伊蔵|一刻者|いいちこ|百年の孤独"
    r"|(?:ホワイト|ブラック)・?ルシアン|コスモポリタン|シンガポール・?スリング|ホワイト・?レディー?|アイリッシュ・?コーヒー|フレンチ75|サイドカーカクテル|ベリーニ|ジンフィズ|アイラモルト|ラフロイグ|ボウモア"
    r"|(?<!ジンジャー)(?<!ジンジャ)エール(?:ビール)?(?![ァ-ヶー])|ピルス(?:ナー)?(?![ァ-ヶー])|ラガー(?![ァ-ヶー])|ホットワイン|ヴァンショー|グリューワイン|マンハッタン(?=$|[^ァ-ヶー])"
    r"|莫吉托|琴[湯费費][尼寧斯士]|金[費菲汤][士力]|曼哈[頓顿]|尼格[羅罗]尼|瑪格麗特調酒|[黑白]色俄[羅罗]斯|白色佳人|柯夢波丹|新加坡司令|法式75|法蘭西75|[鹹咸]狗|貝里尼|贝里尼|椰林[飄飘]香|黛克瑞|戴克瑞|阿佩[羅罗]"
    r"|[愛爱][爾尔][蘭兰]咖啡|波本|自由古巴|白[蘇苏][維维][翁濃浓]|卡本[內内]|赤霞珠|(?<![A-Za-z])[Ii][Pp][Aa](?![A-Za-z])|[單单]一[麥麦]芽|單一純麥|拉弗格|波摩|艾雷[島岛]|司陶特|世涛|皮[爾尔]森|普[羅罗][賽塞][克柯]"
    r"|香[檳槟]|威士忌|伏特加|[龍龙]舌[蘭兰]|白[蘭兰]地|干邑|蘇格[蘭兰]|馬丁尼|马丁尼|莫希托|[內内]格[羅罗]尼|黛[綺绮]莉|琴通[寧宁]|金巴利|血腥[瑪玛]"
    r"|莫斯科[騾骡]|[長长][島岛]冰茶|[樂乐][達达]|姆可[樂乐]|黑醋栗(?:[調调]|柳橙|[烏乌])|卡[魯鲁]哇|夏多[內内]|[維维][濃浓]|[麗丽][絲丝]玲|夏布利|梅洛|黑皮[諾诺]|奇[揚扬]地"
    r"|台啤|サゼラック|올드 패션드|사제락|[薩萨][澤泽]拉克|[馬马]格利|艾碧斯|淡色艾[爾尔]|香甜調酒"
    r"|\b(?:gin|vodka|rum|tequila|mezcal|whiske?y|bourbon|scotch|single malt|brandy|grappa|cognac|sherry|vermouth|absinthe|champagne|prosecco"
    r"|sangria|cider|chardonnay|cabernet|merlot|pinot noir|sauvignon blanc|riesling|chablis|chianti|port wine|kir|mojito|daiquiri|martini|negroni"
    r"|aperol|gimlet|moscow mule|pina colada|bloody mary|screwdriver|long island|cassis (?:oolong|orange|soda)|campari|bellini|kahlua milk"
    r"|shandy|stout|guinness|heineken|pale ale|super dry|kirin ichiban|(?:junmai )?(?:dai)?ginjo|junmai|honjozo|namazake|awamori|shochu|chuhai|sour cocktail"
    r"|boozy|sazerac|highball|makgeolli|soju|baijiu|shaoxing|hoppy|dassai|hakkaisan|limoncello)\b"
    r"|맥주|와인|소주|막걸리|하이볼|사케(?!동)|위스키|샴페인|칵테일|보드카|데킬라|테킬라|브랜디|버번|코냑|리큐어|진토닉|모히토|마티니|네그로니"
    r"|추하이|사와(?!디)|긴조|준마이|아와모리|쇼추|상그리아|고량주"
    r"|(?:매실|과실|살구|딸기|레몬|망고|멜론|귤|복숭아|사과|파인애플|유자|리치|블루베리)주(?!스)"
)


def _alcohol_in(text):
    """Snippet of the first drink named in `text`, or None. Non-alcoholic versions do not count."""
    text = _ALCOHOL_FREE.sub("", _NOT_ALCOHOL.sub("", plain(text)))
    hit, excluded = word_hit(text, _DRINKS)
    if hit and not excluded:
        return hit
    for match in _ALCOHOL_NAME.finditer(text):
        if not _NEGATED.match(text[match.end():]):
            return text[max(0, match.start() - 20) : match.end() + 20].strip()
    return None


def contains_alcohol(text):
    return _alcohol_in(text) is not None


def check_text(rule, item_text, venue_text=""):
    """Outcome for one observed item inside one venue.

    conflict: the item or the venue's focus names the restricted food.
    requires_confirmation: nothing found, which is not evidence of safety.
    """
    if rule["key"] in _LOOKALIKES:
        item_text, venue_text = (_LOOKALIKES[rule["key"]].sub("", plain(t)) for t in (item_text, venue_text))
    if rule["key"] in {"no_alcohol", "pregnancy_guidance", "halal"}:
        item_text = _ALCOHOL_FREE.sub("", _NOT_ALCOHOL.sub("", plain(item_text)))
    if rule["key"] in {"wheat", "gluten"}:
        item_text, venue_text = (without_wheat_lookalikes(plain(t)) for t in (item_text, venue_text))
    gluten = rule["key"] == "gluten"
    hit, excluded = word_hit(item_text, (*rule["words"], *rule["primary_words"]), gluten=gluten)
    if (not hit or excluded) and rule["key"] in {"no_alcohol", "pregnancy_guidance", "halal"}:
        named = _alcohol_in(item_text)
        hit, excluded = (named, False) if named else (hit, excluded)
    base = {"type": rule["type"], "key": rule["key"], "person": rule["person"], "source": rule["source"]}
    if hit and not excluded:
        return {**base, "outcome": "conflict", "reason": "named_in_item", "evidence": hit}
    focus, focus_excluded = word_hit(venue_text, rule["primary_words"] or rule["words"], gluten=gluten)
    if focus and not focus_excluded and rule["type"] != "religious_ethical":
        if rule["key"] == "no_raw":
            return {**base, "outcome": "requires_confirmation", "reason": "venue_focus", "evidence": focus}
        return {**base, "outcome": "conflict", "reason": "venue_focus", "evidence": focus}
    if excluded and hit:
        return {
            **base,
            "outcome": "requires_confirmation",
            "reason": "exclusion_stated_cross_contact_unknown",
            "evidence": hit,
        }
    risk, _ = word_hit(f"{item_text} {venue_text}", rule["risk_words"])
    if risk:
        return {**base, "outcome": "requires_confirmation", "reason": "category_risk", "evidence": risk}
    if rule["type"] == "dislike":
        return {**base, "outcome": "none_found", "reason": "not_detected", "evidence": None}
    # An allergen outside the word table was only searched by its own spelling.
    known = rule["type"] != "allergy" or rule["key"] in _ALLERGENS
    return {
        **base,
        "outcome": "requires_confirmation",
        "evidence": None,
        "reason": "not_detected_is_not_safe" if known else "allergen_not_auto_detectable",
    }


# ---------- preferences ----------


def active_preferences(events, now):
    """Drop expired/superseded events; explicit and newer statements win.

    A later soft wish cannot quietly undo a hard one: that pair is reported
    as a conflict and the hard rule stays active until it is superseded.
    """
    instant = parse_instant(now)
    live = [
        e
        for e in events
        if not e["superseded_by"] and (not e["expires_at"] or parse_instant(e["expires_at"]) > instant)
    ]
    groups = {}
    for event in live:
        groups.setdefault((event["member_id"], event["target"]), []).append(event)
    chosen, conflicts = [], []
    for _, rows in sorted(groups.items()):
        rows.sort(key=lambda e: (e["source"] == "explicit", parse_instant(e["created_at"]), e["id"]))
        winner = rows[-1]
        opposed = [
            e for e in rows if is_hard(e) and (e["direction"] == "avoid") != (winner["direction"] == "avoid")
        ]
        if opposed:
            conflicts.append(
                {
                    "code": "conflicting_preferences",
                    "target": winner["target"],
                    "event_ids": sorted({winner["id"], *(e["id"] for e in opposed)}),
                }
            )
            winner = opposed[-1]
        chosen.append(winner)
    return chosen, conflicts


def is_hard(event):
    return event["hard"] or event["direction"] == "require"


def dimension(target):
    name = target.removeprefix("dimension:")
    return name if name in DIMENSIONS else None


def desired_interval(event):
    if event["direction"] == "avoid":
        return (0, 2) if event["strength"] == "weak" else (0, 1)
    return (2, 4) if event["strength"] == "weak" else (3, 4)


def interval_fit(desired, actual):
    gap = max(0, desired[0] - actual[1], actual[0] - desired[1])
    return 1 - gap / 4


def assess_preference(event, features):
    """Compare one preference with supported features of a dish or offer."""
    base = {
        "preference_id": event["id"],
        "target": event["target"],
        "hard": is_hard(event),
        "direction": event["direction"],
        "weight": STRENGTH[event["strength"]],
    }
    unknown = {
        **base,
        "outcome": "unknown",
        "fit": 0.5,
        "claim_ids": [],
        "verified": False,
        "basis": None,
        "interval": None,
    }
    name = dimension(event["target"])
    if name:
        row = features["dims"].get(name)
        if not row:
            return unknown
        low, high = row["interval"]
        want = desired_interval(event)
        outcome = (
            "match"
            if low >= want[0] and high <= want[1]
            else "conflict"
            if high < want[0] or low > want[1]
            else "mixed"
        )
        fit = interval_fit(want, (low, high))
        if outcome == "mixed":  # a wide range only partly supports the wish
            fit = 0.5 + 0.5 * (min(high, want[1]) - max(low, want[0])) / max(high - low, 1)
        elif outcome == "conflict":  # known contradiction ranks below no information
            fit /= 2
        return {
            **base,
            "outcome": outcome,
            "fit": round(fit, 4),
            "claim_ids": row["claim_ids"],
            "verified": row["verified"],
            "basis": row["basis"],
            "interval": [low, high],
        }
    row = features["entities"].get(event["target"])
    if not row:
        return unknown
    present = event["direction"] != "avoid"
    outcome = "mixed" if row["certainty"] == "possible" else "match" if present else "conflict"
    fit = 0.5 if outcome == "mixed" else 1.0 if present else 0.0
    return {
        **base,
        "outcome": outcome,
        "fit": fit,
        "claim_ids": row["claim_ids"],
        "verified": row["verified"],
        "basis": row["basis"],
        "interval": None,
    }


def merge_dims(rows):
    """Hull of supported intervals. Current evidence replaces unverified rows."""
    merged = {}
    for name in sorted({r["dimension"] for r in rows}):
        group = [r for r in rows if r["dimension"] == name]
        current = [r for r in group if r["verified"]] or group
        lows, highs = [r["interval"][0] for r in current], [r["interval"][1] for r in current]
        merged[name] = {
            "interval": [min(lows), max(highs)],
            "verified": current[0]["verified"],
            "claim_ids": sorted({r["claim_id"] for r in current}),
            "basis": current[0]["basis"],
            "disputed": max(lows) > min(highs),
        }
    return merged


# ---------- claim scope ----------


def _pointer(context, path):
    value = context
    for part in path.strip("/").split("/"):
        if isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        elif isinstance(value, dict) and part in value:
            value = value[part]
        else:
            return None
    return value


def scope_state(scope, context, regions, month, year):
    """applies / excluded / unknown for one claim's declared scope."""
    states = []
    if scope["region_ids"]:
        states.append(
            "unknown" if not regions else "applies" if regions & set(scope["region_ids"]) else "excluded"
        )
    if scope["months"]:
        states.append("unknown" if not month else "applies" if month in scope["months"] else "excluded")
    if scope["year"]:
        states.append("unknown" if not year else "applies" if year == scope["year"] else "excluded")
    for rule in scope["conditions"]:
        actual, wanted = _pointer(context, rule["intent_path"]), rule["value"]
        if actual is None or actual == "unknown":
            states.append("unknown")
            continue
        try:
            passed = {
                "eq": lambda: actual == wanted or (isinstance(actual, list) and wanted in actual),
                "in": lambda: set(actual) & set(wanted) if isinstance(actual, list) else actual in wanted,
                "gte": lambda: actual >= wanted,
                "lte": lambda: actual <= wanted,
            }[rule["operator"]]()
            states.append("applies" if passed else "excluded")
        except TypeError:
            states.append("unknown")
    return "excluded" if "excluded" in states else "unknown" if "unknown" in states else "applies"


# ---------- fusion, scoring and selection ----------


def fuse(rankings, k=10):
    """Reciprocal rank fusion with shared ranks for equal raw scores."""
    scores = {}
    for ranking in rankings:
        rank, previous = 0, None
        for key, raw in sorted(ranking.items(), key=lambda row: (-row[1], row[0])):
            if raw != previous:
                rank, previous = rank + 1, raw
            scores[key] = scores.get(key, 0) + 1 / (k + rank)
    return scores


def weighted_fit(rows):
    """Weighted mean fit plus how much of the request had any evidence."""
    total = sum(r["weight"] for r in rows)
    if not total:
        return 0.5, 0.0
    known = sum(r["weight"] for r in rows if r["outcome"] != "unknown")
    return sum(r["weight"] * r["fit"] for r in rows) / total, known / total


def total_score(groups):
    return 100 * sum(weight * groups[name] for name, weight in SCORE_GROUPS.items())


def select(offers, limit, *, diversify=True, one_per_venue=True):
    """Greedy pick that trades up to ten points against repeated features."""
    remaining, chosen, venues = list(offers), [], set()
    while remaining and len(chosen) < limit:
        used = [set(o["features_key"]) for o in chosen]

        def value(offer):
            mine = set(offer["features_key"])
            overlap = max(
                (len(mine & other) / len(mine | other) for other in used if mine | other), default=0
            )
            return offer["score"] - (100 * DIVERSITY_PENALTY * overlap if diversify else 0)

        best = min(
            remaining, key=lambda o: (o.get("tier", 0), -value(o), -o["evidence_coverage"], o["offer_id"])
        )
        remaining.remove(best)
        if one_per_venue and best["venue_key"] in venues:
            continue
        venues.add(best["venue_key"])
        chosen.append(best)
    return chosen


def japan_time(value):
    from zoneinfo import ZoneInfo

    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(ZoneInfo("Asia/Tokyo"))
