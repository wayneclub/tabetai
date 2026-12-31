"""One cuisine list for every provider.

The first word is Japanese, because text-search providers need it. The rest are
words travellers say and labels providers print. A word must name one cuisine
only: leave out anything a cook could read two ways.
"""
import re
import unicodedata

CUISINES = {
    "sushi": ("寿司", "寿し", "鮨", "壽司", "板前壽司", "板前寿司", "寿司店", "스시", "초밥"),
    "ramen": ("ラーメン", "拉麵", "拉面", "拉麵/沾麵", "라멘"),
    "yakiniku": ("焼肉", "焼き肉", "燒肉", "烧肉", "日式燒肉", "야키니쿠"),
    "yakitori": ("焼鳥", "焼き鳥", "やきとり", "燒鳥", "烧鸟", "烤雞肉串", "烤鸡肉串", "야키토리"),
    "korean": ("韓国料理", "韓國料理", "韩国料理", "韓國菜", "韩国菜", "韓式料理", "韓式餐廳", "korean food", "한국요리"),
    "gyutan": ("牛タン", "牛たん", "牛舌", "beef tongue", "규탄"),
    "churrasco": ("シュラスコ", "巴西烤肉", "巴西燒肉"),
    "jingisukan": ("ジンギスカン", "成吉思汗", "成吉思汗烤羊肉", "蒙古烤肉", "genghis khan", "징기스칸"),
    "seafood": ("海鮮", "魚介", "海鲜", "해산물"),
    "nabe": ("鍋", "鍋物", "火鍋", "火锅", "日式火鍋", "日式火锅", "hot pot", "hotpot", "나베"),
    "shabu": ("しゃぶしゃぶ", "涮涮鍋", "涮涮锅", "shabu-shabu", "shabu shabu", "syabusyabu", "샤브샤브"),
    "sukiyaki": ("すき焼き", "壽喜燒", "寿喜烧", "壽喜鍋", "스키야키"),
    "crab": ("かに", "カニ", "蟹", "螃蟹", "게요리"),
    "dessert": ("スイーツ", "甜點", "甜点", "甜食", "甜品", "sweets", "디저트"),
    "izakaya": ("居酒屋", "居酒屋 (酒館)", "이자카야"),
    "cafe": ("カフェ", "咖啡廳", "咖啡厅", "咖啡店", "咖啡館", "카페"),
    "steak": ("ステーキ", "牛排", "스테이크"),
    "italian": ("イタリアン", "義大利料理", "意大利料理", "意大利菜", "義大利菜", "義式料理", "イタリア料理", "italian food"),
    "washoku": ("和食", "日本料理", "日餐", "日式料理", "日本菜", "日料", "日本餐廳", "日式餐廳", "japanese", "일식"),
    "teppanyaki": ("鉄板焼き", "鉄板焼", "鐵板燒", "铁板烧", "철판구이"),
    "tempura": ("天ぷら", "天麩羅", "天婦羅", "天妇罗", "덴푸라", "튀김"),
    "tonkatsu": ("とんかつ", "炸豬排", "炸猪排", "豬排", "돈카츠"),
    "udon": ("うどん", "烏龍麵", "乌冬面", "烏冬麵", "우동"),
    "soba": ("そば", "蕎麦", "蕎麥麵", "荞麦面", "소바"),
    "unagi": ("うなぎ", "鰻", "鰻魚", "鳗鱼", "鰻魚飯", "鳗鱼饭", "eel", "장어"),
    "curry": ("カレー", "咖哩", "咖喱", "카레"),
    "gyoza": ("餃子", "ギョーザ", "饺子", "煎餃", "日式煎餃", "gyouza", "교자"),
    "okonomiyaki": ("お好み焼き", "お好み焼", "大阪燒", "大阪烧", "御好燒", "什錦燒", "広島焼き", "廣島燒", "오코노미야키"),
    "monjayaki": ("もんじゃ焼き", "もんじゃ", "文字燒", "文字烧", "monja", "monjya", "몬자야키"),
    "kushiage": ("串揚げ", "串カツ", "炸串", "串炸", "kushikatsu", "쿠시카츠"),
    "motsunabe": ("もつ鍋", "大腸火鍋", "牛腸鍋", "內臟鍋", "牛肠锅", "motsu", "모츠나베"),
    "chinese": ("中華料理", "中国料理", "中華", "中餐", "中國菜", "中国菜", "中菜", "閩菜 (福建)", "潮州菜", "滬菜 (上海)", "chinese food", "중화요리"),
    "hamburg_steak": ("ハンバーグ", "漢堡排", "汉堡排", "hamburg steak", "hamburgersteak", "함박스테이크"),
    "hamburger": ("ハンバーガー", "漢堡", "汉堡", "burger", "햄버거"),
    "bistro": ("ビストロ", "法式小酒館", "法式小酒馆"),
    "bar": ("バー", "酒吧", "바"),
    "cocktail_bar": ("カクテルバー", "カクテル", "調酒", "调酒", "調酒吧", "调酒吧", "雞尾酒", "鸡尾酒", "雞尾酒吧", "鸡尾酒吧", "cocktail",
                     "cocktails", "cocktail bar", "オーセンティックバー", "칵테일", "칵테일바"),
    "whisky_bar": ("ウイスキーバー", "ウイスキー", "威士忌", "威士忌酒吧", "威士忌吧", "whisky", "whiskey", "whisky bar", "whiskey bar", "위스키", "위스키바"),
    "wine_bar": ("ワインバー", "ワイン", "葡萄酒酒吧", "葡萄酒吧", "葡萄酒", "紅酒吧", "红酒吧", "wine", "wine bar", "와인", "와인바"),
    "beer_bar": ("ビアバー", "クラフトビール", "ビアホール", "啤酒酒吧", "啤酒吧", "啤酒屋", "精釀啤酒", "精酿啤酒", "精釀", "精酿", "啤酒", "craft beer", "beer",
                 "beer bar", "ビール", "수제맥주", "맥주집"),
    "sake_bar": ("日本酒バー", "日本酒", "日本酒酒吧", "日本酒吧", "清酒", "清酒吧", "sake", "sake bar", "사케", "사케바"),
    "shochu_bar": ("焼酎バー", "焼酎", "燒酎", "烧酎", "燒酎吧", "烧酎吧", "燒酒酒吧", "shochu", "shochu bar", "쇼추바"),
    "pub": ("パブ", "英式酒吧", "英式酒館", "英式酒馆", "펍"),
    "standing_bar": ("立ち飲み", "立飲", "立饮", "立飲酒吧", "立吞", "站著喝", "standing bar", "선술집"),
    "dining_bar": ("ダイニングバー", "餐酒吧", "餐酒館", "餐酒馆", "dining bar", "다이닝바"),
    "oden": ("おでん", "關東煮", "关东煮", "黑輪", "오뎅", "어묵탕"),
    "robatayaki": ("炉端焼き", "ろばた焼き", "炉ばた焼き", "爐端燒", "炉端烧", "robata", "로바타야키"),
    "fugu": ("ふぐ", "河豚", "河豚料理", "てっちり", "てっさ", "blowfish", "복어"),
    "oyster": ("牡蠣", "かき", "カキ", "生蠔", "生蚝", "牡蛎", "oysters", "굴"),
    "kaiseki": ("懐石料理", "懐石", "会席料理", "会席", "懷石料理", "懷石", "怀石料理", "가이세키"),
    # A set course by the chef, at a counter: sushi most often, but also kaiseki or tempura.
    "omakase": ("おまかせ", "無菜單料理", "无菜单料理", "無菜單", "无菜单", "板前料理", "chef's choice", "오마카세"),
    "kappo": ("割烹", "割烹料理", "갓포"),
    "conveyor_sushi": ("回転寿司", "迴轉壽司", "回轉壽司", "回转寿司", "kaiten sushi", "회전초밥"),
    "kaisendon": ("海鮮丼", "海鮮蓋飯", "海鲜盖饭", "seafood bowl", "카이센동"),
    "anago": ("あなご", "穴子", "星鰻", "星鳗", "conger eel", "붕장어"),
    "kamameshi": ("釜飯", "釜饭", "가마메시"),
    "kushiyaki": ("串焼き", "串燒", "串烧", "꼬치구이"),
    "horumon": ("ホルモン", "烤內臟", "烤内脏", "내장구이"),
    "mizutaki": ("水炊き", "博多水炊鍋", "水炊鍋", "미즈타키"),
    "chanko": ("ちゃんこ鍋", "相撲火鍋", "相扑火锅", "chanko nabe", "창코나베"),
    "okinawan": ("沖縄料理", "沖繩料理", "冲绳料理", "okinawa food", "오키나와 요리"),
    "obanzai": ("おばんざい", "京都家常菜", "오반자이"),
    "kyoto_cuisine": ("京料理", "京都料理", "교토 요리"),
    "tofu": ("豆腐料理", "豆腐", "두부 요리"),
    "hoto": ("ほうとう", "餺飥", "餺飥麵", "houtou", "호토"),
    "takoyaki": ("たこ焼き", "章魚燒", "章鱼烧", "章魚小丸子", "타코야키"),
    "yakisoba": ("焼きそば", "日式炒麵", "日式炒面", "야키소바"),
    "champon": ("ちゃんぽん", "強棒麵", "强棒面", "나가사키 짬뽕"),
    "tsukemen": ("つけ麺", "沾麵", "蘸面", "츠케멘"),
    "teishoku": ("定食", "日式定食", "定食屋", "정식"),
    "yoshoku": ("洋食", "日式洋食", "西式料理", "경양식"),
    "omurice": ("オムライス", "蛋包飯", "蛋包饭", "오므라이스"),
    "french": ("フレンチ", "フランス料理", "法國料理", "法国料理", "法式料理", "法國菜", "法国菜", "french food", "프랑스 요리"),
    "spanish": ("スペイン料理", "西班牙料理", "西班牙菜", "spain", "스페인 요리"),
    "pasta": ("パスタ", "義大利麵", "意大利面", "파스타"),
    "pizza": ("ピザ", "ピッツァ", "披薩", "比萨", "披萨", "피자"),
    "german": ("ドイツ料理", "德國料理", "德国料理", "德式料理", "독일 요리"),
    "russian": ("ロシア料理", "俄羅斯料理", "俄罗斯料理", "俄式料理", "러시아 요리"),
    "hawaiian": ("ハワイ料理", "ハワイアン", "夏威夷料理", "하와이 요리"),
    "mexican": ("メキシコ料理", "墨西哥料理", "墨西哥菜", "멕시코 요리"),
    "taiwanese": ("台湾料理", "台灣料理", "臺灣料理", "台灣菜", "台湾菜", "台菜", "대만 요리"),
    "sichuan": ("四川料理", "川菜", "四川菜", "szechuan", "쓰촨 요리"),
    "cantonese": ("広東料理", "廣東料理", "粵菜", "粤菜", "粵菜 (廣東)", "广东菜", "광둥 요리"),
    "shanghai": ("上海料理", "上海菜", "shanghainese", "상하이 요리"),
    "beijing": ("北京料理", "北京菜", "베이징 요리"),
    "dimsum": ("飲茶", "点心", "點心", "港式飲茶", "港式点心", "dim sum", "yum cha", "딤섬"),
    "thai": ("タイ料理", "泰式料理", "泰國料理", "泰国料理", "泰國菜", "泰国菜", "thai food", "태국 요리"),
    "vietnamese": ("ベトナム料理", "越南料理", "越南菜", "베트남 요리"),
    "indian": ("インド料理", "印度料理", "印度菜", "인도 요리"),
    "indonesian": ("インドネシア料理", "印尼料理", "인도네시아 요리"),
    "singaporean": ("シンガポール料理", "新加坡料理", "싱가포르 요리"),
    "turkish": ("トルコ料理", "土耳其料理", "터키 요리"),
    "soup_curry": ("スープカレー", "湯咖哩", "汤咖喱", "soup curry", "수프카레"),
    "gibier": ("ジビエ", "ジビエ料理", "野味", "野味料理", "game meat", "지비에"),
    "creative": ("創作料理", "創意料理", "创意料理", "창작 요리"),
    "kissaten": ("喫茶店", "日式老咖啡館", "昭和咖啡廳", "킷사텐"),
    "cake": ("ケーキ", "蛋糕", "케이크"),
    "pancakes": ("パンケーキ", "鬆餅", "松饼", "pancake", "팬케이크"),
    "bakery": ("パン", "パン屋", "麵包", "麵包店", "面包店", "bread", "빵집"),
    "afternoon_tea": ("アフタヌーンティー", "英式下午茶", "afternoon tea", "애프터눈 티"),
    "karaage": ("唐揚げ", "からあげ", "日式炸雞", "日式炸鸡", "日式炸雞塊", "가라아게"),
    "sashimi": ("刺身", "お刺身", "生魚片", "生鱼片", "사시미"),
    "beer_garden": ("ビアガーデン", "啤酒花園", "啤酒花园", "비어가든"),
    "coffee": ("コーヒースタンド", "コーヒー", "珈琲", "咖啡攤", "咖啡", "手沖咖啡", "手冲咖啡", "精品咖啡", "スペシャルティコーヒー", "coffee shop", "coffee stand",
               "specialty coffee", "커피"),
    "bubble_tea": ("タピオカ", "タピオカミルクティー", "珍珠奶茶", "珍奶", "奶茶", "奶茶店", "手搖飲", "手摇饮", "手搖飲料", "手搖杯", "ミルクティー", "中国茶ミルクティー",
                   "bubble tea", "boba", "milk tea", "버블티", "밀크티"),
    "tea": ("ティースタンド", "茶攤", "茶館", "茶馆", "茶飲", "茶饮", "tea house", "tea stand", "찻집"),
    "matcha": ("抹茶", "抹茶カフェ", "抹茶店", "抹茶咖啡廳", "抹茶咖啡厅", "말차"),
    "japanese_tea": ("日本茶", "日本茶カフェ", "煎茶", "japanese tea", "green tea", "일본차"),
    "black_tea": ("紅茶", "紅茶専門店", "紅茶專賣店", "红茶", "英式紅茶", "tea room", "홍차"),
    "juice": ("ジューススタンド", "フルーツジュース", "果汁吧攤", "果汁", "鮮榨果汁", "鲜榨果汁", "juice bar", "주스"),
    "kanmi": ("甘味処", "甘味處", "日式甜品店", "日式甜點店", "日式甜点店", "간미도코로"),
    "buffet": ("ビュッフェ", "バイキング", "自助餐", "西式自助餐", "viking", "뷔페"),
}
# Too wide to say what a dish is: 日本料理 fits most of them.
BROAD = frozenset({"washoku", "seafood", "dessert", "izakaya", "cafe", "bar", "creative", "buffet"})
# Platforms often print only the wider kind: a whisky bar is a 酒吧, a matcha cafe a 咖啡店.
_BARS = frozenset({"bar", "cocktail_bar", "whisky_bar", "wine_bar", "beer_bar", "sake_bar", "shochu_bar", "pub"})
_CAFES = frozenset({"cafe", "kissaten", "coffee", "tea", "matcha", "japanese_tea", "black_tea", "kanmi"})
LABELLED_AS = {
    "omakase": frozenset({"sushi", "kaiseki", "kappo", "tempura"}),
    "bar": _BARS, "cocktail_bar": frozenset({"bar"}), "cafe": _CAFES,
    # Tabelog's own labels, too vague as search words: a user's 咖啡館 is any cafe, and a 食堂 any place to eat.
    "pub": frozenset({"pub", "酒館"}), "kissaten": frozenset({"咖啡館"}), "teishoku": frozenset({"食堂"}),
    "beer_garden": frozenset({"啤酒屋"}), "horumon": frozenset({"內臟類"}), "mizutaki": frozenset({"雞肉鍋"}),
    "dessert": frozenset({"cake", "kanmi", "pancakes", "甜食", "西式甜點", "日式點心", "日式甜點店", "水果聖代", "意式冰淇淋", "冰淇淋", "刨冰"}),
    # Naver's own categories for 고기집. It names the meat, never the grill.
    "korean_bbq": frozenset({"肉類", "肉类", "肉料理", "豬肉料理", "猪肉料理", "烤牛肉", "牛腸", "牛肠", "皺腸", "皱肠",
                             "육류", "고기요리", "돼지고기구이", "소고기구이", "곱창", "막창"}),
    "yakisoba": frozenset({"炒麵"}), "champon": frozenset({"什錦麵"}),
}
# The kind a platform prints when it has no category for the cuisine: Tabelog files 懐石 under 日本料理.
WIDER = {**dict.fromkeys(("kaiseki", "kappo", "kyoto_cuisine", "obanzai"), "washoku"),
         **dict.fromkeys(("cantonese", "shanghai", "beijing", "sichuan"), "chinese"),
         "whisky_bar": "bar", "curry": "indian", **dict.fromkeys(("coffee", "matcha", "japanese_tea", "black_tea"), "cafe")}
# Dishes of a Japanese kitchen. Abroad a platform files them all under 日本菜 or "Japanese".
JAPANESE = frozenset({
    "sushi", "ramen", "yakiniku", "yakitori", "shabu", "sukiyaki", "izakaya", "teppanyaki", "tempura", "tonkatsu", "udon", "soba",
    "unagi", "okonomiyaki", "monjayaki", "kushiage", "motsunabe", "oden", "robatayaki", "fugu", "kaisendon", "anago", "kamameshi",
    "kushiyaki", "takoyaki", "tsukemen", "sashimi", "karaage"})
# A kitchen of one country other than Japan.
FOREIGN = frozenset({
    "korean", "chinese", "sichuan", "cantonese", "shanghai", "beijing", "dimsum", "taiwanese", "thai", "vietnamese", "indian",
    "indonesian", "singaporean", "turkish", "italian", "french", "spanish", "german", "russian", "mexican", "hawaiian"})
# Shops for a break and not for a meal. A platform's label for one of them may have no cuisine of its own.
_SWEET_SHOPS = frozenset("dessert kanmi cake pancakes bakery afternoon_tea bubble_tea juice matcha".split())
_SWEET_LABELS = frozenset("意式冰淇淋 ジェラート 젤라또 gelato 刨冰 かき氷 빙수 水果聖代 甜甜圈 可麗餅 クレープ 日式點心 日式甜點店 甜食 甜点 甜品\n                          巧克力 朱古力 チョコレート 초콜릿 chocolate "
                          "冰淇淋 アイスクリーム 아이스크림 和菓子 日式甜點 西式甜點 洋菓子 patisserie 베이커리".split())
DRINK_PLACES = _BARS | _CAFES | {"standing_bar", "dining_bar", "bubble_tea", "juice"}
# The drink itself, for a keyword: "wine" asks for the drink, not for shops called wine bar.
_DRINKS = {
    "cocktail_bar": "カクテル", "whisky_bar": "ウイスキー", "wine_bar": "ワイン", "beer_bar": "ビール", "sake_bar": "日本酒",
    "shochu_bar": "焼酎", "coffee": "コーヒー", "bubble_tea": "タピオカ",
}
_IDS = {word: name for name, words in CUISINES.items() for word in (name, *words)}


def cuisine_id(text):
    """The cuisine a word names, or the word unchanged when it is not in the list."""
    if not text:
        return text
    return _IDS.get(" ".join(unicodedata.normalize("NFKC", text).casefold().split()), text.strip())


def japanese_word(text):
    """What to type into a Japanese text search for this cuisine."""
    words = CUISINES.get(cuisine_id(text))
    return words[0] if words else text


def japanese_keyword(text):
    """The same for a free keyword. A Japanese word stays as typed."""
    if text and any("\u3041" <= c <= "\u30ff" for c in text):
        return text
    return _DRINKS.get(cuisine_id(text)) or japanese_word(text)


# Cuisines that are one dish to order, so a course that names it is the one the user means.
_ONE_DISH = set("""gyutan churrasco jingisukan nabe shabu sukiyaki crab teppanyaki tempura tonkatsu udon soba unagi curry gyoza
    okonomiyaki monjayaki kushiage motsunabe hamburg_steak hamburger oden fugu oyster anago kamameshi horumon mizutaki chanko
    hoto takoyaki yakisoba champon tsukemen omurice pizza soup_curry karaage sashimi kaisendon dimsum afternoon_tea""".split())


def dish_names(cuisine):
    """The names of a cuisine that is one dish, such as sukiyaki. Empty for the others."""
    return tuple(w for w in CUISINES[cuisine] if not (w.isascii() and len(w) < 4)) if cuisine in _ONE_DISH else ()


def sweet_shop(label):
    """Whether a platform's label names a shop for bread, cake or a sweet drink. Nobody means that by "dinner"."""
    return cuisine_id(label) in _SWEET_SHOPS or (label or "").strip().casefold() in _SWEET_LABELS


# What people say when they ask, never a platform's label: a label "Meat" is no yakiniku shop, but a wish for 고기 is.
_ASKED = {word: cuisine for cuisine, words in {
    "yakiniku": "烤肉 bbq barbecue 고기 고깃집 고기집 wagyu 和牛 와규", "korean": "한식 韓式 韩式 韓食", "chinese": "중식 中式 中菜",
    "washoku": "日式 日料 日本料裡 高級日料 일식 和風", "yoshoku": "양식 western", "italian": "義式 意式 이탈리안", "thai": "泰式 태국음식",
    "tonkatsu": "돈까스 돈가스 炸豬排飯 豬排飯", "sashimi": "회 생선회", "seafood": "fish 魚 鱼 魚料理 생선", "izakaya": "술집 선술집", "mizutaki": "水炊",
    "karaage": "炸雞 炸鸡 치킨 닭튀김", "cafe": "brunch 早午餐 브런치 ブランチ breakfast 早餐 朝食 朝ごはん 아침식사 モーニング", "dessert": "donuts donut 甜甜圈 ドーナツ",
    "gyutan": "규탄 우설", "french": "法式", "spanish": "西班牙式", "vietnamese": "越式 베트남음식", "indian": "印式",
}.items() for word in words.split()}
_SHOP = re.compile(r"(?:餐廳|餐厅|專賣店|专卖店|専門店|料理店|屋さん|店|屋|집| restaurants?| shops?| places?)$", re.I)


def asked_cuisine(text):
    """The cuisine that a guest's own word asks for, or the word unchanged."""
    if not text:
        return text
    word = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
    for spelling in (word, _SHOP.sub("", word)):
        found = _ASKED.get(spelling) or cuisine_id(spelling)
        if found in CUISINES:
            return found
    return cuisine_id(text)
