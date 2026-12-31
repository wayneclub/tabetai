"""Area names people type, by Tabelog area.

Every code was read from the title or link text of Tabelog's own area page.
Codes do not follow the map (下北沢 is A131802, not A131801), so check the title
of https://tabelog.com/<path>/ before adding one; a search engine shows it too.
Names are lower case. A station suffix is handled by ``area_path``.
Other providers resolve names here too, so one name means one place everywhere.
Keep this file free of network code.
"""
import re

AREA_NAMES = {
    # A city name means the city, not its prefecture.
    "kanagawa/A1401": ("橫濱", "横浜", "横滨", "yokohama", "요코하마"),
    "aichi/A2301": ("名古屋", "nagoya", "나고야"),
    "hokkaido/A0101": ("札幌", "sapporo", "삿포로"),
    "fukuoka/A4001": ("福岡", "福冈", "fukuoka", "후쿠오카"),
    "hyogo/A2801": ("神戶", "神戸", "神户", "kobe", "고베"),
    # Tokyo
    "tokyo/A1302/A130201": ("東京站", "東京駅", "东京站", "東京車站", "tokyo station", "도쿄역", "大手町", "otemachi"),
    "tokyo/A1302/A130202": ("東京日本橋", "东京日本桥", "nihonbashi", "니혼바시", "三越前", "東京京橋", "东京京桥"),
    "tokyo/A1302/A130204": ("人形町", "ningyocho", "닌교초"),
    "tokyo/A1303/A130302": ("惠比壽", "恵比寿", "惠比寿", "ebisu", "에비스"),
    "tokyo/A1303/A130303": ("代官山", "daikanyama", "다이칸야마"),
    "tokyo/A1304/A130404": ("新大久保", "大久保", "shin-okubo", "shin okubo", "okubo", "신오쿠보"),
    "tokyo/A1305/A130503": ("高田馬場", "高田马场", "takadanobaba", "다카다노바바"),
    "tokyo/A1306/A130601": ("原宿", "harajuku", "하라주쿠", "明治神宮前"),
    "tokyo/A1306/A130602": ("表參道", "表参道", "omotesando", "오모테산도"),
    "tokyo/A1308/A130801": ("赤坂", "akasaka", "아카사카", "赤坂見附", "赤坂见附"),
    "tokyo/A1309/A130905": ("神樂坂", "神楽坂", "神乐坂", "kagurazaka", "가구라자카", "飯田橋", "饭田桥", "iidabashi"),
    "tokyo/A1310/A131001": ("秋葉原", "秋叶原", "akihabara", "아키하바라"),
    "tokyo/A1313/A131301": ("築地", "筑地"),
    "tokyo/A1313/A131306": ("台場", "お台場", "御台場", "台场", "odaiba", "오다이바"),
    "tokyo/A1313/A131307": ("豐洲", "豊洲", "丰洲", "toyosu", "도요스"),
    "tokyo/A1314/A131403": ("品川", "shinagawa", "시나가와"),
    "tokyo/A1315/A131504": ("羽田", "羽田機場", "羽田空港", "羽田机场", "haneda", "haneda airport", "하네다", "하네다공항"),
    "tokyo/A1316/A131601": ("目黑", "目黒", "meguro", "메구로"),
    "tokyo/A1316/A131603": ("五反田", "gotanda", "고탄다"),
    "tokyo/A1316/A131604": ("大崎", "osaki", "오사키"),
    "tokyo/A1317/A131701": ("中目黑", "中目黒", "nakameguro", "naka-meguro", "나카메구로"),
    "tokyo/A1317/A131703": ("自由之丘", "自由が丘", "jiyugaoka", "지유가오카"),
    "tokyo/A1318/A131802": ("下北澤", "下北沢", "下北泽", "shimokitazawa", "시모키타자와"),
    "tokyo/A1319/A131902": ("中野", "nakano", "나카노"),
    "tokyo/A1320/A132001": ("吉祥寺", "kichijoji", "기치조지"),
    # Around Tokyo
    "chiba/A1202/A120203": ("浦安", "urayasu", "舞濱", "舞浜", "舞滨", "maihama", "마이하마",
                            "東京迪士尼", "东京迪士尼", "tokyo disneyland", "tokyo disney resort"),
    "chiba/A1204/A120401": ("成田", "narita", "나리타"),
    "saitama/A1101/A110101": ("大宮", "大宫", "omiya", "오미야"),
    "saitama/A1103/A110303": ("川越", "kawagoe", "가와고에"),
    "tochigi/A0903/A090301": ("日光", "nikko", "닛코"),
    "kanagawa/A1401/A140101": ("橫濱站", "横浜駅", "横浜站", "横滨站", "橫濱車站", "yokohama station", "요코하마역"),
    "kanagawa/A1401/A140103": ("港未來", "港未来", "みなとみらい", "minato mirai", "미나토미라이"),
    "kanagawa/A1401/A140105": ("橫濱元町", "横浜元町", "横滨元町", "yokohama motomachi", "橫濱中華街", "横浜中華街", "横滨中华街", "yokohama chinatown", "요코하마 차이나타운"),
    "kanagawa/A1409/A140901": ("小田原", "odawara", "오다와라"),
    # Kansai
    "osaka/A2701/A270201": ("心齋橋", "心斎橋", "心斋桥", "shinsaibashi", "신사이바시"),
    "osaka/A2701/A270203": ("天王寺", "tennoji", "덴노지", "阿倍野", "abeno"),
    "osaka/A2701/A270301": ("新大阪", "shin-osaka", "shin osaka", "신오사카"),
    "kyoto/A2601/A260202": ("烏丸御池", "乌丸御池", "karasuma oike"),
    "kyoto/A2601/A260201": ("河原町", "kawaramachi", "가와라마치", "四条河原町", "四條河原町", "木屋町", "kiyamachi", "先斗町", "pontocho"),
    "kyoto/A2607/A260701": ("宇治", "uji", "우지"),
    "hyogo/A2801/A280101": ("三宮", "三宫", "sannomiya", "산노미야"),
    "hyogo/A2801/A280102": ("神戶元町", "神戸元町", "神户元町", "kobe motomachi"),
    "hyogo/A2805/A280501": ("姬路", "姫路", "himeji", "히메지"),
    # Hokkaido and Tohoku
    "hokkaido/A0101/A010101": ("札幌站", "札幌駅", "札幌車站", "sapporo station", "삿포로역"),
    "hokkaido/A0101/A010103": ("薄野", "すすきの", "ススキノ", "susukino", "스스키노"),
    "hokkaido/A0105/A010501": ("函館", "函馆", "hakodate", "하코다테"),
    "hokkaido/A0106/A010601": ("小樽", "otaru", "오타루"),
    "hokkaido/A0104/A010403": ("富良野", "furano", "후라노"),
    "miyagi/A0401": ("仙台", "sendai", "센다이"),
    # Chubu
    "aichi/A2301/A230101": ("名古屋站", "名古屋駅", "名古屋車站", "nagoya station", "나고야역"),
    "aichi/A2301/A230103": ("榮", "栄", "荣", "sakae", "사카에"),
    "gifu/A2104/A210401": ("高山", "飛驒高山", "飛騨高山", "飞驒高山", "takayama", "다카야마"),
    "gifu/A2104/A210404": ("白川鄉", "白川郷", "白川乡", "shirakawa-go", "shirakawago", "시라카와고"),
    "ishikawa/A1701/A170101": ("金澤", "金沢", "金泽", "kanazawa", "가나자와"),
    "nagano/A2003/A200301": ("輕井澤", "軽井沢", "轻井泽", "karuizawa", "가루이자와"),
    "shizuoka/A2205/A220502": ("熱海", "热海", "atami", "아타미"),
    # Chugoku, Kyushu and Okinawa
    "hiroshima/A3401": ("廣島", "広島", "广岛", "hiroshima", "히로시마"),
    "hiroshima/A3401/A340121": ("廣島站", "広島駅", "广岛站", "廣島車站", "hiroshima station", "히로시마역"),
    "hiroshima/A3402/A340202": ("宮島", "宫岛", "miyajima", "미야지마"),
    "fukuoka/A4001/A400101": ("博多", "hakata", "하카타"),
    "fukuoka/A4001/A400102": ("中洲", "nakasu", "나카스"),
    "fukuoka/A4003/A400301": ("太宰府", "dazaifu", "다자이후"),
    "okinawa/A4701": ("那霸", "那覇", "naha", "나하"),
    "okinawa/A4701/A470101": ("國際通", "国際通り", "国际通", "kokusai-dori", "kokusai dori", "국제거리"),
    "okinawa/A4705/A470501": ("石垣島", "石垣岛", "石垣", "ishigaki", "이시가키"),
    # Smaller cities and districts. The Japanese name comes first.
    "tokyo/A1304": ("代々木", "代代木", "yoyogi"),
    "tokyo/A1305": ("早稲田", "早稻田", "waseda"),
    "tokyo/A1306": ("青山", "aoyama", "아오야마"),
    "tokyo/A1307": ("麻布", "azabu", "広尾", "廣尾", "广尾", "hiroo"),
    "tokyo/A1308": ("永田町", "溜池"),
    "tokyo/A1309": ("四ツ谷", "四谷", "yotsuya", "市ヶ谷", "市谷", "ichigaya"),
    "tokyo/A1310/A131002": ("神田", "kanda", "간다"),
    "tokyo/A1310/A131003": ("神保町", "jimbocho", "진보초", "水道橋", "水道桥", "suidobashi"),
    "tokyo/A1311": ("日暮里", "nippori", "닛포리"),
    "tokyo/A1312": ("錦糸町", "錦系町", "锦糸町", "kinshicho", "両国", "兩國", "两国", "ryogoku", "小岩", "koiwa"),
    "tokyo/A1314": ("田町", "tamachi"),
    "tokyo/A1314/A131401": ("浜松町", "濱松町", "滨松町", "hamamatsucho", "하마마쓰초"),
    "tokyo/A1315": ("蒲田", "kamata", "大井", "大井町", "oimachi"),
    "tokyo/A1316": ("白金", "shirokane"),
    "tokyo/A1319/A131907": ("西荻窪", "nishi-ogikubo"),
    "tokyo/A1320/A132002": ("三鷹", "三鹰", "mitaka"),
    "tokyo/A1323": ("大塚", "otsuka", "巣鴨", "巢鴨", "sugamo", "駒込", "驹込", "komagome", "赤羽", "akabane"),
    "tokyo/A1324": ("千住", "北千住", "kita-senju", "kitasenju", "綾瀬", "綾瀨", "葛飾", "葛饰"),
    "tokyo/A1325": ("国分寺", "國分寺", "kokubunji", "国立", "國立", "小金井"),
    "tokyo/A1326": ("調布", "调布", "chofu", "府中", "fuchu"),
    "tokyo/A1327": ("町田", "machida"),
    "tokyo/A1329": ("立川", "tachikawa", "八王子", "hachioji"),
    "kanagawa/A1401/A140102": ("桜木町", "櫻木町", "樱木町", "sakuragicho"),
    "kanagawa/A1404": ("湘南", "shonan"),
    "kanagawa/A1405": ("川崎", "kawasaki", "가와사키"),
    "kanagawa/A1406": ("横須賀", "橫須賀", "横须贺", "yokosuka", "逗子", "zushi", "葉山", "hayama"),
    "kanagawa/A1407": ("相模原", "sagamihara"),
    "kanagawa/A1408": ("海老名", "ebina", "厚木", "atsugi"),
    "chiba/A1201": ("千葉市", "千葉駅", "千葉站", "千叶站", "chiba station"),
    "chiba/A1201/A120102": ("幕張", "幕张", "makuhari"),
    "chiba/A1202/A120201": ("船橋", "船桥", "funabashi"),
    "chiba/A1202/A120202": ("市川", "ichikawa"),
    "chiba/A1203/A120301": ("柏", "kashiwa"),
    "chiba/A1205": ("銚子", "铫子", "choshi"),
    "chiba/A1206/A120602": ("木更津", "kisarazu"),
    "chiba/A1207": ("館山", "馆山", "tateyama", "鴨川", "鸭川", "kamogawa", "勝浦", "胜浦"),
    "saitama/A1101": ("さいたま市", "埼玉市"),
    "saitama/A1101/A110102": ("浦和", "urawa"),
    "saitama/A1102/A110201": ("川口", "kawaguchi"),
    "saitama/A1105/A110501": ("熊谷", "kumagaya"),
    "saitama/A1106": ("所沢", "所澤", "所泽", "tokorozawa", "飯能", "饭能", "hanno"),
    "saitama/A1107": ("秩父", "chichibu", "長瀞", "长瀞", "nagatoro"),
    "tochigi/A0901/A090101": ("宇都宮", "宇都宫", "utsunomiya", "우쓰노미야"),
    "tochigi/A0903/A090303": ("鬼怒川", "鬼怒川溫泉", "kinugawa", "kinugawa onsen"),
    "tochigi/A0905/A090501": ("那須", "那须", "nasu"),
    "hokkaido/A0101/A010105": ("円山公園", "圓山公園", "maruyama park"),
    "hokkaido/A0104": ("旭川", "asahikawa", "아사히카와"),
    "hokkaido/A0106": ("ニセコ", "二世谷", "二世古", "新雪谷", "niseko", "니세코"),
    "hokkaido/A0107": ("千歳", "千歲", "千岁", "chitose", "夕張", "夕张", "yubari"),
    "hokkaido/A0108": ("洞爺", "洞爺湖", "洞爷湖", "toyako", "室蘭", "muroran", "苫小牧", "tomakomai"),
    "hokkaido/A0109": ("稚内", "稚內", "wakkanai"),
    "hokkaido/A0110": ("網走", "网走", "abashiri", "北見", "kitami", "紋別"),
    "hokkaido/A0111": ("帯広", "帶廣", "带广", "obihiro", "오비히로", "十勝", "十胜", "tokachi"),
    "hokkaido/A0112": ("釧路", "钏路", "kushiro", "구시로", "根室", "nemuro"),
    "miyagi/A0404": ("松島", "松岛", "matsushima", "마쓰시마"),
    "miyagi/A0404/A040401": ("気仙沼", "氣仙沼", "气仙沼", "kesennuma"),
    "miyagi/A0404/A040404": ("塩釜", "鹽釜", "盐釜", "shiogama"),
    "aichi/A2301/A230102": ("名古屋伏見", "名古屋伏见", "nagoya fushimi"),
    "aichi/A2301/A230105": ("大須", "大须", "osu", "오스", "金山", "kanayama", "鶴舞", "鹤舞"),
    "aichi/A2303": ("犬山", "inuyama", "이누야마"),
    "aichi/A2304/A230402": ("常滑", "tokoname", "知多", "chita"),
    "aichi/A2305": ("豊田", "豐田市", "丰田市", "豊田市", "岡崎", "冈崎", "okazaki"),
    "aichi/A2306": ("豊橋", "豐橋", "丰桥", "toyohashi"),
    "gifu/A2101/A210101": ("岐阜市", "岐阜駅", "岐阜站", "gifu station"),
    "gifu/A2101/A210104": ("大垣", "ogaki", "関ヶ原", "關原", "关原", "sekigahara"),
    "gifu/A2102": ("郡上", "郡上八幡", "gujo"),
    "gifu/A2103": ("中津川", "nakatsugawa", "恵那", "惠那"),
    "gifu/A2103/A210301": ("多治見", "多治见", "tajimi"),
    "gifu/A2104": ("下呂", "下吕", "下呂溫泉", "下呂温泉", "gero", "gero onsen"),
    "gifu/A2104/A210402": ("飛騨市",),
    "ishikawa/A1702/A170201": ("加賀", "加贺", "kaga"),
    "ishikawa/A1702/A170202": ("小松", "komatsu"),
    "ishikawa/A1703/A170302": ("和倉温泉", "和倉溫泉", "和仓温泉", "wakura onsen", "七尾", "nanao"),
    "ishikawa/A1704/A170401": ("輪島", "轮岛", "wajima"),
    "nagano/A2001/A200101": ("長野市", "長野駅", "長野站", "长野站", "nagano station"),
    "nagano/A2001": ("志賀高原", "志贺高原", "shiga kogen"),
    "nagano/A2002": ("上高地", "kamikochi", "가미코치", "美ヶ原"),
    "nagano/A2002/A200201": ("松本", "matsumoto", "마쓰모토"),
    "nagano/A2004": ("上田", "ueda", "蓼科", "tateshina", "小諸"),
    "nagano/A2004/A200404": ("諏訪", "诹访", "suwa"),
    "nagano/A2005": ("白馬", "白马", "hakuba", "하쿠바"),
    "nagano/A2005/A200501": ("安曇野", "安昙野", "azumino"),
    "nagano/A2007": ("木曽路", "木曾路", "kiso valley"),
    "shizuoka/A2201": ("静岡市", "靜岡市", "静岡駅", "靜岡站", "静冈站", "shizuoka station"),
    "shizuoka/A2202/A220201": ("浜松", "濱松", "滨松", "hamamatsu", "하마마쓰"),
    "shizuoka/A2203": ("焼津", "燒津", "烧津", "yaizu", "藤枝"),
    "shizuoka/A2204/A220402": ("御殿場", "御殿场", "gotemba", "고텐바"),
    "shizuoka/A2205": ("伊豆", "伊豆半島", "伊豆半岛", "izu", "이즈"),
    "shizuoka/A2205/A220501": ("沼津", "numazu", "三島", "三岛", "mishima"),
    "kyoto/A2601/A260302": ("銀閣寺", "银阁寺", "ginkakuji", "下鴨神社", "下鸭神社"),
    "kyoto/A2601/A260403": ("嵐山", "岚山", "arashiyama", "아라시야마"),
    "kyoto/A2601/A260502": ("貴船", "贵船", "kibune", "鞍馬", "鞍马", "kurama"),
    "kyoto/A2608": ("亀岡", "龜岡", "龟冈", "kameoka", "福知山", "fukuchiyama"),
    "kyoto/A2609/A260901": ("天橋立", "天桥立", "amanohashidate", "아마노하시다테", "伊根", "ine"),
    "osaka/A2701/A270202": ("大阪日本橋", "大阪日本桥", "nipponbashi", "닛폰바시"),
    "kyoto/A2601/A260601": ("京都伏見", "京都伏见", "kyoto fushimi"),
    "osaka/A2701/A270107": ("大阪京橋", "大阪京桥"),
    "osaka/A2705/A270501": ("堺", "sakai"),
    "osaka/A2706": ("豊中", "豐中", "toyonaka", "高槻", "takatsuki"),
    "osaka/A2706/A270603": ("箕面", "minoh"),
    "osaka/A2707": ("東大阪", "东大阪", "higashi-osaka"),
    "hyogo/A2803": ("西宮", "西宫", "nishinomiya"),
    "hyogo/A2803/A280303": ("宝塚", "寶塚", "宝冢", "takarazuka"),
    "hyogo/A2803/A280304": ("尼崎", "amagasaki"),
    "hyogo/A2804": ("明石", "akashi", "아카시"),
    "hyogo/A2806": ("淡路島", "淡路岛", "awaji", "아와지"),
    "hyogo/A2808": ("城崎", "城崎溫泉", "城崎温泉", "kinosaki", "기노사키"),
    "hiroshima/A3403": ("福山", "fukuyama"),
    "hiroshima/A3404/A340401": ("呉", "吳", "吴", "kure"),
    "hiroshima/A3406/A340302": ("尾道", "onomichi", "오노미치"),
    "fukuoka/A4004": ("北九州", "北九州市", "kitakyushu", "기타큐슈"),
    "fukuoka/A4004/A400501": ("門司", "门司", "門司港", "门司港", "moji", "mojiko"),
    "fukuoka/A4008": ("久留米", "kurume"),
    "fukuoka/A4009": ("糸島", "絲島", "itoshima", "이토시마"),
    "okinawa/A4701/A470102": ("首里", "首里城", "shuri"),
    "okinawa/A4702/A470201": ("名護", "名护", "nago"),
    "okinawa/A4705": ("宮古島", "宫古岛", "miyakojima", "미야코지마"),
    # Tokyo
    "tokyo/A1313/A131303": ("門前仲町", "门前仲町", "monzen-nakacho"),
    "tokyo/A1317/A131706": ("三軒茶屋", "三轩茶屋", "sangenjaya"),
    "tokyo/A1312/A131202": ("亀戸", "龜戶", "龟户", "kameido"),
    # Around Tokyo
    "kanagawa/A1401/A140206": ("新横浜", "新橫濱", "新横滨", "shin-yokohama", "shin yokohama", "신요코하마"),
    "kanagawa/A1404/A140403": ("江の島", "江ノ島", "江之島", "江之岛", "enoshima", "에노시마"),
    "kanagawa/A1405/A140504": ("武蔵小杉", "武藏小杉", "musashi-kosugi"),
    "gunma/A1001/A100101": ("前橋", "前桥", "maebashi"),
    "gunma/A1001/A100102": ("高崎", "takasaki"),
    "ibaraki/A0801/A080101": ("水戸", "水戶", "水户", "mito"),
    "ibaraki/A0801/A080102": ("大洗", "oarai"),
    "yamanashi/A1901/A190101": ("甲府", "kofu"),
    "yamanashi/A1903/A190302": ("山中湖", "yamanakako"),
    # Tohoku and Hokuriku
    "iwate/A0301/A030101": ("盛岡", "盛冈", "morioka", "모리오카"),
    "aomori/A0202/A020201": ("弘前", "hirosaki"),
    "yamagata/A0603/A060302": ("鶴岡", "鹤冈", "tsuruoka"),
    "fukushima/A0702/A070201": ("郡山", "koriyama", "고리야마"),
    "fukushima/A0705": ("会津若松", "會津若松", "aizuwakamatsu", "aizu-wakamatsu"),
    "niigata/A1501/A150101": ("新潟站", "新潟駅", "新潟車站", "新潟市", "niigata station"),
    "niigata/A1504/A150404": ("越後湯沢", "越後湯澤", "越后汤泽", "echigo-yuzawa"),
    "fukui/A1803/A180301": ("敦賀", "敦贺", "tsuruga"),
    # Central Japan and Kansai
    "aichi/A2306/A230603": ("蒲郡", "gamagori"),
    "mie/A2401/A240101": ("津", "津市", "tsu"),
    "mie/A2403/A240301": ("伊勢", "伊势", "ise", "이세"),
    "mie/A2402/A240201": ("四日市", "yokkaichi"),
    "mie/A2403/A240302": ("鳥羽", "鸟羽", "toba"),
    "osaka/A2701/A270103": ("天満", "天滿", "天满", "tenma"),
    "osaka/A2706/A270602": ("江坂", "esaka"),
    "kyoto/A2609/A260902": ("舞鶴", "舞鹤", "maizuru"),
    "shiga/A2501/A250101": ("大津", "otsu", "오쓰"),
    "shiga/A2503/A250303": ("彦根", "彥根", "hikone"),
    "wakayama/A3004/A300401": ("白浜", "白濱", "白滨", "shirahama"),
    # Chugoku, Shikoku and Kyushu
    "okayama/A3301/A330101": ("岡山站", "岡山駅", "岡山車站", "冈山站", "岡山市", "okayama station"),
    "okayama/A3302/A330201": ("倉敷", "仓敷", "kurashiki", "구라시키"),
    "shimane/A3202/A320201": ("出雲", "出云", "izumo", "이즈모"),
    "shimane/A3201/A320101": ("松江", "matsue"),
    "tottori/A3103/A310301": ("米子", "yonago"),
    "yamaguchi/A3502/A350201": ("下関", "下關", "下关", "shimonoseki"),
    "tokushima/A3601/A360101": ("徳島駅", "德島站", "德島車站", "德岛站", "徳島市", "德島市", "tokushima station"),
    "kagawa/A3701/A370101": ("高松", "takamatsu", "다카마쓰"),
    "ehime/A3801/A380101": ("松山", "matsuyama", "마쓰야마"),
    "ehime/A3802/A380201": ("今治", "imabari"),
    "fukuoka/A4004/A400401": ("小倉", "小仓", "kokura", "고쿠라"),
    "saga/A4101/A410103": ("鳥栖", "鸟栖", "tosu"),
    "nagasaki/A4202/A420201": ("佐世保", "sasebo"),
    "kumamoto/A4302": ("阿蘇", "阿苏", "aso"),
    "oita/A4402/A440202": ("別府", "别府", "beppu", "벳푸"),
    "oita/A4402/A440201": ("湯布院", "由布院", "汤布院", "yufuin", "유후인"),
    "miyazaki/A4505/A450501": ("延岡", "延冈", "nobeoka"),
    "kagoshima/A4601/A460101": ("天文館", "天文馆", "tenmonkan"),
}

# One name, two well-known places. ``area_path`` refuses the bare name; ask which one.
# Every choice is a name above.
_SAME_NAME = {
    ("京橋", "京桥", "kyobashi", "교바시"): ("東京京橋", "大阪京橋"),
    ("日本橋", "日本桥"): ("東京日本橋", "大阪日本橋"),
    ("元町", "motomachi", "모토마치"): ("神戶元町", "橫濱元町"),
    ("伏見", "伏见", "fushimi", "후시미"): ("京都伏見", "名古屋伏見"),
    ("港区",): ("東京都港区", "名古屋市港区"),
    ("中央区",): ("東京都中央区", "大阪市中央区", "福岡市中央区", "神戸市中央区", "札幌市中央区"),
}

# A bare name such as 静岡 means the prefecture. Where a city above has the same
# name, the city wins and the prefecture needs its suffix (福岡縣).
PREFECTURES = {
    "hokkaido": ("北海道", "홋카이도",),
    "aomori": ("青森", "아오모리",),
    "akita": ("秋田", "아키타",),
    "yamagata": ("山形", "야마가타",),
    "iwate": ("岩手", "이와테",),
    "miyagi": ("宮城", "宫城", "미야기",),
    "fukushima": ("福島", "福岛", "후쿠시마",),
    "tokyo": ("東京", "东京", "도쿄",),
    "kanagawa": ("神奈川", "가나가와",),
    "saitama": ("埼玉", "사이타마",),
    "chiba": ("千葉", "千叶", "지바",),
    "tochigi": ("栃木", "도치기",),
    "ibaraki": ("茨城", "이바라키",),
    "gunma": ("群馬", "群马", "군마",),
    "aichi": ("愛知", "爱知", "아이치",),
    "gifu": ("岐阜", "기후",),
    "shizuoka": ("静岡", "靜岡", "静冈", "시즈오카",),
    "mie": ("三重", "미에",),
    "niigata": ("新潟", "니가타",),
    "yamanashi": ("山梨", "야마나시",),
    "nagano": ("長野", "长野", "나가노",),
    "ishikawa": ("石川", "이시카와",),
    "toyama": ("富山", "도야마",),
    "fukui": ("福井", "후쿠이",),
    "osaka": ("大阪", "오사카",),
    "hyogo": ("兵庫", "兵库", "효고",),
    "kyoto": ("京都", "교토",),
    "shiga": ("滋賀", "滋贺", "시가",),
    "nara": ("奈良", "나라",),
    "wakayama": ("和歌山", "와카야마",),
    "okayama": ("岡山", "冈山", "오카야마",),
    "hiroshima": ("広島", "廣島", "广岛",),
    "tottori": ("鳥取", "鸟取", "돗토리",),
    "shimane": ("島根", "岛根", "시마네",),
    "yamaguchi": ("山口", "야마구치",),
    "kagawa": ("香川", "가가와",),
    "tokushima": ("徳島", "德島", "德岛", "도쿠시마",),
    "ehime": ("愛媛", "爱媛", "에히메",),
    "kochi": ("高知", "고치",),
    "fukuoka": ("福岡", "福冈",),
    "saga": ("佐賀", "佐贺", "사가",),
    "nagasaki": ("長崎", "长崎", "나가사키",),
    "kumamoto": ("熊本", "구마모토",),
    "oita": ("大分", "오이타",),
    "miyazaki": ("宮崎", "宫崎", "미야자키",),
    "kagoshima": ("鹿児島", "鹿兒島", "鹿儿岛", "가고시마",),
    "okinawa": ("沖縄", "沖繩", "冲绳", "오키나와",),
}

AREA_PATHS = {
    **{name + suffix: path for path, names in PREFECTURES.items()
       for name in (path, *names) for suffix in ("", "縣", "県", "县", " prefecture")},
    "kawaguchiko": "yamanashi/A1903/A190303",
    "富士吉田": "yamanashi/A1903/A190301", "fujiyoshida": "yamanashi/A1903/A190301",
    **dict.fromkeys(("河口湖駅", "河口湖站", "河口湖車站", "kawaguchiko station"), "yamanashi/A1903/A190303/R2844"),
    **dict.fromkeys(("富士山駅", "富士山站", "富士山車站", "mt fuji station", "fujisan station"), "yamanashi/A1903/A190301/R8813"),
    "銀座": "tokyo/A1301/A130101", "有樂町": "tokyo/A1301/A130102",
    "有楽町": "tokyo/A1301/A130102", "日比谷": "tokyo/A1301/A130102",
    "新橋": "tokyo/A1301/A130103", "汐留": "tokyo/A1301/A130103",
    "丸之內": "tokyo/A1302/A130201", "丸の内": "tokyo/A1302/A130201",
    "澀谷": "tokyo/A1303/A130301", "渋谷": "tokyo/A1303/A130301",
    "新宿": "tokyo/A1304/A130401", "池袋": "tokyo/A1305/A130501",
    "難波": "osaka/A2701/A270202", "なんば": "osaka/A2701/A270202",
    "梅田": "osaka/A2701/A270101", "大阪站": "osaka/A2701/A270101", "大阪駅": "osaka/A2701/A270101",
    "京都站": "kyoto/A2601/A260101", "京都駅": "kyoto/A2601/A260101",
    "上野": "tokyo/A1311/A131101", "御徒町": "tokyo/A1311/A131101", "上野御徒町": "tokyo/A1311/A131101",
    "淺草": "tokyo/A1311/A131102", "浅草": "tokyo/A1311/A131102",
    "六本木": "tokyo/A1307/A130701", "六本木一丁目": "tokyo/A1307/A130701", "乃木坂": "tokyo/A1307/A130701", "麻布十番": "tokyo/A1307/A130702",
    "ginza": "tokyo/A1301/A130101", "yurakucho": "tokyo/A1301/A130102",
    "hibiya": "tokyo/A1301/A130102", "shimbashi": "tokyo/A1301/A130103",
    "shiodome": "tokyo/A1301/A130103", "marunouchi": "tokyo/A1302/A130201",
    "shibuya": "tokyo/A1303/A130301", "shinjuku": "tokyo/A1304/A130401",
    "ikebukuro": "tokyo/A1305/A130501", "namba": "osaka/A2701/A270202",
    "umeda": "osaka/A2701/A270101", "osaka station": "osaka/A2701/A270101",
    "kyoto station": "kyoto/A2601/A260101", "ueno": "tokyo/A1311/A131101",
    "okachimachi": "tokyo/A1311/A131101", "asakusa": "tokyo/A1311/A131102",
    "roppongi": "tokyo/A1307/A130701",
    "nogizaka": "tokyo/A1307/A130701", "azabu-juban": "tokyo/A1307/A130702",
    "東京": "tokyo", "tokyo": "tokyo", "大阪": "osaka", "osaka": "osaka",
    "京都": "kyoto", "kyoto": "kyoto",
    "箱根": "kanagawa/A1410", "hakone": "kanagawa/A1410",
    "銀座駅": "tokyo/A1301/A130101", "新宿駅": "tokyo/A1304/A130401",
    "긴자": "tokyo/A1301/A130101", "신주쿠": "tokyo/A1304/A130401",
    "시부야": "tokyo/A1303/A130301", "우에노": "tokyo/A1311/A131101",
    "롯폰기": "tokyo/A1307/A130701", "난바": "osaka/A2701/A270202",
    "우메다": "osaka/A2701/A270101", "이케부쿠로": "tokyo/A1305/A130501",
    # Codes verified through the landmark table below.
    "鎌倉": "kanagawa/A1404/A140402",
    "镰仓": "kanagawa/A1404/A140402",
    "kamakura": "kanagawa/A1404/A140402",
    "祇園": "kyoto/A2601/A260301",
    "祇園四条": "kyoto/A2601/A260301",
    "祇園四條": "kyoto/A2601/A260301",
    "gion-shijo": "kyoto/A2601/A260301",
    "祇园": "kyoto/A2601/A260301",
    "gion": "kyoto/A2601/A260301",
    "奈良": "nara/A2901/A290101",
    "nara": "nara/A2901/A290101",
    "天神": "fukuoka/A4001/A400103",
    **{name: path for path, names in AREA_NAMES.items() for name in names},
}
# Airports by the area they stand in. The titles of Tabelog's area pages were read on 2026-12-30.
AREA_PATHS.update({name: path for path, names in {
    "hokkaido/A0107/A010701": "新千歳空港|新千歲機場|新千岁机场|new chitose airport|신치토세공항|千歳市",
    "osaka/A2705/A270503": "関西空港|関西国際空港|關西機場|关西机场|kansai airport|간사이공항|泉佐野",
    "aichi/A2304/A230402": "中部国際空港|中部機場|中部机场|chubu airport",
}.items() for name in names.split("|")})
# Other spellings of the names above, in Simplified Chinese and Korean, and airports named after their town.
_SPELLINGS = dict(pair.split("=") for pair in """
    広岛=広島 広岛县=広島縣 徳岛=徳島 徳岛县=徳島縣 鹿児岛=鹿児島 鹿児岛县=鹿児島縣 冲縄=沖縄 冲縄县=沖縄縣 河口湖车站=河口湖車站 富士山车站=富士山車站 银座=銀座 有乐町=有楽町 新桥=新橋 丸之内=丸之內
    涩谷=澀谷 难波=難波 祇园四条=祇園四条 东京车站=東京車站 明治神宫前=明治神宮前 お台场=お台場 御台场=御台場 横浜中华街=横浜中華街 心斎桥=心斎橋 飞騨高山=飛騨高山 国际通り=国際通り 锦系町=錦系町
    西荻洼=西荻窪 大冢=大塚 巣鸭=巣鴨 巢鸭=巢鴨 绫瀬=綾瀬 绫濑=綾瀨 叶山=葉山 千叶市=千葉市 鬼怒川温泉=鬼怒川溫泉 円山公园=円山公園 圆山公园=圓山公園 洞爷=洞爺 室兰=室蘭 北见=北見 纹别=紋別
    豊桥=豊橋 下吕温泉=下呂溫泉 飞騨市=飛騨市 长野市=長野市 小诸=小諸 静冈市=静岡市 亀冈=亀岡 丰中=豐中 糸岛=糸島 丝岛=絲島 江の岛=江の島 江ノ岛=江ノ島 新潟车站=新潟車站 越后汤沢=越後湯沢
    冈山车站=岡山車站 冈山市=岡山市 德岛车站=德島車站 徳岛市=徳島市 德岛市=德島市 东京铁塔=東京鐵塔 东京タワー=東京タワー 伏见稻荷=伏見稻荷 伏见稲荷=伏見稲荷 东京晴空塔=東京晴空塔
    东京スカイツリー=東京スカイツリー 涩谷十字路口=澀谷十字路口 明治神宫=明治神宮 筑地市场=築地市場 筑地场外市场=築地場外市場 道顿堀=道頓堀 通天阁=通天閣 金阁寺=金閣寺 奈良公园=奈良公園 镰仓大佛=鎌倉大佛
    镰仓大仏=鎌倉大仏 札幌大通公园=札幌大通公園 大通公园=大通公園 福冈天神=福岡天神 严岛神社=嚴島神社 厳岛神社=厳島神社 富士河口湖=河口湖 富士河口湖町=河口湖 아사쿠사=浅草 키치조지=吉祥寺 신바시=新橋
    쓰키지=築地 텐노지=天王寺 기온=祇園 하코네=箱根 가마쿠라=鎌倉 成田空港=成田 成田機場=成田 成田机场=成田 나리타공항=成田""".split())
_SPELLINGS.update({'narita airport': '成田'})
# A ward of Tokyo stands for the wider area that holds its best-known town. 中央区, 港区 and 北区 exist in several cities.
_WARDS = {"台東区": "tokyo/A1311", "渋谷区": "tokyo/A1303", "新宿区": "tokyo/A1304", "豊島区": "tokyo/A1305", "千代田区": "tokyo/A1310",
          "墨田区": "tokyo/A1312", "目黒区": "tokyo/A1317", "世田谷区": "tokyo/A1317", "品川区": "tokyo/A1314", "江東区": "tokyo/A1313",
          "大田区": "tokyo/A1315", "中野区": "tokyo/A1319"}
_CITY_WARDS = {"東京都港区": "tokyo/A1307", "名古屋市港区": "aichi/A2301", "東京都中央区": "tokyo/A1301", "大阪市中央区": "osaka/A2701",
               "大阪市北区": "osaka/A2701", "福岡市中央区": "fukuoka/A4001", "神戸市中央区": "hyogo/A2801",
               "札幌市中央区": "hokkaido/A0101", "東京都北区": "tokyo/A1323"}
_TOKYO = re.compile(r"^(?:東京都?|东京都?)\s*(?=.+区$)")
_STATION = re.compile(r"(?:車站|车站|駅|站|역| station)$", re.I)


# Landmark -> Tabelog area mapping (verified 2026-12-21 against Tabelog
# restaurant/area page URLs in or beside each landmark). Keys are accepted
# input aliases in several languages; values carry the area-code path, the
# Tabelog area name, and the nearest station(s). Note Kyoto/Osaka child
# codes do not extend the parent prefix (kyoto/A2601/A26xxxx,
# osaka/A2701/A2702xx) -- never assume prefix inheritance.
# The agent maps any other landmark from geographic knowledge to the
# nearest station/area and passes that area (or an explicit code path);
# this table only covers common sights so they never fall back to a
# Japan-wide keyword search.
LANDMARKS = {
    "大阪城": ("osaka/A2701/A270104", "天満橋・谷町四丁目", "大阪城公園/谷町四丁目"),
    "osaka castle": ("osaka/A2701/A270104", "天満橋・谷町四丁目", "大阪城公園/谷町四丁目"),
    "오사카성": ("osaka/A2701/A270104", "天満橋・谷町四丁目", "大阪城公園/谷町四丁目"),
    "東京鐵塔": ("tokyo/A1314/A131401", "浜松町・芝公園", "赤羽橋"),
    "東京タワー": ("tokyo/A1314/A131401", "浜松町・芝公園", "赤羽橋"),
    "tokyo tower": ("tokyo/A1314/A131401", "浜松町・芝公園", "赤羽橋"),
    "도쿄타워": ("tokyo/A1314/A131401", "浜松町・芝公園", "赤羽橋"),
    "淺草寺": ("tokyo/A1311/A131102", "浅草", "浅草"),
    "浅草寺": ("tokyo/A1311/A131102", "浅草", "浅草"),
    "senso-ji": ("tokyo/A1311/A131102", "浅草", "浅草"),
    "센소지": ("tokyo/A1311/A131102", "浅草", "浅草"),
    "清水寺": ("kyoto/A2601/A260301", "祇園", "清水五条/祇園四条"),
    "kiyomizu-dera": ("kyoto/A2601/A260301", "祇園", "清水五条/祇園四条"),
    "기요미즈데라": ("kyoto/A2601/A260301", "祇園", "清水五条/祇園四条"),
    "伏見稻荷": ("kyoto/A2601/A260601", "伏見稲荷・伏見桃山", "稲荷/伏見稲荷"),
    "伏見稲荷": ("kyoto/A2601/A260601", "伏見稲荷・伏見桃山", "稲荷/伏見稲荷"),
    "fushimi inari": ("kyoto/A2601/A260601", "伏見稲荷・伏見桃山", "稲荷/伏見稲荷"),
    "후시미이나리": ("kyoto/A2601/A260601", "伏見稲荷・伏見桃山", "稲荷/伏見稲荷"),
    "嵐山": ("kyoto/A2601/A260403", "嵯峨・嵐山・保津峡", "嵐山/嵯峨嵐山"),
    "arashiyama": ("kyoto/A2601/A260403", "嵯峨・嵐山・保津峡", "嵐山/嵯峨嵐山"),
    "아라시야마": ("kyoto/A2601/A260403", "嵯峨・嵐山・保津峡", "嵐山/嵯峨嵐山"),
    "東京晴空塔": ("tokyo/A1312/A131203", "押上", "押上"),
    "東京スカイツリー": ("tokyo/A1312/A131203", "押上", "押上"),
    "tokyo skytree": ("tokyo/A1312/A131203", "押上", "押上"),
    "도쿄스카이트리": ("tokyo/A1312/A131203", "押上", "押上"),
    "澀谷十字路口": ("tokyo/A1303/A130301", "渋谷", "渋谷"),
    "忠犬八公": ("tokyo/A1303/A130301", "渋谷", "渋谷"),
    "shibuya crossing": ("tokyo/A1303/A130301", "渋谷", "渋谷"),
    "hachiko": ("tokyo/A1303/A130301", "渋谷", "渋谷"),
    "明治神宮": ("tokyo/A1306/A130601", "原宿・表参道・青山", "原宿/明治神宮前"),
    "meiji jingu": ("tokyo/A1306/A130601", "原宿・表参道・青山", "原宿/明治神宮前"),
    "메이지신궁": ("tokyo/A1306/A130601", "原宿・表参道・青山", "原宿/明治神宮前"),
    "築地市場": ("tokyo/A1313/A131301", "築地", "築地/築地市場"),
    "築地場外市場": ("tokyo/A1313/A131301", "築地", "築地/築地市場"),
    "tsukiji": ("tokyo/A1313/A131301", "築地", "築地/築地市場"),
    "츠키지": ("tokyo/A1313/A131301", "築地", "築地/築地市場"),
    "道頓堀": ("osaka/A2701/A270202", "難波・日本橋・道頓堀", "なんば"),
    "dotonbori": ("osaka/A2701/A270202", "難波・日本橋・道頓堀", "なんば"),
    "도톤보리": ("osaka/A2701/A270202", "難波・日本橋・道頓堀", "なんば"),
    "通天閣": ("osaka/A2701/A270206", "恵美須・今宮・芦原", "恵美須町/動物園前"),
    "tsutenkaku": ("osaka/A2701/A270206", "恵美須・今宮・芦原", "恵美須町/動物園前"),
    "츠텐카쿠": ("osaka/A2701/A270206", "恵美須・今宮・芦原", "恵美須町/動物園前"),
    "金閣寺": ("kyoto/A2601/A260501", "金閣寺・北野天満宮周辺", "北野白梅町"),
    "kinkaku-ji": ("kyoto/A2601/A260501", "金閣寺・北野天満宮周辺", "北野白梅町"),
    "킨카쿠지": ("kyoto/A2601/A260501", "金閣寺・北野天満宮周辺", "北野白梅町"),
    "奈良公園": ("nara/A2901/A290101", "奈良市・近鉄奈良", "近鉄奈良"),
    "nara park": ("nara/A2901/A290101", "奈良市・近鉄奈良", "近鉄奈良"),
    "나라공원": ("nara/A2901/A290101", "奈良市・近鉄奈良", "近鉄奈良"),
    "鎌倉大佛": ("kanagawa/A1404/A140402", "鎌倉", "長谷"),
    "鎌倉大仏": ("kanagawa/A1404/A140402", "鎌倉", "長谷"),
    "kamakura daibutsu": ("kanagawa/A1404/A140402", "鎌倉", "長谷"),
    "가마쿠라 대불": ("kanagawa/A1404/A140402", "鎌倉", "長谷"),
    "河口湖": ("yamanashi/A1903/A190303", "河口湖・鳴沢", "河口湖"),
    "富士山河口湖": ("yamanashi/A1903/A190303", "河口湖・鳴沢", "河口湖"),
    "lake kawaguchi": ("yamanashi/A1903/A190303", "河口湖・鳴沢", "河口湖"),
    "가와구치호": ("yamanashi/A1903/A190303", "河口湖・鳴沢", "河口湖"),
    "札幌大通公園": ("hokkaido/A0101/A010102", "大通", "大通"),
    "大通公園": ("hokkaido/A0101/A010102", "大通", "大通"),
    "odori park": ("hokkaido/A0101/A010102", "大通", "大通"),
    "오도리공원": ("hokkaido/A0101/A010102", "大通", "大通"),
    "福岡天神": ("fukuoka/A4001/A400103", "天神", "天神"),
    "tenjin": ("fukuoka/A4001/A400103", "天神", "天神"),
    "텐진": ("fukuoka/A4001/A400103", "天神", "天神"),
    "名古屋城": ("aichi/A2301/A230109", "名古屋城周辺", "名古屋城/名城公園"),
    "nagoya castle": ("aichi/A2301/A230109", "名古屋城周辺", "名古屋城/名城公園"),
    "나고야성": ("aichi/A2301/A230109", "名古屋城周辺", "名古屋城/名城公園"),
    "姬路城": ("hyogo/A2805/A280501", "姫路", "姫路"),
    "姫路城": ("hyogo/A2805/A280501", "姫路", "姫路"),
    "himeji castle": ("hyogo/A2805/A280501", "姫路", "姫路"),
    "히메지성": ("hyogo/A2805/A280501", "姫路", "姫路"),
    "嚴島神社": ("hiroshima/A3402/A340202", "宮島", "宮島口"),
    "厳島神社": ("hiroshima/A3402/A340202", "宮島", "宮島口"),
    "itsukushima": ("hiroshima/A3402/A340202", "宮島", "宮島口"),
    "이츠쿠시마": ("hiroshima/A3402/A340202", "宮島", "宮島口"),
}

def landmark_info(area):
    """Mapping disclosure for a landmark --area, else None."""
    if not area: return None
    key = area.strip()
    key = _SPELLINGS.get(key.lower(), key)
    hit = LANDMARKS.get(key) or LANDMARKS.get(key.lower())
    if not hit: return None
    return {"landmark": key, "area_path": hit[0], "area_name": hit[1],
            "nearest_station": hit[2]}

_AREA_PATH_RE = re.compile(r"^[a-z]+(?:/A\d{4}(?:/A\d{6})?)?$")

def same_name(area):
    """The places a shared name can mean, or an empty tuple when it means one place."""
    name = _STATION.sub("", (area or "").strip()).lower()
    return next((choices for names, choices in _SAME_NAME.items() if name in names), ())


def require_one_place(area):
    """Stop before any request when the name is shared, and tell the host what to ask."""
    choices = same_name(area)
    if choices:
        error = ValueError(f"{area} is the name of more than one place")
        error.payload = {"error": str(error), "choices": choices, "next_step":
                         "Ask the user which one, with these choices as options. Then run the same command "
                         "with the chosen name in a new directory."}
        raise error


def area_path(area):
    if not area: return None
    area = area.strip()
    if "/" in area:  # explicit code path, e.g. tokyo/A1301/A130101; validated
        return area.strip("/") if _AREA_PATH_RE.match(area.strip("/")) else None
    area = _SPELLINGS.get(area.lower()) or _SPELLINGS.get(_STATION.sub("", area).lower(), area)
    hit = AREA_PATHS.get(area) or AREA_PATHS.get(area.lower())
    if hit: return hit
    lm = landmark_info(area)
    if lm: return lm["area_path"]
    ward = _WARDS.get(_TOKYO.sub("", area)) or _CITY_WARDS.get(area)
    if ward: return ward
    if area.endswith("市") and area[:-1] in AREA_PATHS: return AREA_PATHS[area[:-1]]  # 大阪市
    # A station stands for the area around it, but never for a whole prefecture.
    around = AREA_PATHS.get(_STATION.sub("", area).lower())
    return around if around and "/" in around else None
