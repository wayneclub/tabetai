"""The country a place name is in, for names that are clearly outside Japan.

Legacy hints may be empty. Dispatch uses resolve to validate the entire destination. Names that a Japanese
place shares (仁川, 大田, 江南, 高雄, 中国) are left out: they need a question, not a guess."""
import re
import unicodedata

from tabetai.domain.known_places import PLACES, STATE_ZONES, ZONES
from tabetai.domain.market_directory import MARKET_DIRECTORY
from tabetai.domain.market_places import aliases

# Cities count wherever they stand in the text, so "East Village, New York" is found.
# An alias can identify a place inside a market without identifying the country.
# Never infer a country from shared names, a short abbreviation or a generic district.
_SHARED_NAMES = {"仁川", "高雄", "江南", "大田", "中国"}
_CITY_KEYS = {
    "US": "nyc la",
    "TW": "taipei new_taipei taichung tainan kaohsiung hsinchu taoyuan keelung chiayi yilan hualien",
    "KR": "seoul busan incheon jeju seongsu hongdae itaewon myeongdong",
    "HK": ("hong_kong kowloon causeway_bay mong_kok wan_chai sheung_wan admiralty north_point quarry_bay"
           " sha_tin tsuen_wan tuen_mun yuen_long kwun_tong hung_hom yau_ma_tei sham_shui_po sai_kung"
           " kennedy_town sai_ying_pun tin_hau happy_valley"),
    "TH": "bangkok phuket chiang_mai chiang_rai pattaya hua_hin krabi samui hat_yai ayutthaya sukhumvit thonglor silom ekkamai asok",
    "SG": "singapore",
    "GB": "london",
    "FR": "paris",
    "AU": "sydney",
}
_ROUTING = {market: aliases(market, keys.split()) for market, keys in _CITY_KEYS.items()}
# Extra country hints without a shared platform place.
_CITIES = {
    "US": ("manhattan|brooklyn|san francisco|san diego|san jose|las vegas|chicago|boston|seattle|houston"
           "|dallas|austin|miami|orlando|philadelphia|washington dc|washington d.c.|atlanta|denver"
           "|honolulu|waikiki|舊金山|旧金山|三藩市|拉斯維加斯|拉斯维加斯|芝加哥|波士頓|波士顿|西雅圖|西雅图|夏威夷|檀香山|サンフランシスコ|ラスベガス|シカゴ|ボストン"
           "|シアトル|ホノルル|ワイキキ|ハワイ|샌프란시스코|라스베이거스|시카고|보스턴|시애틀|하와이|호놀룰루"),
    "TW": "西門町|墾丁|九份",
    "KR": "チェジュ",
    "HK": "九龍塘|尖沙咀|尖沙嘴|中環|中环|tsuenwan",
    "CN": "shanghai|beijing|shenzhen|guangzhou|chengdu|上海|北京|深圳|廣州|广州|成都|상하이|베이징",
    "DE": "berlin|munich|frankfurt|hamburg|柏林|慕尼黑|法蘭克福|汉堡市|漢堡市",
    "MX": "mexico city|cancun|墨西哥城|坎昆",
    "AE": "dubai|abu dhabi|杜拜|迪拜|阿布達比",
    "IE": "dublin|都柏林",
    "NL": "amsterdam|rotterdam|阿姆斯特丹|鹿特丹",
    "GB": "edinburgh",
    "GE": "tbilisi|batumi|第比利斯|巴統|トビリシ|트빌리시",
    "IT": "rome|milan|venice|florence|羅馬|罗马|米蘭|米兰|威尼斯|ローマ|ミラノ|ベネチア|로마|밀라노",
    "ES": "madrid|barcelona|巴塞隆納|巴塞罗那|バルセロナ|マドリード|바르셀로나",
    "AU": "melbourne|墨爾本|墨尔本|メルボルン",
    "CA": "toronto|vancouver|montreal|多倫多|多伦多|溫哥華|温哥华|トロント|バンクーバー|밴쿠버",
}
for _market, _aliases in _ROUTING.items():
    _safe = [word for word in _aliases if word not in _SHARED_NAMES and word not in ("大城", "普吉")]
    _CITIES[_market] = "|".join([*_safe, _CITIES.get(_market, "")])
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
    if _in_a_state(area):
        return "US"
    text = unicodedata.normalize("NFKC", area or "").casefold().strip()
    for part in reversed(re.split(r"\s*[,、/]\s*", text)):
        if part in _COUNTRY:
            return _COUNTRY[part]
    if known := _known(area):
        return known[0]
    return next((country for country, pattern in _CITY.items() if pattern.search(text)), None)


_ZONES = {"JP": "Asia/Tokyo", "TW": "Asia/Taipei", "KR": "Asia/Seoul", "HK": "Asia/Hong_Kong", "CN": "Asia/Shanghai",
          "SG": "Asia/Singapore", "TH": "Asia/Bangkok", "GB": "Europe/London", "FR": "Europe/Paris",
          "DE": "Europe/Berlin", "AE": "Asia/Dubai", "IE": "Europe/Dublin", "NL": "Europe/Amsterdam",
          "IT": "Europe/Rome", "ES": "Europe/Madrid", "GE": "Asia/Tbilisi", "CR": "America/Costa_Rica"}
# Countries with several zones are known by city only.
_CITY_ZONES = {zone: _city(_words(text)) for zone, text in {
    "America/Mexico_City": "mexico city|墨西哥城",
    "America/Cancun": "cancun|坎昆",
    "America/New_York": ("new york|nyc|manhattan|brooklyn|boston|miami|orlando|philadelphia|washington dc"
           "|atlanta|紐約|纽约|波士頓|波士顿|ニューヨーク|ボストン|뉴욕|보스턴"),
    "America/Chicago": "chicago|houston|dallas|austin|芝加哥|シカゴ|시카고",
    "America/Denver": "denver",
    "America/Los_Angeles": ("los angeles|la|san francisco|sf|san diego|san jose|las vegas|seattle|洛杉磯|洛杉矶"
           "|舊金山|旧金山|三藩市|拉斯維加斯|拉斯维加斯|西雅圖|西雅图|ロサンゼルス|サンフランシスコ|ラスベガス|シアトル|로스앤젤레스|샌프란시스코|라스베이거스|시애틀"),
    "Pacific/Honolulu": "honolulu|waikiki|夏威夷|檀香山|ホノルル|ワイキキ|ハワイ|하와이|호놀룰루",
    "Australia/Sydney": "sydney|melbourne|雪梨|悉尼|墨爾本|墨尔本|シドニー|メルボルン|시드니",
    "America/Toronto": "toronto|montreal|多倫多|多伦多|トロント",
    "America/Vancouver": "vancouver|溫哥華|温哥华|バンクーバー|밴쿠버",
}.items()}


def time_zone(area, country):
    """The IANA time zone of a place, or None when its name does not settle it."""
    if local := _locality(area):
        return local[3] if country == local[0] else None
    if country == "US" and _in_a_state(area):
        return (known[1] if (known := _known(area)) and known[0] == "US" else None) or STATE_ZONES[_state(area)]
    if zone := _ZONES.get(country) or ZONES.get(country):
        return zone
    if (known := _known(area)) and known[0] == country:
        return known[1]
    text = unicodedata.normalize("NFKC", area or "").casefold()
    return next((zone for zone, pattern in _CITY_ZONES.items() if pattern.search(text) and destination(area) == country),
                STATE_ZONES.get(_parts(area)[-1]) if country == "US" else None)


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
    "macau": ("MO", None, "Macau", "Asia/Macau"),
    "kuala lumpur": ("MY", None, "Kuala Lumpur", "Asia/Kuala_Lumpur"),
    "penang": ("MY", None, "Penang", "Asia/Kuala_Lumpur"),
    "hanoi": ("VN", None, "Hanoi", "Asia/Ho_Chi_Minh"),
    "ho chi minh city": ("VN", None, "Ho Chi Minh City", "Asia/Ho_Chi_Minh"),
    "da nang": ("VN", None, "Da Nang", "Asia/Ho_Chi_Minh"),
    "jakarta": ("ID", None, "Jakarta", "Asia/Jakarta"),
    "bali": ("ID", None, "Bali", "Asia/Makassar"),
    "manila": ("PH", None, "Manila", "Asia/Manila"),
    "cebu": ("PH", None, "Cebu", "Asia/Manila"),
    "daegu": ("KR", None, "Daegu", "Asia/Seoul"),
    "florence": ("IT", None, "Florence", "Europe/Rome"),
    "madrid": ("ES", None, "Madrid", "Europe/Madrid"),
    "lisbon": ("PT", None, "Lisbon", "Europe/Lisbon"),
    "vienna": ("AT", None, "Vienna", "Europe/Vienna"),
    "prague": ("CZ", None, "Prague", "Europe/Prague"),
    "budapest": ("HU", None, "Budapest", "Europe/Budapest"),
    "zurich": ("CH", None, "Zurich", "Europe/Zurich"),
    "copenhagen": ("DK", None, "Copenhagen", "Europe/Copenhagen"),
    "istanbul": ("TR", None, "Istanbul", "Europe/Istanbul"),
    "auckland": ("NZ", None, "Auckland", "Pacific/Auckland"),
    "manchester, england": ("GB", "ENG", "Manchester", "Europe/London"),
}
_QUALIFIED = {(key.split(", ")[0], value[1].lower()): value
              for key, value in _LOCALITIES.items() if ", " in key}
# A city hint of one country that is also a city of another. The country the guest names decides.
_NAMESAKES = {("US", "CR"): "san jose"}
_CURRENCY = {code: currency for code, (_, currency) in MARKET_DIRECTORY.items()}
# Do not interpret US state abbreviations or ordinary words as new country hints.
_AREA_CODES = frozenset("JP US GB FR ES IT SG AU TW CN KR HK TH".split())
_US_STATES = frozenset("al ak az ar ca co ct de fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm ny nc nd oh ok or"
                       " pa ri sc sd tn tx ut vt va wa wv wi wy".split())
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
    "macau": "澳門|澳门|マカオ|마카오",
    "kuala lumpur": "吉隆坡|クアラルンプール|쿠알라룸푸르",
    "penang": "檳城|槟城|ペナン|페낭",
    "hanoi": "河內|ハノイ|하노이",
    "ho chi minh city": "saigon|胡志明市|胡志明|西貢|西贡|ホーチミン|호치민",
    "da nang": "danang|峴港|岘港|ダナン|다낭",
    "jakarta": "雅加達|雅加达|ジャカルタ|자카르타",
    "bali": "峇里島|峇里|巴厘岛|バリ島|발리",
    "manila": "馬尼拉|马尼拉|マニラ|마닐라",
    "cebu": "宿霧|宿务|セブ島|세부",
    "daegu": "大邱|テグ|대구",
    "florence": "佛羅倫斯|佛罗伦萨|フィレンツェ|피렌체",
    "madrid": "馬德里|马德里|マドリード|마드리드",
    "lisbon": "里斯本|リスボン|리스본",
    "vienna": "維也納|维也纳|ウィーン|빈",
    "prague": "布拉格|プラハ|프라하",
    "budapest": "布達佩斯|布达佩斯|ブダペスト|부다페스트",
    "zurich": "zürich|蘇黎世|苏黎世|チューリッヒ|취리히",
    "copenhagen": "哥本哈根|コペンハーゲン|코펜하겐",
    "istanbul": "伊斯坦堡|伊斯坦布尔|イスタンブール|이스탄불",
    "auckland": "奧克蘭|オークランド|오클랜드",
    "lyon": "里昂", "new taipei": "新北|新北市|new taipei city",
}
for _name, _aliases in _LOCAL_ALIASES.items():
    for _alias in _words(_aliases):
        _LOCALITIES[_alias] = _LOCALITIES[_name]
_CITY_NAME = {name: key.replace("_", " ").title() for market, names in _ROUTING.items()
              for name, key in names.items() if key in {"taipei", "seoul", "london", "paris", "bangkok",
                                                       "hong_kong", "singapore"}}
_CITY_NAME.update({"kowloon": "Hong Kong", "尖沙咀": "Hong Kong"})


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
    place = next((_LOCALITIES[p] for p in parts if p in _LOCALITIES), None)
    if place and place[0] != "US" and (state := _state(area)) and state.upper() not in place[:2]:
        return None  # Melbourne, FL
    return place


_STOP = re.compile(r"(?:車站|车站|駅|站|역| station)$")


def _known(area):
    """(country, its zone or None) of a district that settles them as a whole part of the name, or None.

    "Athens, GA" is not the Greek one."""
    parts = _parts(area)
    found = {PLACES.get(part) or PLACES.get(_STOP.sub("", part)) for part in (*parts, ", ".join(parts[:2]))} - {None}
    if len({country for country, _ in found}) != 1:
        return None
    place = min(found, key=lambda known: known[1] is None)
    return None if place[0] not in ("US", "CA") and _US_STATES & set(parts[1:]) - {place[0].lower()} else place


_STATE_NAMES = dict(pair.split("=") for pair in (
    "alabama=al alaska=ak arizona=az arkansas=ar california=ca colorado=co connecticut=ct delaware=de florida=fl hawaii=hi illinois=il "
    "iowa=ia louisiana=la maine=me maryland=md massachusetts=ma michigan=mi minnesota=mn mississippi=ms missouri=mo montana=mt "
    "nevada=nv ohio=oh oklahoma=ok oregon=or pennsylvania=pa texas=tx utah=ut vermont=vt virginia=va washington=wa wisconsin=wi "
    "wyoming=wy").split())
_GEORGIA_US = frozenset(("athens", "atlanta", "savannah", "augusta", "macon", "columbus"))


def _state(area):
    """The postal code of the US state that ends a name, or None."""
    city, *rest = _parts(area) or [""]
    if not rest:
        return None
    if rest[-1] == "georgia":
        return "ga" if city in _GEORGIA_US else None
    code = _STATE_NAMES.get(rest[-1], rest[-1])
    return code if code in STATE_ZONES else None


def _in_a_state(area):
    """A US state after the city decides: "Naples, FL" is not in Italy. "Berlin, DE" and "Perth, WA" are not in the US."""
    code = _state(area)
    if not code:
        return False
    city, last = _parts(area)[0], _parts(area)[-1]
    abroad = {country for country, pattern in _CITY.items() if pattern.search(city)} | {(PLACES.get(city) or ("",))[0]}
    return last.upper() not in abroad and not (last == "wa" and "AU" in abroad)


def _clarify(reason, message):
    error = ValueError(message)
    error.payload = {"error": message, "reason": reason,
                     "next_step": ("Run it again with --market and the country's two letters if you know the country. Ask only when unsure."
                                   if reason == "unknown_area" else
                                   "Confirm the country, city and state or province before searching.")}
    raise error


def resolve(area, given=None, *, japan_path=None, japanese=False):
    """Build a JSON-safe run context. The country hint alone never authorizes a call."""
    parts = _parts(area)
    local = _locality(area)
    known = _known(area)
    rest = ", ".join(part for part in parts if not (known and part in PLACES))  # Venice Beach is not in Italy
    detected = {country for country, pattern in _CITY.items() if pattern.search(rest)}
    # The country the guest names decides between two places of one name.
    if not local and _in_a_state(area):
        detected = {"US"}
    elif known and (given or known[0]) == known[0] and not any(_COUNTRY.get(part, known[0]) != known[0] for part in parts):
        detected.add(known[0])
    if len({_LOCALITIES[p][0:3] for p in parts if p in _LOCALITIES}) > 1:
        _clarify("destination_conflict", "More than one city was given")
    if local:
        if local[2] in ("Paris", "London"):
            detected.discard("FR" if local[2] == "Paris" else "GB")
        detected.add(local[0])
        if len(parts) > 1 and not local[1] and parts[1].upper() != local[0] and parts[1] in _US_STATES:
            _clarify("destination_conflict", "The city and subdivision do not agree")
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
    for (hinted, named), city in _NAMESAKES.items():
        if city in parts and (given == named or any(_COUNTRY.get(part) == named for part in parts)):
            detected.discard(hinted)
    if japanese or japan_path:
        detected.add("JP")
    if given and given not in _CURRENCY:
        _clarify("unsupported_market", "Unsupported destination market")
    if given:
        detected.add(given)
    if len(detected) > 1:
        _clarify("destination_conflict", "The destination and country do not agree")
    if (parts[0] in ("portland", "springfield") or parts[0] == "manchester" and "GB" not in detected) and not local and not _state(area):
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
