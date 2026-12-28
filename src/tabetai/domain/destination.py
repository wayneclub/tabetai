"""The country a place name is in, for names that are clearly outside Japan.

Any Japanese station can be typed, so an unknown name says nothing and gives None. Names that a Japanese
place shares (仁川, 大田, 江南, 高雄, 中国) are left out: they need a question, not a guess."""
import re
import unicodedata

# Cities count wherever they stand in the text, so "East Village, New York" is found.
_CITIES = {
    "US": """new york|nyc|manhattan|brooklyn|los angeles|san francisco|san diego|san jose|las vegas|chicago|boston|seattle
        |houston|dallas|austin|miami|orlando|philadelphia|washington dc|washington d.c.|atlanta|denver|honolulu|waikiki
        |紐約|纽约|洛杉磯|洛杉矶|舊金山|旧金山|三藩市|拉斯維加斯|拉斯维加斯|芝加哥|波士頓|波士顿|西雅圖|西雅图|夏威夷|檀香山
        |ニューヨーク|ロサンゼルス|サンフランシスコ|ラスベガス|シカゴ|ボストン|シアトル|ホノルル|ワイキキ|ハワイ
        |뉴욕|로스앤젤레스|샌프란시스코|라스베이거스|시카고|보스턴|시애틀|하와이|호놀룰루""",
    "TW": """taipei|kaohsiung|taichung|tainan|hsinchu|taoyuan|keelung|台北|臺北|新北|新北市|高雄市|台中|臺中|台中市|臺中市
        |台南|臺南|台南市|臺南市|桃園|桃園市|基隆|基隆市|西門町|타이베이""",
    "KR": """seoul|busan|incheon|jeju|seongsu|hongdae|itaewon|myeongdong|首爾|首尔|釜山|濟州|济州|聖水|聖水洞|弘大|梨泰院|明洞
        |ソウル|プサン|チェジュ|서울|부산|인천|제주|명동|홍대|성수|성수동|이태원""",
    "HK": "hong kong|kowloon|香港|九龍塘|尖沙咀|홍콩",
    "CN": "shanghai|beijing|shenzhen|guangzhou|chengdu|上海|北京|深圳|廣州|广州|成都|상하이|베이징",
    "SG": "singapore|新加坡|シンガポール|싱가포르",
    "TH": "bangkok|phuket|chiang mai|曼谷|清邁|清迈|バンコク|プーケット|チェンマイ|방콕",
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


def destination(area):
    """A two-letter country for a name outside Japan, or None."""
    text = unicodedata.normalize("NFKC", area or "").casefold().strip()
    for part in reversed(re.split(r"\s*[,、/]\s*", text)):
        if part in _COUNTRY:
            return _COUNTRY[part]
    return next((country for country, pattern in _CITY.items() if pattern.search(text)), None)


_ZONES = {"JP": "Asia/Tokyo", "TW": "Asia/Taipei", "KR": "Asia/Seoul", "HK": "Asia/Hong_Kong", "CN": "Asia/Shanghai",
          "SG": "Asia/Singapore", "TH": "Asia/Bangkok", "GB": "Europe/London", "FR": "Europe/Paris",
          "IT": "Europe/Rome", "ES": "Europe/Madrid"}
# Countries with several zones are known by city only.
_CITY_ZONES = {zone: _city(_words(text)) for zone, text in {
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
    if country in _ZONES:
        return _ZONES[country]
    text = unicodedata.normalize("NFKC", area or "").casefold()
    return next((zone for zone, pattern in _CITY_ZONES.items() if pattern.search(text)), None)
