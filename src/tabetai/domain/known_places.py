"""Districts and cities that settle their country alone, when they are the whole name that was given.

A name that two countries share stays out and is asked about: 東區, 江南, 仁川, 大田, 高雄, 板橋, 北村, SoHo, Springfield.
The first part names the country or its time zone, for a country with several."""

_BY_COUNTRY = {
    "KR": """東大門|东大门|景福宮|景福宫|仁寺洞|益善洞|北村韓屋村|北村韩屋村|延南洞|望遠洞|望远洞|狎鷗亭|狎鸥亭|狎鴎亭|清潭洞|新沙洞|林蔭道|林荫道
        |蠶室|蚕室|汝矣島|汝矣岛|鐘路|鍾路|钟路|漢南洞|汉南洞|乙支路|海雲台|海云台|西面|南浦洞|廣安里|广安里|広安里|西歸浦|西归浦|慶州|庆州|全州|江陵|束草
        |水原|光州|麗水|丽水|大田廣域市|仁川廣域市|済州島|済州|江南站|江南駅|江南區|江南区|강남|강남구|한남동|연남동|망원동|압구정|청담|청담동|신사동|가로수길|잠실
        |여의도|종로|종로3가|을지로|을지로3가|익선동|북촌|서촌|신촌|합정|상수|건대|건대입구|왕십리|사당|교대|신림|노량진|삼성동|선릉|역삼|논현|신논현|문래|용산
        |삼각지|해방촌|경리단길|동대문|남대문|광화문|시청|안국|인사동|삼청동|대학로|혜화|판교|분당|일산|송도|해운대|서면|남포동|광안리|전포|센텀시티|서귀포
        |애월|중문|대전|대전광역시|광주|광주광역시|경주|강릉|속초|여수|울산|포항|통영|안동|천안|청주|gangnam|haeundae|seomyeon|gwangalli|gyeongju|gangneung|sokcho|yeosu
        |apgujeong|cheongdam|jamsil|yeouido|jongno|euljiro|ikseon-dong|ikseondong|insadong|bukchon|hannam-dong|hannamdong|yeonnam-dong|yeonnamdong|mangwon|sinsa
        |garosu-gil|dongdaemun|namdaemun|sinchon|seogwipo|ulsan|カンナム|ホンデ|ミョンドン|ソンス|イテウォン|トンデムン|ヘウンデ|ソミョン|チャムシル|キョンジュ|スウォン""",
    "TW": """信義區|信义区|大安區|大安区|中山區|中山区|松山區|松山区|萬華|万华|萬華區|內湖|內湖區|内湖|南港區|大同區|文山區|中正區|士林|士林區|北投|北投區|永康街
        |師大夜市|士林夜市|饒河夜市|寧夏夜市|公館夜市|迪化街|大稻埕|富錦街|赤峰街|東門永康|淡水|淡水老街|三峽|鶯歌|烏來|平溪|瑞芳|板橋區|新店區|中和區|永和區|三重區
        |林口|苗栗|逢甲|逢甲夜市|一中街|勤美|審計新村|鹿港|南投|日月潭|埔里|清境|雲林|云林|斗六|阿里山|安平|安平老街|赤崁樓|神農街|花園夜市|駁二|鹽埕|鹽埕區|左營
        |六合夜市|瑞豐夜市|美麗島站|旗津|屏東|屏东|恆春|小琉球|礁溪|羅東|台東市|台東縣|臺東|池上|綠島|蘭嶼|澎湖|馬公|金門|金门|馬祖|马祖|高雄市|高雄左營|竹北
        |ximending|xinyi district|da'an district|daan district|zhongshan district|shilin|beitou|tamsui|yongkang street|dadaocheng|sun moon lake|alishan|taitung
        |pingtung|kenting|penghu|kinmen|yilan|jiaoxi|lukang|タイペイ|タイチュン|タイナン|カオシュン|西門|타이중|가오슝|타이난|시먼딩|지우펀|화롄""",
    "TH": """普吉島|普吉岛|素坤逸|暹羅廣場|暹罗广场|蘇梅島|苏梅岛|蘇美島|考山路|唐人街 曼谷|拷叻|清萊|清莱|siam square|khao san road|chatuchak|ari bangkok|sathorn|ratchada
        |koh phangan|koh tao|koh chang|koh lanta|พัทยา|หัวหิน|ภูเก็ต|สยาม|ทองหล่อ|เอกมัย|อารีย์|สีลม|สุขุมวิท|เยาวราช|치앙마이|푸켓|파타야|プーケット|パタヤ|チェンライ|サムイ島""",
    "HK": """西環|西环|西營盤|西营盘|堅尼地城|坚尼地城|觀塘|观塘|荃灣|荃湾|元朗|屯門|屯门|將軍澳|将军澳|大埔 香港|鰂魚涌|鲗鱼涌|佐敦|紅磡|红磡|黃大仙|黄大仙|九龍城|九龙城
        |赤柱|西貢 香港|蘭桂坊|兰桂坊|太子 香港|北角|炮台山|天后 香港|跑馬地|跑马地|大嶼山|大屿山|tsim sha tsui|tst|lan kwai fong|tseung kwan o|lantau|tai o|チムサーチョイ
        |モンコック|セントラル 香港|침사추이|몽콕""",
    "SG": """烏節路|乌节路|濱海灣|滨海湾|牛車水|牛车水|小印度 新加坡|克拉碼頭|克拉码头|聖淘沙|圣淘沙|樟宜機場|樟宜机场|orchard road|marina bay|clarke quay|sentosa|bugis|tiong bahru
        |tanjong pagar|holland village|katong|joo chiat|dempsey hill|changi|jewel changi|kampong glam|boat quay|オーチャード|マリーナベイ|セントーサ|오차드|마리나베이|센토사""",
    "GB": """liverpool|oxford|glasgow|bristol|york, england|brighton|leeds|bath|bath, england|cambridge, england|covent garden|notting hill|shoreditch|soho, london|camden town
        |kensington|mayfair|西倫敦|利物浦|牛津|愛丁堡|爱丁堡|格拉斯哥|曼徹斯特|曼彻斯特|エディンバラ|リバプール|マンチェスター|에든버러|리버풀|맨체스터""",
    "FR": "nice|marseille|bordeaux|strasbourg|cannes|toulouse|lille|le marais|montmartre|尼斯|馬賽|马赛|波爾多|波尔多|史特拉斯堡|坎城|瑪黑區|蒙馬特|ニース|マルセイユ|ボルドー|リヨン|니스|마르세유|보르도|리옹",
    "IT": "naples|bologna|turin|verona|palermo|siena|pisa|amalfi|positano|拿坡里|那不勒斯|波隆那|博洛尼亞|都靈|维罗纳|維洛納|ナポリ|ボローニャ|トリノ|나폴리|볼로냐|피렌체|베네치아",
    "DE": "cologne|köln|düsseldorf|dusseldorf|stuttgart|leipzig|dresden|heidelberg|科隆|杜塞道夫|杜塞尔多夫|司徒加特|海德堡|ベルリン|ミュンヘン|フランクフルト|デュッセルドルフ|베를린|뮌헨|프랑크푸르트",
    "CN": "杭州|蘇州|苏州|西安|重慶|重庆|南京|天津|武漢|武汉|廈門|厦门|青島 中國|青岛|長沙|长沙|昆明|大理|麗江|丽江|三亞|三亚|佛山|順德|顺德|珠海|東莞|东莞|寧波|宁波|無錫|无锡|揚州|扬州|哈爾濱|哈尔滨|外灘|外滩|靜安寺|静安寺|hangzhou|suzhou|xi'an|xian|chongqing|nanjing|xiamen|qingdao|hainan|sanya",
    "CH": "geneva|lucerne|basel|bern|interlaken|zermatt|日內瓦|日内瓦|琉森|盧森|因特拉肯|策馬特|ジュネーブ|제네바|루체른|인터라켄",
    "GR": "athens|santorini|mykonos|thessaloniki|crete|雅典|聖托里尼|圣托里尼|米克諾斯|米科诺斯|アテネ|サントリーニ島|아테네|산토리니",
    "BE": "brussels|bruges|antwerp|ghent|布魯塞爾|布鲁塞尔|布魯日|布鲁日|安特衛普|ブリュッセル|브뤼셀",
    "IS": "reykjavik|reykjavík|雷克雅維克|雷克雅未克|レイキャビク|레이캬비크", "NO": "oslo|bergen|奧斯陸|奥斯陆|オスロ|오슬로",
    "SE": "stockholm|gothenburg|斯德哥爾摩|斯德哥尔摩|ストックホルム|스톡홀름", "FI": "helsinki|赫爾辛基|赫尔辛基|ヘルシンキ|헬싱키",
    "PL": "warsaw|krakow|kraków|華沙|华沙|克拉科夫|ワルシャワ|바르샤바", "HR": "zagreb|dubrovnik|split, croatia|杜布羅夫尼克|杜布罗夫尼克|두브로브니크",
    "IN": "mumbai|new delhi|delhi|bangalore|bengaluru|chennai|kolkata|jaipur|孟買|孟买|新德里|德里|ムンバイ|デリー|뭄바이|뉴델리",
    "AE": "dubai marina|downtown dubai|ドバイ|アブダビ|두바이|아부다비", "TR": "ankara|cappadocia|antalya|卡帕多奇亞|卡帕多奇亚|カッパドキア|카파도키아",
    "EG": "cairo|開羅|开罗|カイロ|카이로", "MA": "marrakech|marrakesh|馬拉喀什|马拉喀什|マラケシュ", "KH": "siem reap|phnom penh|暹粒|金邊|金边|シェムリアップ|씨엠립",
    "PH": "boracay|makati|bgc|長灘島|长滩岛|薄荷島|薄荷岛|ボラカイ島|보라카이", "VN": "hoi an|nha trang|phu quoc|sapa|hue|dalat|da lat|會安|会安|芽莊|芽庄|富國島|富国岛|大叻|ホイアン|ニャチャン|호이안|나트랑|푸꾸옥|달랏",
    "ZA": "cape town|johannesburg|開普敦|开普敦|ケープタウン|케이프타운", "PE": "lima|cusco|利馬|利马|庫斯科|库斯科", "GU": "guam|關島|关岛|グアム|괌",
    "LA": "luang prabang|vientiane|龍坡邦|琅勃拉邦|永珍", "LK": "colombo|可倫坡|科伦坡",
    "IE": "galway|cork, ireland|ダブリン|더블린", "NL": "the hague|utrecht|海牙|アムステルダム|암스테르담",
    "AT": "salzburg|innsbruck|hallstatt|薩爾斯堡|萨尔茨堡|哈修塔特|哈尔施塔特|ザルツブルク|잘츠부르크|할슈타트",
}
# Countries with several zones: every name carries its own.
_BY_ZONE = {
    ("US", "America/New_York"): """queens|bronx|the bronx|staten island|williamsburg, brooklyn|times square|east village|west village|greenwich village|tribeca|harlem|lower east side
        |upper east side|upper west side|midtown manhattan|flushing|flushing, queens|long island city|astoria|k-town new york|detroit|charlotte|tampa|pittsburgh|cleveland|columbus, ohio|baltimore
        |raleigh|savannah|charleston|key west|miami beach|fort lauderdale|jersey city|hoboken|cambridge, ma|washington, dc|washington, d.c.|new haven|曼哈頓|曼哈顿|布魯克林|布鲁克林
        |皇后區|皇后区|法拉盛|時報廣場|时代广场|邁阿密|迈阿密|奧蘭多|奥兰多|費城|亚特兰大|華盛頓特區|华盛顿特区|華盛頓 dc|底特律|匹茲堡|マンハッタン|ブルックリン|マイアミ|フィラデルフィア
        |ワシントンdc|オーランド|アトランタ|タイムズスクエア|맨해튼|브루클린|마이애미|플러싱|올랜도|애틀랜타|필라델피아|워싱턴 dc""",
    ("US", "America/Chicago"): "san antonio|fort worth|minneapolis|milwaukee|st. louis|st louis|kansas city|memphis|plano|plano, tx|休士頓|休斯顿|達拉斯|达拉斯|奧斯汀|奥斯汀|明尼亞波利斯|紐奧良|新奥尔良|聖安東尼奧|ヒューストン|ダラス|オースティン|ニューオーリンズ|휴스턴|댈러스|오스틴|뉴올리언스",
    ("US", "America/Denver"): "salt lake city|boulder|aspen|santa fe|albuquerque|丹佛|鹽湖城|盐湖城|デンバー|덴버",
    ("US", "America/Phoenix"): "phoenix|scottsdale|sedona|tucson|鳳凰城|凤凰城|フェニックス|피닉스",
    ("US", "America/Los_Angeles"): """hollywood|west hollywood|beverly hills|santa monica|venice beach|koreatown, los angeles|koreatown los angeles|downtown los angeles|dtla|pasadena|long beach|arcadia, ca
        |san gabriel|monterey park|rowland heights|irvine|anaheim|costa mesa|newport beach|laguna beach|malibu|burbank|glendale, ca|torrance|santa barbara|palm springs|napa|napa valley|sonoma
        |oakland|berkeley|palo alto|mountain view|sunnyvale|cupertino|menlo park|san mateo|daly city|fremont|milpitas|santa clara|santa cruz|monterey|carmel-by-the-sea|sacramento|bellevue|redmond, wa
        |tacoma|the strip las vegas|las vegas strip|reno|好萊塢|好莱坞|比佛利山莊|聖塔莫尼卡|圣莫尼卡|爾灣|尔湾|柏克萊|伯克利|奧克蘭 加州|納帕|纳帕|庫比蒂諾|聖荷西|圣何塞|貝爾維尤|ハリウッド
        |サンタモニカ|ビバリーヒルズ|サンノゼ|サンディエゴ|バークレー|アーバイン|할리우드|산타모니카|어바인|산호세|샌디에이고|버클리""",
    ("US", "Pacific/Honolulu"): "maui|kauai|oahu|big island|kona|hilo|lahaina|kihei|威基基|歐胡島|欧胡岛|茂宜島|毛伊岛|マウイ島|オアフ島|ハワイ島|カウアイ島|와이키키|마우이|오아후",
    ("US", "America/Anchorage"): "anchorage|安克拉治|アンカレッジ",
    ("CA", "America/Toronto"): "ottawa|mississauga|markham|markham, on|niagara falls, ontario|quebec city|蒙特婁|蒙特利尔|渥太華|渥太华|魁北克|オタワ|モントリオール|ケベック|몬트리올|퀘벡|토론토",
    ("CA", "America/Vancouver"): "richmond, bc|burnaby|whistler|victoria, bc|surrey, bc|列治文|本拿比|惠斯勒|ウィスラー|리치먼드 bc",
    ("CA", "America/Edmonton"): "calgary|banff|edmonton|jasper, ab|lake louise|卡加利|卡尔加里|班夫|愛德蒙頓|露易絲湖|カルガリー|バンフ|캘거리|밴프",
    ("CA", "America/Halifax"): "halifax|哈利法克斯",
    ("AU", "Australia/Brisbane"): "gold coast|surfers paradise|cairns|noosa|黃金海岸|黄金海岸|凱恩斯|凯恩斯|ゴールドコースト|ケアンズ|ブリスベン|골드코스트|케언즈|브리즈번",
    ("AU", "Australia/Sydney"): "bondi beach|canberra|surry hills|坎培拉|堪培拉|キャンベラ|캔버라",
    ("AU", "Australia/Adelaide"): "adelaide|阿德雷德|阿德莱德|アデレード|애들레이드", ("AU", "Australia/Hobart"): "hobart|tasmania|荷巴特|霍巴特|塔斯馬尼亞",
    ("AU", "Australia/Darwin"): "darwin|達爾文|达尔文", ("AU", "Australia/Perth"): "fremantle|パース|퍼스",
    ("NZ", "Pacific/Auckland"): "queenstown|wellington|christchurch|rotorua|皇后鎮|皇后镇|威靈頓|惠灵顿|基督城|クイーンズタウン|クライストチャーチ|퀸스타운|크라이스트처치",
    ("ES", "Europe/Madrid"): "seville|sevilla|valencia|granada|bilbao|san sebastian|malaga|málaga|ibiza|mallorca|塞維亞|塞维利亚|瓦倫西亞|瓦伦西亚|格拉納達|畢爾包|聖塞巴斯提安|セビリア|バレンシア|グラナダ|세비야|발렌시아|그라나다",
    ("PT", "Europe/Lisbon"): "porto|sintra|faro|波多|波尔图|辛特拉|ポルト|포르투",
    ("ID", "Asia/Makassar"): "ubud|seminyak|canggu|kuta|lombok|jimbaran|烏布|乌布|水明漾|庫塔|库塔|龍目島|ウブド|우붓|스미냑",
    ("ID", "Asia/Jakarta"): "bandung|yogyakarta|surabaya|日惹|萬隆|万隆|泗水|ジョグジャカルタ|족자카르타",
    ("MY", "Asia/Kuala_Lumpur"): "malacca|melaka|johor bahru|ipoh|langkawi|george town, penang|馬六甲|马六甲|新山|怡保|蘭卡威|兰卡威|말라카|랑카위|マラッカ|ランカウイ島",
    ("MY", "Asia/Kuching"): "kota kinabalu|kuching|亞庇|亚庇|沙巴|古晉|古晋|コタキナバル|코타키나발루",
    ("MX", "America/Mexico_City"): "guadalajara|oaxaca|puebla|cdmx|瓦哈卡|メキシコシティ|멕시코시티", ("MX", "America/Cancun"): "tulum|playa del carmen|圖盧姆|カンクン|칸쿤",
    ("BR", "America/Sao_Paulo"): "sao paulo|são paulo|rio de janeiro|聖保羅|圣保罗|里約熱內盧|里约热内卢|サンパウロ|リオデジャネイロ|상파울루|리우데자네이루",
    ("AR", "America/Argentina/Buenos_Aires"): "buenos aires|布宜諾斯艾利斯|布宜诺斯艾利斯|ブエノスアイレス|부에노스아이레스",
    ("CL", "America/Santiago"): "santiago, chile|santiago de chile",
}


def _read(words):
    return [" ".join(word.split()) for word in words.split("|") if word.strip()]


# The usual zone of a state, for a town that has no name of its own above.
_STATES = {
    "America/New_York": "ct dc de fl ga ma md me mi nc nh nj ny oh pa ri sc va vt wv",
    "America/Chicago": "al ar ia il la mn mo ms ok tx wi",
    "America/Denver": "co mt nm ut wy",
    "America/Phoenix": "az", "America/Los_Angeles": "ca nv wa or", "Pacific/Honolulu": "hi", "America/Anchorage": "ak",
}
STATE_ZONES = {state: zone for zone, states in _STATES.items() for state in states.split()}

PLACES = {name: (country, None) for country, words in _BY_COUNTRY.items() for name in _read(words)}
PLACES.update({name: place for place, words in _BY_ZONE.items() for name in _read(words)})

# Countries inside one time zone, from the IANA table.
ZONES = dict(pair.split("=") for pair in """
    AD=Europe/Andorra AG=America/Antigua AI=America/Anguilla AL=Europe/Tirane AM=Asia/Yerevan AT=Europe/Vienna
    AW=America/Aruba AZ=Asia/Baku BA=Europe/Sarajevo BB=America/Barbados BD=Asia/Dhaka BE=Europe/Brussels
    BG=Europe/Sofia BH=Asia/Bahrain BL=America/St_Barthelemy BM=Atlantic/Bermuda BO=America/La_Paz BQ=America/Kralendijk
    BS=America/Nassau BT=Asia/Thimphu BW=Africa/Gaborone BY=Europe/Minsk BZ=America/Belize CH=Europe/Zurich
    CO=America/Bogota CW=America/Curacao CZ=Europe/Prague DJ=Africa/Djibouti DK=Europe/Copenhagen DM=America/Dominica
    DO=America/Santo_Domingo DZ=Africa/Algiers EE=Europe/Tallinn EG=Africa/Cairo ET=Africa/Addis_Ababa
    FI=Europe/Helsinki FJ=Pacific/Fiji FO=Atlantic/Faroe GD=America/Grenada GF=America/Cayenne GH=Africa/Accra
    GI=Europe/Gibraltar GN=Africa/Conakry GP=America/Guadeloupe GR=Europe/Athens GT=America/Guatemala GU=Pacific/Guam
    GY=America/Guyana HN=America/Tegucigalpa HR=Europe/Zagreb HT=America/Port-au-Prince HU=Europe/Budapest
    IL=Asia/Jerusalem IN=Asia/Kolkata IS=Atlantic/Reykjavik JE=Europe/Jersey JM=America/Jamaica JO=Asia/Amman
    KE=Africa/Nairobi KG=Asia/Bishkek KH=Asia/Phnom_Penh KN=America/St_Kitts KW=Asia/Kuwait KY=America/Cayman
    LA=Asia/Vientiane LB=Asia/Beirut LC=America/St_Lucia LK=Asia/Colombo LT=Europe/Vilnius LU=Europe/Luxembourg
    MA=Africa/Casablanca MC=Europe/Monaco MD=Europe/Chisinau ME=Europe/Podgorica MF=America/Marigot MK=Europe/Skopje
    MM=Asia/Yangon MO=Asia/Macau MQ=America/Martinique MT=Europe/Malta MU=Indian/Mauritius MV=Indian/Maldives
    MW=Africa/Blantyre NA=Africa/Windhoek NC=Pacific/Noumea NG=Africa/Lagos NI=America/Managua NO=Europe/Oslo
    OM=Asia/Muscat PA=America/Panama PE=America/Lima PH=Asia/Manila PK=Asia/Karachi PL=Europe/Warsaw PY=America/Asuncion
    QA=Asia/Qatar RO=Europe/Bucharest RS=Europe/Belgrade RW=Africa/Kigali SA=Asia/Riyadh SC=Indian/Mahe
    SE=Europe/Stockholm SI=Europe/Ljubljana SK=Europe/Bratislava SR=America/Paramaribo SV=America/El_Salvador
    SX=America/Lower_Princes TC=America/Grand_Turk TN=Africa/Tunis TR=Europe/Istanbul TT=America/Port_of_Spain
    TZ=Africa/Dar_es_Salaam UG=Africa/Kampala UY=America/Montevideo VC=America/St_Vincent VE=America/Caracas
    VG=America/Tortola VN=Asia/Ho_Chi_Minh WS=Pacific/Apia ZA=Africa/Johannesburg ZM=Africa/Lusaka""".split())
