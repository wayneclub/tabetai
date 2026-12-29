"""A light context nudge for any-cuisine recommendations.

When the user named no cuisine, the meal's hour, the season and (when the
host looked it up) the temperature say a little about what fits: ramen and
izakaya late at night, hot soup on a cold day, something light in a heat
wave. The nudge is capped at a few points on the 0-100 score (about a
0.07 rating step), so a clearly better place still wins, and it never
applies once the user asked for a cuisine, a dish or a keyword.
"""

# Label words, as platforms write them. Substring match on the genre labels.
LATE_NIGHT = (
    "ラーメン", "拉麵", "拉面", "ramen", "居酒屋", "izakaya", "焼鳥", "燒鳥", "yakitori",
    "焼肉", "燒肉", "yakiniku", "bar", "バー", "酒吧", "おでん", "關東煮", "牛丼", "牛丼飯",
    "diner", "宵夜", "深夜", "24時間", "24小時", "24 hours", "bbq", "barbecue", "燒烤", "烧烤",
    "ホルモン", "串焼", "串燒", "立ち飲み", "立飲", "포차", "술집",
)
FORMAL = (
    "懐石", "懷石", "kaiseki", "おまかせ", "omakase", "板前", "割烹", "フレンチ", "法式", "french",
    "fine dining", "tasting menu", "套餐", "コース", "鐵板燒", "鉄板焼", "teppanyaki",
)
BREAKFAST = ("朝食", "早餐", "breakfast", "brunch", "ベーカリー", "麵包", "面包", "bakery", "cafe", "カフェ", "咖啡")
TEA = ("喫茶", "kissaten", "カフェ", "cafe", "咖啡", "ケーキ", "蛋糕", "cake", "甘味", "甜點", "甜点", "dessert", "下午茶")
WARMING = (
    "鍋", "火鍋", "火锅", "nabe", "hot pot", "しゃぶ", "涮涮", "すき焼き", "壽喜", "おでん", "關東煮",
    "ラーメン", "拉麵", "拉面", "ramen", "うどん", "烏龍麵", "udon", "スープ", "湯", "汤", "soup",
    "味噌", "miso", "参鶏湯", "蔘雞湯", "samgyetang", "국밥", "찌개", "pho", "河粉",
)
COOLING = (
    "そば", "蕎麥", "荞麦", "soba", "寿司", "壽司", "sushi", "冷麺", "冷麵", "冷面", "naengmyeon",
    "サラダ", "沙拉", "salad", "かき氷", "刨冰", "冰品", "うなぎ", "鰻魚", "鳗鱼", "unagi",
    "つけ麺", "沾麵", "tsukemen", "poke", " ceviche",
)

CAP = 4.0


def _slot(args):
    """breakfast / lunch / tea / dinner / late from the asked time, else None."""
    clock = getattr(args, "time", None)
    if not clock:
        meal = getattr(args, "meal", None)
        return meal if meal in ("lunch", "dinner") else None
    minute = int(clock[:2]) * 60 + int(clock[3:5])
    if minute < 4 * 60 or minute >= 22 * 60:
        return "late"
    if minute < 10 * 60 + 30:
        return "breakfast"
    if minute < 14 * 60:
        return "lunch"
    if minute < 17 * 60:
        return "tea"
    return "dinner"


def context_bonus(labels, args):
    """Points to add to the score, from the hour, season and temperature.

    `labels` are the place's genre labels. Zero when the user named a
    cuisine, dish or keyword, or when neither date nor time is known.
    Temperature comes from --temp (the host's weather lookup); without it
    the month alone speaks, and no temperature is ever invented here.
    """
    if getattr(args, "genre", None) or getattr(args, "dish", None) or getattr(args, "keyword", None):
        return 0.0
    slot = _slot(args)
    date = getattr(args, "date", None)
    temp = getattr(args, "temp", None)
    if not slot and not date and temp is None:
        return 0.0
    text = " ".join(labels or ()).casefold()

    def hit(words):
        return any(w.casefold() in text for w in words)

    points = 0.0
    if slot == "late":
        if hit(LATE_NIGHT):
            points += 3.0
        if hit(FORMAL):
            points -= 3.0
    elif slot == "breakfast" and hit(BREAKFAST):
        points += 2.0
    elif slot == "tea" and hit(TEA):
        points += 2.0
    if temp is not None:
        if temp <= 10 and hit(WARMING):
            points += 2.5
        elif temp >= 28 and hit(COOLING):
            points += 2.5
    elif date:
        month = int(date[5:7])
        if month in (12, 1, 2) and hit(WARMING):
            points += 1.5
        elif month in (6, 7, 8) and hit(COOLING):
            points += 1.5
    return max(-CAP, min(CAP, points))
