"""Localized text access rules."""
import re

from tabetai.localization.i18n import (
    I18N,
    _normalize_place,
    to_simplified,
)

# Generic simplified -> traditional script conversion (zh-TW only). Script
# conversion, not place-name correction: traditional forms that match the
# Japanese kanji / zh convention (线->線, 车->車, 铁->鐵).
_S2T = str.maketrans({
    "线": "線", "车": "車", "离": "離", "铁": "鐵", "桥": "橋", "乐": "樂",
    "难": "難", "涩": "澀", "滨": "濱", "锦": "錦", "叶": "葉", "广": "廣",
    "内": "內", "银": "銀", "东": "東", "门": "門", "绫": "綾", "学": "學",
    "艺": "藝", "纲": "綱", "横": "橫", "国": "國", "时": "時", "这": "這",
    "们": "們", "个": "個", "为": "為", "来": "來", "开": "開", "关": "關",
    "见": "見", "长": "長", "鹤": "鶴", "绿": "綠", "斋": "齋", "云": "雲",
    "风": "風", "气": "氣", "电": "電", "话": "話", "号": "號", "场": "場",
    "区": "區", "县": "縣", "岛": "島", "湾": "灣", "宫": "宮", "馆": "館",
    "厅": "廳", "楼": "樓", "层": "層", "间": "間", "点": "點", "钟": "鐘",
    "饭": "飯", "汤": "湯", "烧": "燒", "鸡": "雞", "鱼": "魚",
    "虾": "蝦", "贝": "貝", "猪": "豬", "鸭": "鴨", "盐": "鹽", "酱": "醬",
    "价": "價", "万": "萬", "圆": "圓", "总": "總", "无": "無", "现": "現",
    "实": "實", "应": "應", "该": "該", "还": "還", "进": "進", "远": "遠",
    "运": "運", "达": "達", "边": "邊", "过": "過",
})


def to_traditional(text):
    return text.translate(_S2T) if text else text


_WALK_RE = re.compile(
    r"(?P<body>.*?)(?:步行|徒步|徒歩|walk(?:ing)?)\s*(?:大?約|约|about|僅需?|只需)?\s*"
    r"(?:\d+\s*[-~～〜到至]\s*)?(?P<min>\d+)\s*(?P<unit>分鐘|分钟|分|秒|min(?:utes?)?)", re.I | re.S)
_DIST_RE = re.compile(r"(?:距离|距離|distance)[^。;；]*?(\d[\d,]*)\s*(?:米|メートル|m\b)", re.I)
_EXIT_RE = re.compile(r"[（(]([^（）()]{1,12}?口)[）)]")
_STATION_RE = re.compile(r"([^\s/／、,，・]+?)(?:(?<!電)車站|站|駅(?!前[駅站]|停車)|Station\b)")
_GATE_RE = re.compile(r"\s*的?(?!出口)([^\s，,、（）()]{1,8}?口)")
# Sentences, bullets and headings such as <使用電車的情況>. A heading that names a line or station stays.
_BUS_RE = re.compile(r"^(?:市|都營?|都営)?(?:巴士|公車|公交車?|バス)[\s「『]*(?:在|從|於)?\s*([^\s「」『』，,、。]{2,14}?)[」』]?(?:巴士站|公車站|停留所|站牌|站)?\s*"
                     r"(?:下車)?[後，,、\s]*(?:步行|徒步|徒歩)\s*約?\s*(\d+)\s*分")
_BREAK_RE = re.compile(r"(?:より|から)\s*\d+\s*(?:分|m\b)|[。！!？■◼●○◯◆◇★☆※＊\ufe0f]|(?:^|\s)・|[<＜【](?![^>＞】]*(?:站|駅|線))[^>＞】]{1,30}[>＞】]")


def _last_stop(body):
    """The part the walk belongs to: 從長崎站乘車10分鐘，從思案橋站 is a walk from 思案橋 only."""
    pieces = [p for p in _BREAK_RE.split(body) if _STATION_RE.search(p)]
    body = pieces[-1] if pieces else body
    starts = [m.end() for m in re.finditer("從", body)]
    return next((body[i:] for i in reversed(starts) if _STATION_RE.search(body[i:])), body)


def parse_access(text):
    """Parse access into {segments:[{route,stations,exit,walk_minutes}],
    distance_m}; None when nothing structured is found. Proper-noun stems
    are kept verbatim (only script conversion)."""
    if not text:
        return None
    if "\n" in str(text):  # one way in per line, so a line without a walk cannot join the next
        found = [p for p in map(parse_access, str(text).splitlines()) if p]
        return {"segments": [s for p in found for s in p["segments"]],
                "distance_m": next((p["distance_m"] for p in found if p["distance_m"]), None)} if found else None
    src = to_traditional(str(text)).strip()
    src = re.sub("[０-９Ａ-Ｚａ-ｚ]", lambda m: chr(ord(m[0]) - 0xFEE0), src)
    src = re.sub(r"(?<=[線口])\s*或\s*(?=[^，,。；;]{1,12}?[線口])", "/", src)  # 新宿線或京王新線「新宿」站
    # 步行約五、六分鐘: the longer of the two is the one to plan with.
    src = re.sub(r"((?:步行|徒步|徒歩)\s*約?\s*)(?:[一二三四五六七八九十]\s*[、,，~～]\s*)?([一二三四五六七八九]?十?[一二三四五六七八九十])(?=\s*分)",
                 lambda m: m[1] + str(_count(m[2])), src)
    distance = None
    m = _DIST_RE.search(src)
    if m:
        distance = int(m.group(1).replace(",", ""))
        src = _DIST_RE.sub("", src).strip(" 。;；")
    # drop bare distance parentheticals "(460米)" / "(30m)" that machine
    # translation leaves between segments; they garble the route text
    src = re.sub(r"[（(]\s*\d+\s*(?:米|メートル|m)\s*[）)]", "", src)
    segments = []
    for m in _WALK_RE.finditer(src):
        body = _last_stop(m.group("body")).strip(" ・•·;；,，、")
        body = re.sub(r"^(?:從|from|距離|在)\s*", "", body, flags=re.I)
        exit_ = None
        em = _EXIT_RE.search(body)
        if em:
            exit_ = em.group(1).strip()
            body = _EXIT_RE.sub("", body).strip()
        for ch in "[]【】「」『』“”\"<>＜＞〈〉｢｣":
            body = body.replace(ch, "")
        body = body.strip()
        stations = []
        for sm in _STATION_RE.finditer(body):
            name = sm.group(1).strip().lstrip("的の")
            lm = re.match(r"^(.*?(?:線|ライン|Line)(?:/[^/線]*線)*)\s*(.+)$", name)
            hint = None
            if lm:
                hint, name = lm.group(1), lm.group(2).lstrip("的の")
            stations.append((name, hint))
        if not stations:
            continue
        gate = _GATE_RE.match(body, sm.end())
        if not exit_ and gate and len(stations) == 1:
            exit_ = gate.group(1)
        first = _STATION_RE.search(body)
        route = body[:first.start()].strip(" /／、,，") if first else ""
        if re.search(r"\d+[-－]\d+", route):  # a street address, not a line
            route = ""
        # strip broken fragments machine translation leaves in the route
        # (e.g. "；（、" before a station, stray brackets/commas)
        route = re.sub(r"[（(][、,，]?", "", route)
        route = re.sub(r"[）)]", "", route).strip(" /／、,，;；・")
        # drop lone fragment tokens ("車" split off 車站) from the route
        route = "、".join(t for t in route.split("、")
                           if len(t.strip()) >= 2 or "線" in t or t.strip() in ("JR",))
        hints = [h for _, h in stations if h]
        if hints and hints[0] not in route:
            sep = "、" if "、" in route else ("/" if "/" in route or route.endswith("線") else "")
            route = route + sep + hints[0]
        # operator glued to the station name (JR新橋 / 東京地鐵東銀座)
        cleaned = []
        for name, _h in stations:
            if name in ("車", "站", "駅"):  # fragment split off 車站, not a station
                continue
            for op in ("東京Metro地鐵", "東京地鐵", "東京地下鐵", "都營地下鐵", "JR"):
                if name.startswith(op) and len(name) > len(op):
                    if not route:
                        route = op
                    name = name[len(op):]
                    break
            whole = name.count("（") == name.count("）") and name.count("(") == name.count(")")
            cleaned.append(name if whole else name.strip("（）()"))
        segments.append({"route": route or None,
                         "stations": list(dict.fromkeys(cleaned)),
                         "exit": exit_, "walk_minutes": 1 if m.group("unit") == "秒" else max(1, int(m.group("min")))})
    if not segments:
        return None
    return {"segments": segments, "distance_m": distance}


def _count(numeral):
    """7 for 七, 15 for 十五."""
    tens, ten, ones = numeral.rpartition("十")
    digits = "一二三四五六七八九"
    return (digits.index(tens) + 1 if tens else 1 if ten else 0) * 10 + (digits.index(ones) + 1 if ones else 0)


def _template(lang, key, **kw):
    tpl = I18N.get(lang, I18N["en"]).get(key) or I18N["en"][key]
    return tpl.format(**kw)


def render_access(text, lang):
    """Template rendering of structured access. Unparseable text falls back
    to cleaned original (linter flags it). PLACE_I18N is only the last
    safety net, applied after rendering."""
    if not text:
        return text
    if "\n" in str(text):
        return ("；" if lang in ("zh-TW", "zh-CN", "ja") else "; ").join(
            render_access(line, lang) for line in str(text).splitlines())
    whole = to_traditional(str(text)).strip()
    bus = _BUS_RE.match(whole)
    parsed = None if bus and len(_WALK_RE.findall(whole)) == 1 else parse_access(text)
    if not parsed:
        if bus:
            out = _normalize_place(_template(lang, "access_bus", stop=bus[1], n=bus[2]), lang)
            return _japanese_place(out) if lang == "ja" else to_simplified(out) if lang == "zh-CN" else out
        text = re.sub(r"^[\sー－―—–・-]+(?=\s)", "", str(text)).strip()  # an empty line's dash: ー 距離平尾411米
        out = to_traditional(text) if lang == "zh-TW" else text
        if lang == "ja":
            out = (out.replace("步行", "徒歩").replace("徒步", "徒歩")
                   .replace("分鐘", "分").replace("車站", "駅")
                   .replace("地鐵", "地下鉄").replace("距離", "距離"))
        out = _normalize_place(out, lang)
        if lang == "ja":
            return _japanese_place(out)
        return to_simplified(out) if lang == "zh-CN" else out
    parts = []
    for seg in parsed["segments"]:
        station = ("、" if lang in ("zh-TW", "zh-CN", "ja") else ", ").join(seg["stations"])
        route = seg["route"] or ""
        if lang == "zh-TW":
            route = to_traditional(route)
        if lang == "ja":
            route = route.replace("地鐵", "地下鉄").replace("線", "線")
        exit_part = ""
        if seg["exit"] and lang in ("en", "ko", "es"):
            seg["exit"] = re.sub("(?<=[0-9A-Za-z])[號番]出口$", "出口", seg["exit"])
        if seg["exit"]:
            if seg["exit"].endswith("出口"):
                exit_part = _template(lang, "access_exit", exit=seg["exit"][:-2])
            else:
                exit_part = _template(lang, "access_exit_name", exit=seg["exit"])
        key = "access_walk" if route else "access_walk_noroute"
        parts.append(_template(lang, key, route=route, station=station,
                               exit=exit_part, n=seg["walk_minutes"]).strip())
    sep = "；" if lang in ("zh-TW", "zh-CN", "ja") else "; "
    out = _normalize_place(sep.join(parts), lang)
    if lang == "ja":
        return _japanese_place(out)
    return to_simplified(out) if lang == "zh-CN" else out


# Tabelog's Chinese pages write Japanese places in Chinese characters. A Japanese reader takes those for misprints.
_JAPANESE_KANJI = str.maketrans(
    "澀鐵號國澤濱廣區櫻惠淺藏學會寶德條應橫關龜與島邊榮樂靜圓戶豐萬兩發團黑麥齋總縣灣莊圖黃驛壽營藝舊乘轉瀨繩臺藥當對鄉兒讀稻彌來內",
    "渋鉄号国沢浜広区桜恵浅蔵学会宝徳条応横関亀与島辺栄楽静円戸豊万両発団黒麦斎総県湾荘図黄駅寿営芸旧乗転瀬縄台薬当対郷児読稲弥来内")


def _japanese_place(text):
    return text.replace("禦堂筋", "御堂筋").replace("薄野", "すすきの").translate(_JAPANESE_KANJI)


def render_station(name, lang):
    """Station meta: strip the generic suffix machine translation attached
    (車站/站/駅), re-add it from the template; stem stays original kanji."""
    if not name:
        return name
    base = re.sub(r"\s*\d+\s*m\b", "", str(name)).strip()
    base = re.sub(r"(?:車站|站|駅|Station)$", "", base).strip()
    if not base or base == "-":
        return name
    if lang == "zh-TW":
        base = to_traditional(base)
    out = _normalize_place(_template(lang, "station_name", station=base), lang)
    if lang == "ja":
        return _japanese_place(out)
    return to_simplified(out) if lang == "zh-CN" else out


def place_label(row, lang):
    """Where a listed place is. Tabelog names a station, other providers a district."""
    area = (row.get("area_genre") or "").split("/")[0].strip()
    return render_station(area, lang) if (row.get("provider") or "tabelog") == "tabelog" else area
