"""One cuisine list for every provider.

The first word is Japanese, because text-search providers need it. The rest are
words travellers say and labels providers print. A word must name one cuisine
only: leave out anything a cook could read two ways.
"""
import unicodedata

CUISINES = {
    "sushi": ("寿司", "鮨", "壽司", "寿司店", "스시", "초밥"),
    "ramen": ("ラーメン", "拉麵", "拉面", "拉麵/沾麵", "라멘"),
    "yakiniku": ("焼肉", "焼き肉", "燒肉", "烧肉", "日式燒肉", "야키니쿠"),
    "yakitori": ("焼鳥", "焼き鳥", "やきとり", "燒鳥", "烧鸟", "烤雞肉串", "烤鸡肉串", "야키토리"),
    "korean": ("韓国料理", "韓國料理", "韩国料理", "korean food", "한국요리"),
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
    "italian": ("イタリアン", "義大利料理", "意大利料理", "義式料理", "italian food"),
    "washoku": ("和食", "日本料理", "日餐", "日式料理", "japanese", "일식"),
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
    "chinese": ("中華料理", "中華", "中餐", "中國菜", "中国菜", "中菜", "chinese food", "중화요리"),
    "hamburg_steak": ("ハンバーグ", "漢堡排", "汉堡排", "hamburg steak", "hamburgersteak", "함박스테이크"),
    "hamburger": ("ハンバーガー", "漢堡", "汉堡", "burger", "햄버거"),
    "bistro": ("ビストロ", "法式小酒館", "法式小酒馆"),
    "bar": ("バー", "酒吧", "바"),
    "buffet": ("ビュッフェ", "バイキング", "自助餐", "西式自助餐", "viking", "뷔페"),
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
