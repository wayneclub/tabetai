"""The kinds of food that listings print in Chinese or Japanese, in the guest's language."""
import re

# Names a listing uses | Japanese | Korean | English
_TABLE = """
居酒屋|居酒屋|이자카야|Izakaya
立飲,立飲居酒屋|立ち飲み|서서 마시는 술집|Standing bar
壽司,寿司,鮨,棒壽司|寿司|초밥|Sushi
迴轉壽司,回転寿司|回転寿司|회전초밥|Conveyor-belt sushi
燒肉,焼肉|焼肉|야키니쿠|Yakiniku
內臟類,ホルモン|ホルモン|호르몬(내장구이)|Offal grill
牛舌,牛タン|牛タン|규탄(우설)|Beef tongue
蒙古烤肉,ジンギスカン|ジンギスカン|징기스칸(양고기구이)|Lamb barbecue
日本料理,和食|日本料理|일식|Japanese
鄉土料理,郷土料理|郷土料理|향토 요리|Regional Japanese
懷石料理,懐石料理,懐石・会席料理,會席料理|懐石料理|가이세키|Kaiseki
割烹,割烹・小料理|割烹|갓포|Kappo
拉麵,ラーメン|ラーメン|라멘|Ramen
沾麵,つけ麺|つけ麺|츠케멘|Tsukemen
擔擔麵,担担麵,担々麺,乾擔擔麵|担々麺|탄탄멘|Dandan noodles
烏龍麵,うどん|うどん|우동|Udon
咖哩烏龍麵|カレーうどん|카레 우동|Curry udon
蕎麥麵,そば|そば|소바|Soba
炒麵,焼きそば|焼きそば|야키소바|Yakisoba
天婦羅,天ぷら|天ぷら|덴푸라|Tempura
炸豬排,とんかつ|とんかつ|돈카츠|Tonkatsu
炸串,串炸,串揚げ・串かつ|串カツ|쿠시카츠|Kushikatsu
炸雞,唐揚げ|唐揚げ|가라아게|Fried chicken
鰻魚,うなぎ|うなぎ|장어|Eel
大阪燒,お好み焼き|お好み焼き|오코노미야키|Okonomiyaki
文字燒,もんじゃ焼き|もんじゃ焼き|몬자야키|Monjayaki
章魚燒,たこ焼き|たこ焼き|타코야키|Takoyaki
鐵板燒,鉄板焼き|鉄板焼き|철판구이|Teppanyaki
烤雞肉串,烤雞串,焼鳥,焼き鳥|焼き鳥|야키토리|Yakitori
串燒,串焼き|串焼き|꼬치구이|Skewers
爐端燒,炉端焼き|炉端焼き|로바타야키|Robatayaki
雞肉料理,鳥料理|鳥料理|닭 요리|Chicken
豬肉料理,豚肉料理|豚料理|돼지고기 요리|Pork
牛肉料理|牛料理|소고기 요리|Beef
肉類料理,肉料理|肉料理|고기 요리|Meat
野味料理,ジビエ料理|ジビエ|지비에(야생 고기)|Game
牛排,ステーキ|ステーキ|스테이크|Steak
漢堡排,ハンバーグ|ハンバーグ|함박스테이크|Hamburg steak
漢堡,ハンバーガー|ハンバーガー|햄버거|Hamburgers
海鮮|海鮮|해산물|Seafood
螃蟹,かに|かに|게|Crab
河豚,ふぐ|ふぐ|복어|Fugu
牡蠣|牡蠣|굴|Oysters
火鍋,鍋,火鍋餐廳|鍋|전골|Hotpot
日式火鍋|鍋|전골|Hotpot
涮涮鍋,しゃぶしゃぶ,涮涮鍋餐廳|しゃぶしゃぶ|샤부샤부|Shabu-shabu
壽喜燒,すき焼き|すき焼き|스키야키|Sukiyaki
大腸火鍋,內臟鍋,もつ鍋|もつ鍋|모츠나베|Offal hotpot
關東煮,おでん|おでん|오뎅|Oden
蓋飯,丼飯,丼もの|丼もの|덮밥|Rice bowls
海鮮丼,海鮮蓋飯|海鮮丼|해산물 덮밥|Seafood rice bowls
食堂,定食|食堂|정식|Set meals
咖喱,咖哩,カレー|カレー|카레|Curry
印度咖哩|インドカレー|인도 카레|Indian curry
湯咖哩,スープカレー|スープカレー|수프 카레|Soup curry
餃子|餃子|교자|Gyoza
沖繩料理,沖縄料理|沖縄料理|오키나와 요리|Okinawan
豆腐料理|豆腐料理|두부 요리|Tofu
創新,創新料理,イノベーティブ|イノベーティブ|이노베이티브|Innovative
創作料理,創意料理|創作料理|창작 요리|Creative
洋食|洋食|경양식|Japanese-style Western
法式料理,法國料理,フランス料理,フレンチ|フレンチ|프렌치|French
義大利料理,義式料理,イタリアン,イタリア料理|イタリアン|이탈리안|Italian
義大利麵,パスタ|パスタ|파스타|Pasta
披薩,ピザ|ピザ|피자|Pizza
西班牙料理,スペイン料理|スペイン料理|스페인 요리|Spanish
美國料理|アメリカ料理|미국 요리|American
餐酒館,小酒館,ビストロ|ビストロ|비스트로|Bistro
中華料理,中式料理,中餐,中菜館,中華|中華料理|중화요리|Chinese
四川料理|四川料理|사천요리|Sichuan
粵菜,粵菜館,広東料理,廣東料理|広東料理|광둥요리|Cantonese
台灣菜,台灣料理,台湾料理|台湾料理|대만 요리|Taiwanese
韓國料理,韓国料理,韓國餐廳|韓国料理|한식|Korean
泰國料理,タイ料理|タイ料理|태국 요리|Thai
越南料理,ベトナム料理|ベトナム料理|베트남 요리|Vietnamese
印度料理,インド料理|インド料理|인도 요리|Indian
吃到飽,西式自助餐,ビュッフェ|ビュッフェ|뷔페|Buffet
酒吧,バー|バー|바|Bar
餐酒吧,ダイニングバー|ダイニングバー|다이닝 바|Dining bar
葡萄酒酒吧,ワインバー|ワインバー|와인 바|Wine bar
日本酒酒吧,日本酒バー|日本酒バー|사케 바|Sake bar
咖啡廳,咖啡店,カフェ|カフェ|카페|Cafe
喫茶店|喫茶店|킷사텐(옛 다방)|Kissaten
甜點,甜食,甜品店,甜品餐廳,スイーツ|スイーツ|디저트|Desserts
蛋糕,ケーキ|ケーキ|케이크|Cake
麵包,パン|パン|빵|Bakery
冰品飲料|かき氷・ドリンク|빙수·음료|Ices and drinks
早餐|朝食|아침 식사|Breakfast
"""
_COLUMN = {"ja": 1, "ko": 2, "en": 3}
_ROWS = [row.split("|") for row in _TABLE.strip().splitlines()]
_KINDS = {name: row for row in _ROWS for name in (*row[0].split(","), *row[1:])}
_UNREAD = {"ja": re.compile(r"[\u4e00-\u9fff]"), "ko": re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]"),
           "en": re.compile(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7a3]")}


def kind_name(label, lang):
    """One kind of food for a list that must not lose any: unknown ones stay as the listing has them."""
    return kinds_text(label, lang) or label


def kinds_text(text, lang):
    """A listing's kinds of food as a guest reads them. A kind without a known name in that language is left out."""
    if lang not in _COLUMN:
        return text
    shown = []
    for label in re.split(r"[,、，]", text or ""):
        label = label.strip()
        row = _KINDS.get(label) or _KINDS.get(re.sub(r"\s*[(（].*?[)）]$", "", label))
        if row:
            shown.append(row[_COLUMN[lang]])
        elif label and not (_UNREAD[lang].search(label) and not (lang == "ja" and re.search(r"[\u3040-\u30ff]", label))):
            shown.append(label)
    return ("、" if lang == "ja" else ", ").join(dict.fromkeys(shown))
