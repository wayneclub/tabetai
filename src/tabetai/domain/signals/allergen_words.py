"""Allergens as menus outside Japan name them, for a match inside a longer name (새우튀김).

A word is listed only when it says the food itself. Short ones that hide in other words are left out or written with
their neighbour: หมู stands alone, "นม" is inside ขนม (a snack), "lait" inside laitue (lettuce)."""
import re

_LISTED = {
    "shrimp": "虾|蝦仁|虾仁|明蝦|새우|กุ้ง|crevette|gambas|camarón|camaron|camarão|gamberi|gambero|gamberett|garnele|tôm|udang",
    "crab": "螃蟹|大閘蟹|꽃게|게살|대게|홍게|게장|킹크랩|크랩케이크|ปู|crabe|cangrejo|granchio|taschenkrebs|bún riêu|kepiting|ketam|caranguejo",
    "shellfish": "贝|蛤|蜆|蚬|蚵|蠔|蚝|鮑|鲍|孔雀蛤|淡菜|アワビ|あわび|ムール|조개|홍합|전복|가리비|바지락|꼬막|석화|굴전|생굴|굴국|หอย|huître|huitre|"
                 "moules|palourde|coquille|mejill|almeja|vongole|cozze|ostriche|muscheln|austern|hàu|nghêu|kerang|tiram|mussel|abalone",
    "fish": "鱼|鰻|鳗|鱈|鳕|鯛|鯖|鯡|鰹|うなぎ|かつお|しめさば|생선|연어|참치|고등어|장어|광어|멸치|어묵|명란|ปลา|poisson|saumon|pescado|salmón|salmon|"
            "atún|bacalao|bacalhau|pesce|tonno|branzino|fischgericht|lachs|forelle|cá |ikan|peixe|tuna|anchov|unagi",
    "peanut": "ピーナツ|沙嗲|沙爹|땅콩|ถั่วลิสง|cacahu|arachide|erdnuss|erdnuß|amendoim|đậu phộng|kacang tanah|satay",
    "egg": "鸡蛋|オムレツ|オムライス|マヨネーズ|美乃滋|계란|달걀|지단|ไข่|œuf|oeuf|huevo|uova|uovo|rührei|spiegelei|trứng|telur|ovos|"
           "omelet|frittata|mayonnaise",
    "milk": "バター|クリーム|ヨーグルト|奶油|奶酪|乳酪|芝士|起士|黃油|黄油|優格|酸奶|鮮奶|鲜奶|우유|치즈|버터|크림|นมสด|ชีส|fromage|au lait|beurre|"
            "crème|queso|leche|mantequilla|formaggio|latte|mozzarella|burrata|parmigian|mascarpone|ricotta|käse|milch|sahne|"
            "queijo|manteiga|phô mai|keju|susu|butter|cream|yogurt|yoghurt",
    "wheat": "面包|面条|拉面|餃|饺|ラーメン|パスタ|ピザ|밀가루|국수|우동|라멘|라면사리|신라면|떡라면|만두|파스타|피자|빵|บะหมี่|ขนมปัง|farine|harina|farina|weizen|bánh mì|"
             "ramen|udon|pasta|pizza|bread|noodle",
    "soy": "酱油|豆漿|豆浆|味噌|みそ汁|みそラーメン|納豆|纳豆|枝豆|毛豆|두부|간장|된장|เต้าหู้|soja|đậu hũ|đậu phụ|kedelai|tempeh|edamame|miso soup",
    "sesame": "香油|麻油|麻醬|麻酱|참깨|참기름|깨소금|sésame|sésamo|sesamo|ajonjol|sesamöl|wijen|tahini|hummus",
    "nuts": "坚果|腰果|榛果|開心果|开心果|松子|夏威夷豆|ピスタチオ|カシュー|견과|호두|아몬드|캐슈|피스타치오|noisette|amande|pistach|pistacch|"
            "nueces|avellana|almendra|nocciol|mandorl|haselnuss|walnuss|hazelnut|pecan|macadamia|praline|marzipan|hạt điều|เม็ดมะม่วง",
    "beef": "牛腩|牛腱|牛肚|牛筋|牛丼|牛尾|牛排|ビーフ|소고기|쇠고기|한우|육회|차돌|เนื้อวัว|bœuf|boeuf|ternera|manzo|rindfleisch|phở bò|"
            "thịt bò|bún bò|daging sapi|brisket|bistecca|entrecôte",
    "pork": "叉燒|叉烧|滷肉|卤肉|排骨|培根|火腿|香腸|香肠|チャーシュー|ベーコン|돼지|삼겹|족발|보쌈|베이컨|หมู|de porc|cerdo|maiale|prosciutto|jamón|"
            "schwein|thịt heo|thịt lợn|babi guling|bacon|chorizo",
    "chicken": "チキン|手羽|닭|치킨|삼계탕|ไก่|poulet|pollo|hähnchen|thịt gà|cơm gà|phở gà|ayam|frango",
    "buckwheat": "메밀|막국수|냉면|sarrasin|sarraceno|saraceno|buchweizen",
}
_CRUSTACEAN = "龍蝦|龙虾|小龍蝦|가재|랍스터|homard|langoustine|bogavante|langosta|aragosta|astice|hummerkrabben"
_SEAFOOD = ("海鲜|花枝|魷魚|鱿鱼|章魚|章鱼|小卷|透抽|墨魚|墨鱼|海膽|海胆|오징어|낙지|문어|쭈꾸미|주꾸미|해물|해산물|ปลาหมึก|อาหารทะเล|ซีฟู้ด|calamar|pulpo|poulpe|polpo|"
            "tintenfisch|fruits de mer|marisco|frutti di mare|meeresfrüchte|hải sản|makanan laut")

ABROAD = {key: tuple(words.split("|")) for key, words in
          {**_LISTED, "crustacean": _CRUSTACEAN, "seafood": _SEAFOOD}.items()}

# Longer words that only contain a food's name.
NOT_THE_FOOD = re.compile(
    r"eggplants?|butternut|butterfish|butterfly|coconut (?:cream|milk)|crab apple|かき(?:氷|揚|あげ|混ぜ)|[貝贝]果|[寶宝][貝贝]|"
    r"魚香|鱼香|ココナッツ(?:ミルク|クリーム)|アーモンドミルク|豆乳クリーム|หมู่|ปู่|ไข่มุก|bayam|platters?|fortuna\w*", re.I)


def without_lookalikes(text):
    """The text with such words blanked out. Its length stays, so a position still points at the original."""
    return NOT_THE_FOOD.sub(lambda found: " " * len(found[0]), text)

# Buckwheat is not a named wheat or gluten ingredient. Keep it visible to
# the independent buckwheat allergy rule; only these grain rules mask it.
_WHEAT_LOOKALIKES = re.compile(r"buckwheat|buchweizen", re.I)


def without_wheat_lookalikes(text):
    return _WHEAT_LOOKALIKES.sub(lambda found: " " * len(found[0]), text)


def gluten_pattern(word):
    """Explicit gluten/grain name; English 'fryer' is not rye."""
    needle = re.escape(word)
    return rf"(?<![a-z]){needle}(?:s)?(?![a-z])" if word.isascii() else needle
