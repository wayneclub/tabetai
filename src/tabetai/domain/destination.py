"""The country a place name is in, for names that are clearly outside Japan.

Legacy hints may be empty. Dispatch uses resolve to validate the entire destination. Names that a Japanese
place shares (大田, 江南, 中国, 青島) are left out: they need a question, not a guess. 台東 alone is the city in
Taiwan, because the ward in Tokyo is written 台東区. 高雄 and 仁川 count
as the large cities when they stand alone, so 京都 高雄 stays in Japan."""
import re
import unicodedata

from tabetai.domain.known_places import PLACES, STATE_ZONES
from tabetai.domain.market_directory import MARKET_DIRECTORY, TIME_ZONES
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
    "SG": "singapore", "MY": "kuala_lumpur", "VN": "ho_chi_minh_city", "ID": "jakarta bali", "PH": "manila",
    "GB": "london",
    "FR": "paris",
    "AU": "sydney",
}
_ROUTING = {market: aliases(market, keys.split()) for market, keys in _CITY_KEYS.items()}
# Extra country hints without a shared platform place.
_CITIES = {
    "US": ("manhattan|brooklyn|san francisco|san diego|san jose|las vegas|chicago|boston|seattle|houston"
           "|dallas|austin|miami|orlando|philadelphia|washington dc|washington d.c.|atlanta|denver"
           "|honolulu|waikiki|hawaii|奧蘭多|奥兰多|聖地牙哥|圣地亚哥|華盛頓|华盛顿|曼哈頓|曼哈顿|布魯克林|布鲁克林|法拉盛|邁阿密|迈阿密|休士頓|休斯顿|達拉斯|达拉斯|丹佛|舊金山|旧金山|三藩市|拉斯維加斯|拉斯维加斯|芝加哥|波士頓|波士顿|西雅圖|西雅图|夏威夷|檀香山|サンフランシスコ|ラスベガス|シカゴ|ボストン"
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
    "FR": "尼斯|ニース",
    "GB": "edinburgh|愛丁堡|爱丁堡|曼徹斯特|曼彻斯特|エディンバラ",
    "AT": "vienna|wien|salzburg|維也納|维也纳|薩爾斯堡|萨尔茨堡|ウィーン|빈",
    "BE": "brussels|bruges|布魯塞爾|布鲁塞尔|ブリュッセル|브뤼셀",
    "CH": "zurich|zürich|geneva|lucerne|interlaken|蘇黎世|苏黎世|日內瓦|日内瓦|琉森|卢塞恩|チューリッヒ|ジュネーブ|취리히",
    "CZ": "prague|布拉格|プラハ|프라하", "HU": "budapest|布達佩斯|布达佩斯|ブダペスト|부다페스트",
    "PL": "warsaw|krakow|kraków|華沙|华沙|克拉科夫|ワルシャワ|바르샤바",
    "DK": "copenhagen|哥本哈根|コペンハーゲン|코펜하겐", "SE": "stockholm|斯德哥爾摩|斯德哥尔摩|ストックホルム|스톡홀름",
    "NO": "oslo|奧斯陸|奥斯陆|オスロ|오슬로", "FI": "helsinki|赫爾辛基|赫尔辛基|ヘルシンキ|헬싱키",
    "IS": "reykjavik|雷克雅維克|雷克雅未克|レイキャビク", "GR": "athens|santorini|雅典|聖托里尼|圣托里尼|アテネ|아테네",
    "HR": "dubrovnik|zagreb|杜布羅夫尼克|札格瑞布", "TR": "istanbul|伊斯坦堡|伊斯坦布尔|イスタンブール|이스탄불",
    "QA": "doha|杜哈|多哈", "EG": "cairo|開羅|开罗|カイロ|카이로", "MA": "marrakech|marrakesh|casablanca|馬拉喀什|马拉喀什",
    "ZA": "cape town|johannesburg|開普敦|开普敦|ケープタウン",
    "IN": "mumbai|delhi|new delhi|bangalore|bengaluru|孟買|孟买|新德里|德里|班加羅爾|班加罗尔|ムンバイ|デリー|뭄바이",
    "KH": "siem reap|phnom penh|暹粒|金邊|金边|シェムリアップ|プノンペン|시엠립|프놈펜",
    "LA": "luang prabang|vientiane|龍坡邦|琅勃拉邦|ルアンパバーン",
    "NZ": "auckland|queenstown|wellington|奧克蘭|奥克兰|皇后鎮|皇后镇|オークランド|クイーンズタウン|오클랜드",
    "BR": "rio de janeiro|sao paulo|são paulo|里約熱內盧|里约热内卢|聖保羅|圣保罗|リオデジャネイロ|サンパウロ|상파울루",
    "AR": "buenos aires|布宜諾斯艾利斯|布宜诺斯艾利斯|ブエノスアイレス", "PE": "lima|cusco|利馬|利马|庫斯科",
    "GU": "guam|關島|关岛|グアム|괌", "MV": "馬爾地夫|马尔代夫|モルディブ|몰디브",
    "GE": "tbilisi|batumi|第比利斯|巴統|トビリシ|트빌리시",
    "IT": "rome|milan|venice|florence|佛羅倫斯|佛罗伦萨|那不勒斯|フィレンツェ|피렌체|羅馬|罗马|米蘭|米兰|威尼斯|ローマ|ミラノ|ベネチア|로마|밀라노",
    "ES": "madrid|barcelona|seville|馬德里|马德里|塞維亞|塞维利亚|마드리드|巴塞隆納|巴塞罗那|バルセロナ|マドリード|바르셀로나",
    "AU": "melbourne|墨爾本|墨尔本|メルボルン",
    "MO": "macau|macao|taipa|澳門|澳门|氹仔|マカオ|마카오",
    "VN": "ho chi minh city|saigon|hanoi|da nang|nha trang|phu quoc|芽莊|芽庄|富國島|富国岛|胡志明市|峴港|岘港|ホーチミン|ハノイ|ダナン|호치민|하노이|다낭",
    "MY": "kuala lumpur|penang|johor bahru|吉隆坡|檳城|槟城|クアラルンプール|ペナン|쿠알라룸푸르",
    "PH": "manila|cebu|boracay|長灘島|长滩岛|馬尼拉|马尼拉|宿霧|宿务|マニラ|セブ島|마닐라|세부",
    "ID": "jakarta|bali|ubud|雅加達|雅加达|峇里島|巴厘岛|ジャカルタ|バリ島|자카르타|발리",
    "PT": "lisbon|porto|里斯本|波多|リスボン|ポルト|리스본|포르투",
    "CA": "toronto|vancouver|montreal|蒙特婁|蒙特利尔|多倫多|多伦多|溫哥華|温哥华|トロント|バンクーバー|밴쿠버",
}
# More cities, and names of known ones in the languages that guests write. A Japanese place that shares one keeps it:
# 台東 (Tokyo), 青島 (Miyazaki), 南京町 (Kobe), 河内 (Osaka) and 新山 are named here only in a form of their own.
_MORE_CITIES = {
    "TW": "屏東|屏东|澎湖|南投|苗栗|雲林|云林|金門|金门|馬祖|马祖|台東縣|台東市|臺東|日月潭|礁溪|羅東|罗东|恆春|恒春|小琉球|阿里山|淡水|kenting|"
          "taitung|pingtung|penghu|nantou|yunlin|miaoli|kinmen|타이중|타이난|화롄|지우펀",
    "KR": "水原|大邱|光州|慶州|庆州|全州|江陵|束草|蔚山|麗水|丽水|坡州|統營|统营|春川|daegu|gwangju|gyeongju|gangneung|sokcho|ulsan|yeosu|"
          "daejeon|busan|テグ|キョンジュ|スウォン|カンヌン|ソクチョ|チョンジュ|대구|광주|경주|강릉|속초|울산|여수|대전|수원|통영|파주|제주|인천",
    "CN": "hangzhou|suzhou|nanjing|xiamen|chongqing|wuhan|qingdao|tianjin|changsha|kunming|dalian|harbin|sanya|杭州|蘇州|苏州|"
          "南京市|西安|廈門|厦门|重慶|重庆|武漢|武汉|青岛|青島市|天津|長沙|长沙|昆明|大連市|大连|哈爾濱|哈尔滨|三亞|三亚|廣州市|항저우|칭다오|시안",
    "TH": "普吉島|普吉岛|華欣|华欣|蘇梅島|苏梅岛|甲米|大城府|芭達雅|芭提雅|ayutthaya|kanchanaburi|北碧|アユタヤ|プーケット|パタヤ|チェンマイ|푸켓|치앙마이|파타야",
    "VN": "會安|会安|大叻|順化|顺化|下龍灣|下龙湾|沙壩|美奈|hoi an|dalat|da lat|hue city|danang|sapa|ニャチャン|ホイアン|フーコック|나트랑|푸꾸옥|호이안",
    "MY": "新山市|馬六甲|马六甲|怡保|亞庇|亚庇|沙巴|蘭卡威|兰卡威|malacca|melaka|ipoh|kota kinabalu|langkawi|マラッカ|コタキナバル|ランカウイ|코타키나발루",
    "PH": "薄荷島|薄荷岛|巴拉望|愛妮島|bohol|palawan|el nido|davao|ボラカイ|보라카이|보홀", "MM": "yangon|mandalay|仰光|蒲甘|ヤンゴン",
    "LK": "colombo|kandy|可倫坡|科伦坡|コロンボ",
    "AE": "ドバイ|アブダビ|두바이|아부다비", "IL": "tel aviv|jerusalem|特拉維夫|耶路撒冷", "SA": "riyadh|jeddah|利雅德", "KE": "nairobi|奈洛比",
    "GB": "liverpool|glasgow|bristol|oxford|cambridge|brighton|利物浦|格拉斯哥|牛津|劍橋|剑桥|布萊頓|リバプール|グラスゴー|オックスフォード|에든버러|맨체스터",
    "FR": "marseille|bordeaux|strasbourg|cannes|toulouse|montpellier|annecy|馬賽|马赛|波爾多|波尔多|史特拉斯堡|斯特拉斯堡|坎城|戛纳|里昂|安錫|"
          "マルセイユ|ボルドー|リヨン|ストラスブール|니스|리옹|마르세유",
    "IT": "bologna|turin|verona|pisa|palermo|siena|amalfi|那不勒斯|拿坡里|波隆那|博洛尼亚|都靈|都灵|維洛納|维罗纳|比薩|比萨|西西里|"
          "ナポリ|ボローニャ|ヴェネツィア|나폴리|베네치아",
    "ES": "valencia|granada|bilbao|san sebastian|san sebastián|malaga|málaga|cordoba|ibiza|瓦倫西亞|巴伦西亚|格拉納達|格拉纳达|"
          "畢爾包|毕尔巴鄂|聖塞巴斯提安|馬拉加|セビリア|グラナダ|バレンシア|サンセバスチャン|세비야|그라나다",
    "DE": "cologne|köln|dusseldorf|düsseldorf|stuttgart|dresden|heidelberg|nuremberg|leipzig|科隆|杜塞道夫|杜塞尔多夫|斯圖加特|斯图加特|"
          "德勒斯登|德累斯顿|海德堡|紐倫堡|纽伦堡|ベルリン|ミュンヘン|フランクフルト|デュッセルドルフ|ハンブルク|ケルン|베를린|뮌헨|프랑크푸르트",
    "AT": "hallstatt|innsbruck|哈修塔特|哈尔施塔特|因斯布魯克|因斯布鲁克|ザルツブルク|잘츠부르크",
    "CH": "bern|basel|zermatt|lausanne|伯恩|巴塞爾|巴塞尔|策馬特|采尔马特|茵特拉肯|因特拉肯|洛桑|インターラーケン|인터라켄",
    "BE": "ghent|antwerp|根特|安特衛普|安特卫普|布魯日|布鲁日|ブルージュ", "NL": "the hague|utrecht|海牙|烏特勒支|アムステルダム|암스테르담",
    "SE": "gothenburg|哥德堡", "NO": "bergen|tromso|tromsø|卑爾根|卑尔根|特羅姆瑟", "FI": "rovaniemi|羅瓦涅米|罗瓦涅米",
    "EE": "tallinn|塔林", "LT": "vilnius", "SI": "ljubljana|盧比安納|卢布尔雅那", "SK": "bratislava", "RO": "bucharest|布加勒斯特",
    "BG": "sofia", "RS": "belgrade|貝爾格勒", "HR": "spalato|斯普利特|ドブロブニク|두브로브니크", "TR": "cappadocia|antalya|卡帕多奇亞|卡帕多奇亚|カッパドキア|카파도키아",
    "GR": "mykonos|thessaloniki|米克諾斯|サントリーニ|산토리니", "EG": "luxor|路克索", "CO": "bogota|bogotá|medellin|波哥大",
    "NZ": "christchurch|rotorua|基督城|威靈頓|惠灵顿|クライストチャーチ",
}
_CITIES.update({market: "|".join(filter(None, (_CITIES.get(market), names))) for market, names in _MORE_CITIES.items()})
# What a city is called at home: --area Roma, and an address in Roma for a name with "Rome".
OWN_NAMES = {
    "IT": {"roma": "rome", "milano": "milan", "firenze": "florence", "venezia": "venice", "napoli": "naples", "torino": "turin"},
    "DE": {"münchen": "munich", "köln": "cologne", "nürnberg": "nuremberg"}, "AT": {"wien": "vienna"}, "CH": {"genève": "geneva", "zürich": "zurich"},
    "PT": {"lisboa": "lisbon"}, "ES": {"sevilla": "seville"}, "BE": {"bruxelles": "brussels", "brussel": "brussels", "antwerpen": "antwerp", "brugge": "bruges"},
    "DK": {"københavn": "copenhagen"}, "SE": {"göteborg": "gothenburg"}, "CZ": {"praha": "prague"}, "PL": {"warszawa": "warsaw", "kraków": "krakow"},
    "NL": {"den haag": "the hague"}, "GR": {"athina": "athens"}, "RO": {"bucurești": "bucharest"}, "RS": {"beograd": "belgrade"},
    "TR": {"i̇stanbul": "istanbul"}, "VN": {"hà nội": "hanoi", "sài gòn": "saigon", "đà nẵng": "da nang", "hội an": "hoi an", "hồ chí minh": "ho chi minh city"},
}
_CITIES.update({market: "|".join(filter(None, (_CITIES.get(market), *names, *names.values()))) for market, names in OWN_NAMES.items()})
# In countries with several time zones a city is listed under its zone, so a dated search needs no further question.
_ZONED_CITIES = {
    "America/New_York": ("US", "queens|bronx|flushing|long island city|pittsburgh|baltimore|detroit|charlotte|savannah|charleston|tampa|key west|"
                               "cleveland|皇后區|皇后区|布朗克斯|匹茲堡|匹兹堡|巴爾的摩|巴尔的摩|底特律|坦帕|マイアミ|フィラデルフィア|마이애미|워싱턴"),
    "America/Chicago": ("US", "san antonio|minneapolis|milwaukee|kansas city|st. louis|memphis|聖安東尼奧|圣安东尼奥|明尼阿波利斯|密爾瓦基|曼菲斯|ダラス|ヒューストン|오스틴|댈러스"),
    "America/Denver": ("US", "salt lake city|santa fe|boulder|鹽湖城|盐湖城"),
    "Asia/Jakarta": ("ID", "yogyakarta|surabaya|日惹|泗水"),
    "Asia/Makassar": ("ID", "烏布|乌布|ウブド|우붓"),
    "America/Phoenix": ("US", "phoenix|scottsdale|sedona|鳳凰城|凤凰城"),
    "America/Los_Angeles": ("US", "sacramento|oakland|berkeley|santa monica|beverly hills|pasadena|irvine|anaheim|napa|palo alto|santa barbara|"
                                  "silicon valley|沙加緬度|柏克萊|伯克利|聖塔莫尼卡|圣莫尼卡|爾灣|尔湾|帕羅奧圖|矽谷|硅谷|サンディエゴ|샌디에이고"),
    "Pacific/Honolulu": ("US", "maui|kauai|oahu|茂宜島|茂伊岛|歐胡島|欧胡岛|マウイ|오아후|마우이"),
    "America/Toronto": ("CA", "ottawa|quebec city|渥太華|渥太华|魁北克|モントリオール|몬트리올"),
    "America/Edmonton": ("CA", "calgary|banff|edmonton|卡加利|卡尔加里|班夫|バンフ|밴프"),
    "America/Vancouver": ("CA", "richmond, bc|whistler|惠斯勒"),
    "Australia/Sydney": ("AU", "canberra|hobart|坎培拉|堪培拉|荷巴特|霍巴特"),
    "Australia/Brisbane": ("AU", "gold coast|cairns|noosa|黃金海岸|黄金海岸|凱恩斯|凯恩斯|ゴールドコースト|ケアンズ|브리즈번|골드코스트"),
    "Australia/Adelaide": ("AU", "adelaide|阿德雷德|阿德莱德"),
    "Australia/Perth": ("AU", "fremantle|퍼스"),
}
for _market, _names in _ZONED_CITIES.values():
    _CITIES[_market] = f"{_CITIES[_market]}|{_names}"
for _market, _aliases in _ROUTING.items():
    _safe = [word for word in _aliases if word not in _SHARED_NAMES and word not in ("大城", "普吉")]
    _CITIES[_market] = "|".join([*_safe, _CITIES.get(_market, "")])
# Countries count only as a whole part: "Little Korea" and "China Town Yokohama" are in Japan.
_COUNTRIES = {
    "US": "usa|u.s.a.|united states|united states of america|america|美國|美国|アメリカ|미국|la|l.a.|sf",
    "TW": "taiwan|台灣|臺灣|台湾|대만", "KR": "korea|south korea|韓國|韩国|韓国|한국", "CN": "china|중국",
    "MY": "馬來西亞|马来西亚", "VN": "越南", "PH": "菲律賓|菲律宾", "ID": "印尼|印度尼西亞",
    "SG": "", "HK": "", "TH": "thailand|泰國|泰国|タイ|태국", "GB": "uk|united kingdom|england|英國|英国|イギリス|영국",
    "FR": "france|法國|法国|フランス|프랑스", "IT": "italy|義大利|意大利|イタリア|이탈리아",
    "ES": "spain|西班牙|スペイン|스페인", "AU": "australia|澳洲|澳大利亞|澳大利亚|オーストラリア|호주",
    "DE": "德國|德国|ドイツ|독일", "MX": "墨西哥", "AE": "阿聯|阿拉伯聯合大公國",
    "IE": "愛爾蘭|爱尔兰", "NL": "荷蘭|荷兰",
    "CA": "canada|加拿大|カナダ|캐나다",
    "VN": "越南|ベトナム|베트남", "MY": "馬來西亞|马来西亚|マレーシア|말레이시아", "PH": "菲律賓|菲律宾|フィリピン|필리핀",
    "ID": "印尼|印度尼西亞|印度尼西亚|インドネシア|인도네시아", "PT": "葡萄牙|ポルトガル|포르투갈", "TR": "turkey|土耳其|トルコ|튀르키예",
    "AT": "奧地利|奥地利|オーストリア|오스트리아", "CH": "瑞士|スイス|스위스", "NZ": "紐西蘭|新西兰|ニュージーランド|뉴질랜드",
    "GR": "希臘|希腊|ギリシャ|그리스", "CZ": "捷克|チェコ|체코", "HU": "匈牙利|ハンガリー|헝가리",
}


def _words(text):
    return [w.strip() for w in text.split("|") if w.strip()]


_NOT_BEFORE = {"roma": "(?! (?:norte|sur))"}  # parts of Mexico City


def _city(words):
    latin = "|".join(re.escape(w) + _NOT_BEFORE.get(w, "") for w in words if w.isascii())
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


# Countries with several zones are known by city only.
_CITY_ZONES = {
    "America/Mexico_City": "mexico city|墨西哥城",
    "America/Cancun": "cancun|坎昆",
    "America/New_York": ("new york|nyc|manhattan|brooklyn|boston|miami|orlando|philadelphia|washington dc|washington d.c.|奧蘭多|奥兰多|華盛頓|华盛顿"
           "|atlanta|曼哈頓|曼哈顿|布魯克林|布鲁克林|法拉盛|邁阿密|迈阿密|紐約|纽约|波士頓|波士顿|ニューヨーク|ボストン|뉴욕|보스턴"),
    "America/Chicago": "chicago|houston|dallas|austin|休士頓|休斯顿|達拉斯|达拉斯|芝加哥|シカゴ|시카고",
    "America/Denver": "denver|丹佛",
    "Asia/Jakarta": "jakarta|雅加達|雅加达|ジャカルタ|자카르타",
    "Asia/Makassar": "bali|ubud|峇里島|巴厘岛|バリ島|발리",
    "Europe/Lisbon": "lisbon|lisboa|porto|里斯本|波多|リスボン|ポルト|리스본|포르투",
    "America/Los_Angeles": ("los angeles|la|san francisco|sf|san diego|聖地牙哥|圣地亚哥|san jose|las vegas|seattle|洛杉磯|洛杉矶"
           "|舊金山|旧金山|三藩市|拉斯維加斯|拉斯维加斯|西雅圖|西雅图|ロサンゼルス|サンフランシスコ|ラスベガス|シアトル|로스앤젤레스|샌프란시스코|라스베이거스|시애틀"),
    "Pacific/Honolulu": "honolulu|waikiki|hawaii|夏威夷|檀香山|ホノルル|ワイキキ|ハワイ|하와이|호놀룰루",
    "Australia/Sydney": "sydney|melbourne|雪梨|悉尼|墨爾本|墨尔本|シドニー|メルボルン|시드니",
    "America/Toronto": "toronto|montreal|蒙特婁|蒙特利尔|多倫多|多伦多|トロント",
    "America/Sao_Paulo": "rio de janeiro|sao paulo|são paulo|里約熱內盧|里约热内卢|聖保羅|圣保罗|リオデジャネイロ|サンパウロ|상파울루",
    "America/Vancouver": "vancouver|溫哥華|温哥华|バンクーバー|밴쿠버",
}
for _zone, (_, _names) in _ZONED_CITIES.items():
    _CITY_ZONES[_zone] = "|".join(filter(None, (_CITY_ZONES.get(_zone), _names)))
_CITY_ZONES = {zone: _city(_words(text)) for zone, text in _CITY_ZONES.items()}


def time_zone(area, country):
    """The IANA time zone of a place, or None when its name does not settle it."""
    if local := _locality(area, country):
        return local[3] if country == local[0] else None
    if country == "US" and _in_a_state(area):
        return (known[1] if (known := _known(area)) and known[0] == "US" else None) or STATE_ZONES[_state(area)]
    if country in TIME_ZONES:
        return TIME_ZONES[country]
    if (known := _known(area)) and known[0] == country:
        return known[1]
    text = unicodedata.normalize("NFKC", area or "").casefold()
    return next((zone for zone, pattern in _CITY_ZONES.items() if pattern.search(text) and destination(area) == country),
                STATE_ZONES.get(_parts(area)[-1]) if country == "US" else None)


# Explicit subdivisions override a namesake city, never an incompatible country.
_LOCALITIES = {
    "chiayi": ("TW", None, "Chiayi", "Asia/Taipei"),
    "kaohsiung": ("TW", None, "Kaohsiung", "Asia/Taipei"),
    "incheon": ("KR", None, "Incheon", "Asia/Seoul"),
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
    "kaohsiung": "高雄|高雄市|가오슝", "incheon": "仁川|인천",
    "chiayi": "嘉義", "austin": "奧斯汀", "philadelphia": "費城", "atlanta": "亞特蘭大",
    "new orleans": "紐奧良|新奥尔良|ニューオーリンズ|뉴올리언스", "suwon": "수원",
    "changhua": "彰化", "jiufen": "九份", "nashville": "納許維爾", "buffalo": "水牛城",
    "chuncheon": "春川|춘천|춘천시", "jeonju": "전주", "uijeongbu": "議政府|의정부",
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


# Exact food-guide locality names, not substring country hints. Districts and
# townships retain the original area while using their parent city/region for
# guide selection. The two common romanized names require Taiwan qualification.
_GUIDE_PARENT_ALIASES = {
    "Seoul": frozenset(_words("seoul|서울|서울특별시|首爾|首尔|ソウル")),
    "Changhua": frozenset(_words("changhua|changhua city|changhua county|彰化|彰化市|彰化縣|彰化县")),
    "Chiayi": frozenset(_words("chiayi|chiayi city|chiayi county|嘉義|嘉义|嘉義縣|嘉义县|嘉義市|嘉义市")),
    "Yunlin": frozenset(_words("yunlin|yunlin county|雲林|云林|雲林縣|云林县")),
    "Taoyuan": frozenset(_words("taoyuan|taoyuan city|桃園|桃园|桃園市|桃园市")),
}
# Locality sources: Visit Seoul ENP029047/ENP001999, Taiwan Tax Bureau
# 966d2eb75191481693f02cd5d3b2dc8a, Dounan Township n=6290, Taoyuan
# Xinwu n=968 and Changhua City Office. Dounan in Kunming and the romanized
# Xinwu in Wuxi are distinct, so their bare names do not select Taiwan.
# (id, destination tuple, requires qualification, is sublocality, aliases)
_GUIDE_ROWS = (
    ("jangchung", ("KR", None, "Seoul", "Asia/Seoul"), False, True,
     "jangchung-dong|jangchung dong|장충동|獎忠洞|奖忠洞"),
    ("dongdaemun", ("KR", None, "Seoul", "Asia/Seoul"), False, True,
     "dongdaemun|동대문|東大門|东大门"),
    ("changhua", ("TW", None, "Changhua", "Asia/Taipei"), False, False,
     "changhua county|changhua city|彰化縣|彰化县|彰化市"),
    ("chiayi", ("TW", None, "Chiayi", "Asia/Taipei"), False, False,
     "嘉义|嘉义县|嘉义市"),
    ("taoyuan", ("TW", None, "Taoyuan", "Asia/Taipei"), False, False,
     "taoyuan city|桃園市|桃园市"),
    ("minxiong", ("TW", None, "Chiayi", "Asia/Taipei"), False, True,
     "minxiong|minxiong township|minsyong|minsyong township|民雄|民雄鄉|民雄乡"),
    ("dounan", ("TW", None, "Yunlin", "Asia/Taipei"), True, True,
     "dounan|斗南|斗南镇"),
    ("dounan", ("TW", None, "Yunlin", "Asia/Taipei"), False, True,
     "dounan township|斗南鎮"),
    ("xinwu", ("TW", None, "Taoyuan", "Asia/Taipei"), True, True,
     "xinwu|xinwu district|新屋"),
    ("xinwu", ("TW", None, "Taoyuan", "Asia/Taipei"), False, True,
     "新屋區|新屋区"),
)
_GUIDE_NAMES = {name:(key, locality, qualified, child)
                for key, locality, qualified, child, names in _GUIDE_ROWS for name in _words(names)}
_GUIDE_AMBIGUOUS = {name for name, (_, _, qualified, _) in _GUIDE_NAMES.items() if qualified}
_GUIDE_LOCALITY_LABELS = {"jangchung": "Jangchung-dong", "dongdaemun": "Dongdaemun",
                          "minxiong": "Minxiong", "dounan": "Dounan", "xinwu": "Xinwu"}
# Actual namesakes, not general city heuristics.
_GUIDE_OTHER_PARENTS = {
    "dounan": frozenset(_words("kunming|昆明|yunnan|雲南|云南|chenggong|呈貢|呈贡")),
    "xinwu": frozenset(_words("wuxi|無錫|无锡|jiangsu|江蘇|江苏|新吳區|新吴区")),
    "minxiong": frozenset(_words("chiayi city|嘉義市|嘉义市")),
}


def _guide_choices(parts, given=None):
    choices = []
    for part in parts:
        rule = _GUIDE_NAMES.get(part)
        if not rule:
            continue
        _, locality, qualified, _ = rule
        if qualified and not (given == locality[0] or any(
                p.upper() == locality[0] or _COUNTRY.get(p) == locality[0] or
                p in _GUIDE_PARENT_ALIASES[locality[2]] for p in parts)):
            continue
        if rule not in choices:
            choices.append(rule)
    return choices


def _guide_choice(parts, given=None):
    choices = _guide_choices(parts, given)
    return next((rule for rule in choices if rule[3]), choices[0] if choices else None)


def _guide_conflicts(parts, chosen, given=None):
    """A qualified known parent must agree with the exact guide locality."""
    key, locality, _, _ = chosen
    market, _, city, _ = locality
    choices = _guide_choices(parts, given)
    if (any(rule[1] != locality for rule in choices)
            or len({rule[0] for rule in choices if rule[3]}) > 1):
        return True
    for part in parts:
        if part in _GUIDE_OTHER_PARENTS.get(key, ()):
            return True
        if part in _GUIDE_NAMES:
            other = _GUIDE_NAMES[part]
            if other[1] != locality or (other[3] and chosen[3] and other[0] != key):
                return True
            continue
        if part in _GUIDE_PARENT_ALIASES[city]:
            continue
        known = _LOCALITIES.get(part)
        if known and (known[0] != market or known[2] != city):
            return True
        # A different known city or district is not the selected parent.
        if _CITY.get(market) and _CITY[market].fullmatch(part):
            return True
    return False


def _parts(area):
    text = " ".join(unicodedata.normalize("NFKC", area or "").casefold().split())
    return re.split(r"\s*[,、/]\s*", text)


def _locality(area, given=None):
    parts = _parts(area)
    if guide := _guide_choice(parts, given):
        return guide[1]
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


def resolve(area, given=None, *, japan_path=None, japanese=False, japan_paths=()):
    """Build a JSON-safe run context. The country hint alone never authorizes a call."""
    parts = _parts(area)
    # Explicit known JP components must be the same locality or an
    # ancestor/descendant, not two different cities/prefectures. The
    # provider supplies exact area codes, never substring guesses.
    for i, path in enumerate(japan_paths):
        for other in japan_paths[i + 1:]:
            if path != other and not (path.startswith(other + "/") or other.startswith(path + "/")):
                _clarify("destination_conflict", "More than one Japanese locality was given")
    # The bare postal/market abbreviation LA can mean Los Angeles,
    # Louisiana, or Laos. A market alone does not specify the US city.
    if parts == ["la"]:
        _clarify("ambiguous_area", "LA is ambiguous; specify Los Angeles, Louisiana or Laos")
    if guide := _guide_choice(parts, given):
        if _guide_conflicts(parts, guide, given) or (guide[1][0] != "US" and _state(area)):
            _clarify("destination_conflict", "The locality and parent region do not agree")
    local = _locality(area, given)
    known = _known(area)
    city_parts = parts
    # For a known US city with its exact postal subdivision, interpret
    # the following token as a state only in that qualified position. This
    # distinguishes New Orleans, LA from two cities without relabeling LA
    # globally. An optional explicit US country qualifier is independent.
    if local and local[0] == "US" and local[1]:
        qualifier = len(parts) - 1
        if (qualifier and _STATE_NAMES.get(parts[-1], parts[-1]) not in _US_STATES
                and (parts[-1].upper() == "US" or _COUNTRY.get(parts[-1]) == "US")):
            qualifier -= 1
        if qualifier > 0:
            named_city, state_word = parts[qualifier - 1:qualifier + 1]
            state = _STATE_NAMES.get(state_word, state_word)
            # A district may precede the known city, but the state must be
            # immediately after that *exact* city, not an unrelated token.
            exact_city = (_LOCALITIES.get(named_city) == local
                          or _LOCALITIES.get(", ".join((named_city, state_word))) == local
                          or _QUALIFIED.get((named_city, state)) == local)
            if exact_city and state in _US_STATES and (state_word != "georgia" or named_city in _GEORGIA_US):
                if state.upper() != local[1]:
                    _clarify("destination_conflict", "The city and subdivision do not agree")
                city_parts = parts[:qualifier] + parts[qualifier + 1:]
    rest = ", ".join(part for part in city_parts if not (known and part in PLACES))  # Venice Beach is not in Italy
    detected = {country for country, pattern in _CITY.items() if pattern.search(rest)}
    # The country the guest names decides between two places of one name.
    if local and local[0] == "US" and len(parts) > 1 and parts[0] not in _LOCALITIES or not local and _in_a_state(area):
        detected = {"US"}  # Rome, New York and Naples, FL
    elif known and (given or known[0]) == known[0] and not any(_COUNTRY.get(part, known[0]) != known[0] for part in parts):
        detected.add(known[0])
    if len({_LOCALITIES[p][0:3] for p in city_parts if p in _LOCALITIES}) > 1:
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
    for part in city_parts:
        if part.upper() in _AREA_CODES:
            detected.add(part.upper())
        if part in _COUNTRY:
            detected.add(_COUNTRY[part])
        if part in ("japan", "日本", "일본"):
            detected.add("JP")
    for (hinted, named), city in _NAMESAKES.items():
        if city in parts and (given == named or any(_COUNTRY.get(part) == named for part in parts)):
            detected.discard(hinted)
    if japanese or japan_path or japan_paths:
        detected.add("JP")
    if given and given not in _CURRENCY:
        _clarify("unsupported_market", "Unsupported destination market")
    if given:
        detected.add(given)
    if parts in (["台東"], ["台东"]) and given in (None, "TW"):
        detected = {"TW"}
    if len(detected) > 1:
        _clarify("destination_conflict", "The destination and country do not agree")
    if (parts[0] in ("portland", "springfield") or parts[0] == "manchester" and "GB" not in detected) and not local and not _state(area):
        _clarify("ambiguous_area", "A state or province is needed for this city")
    if not detected and area:
        _clarify("ambiguous_area" if parts[0] in _AMBIGUOUS | _SHARED_NAMES | _GUIDE_AMBIGUOUS else "unknown_area",
                 "The area does not identify a unique market")
    market = next(iter(detected), "JP")
    zone = time_zone(area, market)
    city = local[2] if local else None
    if parts[0] == "manchester" and market == "GB":
        city = "Manchester"
    if not city and market == "JP" and japan_path:
        # Use the existing exact Tabelog locality codes, never an entire
        # Aichi/Kagawa prefecture as Nagoya/Takamatsu.
        if japan_path == "aichi/A2301" or japan_path.startswith("aichi/A2301/"):
            city = "Nagoya"
        elif japan_path == "kagawa/A3701/A370101":
            city = "Takamatsu"
        else:
            city = {"tokyo": "Tokyo", "osaka": "Osaka", "kyoto": "Kyoto"}.get(japan_path.split("/")[0])
    if not city and market in _CITY and (match := _CITY[market].search(", ".join(parts))):
        city = _CITY_NAME.get(match.group(), match.group().title())
    return {"market": market, "subdivision": local[1] if local else None, "city": city,
            "area": area, "timezone": zone, "currency": _CURRENCY[market],
            **({"locality": _GUIDE_LOCALITY_LABELS[guide[0]]} if guide and guide[3] else {})}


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


def context_scope_id(resolved):
    """Stable exact city scope from existing validated destination, not a new taxonomy."""
    if not isinstance(resolved, dict) or not resolved.get("timezone"):
        return None
    market, city, subdivision = (resolved.get(k) for k in ("market", "city", "subdivision"))
    if not isinstance(market, str) or market not in MARKET_DIRECTORY or not isinstance(city, str):
        return None
    # Reuse the existing market-scoped exact alias key. A native-script
    # label may resolve to a city without an ASCII display spelling (台南).
    # No new geographic parents or ambiguous transliterations are inferred.
    slug = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", city).encode("ascii", "ignore").decode().lower()).strip("-")
    if not slug:
        alias = _ROUTING.get(market, {}).get(unicodedata.normalize("NFKC", city).casefold())
        if alias:
            slug = alias.replace("_", "-")
    sub = (subdivision or "_").lower()
    if not slug or not re.fullmatch(r"[a-z0-9_-]+", sub):
        return None
    return f"place:{market.lower()}:{sub}:{slug}"


def exact_context_locality(area, resolved):
    """Distinguish exact city/district labels from substring destination hints."""
    if not context_scope_id(resolved):
        return False
    market, city = resolved["market"], resolved["city"]
    for part in _parts(area):
        found = _LOCALITIES.get(part)
        if found and found[:3] == (market, resolved.get("subdivision"), city):
            return True
        if part == city.casefold() or (market in _CITY and _CITY[market].fullmatch(part)):
            return True
    local = _locality(area, market)
    return bool(local and local[:3] == (market, resolved.get("subdivision"), city)
                and (_guide_choice(_parts(area), market) or ", ".join(_parts(area)[:2]) in _LOCALITIES))
