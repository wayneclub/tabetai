"""Area names people type, by Tabelog area.

Every code was read from the title or link text of Tabelog's own area page.
Codes do not follow the map (下北沢 is A131802, not A131801), so open
https://tabelog.com/<path>/ and check the title before adding one.
Names are lower case. A station suffix is handled by ``area_path``.
"""

AREA_NAMES = {
    # A city name means the city, not its prefecture.
    "kanagawa/A1401": ("橫濱", "横浜", "横滨", "yokohama", "요코하마"),
    "aichi/A2301": ("名古屋", "nagoya", "나고야"),
    "hokkaido/A0101": ("札幌", "sapporo", "삿포로"),
    "fukuoka/A4001": ("福岡", "福冈", "fukuoka", "후쿠오카"),
    "hyogo/A2801": ("神戶", "神戸", "神户", "kobe", "고베"),
    # Tokyo
    "tokyo/A1302/A130201": ("東京站", "東京駅", "东京站", "東京車站", "tokyo station", "도쿄역", "大手町", "otemachi"),
    "tokyo/A1302/A130202": ("日本橋", "日本桥", "nihonbashi", "니혼바시", "三越前"),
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
    "chiba/A1202/A120203": ("舞濱", "舞浜", "舞滨", "maihama", "마이하마", "浦安", "urayasu",
                            "東京迪士尼", "东京迪士尼", "tokyo disneyland", "tokyo disney resort"),
    "chiba/A1204/A120401": ("成田", "narita", "나리타"),
    "saitama/A1101/A110101": ("大宮", "大宫", "omiya", "오미야"),
    "saitama/A1103/A110303": ("川越", "kawagoe", "가와고에"),
    "tochigi/A0903/A090301": ("日光", "nikko", "닛코"),
    "kanagawa/A1401/A140101": ("橫濱站", "横浜駅", "横浜站", "横滨站", "橫濱車站", "yokohama station", "요코하마역"),
    "kanagawa/A1401/A140103": ("港未來", "港未来", "みなとみらい", "minato mirai", "미나토미라이"),
    "kanagawa/A1401/A140105": ("橫濱中華街", "横浜中華街", "横滨中华街", "yokohama chinatown", "요코하마 차이나타운"),
    "kanagawa/A1409/A140901": ("小田原", "odawara", "오다와라"),
    # Kansai
    "osaka/A2701/A270201": ("心齋橋", "心斎橋", "心斋桥", "shinsaibashi", "신사이바시"),
    "osaka/A2701/A270203": ("天王寺", "tennoji", "덴노지", "阿倍野", "abeno"),
    "osaka/A2701/A270301": ("新大阪", "shin-osaka", "shin osaka", "신오사카"),
    "kyoto/A2601/A260201": ("河原町", "kawaramachi", "가와라마치", "木屋町", "kiyamachi", "先斗町", "pontocho"),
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
}
