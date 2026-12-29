"""The country a place name is in, for names that are clearly outside Japan.

Legacy hints may be empty. Dispatch uses resolve to validate the entire destination. Names that a Japanese
place shares (仁川, 大田, 江南, 高雄, 中国) are left out: they need a question, not a guess."""
import re
import unicodedata

from tabetai.domain.market_directory import MARKET_DIRECTORY

# Cities count wherever they stand in the text, so "East Village, New York" is found.
_CITIES = {
    "US": """new york|nyc|manhattan|brooklyn|los angeles|san francisco|san diego|san jose|las vegas|chicago|boston|seattle
        |houston|dallas|austin|miami|orlando|philadelphia|washington dc|washington d.c.|atlanta|denver|honolulu|waikiki
        |紐約|纽约|洛杉磯|洛杉矶|舊金山|旧金山|三藩市|拉斯維加斯|拉斯维加斯|芝加哥|波士頓|波士顿|西雅圖|西雅图|夏威夷|檀香山
        |ニューヨーク|ロサンゼルス|サンフランシスコ|ラスベガス|シカゴ|ボストン|シアトル|ホノルル|ワイキキ|ハワイ
        |뉴욕|로스앤젤레스|샌프란시스코|라스베이거스|시카고|보스턴|시애틀|하와이|호놀룰루""",
    "TW": """taipei|kaohsiung|taichung|tainan|hsinchu|taoyuan|keelung|台北|臺北|新北|新北市|高雄市|台中|臺中|台中市|臺中市
        |台南|臺南|台南市|臺南市|桃園|桃園市|基隆|基隆市|西門町|新竹|嘉義|花蓮|宜蘭|墾丁|九份|타이베이""",
    "KR": """seoul|busan|incheon|jeju|seongsu|hongdae|itaewon|myeongdong|首爾|首尔|釜山|濟州|济州|聖水|聖水洞|弘大|梨泰院|明洞
        |ソウル|プサン|チェジュ|서울|부산|인천|제주|명동|홍대|성수|성수동|이태원""",
    "HK": """hong kong|kowloon|hongkong|香港|九龍|九龙|九龍塘|尖沙咀|尖沙嘴|銅鑼灣|铜锣湾|中環|中环|旺角|灣仔|湾仔
        |上環|上环|金鐘|金钟|causeway bay|mong kok|mongkok|wan chai|wanchai|sheung wan|admiralty|north point
        |quarry bay|sha tin|tsuen wan|tsuenwan|tuen mun|yuen long|kwun tong|hung hom|yau ma tei|sham shui po
        |sai kung|kennedy town|sai ying pun|tin hau|happy valley|홍콩""",
    "CN": "shanghai|beijing|shenzhen|guangzhou|chengdu|上海|北京|深圳|廣州|广州|成都|상하이|베이징",
    "SG": "singapore|新加坡|シンガポール|싱가포르",
    "TH": """bangkok|phuket|chiang mai|chiangmai|chiang rai|pattaya|hua hin|krabi|koh samui|hat yai|ayutthaya
        |sukhumvit|thonglor|thong lor|silom|ekkamai|asok|asoke|曼谷|清邁|清迈|清萊|芭達雅|芭堤雅|華欣|甲米|蘇梅
        |バンコク|プーケット|チェンマイ|방콕""",
    "DE": "berlin|munich|frankfurt|hamburg|柏林|慕尼黑|法蘭克福|汉堡市|漢堡市",
    "MX": "mexico city|cancun|墨西哥城|坎昆",
    "AE": "dubai|abu dhabi|杜拜|迪拜|阿布達比",
    "IE": "dublin|都柏林",
    "NL": "amsterdam|rotterdam|阿姆斯特丹|鹿特丹",
    "GB": "london|edinburgh|倫敦|伦敦|ロンドン|런던",
    "FR": "paris|巴黎|パリ|파리",
    "IT": "rome|milan|venice|florence|羅馬|罗马|米蘭|米兰|威尼斯|ローマ|ミラノ|ベネチア|로마|밀라노",
    "ES": "madrid|barcelona|巴塞隆納|巴塞罗那|バルセロナ|マドリード|바르셀로나",
    "AU": "sydney|melbourne|雪梨|悉尼|墨爾本|墨尔本|シドニー|メルボルン|시드니",
    "CA": "toronto|vancouver|montreal|多倫多|多伦多|溫哥華|温哥华|トロント|バンクーバー|밴쿠버",
}
# Countries count only as a whole part: "Little Korea" and "China Town Yokohama" are in Japan.
_COUNTRIES = {
    "US": "usa|u.s.a.|united states|united states of america|america|美國|美国|アメリカ|미국|la|l.a.|sf",
    "TW": "taiwan|台灣|臺灣|台湾|대만", "KR": "korea|south korea|韓國|韩国|韓国|한국", "CN": "china|중국",
    "SG": "", "HK": "", "TH": "thailand|泰國|泰国|タイ|태국", "GB": "uk|united kingdom|england|英國|英国|イギリス|영국",
    "FR": "france|法國|法国|フランス|프랑스", "IT": "italy|義大利|意大利|イタリア|이탈리아",
    "ES": "spain|西班牙|スペイン|스페인", "AU": "australia|澳洲|澳大利亞|澳大利亚|オーストラリア|호주",
    "DE": "德國|德国|ドイツ|독일", "MX": "墨西哥", "AE": "阿聯|阿拉伯聯合大公國",
    "IE": "愛爾蘭|爱尔兰", "NL": "荷蘭|荷兰",
    "CA": "canada|加拿大|カナダ|캐나다",
}


def _words(text):
    return [w.strip() for w in text.split("|") if w.strip()]


def _city(words):
    latin = "|".join(re.escape(w) for w in words if w.isascii())
    # A name without spaces may run on (紐約東村), but only from the start of a word: 西パリ is not Paris.
    others = "|".join(re.escape(w) for w in words if not w.isascii())
    return re.compile("|".join(filter(None, (rf"(?<![a-z])(?:{latin})(?![a-z])" if latin else "",
                                             rf"(?<![\w・])(?:{others})" if others else ""))))


_CITY = {country: _city(_words(text)) for country, text in _CITIES.items()}
_COUNTRY = {name: country for country, text in _COUNTRIES.items() for name in _words(text)}


# A bare Georgia can also be a US state. Use --market GE there.
_COUNTRY.update({name.casefold(): code for code, (name, _) in MARKET_DIRECTORY.items() if code != "GE"})


def destination(area):
    """A two-letter country for a name outside Japan, or None."""
    if local := _locality(area):
        return local[0]
    text = unicodedata.normalize("NFKC", area or "").casefold().strip()
    for part in reversed(re.split(r"\s*[,、/]\s*", text)):
        if part in _COUNTRY:
            return _COUNTRY[part]
    return next((country for country, pattern in _CITY.items() if pattern.search(text)), None)


_ZONES = {"JP": "Asia/Tokyo", "TW": "Asia/Taipei", "KR": "Asia/Seoul", "HK": "Asia/Hong_Kong", "CN": "Asia/Shanghai",
          "SG": "Asia/Singapore", "TH": "Asia/Bangkok", "GB": "Europe/London", "FR": "Europe/Paris",
          "DE": "Europe/Berlin", "AE": "Asia/Dubai", "IE": "Europe/Dublin", "NL": "Europe/Amsterdam",
          "IT": "Europe/Rome", "ES": "Europe/Madrid"}
# Countries with several zones are known by city only.
_CITY_ZONES = {zone: _city(_words(text)) for zone, text in {
    "America/Mexico_City": "mexico city|墨西哥城",
    "America/Cancun": "cancun|坎昆",
    "America/New_York": "new york|nyc|manhattan|brooklyn|boston|miami|orlando|philadelphia|washington dc|atlanta|紐約|纽约|波士頓|波士顿|ニューヨーク|ボストン|뉴욕|보스턴",
    "America/Chicago": "chicago|houston|dallas|austin|芝加哥|シカゴ|시카고",
    "America/Denver": "denver",
    "America/Los_Angeles": "los angeles|la|san francisco|sf|san diego|san jose|las vegas|seattle|洛杉磯|洛杉矶|舊金山|旧金山|三藩市|拉斯維加斯|拉斯维加斯|西雅圖|西雅图|ロサンゼルス|サンフランシスコ|ラスベガス|シアトル|로스앤젤레스|샌프란시스코|라스베이거스|시애틀",
    "Pacific/Honolulu": "honolulu|waikiki|夏威夷|檀香山|ホノルル|ワイキキ|ハワイ|하와이|호놀룰루",
    "Australia/Sydney": "sydney|melbourne|雪梨|悉尼|墨爾本|墨尔本|シドニー|メルボルン|시드니",
    "America/Toronto": "toronto|montreal|多倫多|多伦多|トロント",
    "America/Vancouver": "vancouver|溫哥華|温哥华|バンクーバー|밴쿠버",
}.items()}


def time_zone(area, country):
    """The IANA time zone of a place, or None when its name does not settle it."""
    if local := _locality(area):
        return local[3] if country == local[0] else None
    if country in _ZONES:
        return _ZONES[country]
    text = unicodedata.normalize("NFKC", area or "").casefold()
    return next((zone for zone, pattern in _CITY_ZONES.items() if pattern.search(text) and destination(area) == country), None)


# Explicit subdivisions override a namesake city, never an incompatible country.
_LOCALITIES = {
    "chiayi": ("TW", None, "Chiayi", "Asia/Taipei"),
    "austin": ("US", "TX", "Austin", "America/Chicago"),
    "philadelphia": ("US", "PA", "Philadelphia", "America/New_York"),
    "atlanta": ("US", "GA", "Atlanta", "America/New_York"),
    "new orleans": ("US", "LA", "New Orleans", "America/Chicago"),
    "suwon": ("KR", None, "Suwon", "Asia/Seoul"),
    "changhua": ("TW", None, "Changhua", "Asia/Taipei"),
    "jiufen": ("TW", None, "Jiufen", "Asia/Taipei"),
    "nashville": ("US", "TN", "Nashville", "America/Chicago"),
    "buffalo": ("US", "NY", "Buffalo", "America/New_York"),
    "chuncheon": ("KR", None, "Chuncheon", "Asia/Seoul"),
    "jeonju": ("KR", None, "Jeonju", "Asia/Seoul"),
    "uijeongbu": ("KR", None, "Uijeongbu", "Asia/Seoul"),
    "paris, texas": ("US", "TX", "Paris", "America/Chicago"),
    "london, ontario": ("CA", "ON", "London", "America/Toronto"),
    "portland, oregon": ("US", "OR", "Portland", "America/Los_Angeles"),
    "portland, maine": ("US", "ME", "Portland", "America/New_York"),
    "perth": ("AU", "WA", "Perth", "Australia/Perth"),
    "brisbane": ("AU", "QLD", "Brisbane", "Australia/Brisbane"),
    "melbourne": ("AU", "VIC", "Melbourne", "Australia/Melbourne"),
    "sydney": ("AU", "NSW", "Sydney", "Australia/Sydney"),
    "new york": ("US", "NY", "New York", "America/New_York"),
    "los angeles": ("US", "CA", "Los Angeles", "America/Los_Angeles"),
    "lyon": ("FR", None, "Lyon", "Europe/Paris"),
    "jurong": ("SG", None, "Singapore", "Asia/Singapore"),
    "new taipei": ("TW", None, "New Taipei", "Asia/Taipei"),
    "manchester, england": ("GB", "ENG", "Manchester", "Europe/London"),
}
_QUALIFIED = {(key.split(", ")[0], value[1].lower()): value
              for key, value in _LOCALITIES.items() if ", " in key}
_CURRENCY = {code: currency for code, (_, currency) in MARKET_DIRECTORY.items()}
# Do not interpret US state abbreviations or ordinary words as new country hints.
_AREA_CODES = frozenset("JP US GB FR ES IT SG AU TW CN KR HK TH".split())
_AMBIGUOUS = {"portland", "springfield", "manchester"}
_LOCAL_ALIASES = {
    "chiayi": "嘉義", "austin": "奧斯汀", "philadelphia": "費城", "atlanta": "亞特蘭大",
    "new orleans": "紐奧良", "suwon": "수원",
    "changhua": "彰化", "jiufen": "九份", "nashville": "納許維爾", "buffalo": "水牛城",
    "chuncheon": "春川|춘천", "jeonju": "전주", "uijeongbu": "議政府|의정부",
    "melbourne": "墨爾本|墨尔本|メルボルン|멜버른",
    "sydney": "雪梨|悉尼|シドニー|시드니",
    "new york": "nyc|manhattan|brooklyn|紐約|纽约|ニューヨーク|뉴욕",
    "los angeles": "la|l.a.|洛杉磯|洛杉矶|ロサンゼルス|로스앤젤레스",
    "perth": "伯斯|珀斯", "brisbane": "布里斯本|布里斯班",
    "lyon": "里昂", "new taipei": "新北|新北市|new taipei city",
}
for _name, _aliases in _LOCAL_ALIASES.items():
    for _alias in _words(_aliases):
        _LOCALITIES[_alias] = _LOCALITIES[_name]
_CITY_LABELS = {
    "Taipei": "台北|臺北|타이베이", "Seoul": "首爾|首尔|ソウル|서울",
    "London": "倫敦|伦敦|ロンドン|런던", "Paris": "巴黎|パリ|파리",
    "Bangkok": "曼谷|バンコク|방콕", "Hong Kong": "香港|홍콩|kowloon|尖沙咀",
    "Singapore": "新加坡|シンガポール|싱가포르",
}
_CITY_NAME = {alias: city for city, aliases in _CITY_LABELS.items() for alias in _words(aliases)}
_SHARED_NAMES = {"仁川", "高雄", "江南", "大田", "中国"}


def _parts(area):
    text = " ".join(unicodedata.normalize("NFKC", area or "").casefold().split())
    return re.split(r"\s*[,、/]\s*", text)


def _locality(area):
    parts = _parts(area)
    if len(parts) >= 2:
        key = ", ".join(parts[:2])
        if key in _LOCALITIES:
            return _LOCALITIES[key]
        if (parts[0], parts[1]) in _QUALIFIED:
            return _QUALIFIED[parts[0], parts[1]]
    return next((_LOCALITIES[p] for p in parts if p in _LOCALITIES), None)


def _clarify(reason, message):
    error = ValueError(message)
    error.payload = {"error": message, "reason": reason,
                     "next_step": "Confirm the country, city and state or province before searching."}
    raise error


def resolve(area, given=None, *, japan_path=None, japanese=False):
    """Build a JSON-safe run context. The country hint alone never authorizes a call."""
    parts = _parts(area)
    local = _locality(area)
    detected = {country for country, pattern in _CITY.items() if pattern.search(", ".join(parts))}
    if len({_LOCALITIES[p][0:3] for p in parts if p in _LOCALITIES}) > 1:
        _clarify("destination_conflict", "More than one city was given")
    if local:
        if local[2] in ("Paris", "London"):
            detected.discard("FR" if local[2] == "Paris" else "GB")
        detected.add(local[0])
        if len(parts) > 1 and local[1] and parts[1] in {"tx", "ny", "ca", "or", "me", "on", "nsw", "qld", "vic", "wa"}:
            if parts[1].upper() != local[1] and not (parts[1] == "ca" and local[0] == "CA"):
                _clarify("destination_conflict", "The city and subdivision do not agree")
    for part in parts:
        if part.upper() in _AREA_CODES:
            detected.add(part.upper())
        if part in _COUNTRY:
            detected.add(_COUNTRY[part])
        if part in ("japan", "日本", "일본"):
            detected.add("JP")
    if japanese or japan_path:
        detected.add("JP")
    if given and given not in _CURRENCY:
        _clarify("unsupported_market", "Unsupported destination market")
    if given:
        detected.add(given)
    if len(detected) > 1:
        _clarify("destination_conflict", "The destination and country do not agree")
    if (parts[0] in ("portland", "springfield") or parts[0] == "manchester" and "GB" not in detected) and not local:
        _clarify("ambiguous_area", "A state or province is needed for this city")
    if not detected and area:
        _clarify("ambiguous_area" if parts[0] in _AMBIGUOUS | _SHARED_NAMES else "unknown_area",
                 "The area does not identify a unique market")
    market = next(iter(detected), "JP")
    zone = time_zone(area, market)
    city = local[2] if local else None
    if parts[0] == "manchester" and market == "GB":
        city = "Manchester"
    if not city and market == "JP" and japan_path:
        city = {"tokyo": "Tokyo", "osaka": "Osaka", "kyoto": "Kyoto"}.get(japan_path.split("/")[0])
    if not city and market in _CITY and (match := _CITY[market].search(", ".join(parts))):
        city = _CITY_NAME.get(match.group(), match.group().title())
    return {"market": market, "subdivision": local[1] if local else None, "city": city,
            "area": area, "timezone": zone, "currency": _CURRENCY[market]}


def visit_instant(day, clock, zone, offset=None):
    """Round-trip both folds to reject skipped times and require a choice for repeated times."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(zone)
    wall = datetime.fromisoformat(f"{day}T{clock}")
    choices = {}
    for fold in (0, 1):
        local = wall.replace(tzinfo=tz, fold=fold)
        utc = local.astimezone(timezone.utc)
        if utc.astimezone(tz).replace(tzinfo=None) == wall:
            choices[local.isoformat()[-6:]] = utc
    if not choices:
        raise ValueError(f"{clock} does not exist in {zone} on {day}")
    if offset is None and len(choices) > 1:
        raise ValueError("Ambiguous local time. Specify --utc-offset=" + " or --utc-offset=".join(choices))
    if offset is not None and offset not in choices:
        raise ValueError(f"Invalid offset for {zone} on {day} at {clock}")
    return choices[offset] if offset else next(iter(choices.values()))
