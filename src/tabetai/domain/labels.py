"""Tabelog's category labels in each language it prints, so that one word list can judge them all.

Collected by reading the same restaurants in every language: their labels come in the same order.
"""
import re
import unicodedata

# Traditional Chinese label: the same label in Simplified Chinese, English, Korean and Thai.
_SAME = {
    "居酒屋 (酒館)": ("居酒屋 (酒馆)", "Izakaya (Japanese style tavern)", "이자카야", "ร้านอิซากายะ",),
    "燒肉": ("烧肉", "Yakiniku (Japanese BBQ)", "야키니쿠", "ยากินิกุ",),
    "海鮮": ("海鲜", "Seafood", "해물", "시푸드", "อาหารทะเล",),
    "咖啡店": ("Cafe", "카페", "คาเฟ่",),
    "日本料理": ("Japanese Cuisine", "일본 요리", "อาหารญี่ปุ่น",),
    "烤雞肉串": ("烤鸡肉串", "Yakitori (Grilled chicken skewers)", "야키토리", "ยากิโทริ (ไก่ย่างสไตล์ญี่ปุ่น)",),
    "內臟類": ("内脏类", "Tripe", "내장구이", "เครื่องใน",),
    "餐酒吧": ("Dining bar", "다이닝 바", "ไดนิ่งบาร์",),
    "牛排": ("Steak", "스테이크", "สเต๊ก",),
    "義大利料理": ("意大利料理", "Italian", "이탈리안", "อาหารอิตาเลียน",),
    "涮涮鍋": ("涮涮锅", "Shabu shabu (Japanese hotpot)", "샤브샤브", "ชาบูชาบู",),
    "壽司": ("寿司", "Sushi", "스시(초밥)", "ซูชิ",),
    "中餐": ("Chinese", "중식", "อาหารจีน",),
    "壽喜燒": ("寿喜烧", "Sukiyaki (Japanese sweet soy hotpot)", "스키야키", "สุกี้ยากี้",),
    "拉麵": ("拉面", "Ramen", "라멘(라면)", "ราเมง",),
    "西式自助餐": ("Buffet", "뷔페", "บุฟเฟต์",),
    "牛舌": ("Gyutan (Beef tongue)", "우설", "ลิ้นวัว",),
    "葡萄酒酒吧": ("Wine bar", "와인바", "ไวน์บาร์",),
    "炸豬排": ("炸猪排", "Tonkatsu (Pork cutlet)", "돈까스", "ทงคัตสึ (หมูชุบเกล็ดขนมปังทอด)",),
    "法式小酒館": ("法式小酒馆", "Bistro", "비스트로", "บิสโทร",),
    "餐吧（西班牙風格餐吧）": ("Baru (Spanish style bar)", "바르", "บาร์สไตล์สเปน",),
    "泰式料理": ("Thai", "태국 요리", "อาหารไทย",),
    "蛋糕": ("Cake", "케이크", "เค้ก",),
    "酒吧": ("Bar", "바", "บาร์",),
    "西式料理": ("Yoshoku (Japanese style western cuisine)", "양식", "อาหารตะวันตก",),
    "餃子": ("饺子", "Dumpling", "교자", "เกี๊ยวซ่า",),
    "漢堡排": ("汉堡肉", "Hamburger steak", "함바그", "สเต๊กแฮมเบิร์ก",),
    "大阪燒": ("大阪烧", "Okonomiyaki (Japanese savory pancake)", "오코노미야키", "โอโคโนมิยากิ",),
    "螃蟹": ("Crab", "게", "ปู",),
    "創作料理": ("创作料理", "Creative", "창작 요리", "อาหารไอเดียใหม่",),
    "飲茶": ("饮茶", "얌차", "Dim sum & Yum cha", "ติ่มซำและชาจีน",),
    "點心": ("点心", "딤섬",),
    "法式料理": ("French", "프렌치", "อาหารฝรั่งเศส",),
    "日式火鍋": ("Nabe (Japanese hot pot)", "냄비요리", "หม้อไฟญี่ปุ่น",),
    "義大利麵": ("意大利面", "Pasta", "파스타", "พาสต้า",),
    "亞洲料理": ("亚洲菜", "Asian", "아시아", "อาหารเอเชีย",),
    "民族料理": ("民族菜肴", "Ethnic", "에스닉", "อาหารเอทนิก",),
    "鐵板燒": ("铁板烧", "Teppanyaki", "철판구이", "เทปปันยากิ",),
    "咖喱": ("Curry", "카레", "แกงกะหรี่",),
    "啤酒酒吧": ("Beer bar", "비어바", "บาร์เบียร์",),
    "日本酒酒吧": ("Japanese sake bar", "사케바(니혼슈바)", "บาร์สาเกญี่ปุ่น",),
    "雞肉料理": ("鸡肉料理", "Chicken dishes", "닭 요리", "เมนูเนื้อไก่",),
    "印度料理": ("Indian", "인도 요리", "อาหารอินเดีย",),
    "漢堡": ("汉堡", "Hamburger", "햄버거", "เบอร์เกอร์",),
    "爐端燒": ("炉端烧", "Robatayaki", "로바타야키", "โรบาตะยากิ",),
    "串燒": ("串烧", "Kushiyaki", "꼬치구이", "เมนูเสียบไม้ย่าง",),
    "文字燒": ("文字烧", "Monjyayaki", "몬자야키", "มอนจายากิ",),
    "食堂": ("Cafeteria", "식당", "โรงอาหาร",),
    "咖啡館": ("咖啡馆", "Kissa (Japanese coffee shop)", "다방", "ร้านกาแฟสไตล์ญี่ปุ่น",),
    "天婦羅": ("天妇罗", "Tempura", "덴푸라", "เทมปุระ",),
    "沾麵": ("沾面", "Tsukemen (Dipping noodles)", "쓰케멘(츠케멘)", "สึเคเมง (ราเมงแบบจุ่มซุป)",),
    "鬆餅": ("松饼", "Pancake", "팬케이크", "แพนเค้ก",),
    "披薩": ("披萨", "Pizza", "피자", "พิซซ่า",),
    "土耳其料理": ("Turkish", "터키 요리", "อาหารตุรกี",),
    "麵包": ("面包", "Bread", "빵", "ขนมปัง",),
    "台灣料理": ("台湾料理", "Taiwanese", "대만 요리", "อาหารไต้หวัน",),
    "豬肉涮涮鍋": ("猪肉涮涮锅", "Pork shabu shabu", "돼지 샤브", "ชาบูชาบูหมู",),
    "關東煮": ("关东煮", "Oden", "오뎅", "โอเด้ง",),
    "炒麵": ("炒面", "Stir-fried noodles", "야키소바", "ยากิโซบะ",),
    "大腸火鍋": ("大肠火锅", "Motsu-nabe", "내장전골", "มตสึนาเบะ (หม้อไฟเครื่องในวัว)",),
    "日式甜點店": ("日式甜点店", "Cafe featuring Japanese sweets", "칸미도코로(간미도코로)", "ร้านขนมญี่ปุ่น",),
    "日式點心": ("日式点心", "Japanese traditional sweets", "화과자", "ขนมญี่ปุ่น",),
    "西班牙料理": ("Spanish", "스페인 요리", "อาหารสเปน",),
    "油麵": ("油面", "Abura-soba", "아부라소바", "อาบุระโซบะ",),
    "拌麵": ("拌面", "Maze-soba", "마제소바", "มาเสะโซบะ",),
    "印度咖哩": ("Indian curry", "인도 카레", "แกงกะหรี่อินเดีย",),
    "小籠包": ("小笼包", "xiaolongbao", "샤오룽바오(소룡포)", "เสี่ยวหลงเปา",),
    "肉類料理": ("肉类料理", "Meat dishes", "육류 요리", "เมนูเนื้อ",),
    "鰻魚": ("鳗鱼", "Unagi (Eel)", "장어", "อุนางิ (ปลาไหลน้ำจืด)",),
    "甜食": ("Sweets", "과자", "ขนมหวาน",),
    "烏龍麵": ("乌冬面", "Udon (Wheat noodles)", "우동", "อุด้ง",),
    "運動酒吧": ("运动酒吧", "Sports bar", "스포츠 바", "บาร์เชียร์กีฬา",),
    "越南料理": ("Vietnamese", "베트남 요리", "อาหารเวียดนาม",),
    "茶攤": ("茶摊", "Tea stand", "홍차숍", "티스탠드", "ร้านชา",),
    "四川料理": ("Sichuan", "사천 요리", "อาหารเสฉวน",),
    "雞肉鍋": ("鸡肉锅", "Mizutaki", "미즈타키", "หม้อไฟมิซึทากิ (หม้อไฟซุปไก่)",),
    "蛋包飯": ("蛋包饭", "Omurice (Omelette rice)", "오므라이스", "ข้าวห่อไข่",),
    "蕎麥麵": ("荞麦面", "Soba (Buckwheat noodles)", "소바", "โซบะ",),
    "歐洲料理": ("欧洲料理", "European", "유럽 요리", "อาหารยุโรป",),
    "啤酒屋": ("Beer garden", "비어 가든", "ลานเบียร์",),
    "珍珠奶茶": ("Bubble tea (Boba tea)", "버블티", "ชาไข่มุก",),
    "炸串": ("Kushi-age (Deep-fried skewers)", "꼬치튀김", "ของทอดเสียบไม้",),
    "三明治": ("Sandwich", "샌드위치", "แซนด์วิช",),
    "生蠔吧": ("生蚝吧", "Oyster Bar", "오이스터 바", "บาร์หอยนางรม",),
    "河豚": ("Fugu (Pufferfish)", "복어", "ปลาปักเป้า",),
    "啤酒館": ("啤酒馆", "Beer hall", "비어 홀(호프)", "เบียร์ฮอลล์",),
    "德式料理": ("German", "독일 요리", "อาหารเยอรมัน",),
    "果汁吧攤": ("果汁吧摊", "Juice stand", "주스가게", "ร้านน้ำผลไม้",),
    "油炸食品": ("Deep-fried foods", "튀긴 음식", "ของทอด",),
    "星鰻": ("星鳗", "Anago (Conger eel)", "아나고", "อานาโกะ (ปลาไหลทะเล)",),
    "湯咖哩": ("汤咖哩", "Soup Curry", "수프 카레", "ซุปแกงกะหรี่",),
    "酒館": ("酒馆", "Pub", "퍼브", "ผับ",),
    "立飲": ("立饮", "Stand-up bar", "타치노미(선술집)", "ร้านยืนดื่ม",),
    "日式炸雞塊": ("日式炸鸡块", "Kara-age (Deep-fried chicken)", "가라아게", "คาราอาเกะ",),
    "俄式料理": ("Russian", "러시아 요리", "อาหารรัสเซีย",),
    "夏威夷料理": ("Hawaiian", "하와이 요리", "อาหารฮาวาย",),
    "肉包": ("Pork bun", "니쿠만", "ซาลาเปาไส้หมู",),
    "乾擔擔麵": ("干担担面", "Tantan-men without the broth", "시루나시탄탄멘", "บะหมี่ตันตันแบบแห้ง",),
    "海鮮蓋飯": ("海鲜盖饭", "Kaisen-don (Seafood bowl)", "가이센동(해물덮밥)", "ไคเซ็นด้ง (ข้าวหน้าอาหารทะเล)",),
    "章魚燒": ("章鱼烧", "Takoyaki (Octopus balls)", "타코야키", "ทาโกะยากิ",),
    "墨西哥料理": ("Mexican", "멕시코 요리", "อาหารเม็กซิกัน",),
    "中式點心": ("中式点心", "Chinese sweets", "중화과자", "ขนมสไตล์จีน",),
    "蒙古烤肉": ("Jingisukan (Grilled lamb)", "징기스칸", "เจงกิสข่าน (เนื้อแกะย่างสไตล์ญี่ปุ่น)",),
    "牡蠣": ("牡蛎", "Oyster", "굴", "หอยนางรม",),
    "回轉壽司": ("回转寿司", "Kaiten sushi (Conveyor belt sushi)", "회전스시(회전초밥)", "ซูชิสายพาน",),
    "野味料理": ("Wild game dishes", "지비에 요리", "เมนูเนื้อสัตว์ป่า",),
    "沖繩料理": ("冲绳料理", "Okinawa cuisine", "오키나와 요리", "อาหารโอกินาวะ",),
    "豆腐料理": ("Tofu dishes", "두부 요리", "เมนูเต้าหู้",),
    "什錦麵": ("什锦面", "Champon noodle soup", "짬뽕", "นางาซากิจัมปง",),
    "台灣拌麵": ("台湾拌面", "Taiwanese mixed noodles", "타이완 마제소바(대만 마제소바)", "บะหมี่คลุกสไตล์ไต้หวัน",),
    "新加坡料理": ("Singaporean", "싱가폴요리", "อาหารสิงคโปร์",),
    "可麗餅": ("可丽饼", "Crepe", "크레페", "เครป",),
    "法式薄餅": ("法式薄饼", "Galette", "갈레트", "กาเล็ตต์",),
    "韓國料理": ("韩国料理", "Korean", "한식", "อาหารเกาหลี",),
    "燒酒酒吧": ("烧酒酒吧", "Japanese shochu (Spirits) bar", "소주바(쇼추바)", "บาร์โชจูญี่ปุ่น",),
    "釜飯": ("釜饭", "Kamameshi", "가마솥 밥", "ข้าวอบหม้อร้อน",),
    "相撲火鍋": ("相扑火锅", "Chanko-nabe", "쟝코나베", "จังโกะนาเบะ",),
    "印尼料理": ("Indonesian", "인도네시아 요리", "อาหารอินโดนีเซีย",),
    "中式粥類": ("中式粥类", "Chinese rice porridge", "중국식 죽", "โจ๊ก",),
    "非洲料理": ("African", "아프리카 요리", "อาหารแอฟริกัน",),
    "咖啡攤": ("咖啡摊", "Coffee Stand", "커피숍", "คอฟฟี่สแตนด์",),
    "創新": ("创新", "Innovative", "이노베디부 요리", "อาหารแนวสร้างสรรค์",),
    "巴西烤肉": ("Churrasco", "슈하스코", "ชูร์ราสโก้",),
    "美國料理": ("美国料理", "American", "미국 요리", "อาหารอเมริกัน",),
    "意式冰淇淋": ("Gelato", "젤라토(젤라또)", "เจลาโต",),
    "冰淇淋": ("Ice cream", "아이스크림", "ไอศกรีม",),
    "担担麵": ("担担面", "Tantan-men (Spicy noodle soup)", "탄탄멘(탄탄면)", "บะหมี่ตันตันเมง (ราเมงน้ำรสเผ็ด)",),
    "郷土料理": ("乡土料理", "Regional Cuisine", "향토 요리", "อาหารท้องถิ่น",),
    "西式甜點": ("Sweets (Western style)", "양과자", "ขนมตะวันตก",),
    "餐廳": ("餐厅", "Restaurants", "레스토랑", "ร้านอาหาร",),
    "刨冰": ("Kakigori (Shaved ice)", "빙수", "น้ำแข็งไส",),
    "麵類": ("面类", "Noodles", "면류", "เมนูเส้น",),
    "火鍋": ("Chinese hot pot", "훠궈", "หม้อไฟจีน",),
    "烤雞雜串": ("烤鸡杂串", "Grilled tripe", "내장 구이", "เครื่องในย่าง",),
    "肉品餐吧": ("니쿠바르(고기바)",),
    "塔可": ("Tacos", "타코", "ทาโก้",),
    "銅鑼燒": ("铜锣烧", "Dorayaki (Japanese sweet pancake)", "도라야키", "โดรายากิ",),
    "天婦羅蓋飯": ("天妇罗盖饭", "Ten-don (Tempura bowl)", "덴동", "เท็นด้ง (ข้าวหน้าเทมปุระ)",),
    "沙威瑪": ("沙威玛", "Kebab", "케밥", "เคบับ",),
    "大福": ("Daifuku (Red bean paste rice cake)", "찹쌀떡(다이후쿠)", "ไดฟุกุ",),
    "炸豬排蓋飯": ("炸猪排盖饭", "Katsu-don (Pork cutlet bowl)", "가쓰동", "คัตสึด้ง (ข้าวหน้าหมูทอด)",),
    "餺飥": ("馎饦", "Houtou noodle soup", "호토", "โฮโต (อุด้งเส้นแบนต้มกับผัก)",),
    "冷麵": ("冷面", "Korean cold noodles", "บะหมี่เย็นสไตล์เกาหลี",),
    "牛肉料理": ("Beef dishes", "쇠고기 요리", "เมนูเนื้อวัว",),
    "烤肉": ("BBQ", "바베큐", "บาร์บีคิว",),
    "中東料理": ("中东料理", "Middle Eastern", "중동 요리", "อาหารตะวันออกกลาง",),
    "巧克力": ("Chocolate", "ช็อกโกแลต",),
    "可樂餅": ("可乐饼", "Croquette", "고로케", "โคร็อกเกะ",),
    "藥膳": ("药膳", "Medicinal", "약선", "อาหารบำรุงสุขภาพ",),
    "便當": ("便当", "Bento (Lunch box)", "도시락", "เบนโตะ",),
    "沖繩麵": ("冲绳面", "Okinawa noodle soup", "오키나와 소바", "โอกินาวะโซบะ",),
    "鯛魚燒": ("鲷鱼烧", "Taiyaki", "붕어빵", "ไทยากิ",),
    "大判燒": ("大判烧", "Obanyaki", "오방떡", "โอบันยากิ",),
    "尼泊爾料理": ("尼泊尔料理", "Nepalese", "네팔 요리", "อาหารเนปาล",),
    "水果聖代": ("水果圣代", "Fruit parlour", "후르츠 팔러", "คาเฟ่ผลไม้",),
    "咖哩烏龍麵": ("Curry Udon", "카레 우동", "อุด้งแกงกะหรี่",),
    "蓋飯": ("Donburi (Rice bowl)", "덮밥", "ดงบุริ (ข้าวหน้าต่างๆ)",),
    "炸豆丸子": ("Falafel", "파라펠", "ฟาลาเฟล",),
    "摩洛哥料理": ("Moroccan", "모로코 요리", "อาหารโมร็อกโก",),
    "鮟鱇魚": ("Monkfish", "아귀", "ปลาอังโกะ",),
    "馬肉料理": ("马肉料理", "Horse meat dishes", "말고기 요리", "เมนูเนื้อม้า",),
    "蔬菜料理": ("Vegetable dishes", "야채 요리", "เมนูผัก",),
    "小菜": ("델리카트슨", "กับข้าวพร้อมทาน",),
    "明石燒": ("아카시야키",),
    "芝士料理": ("Cheese dishes", "치즈 요리", "เมนูชีส",),
    "中南美料理": ("Latin American", "중남미 요리", "อาหารละตินอเมริกา",),
    "葡萄牙料理": ("Portuguese", "포르투갈 요리", "อาหารโปรตุเกส",),
    "雞翅": ("鸡翅", "Chicken wings", "ปีกไก่",),
    "軟冰淇淋": ("软冰淇淋", "Soft serve ice cream", "ไอศกรีมซอฟต์เสิร์ฟ",),
    "巴西料理": ("Brazilian", "브라질 요리", "อาหารบราซิล",),
    "炸牛排": ("Beef cutlet", "규카츠", "กิวคัตสี (เนื้อชุบเกล็ดขนมปังทอด)",),
    "飛鏢": ("飞镖", "다트",),
    "鱉": ("鳖", "Suppon (Soft-shell turtle)", "자라", "ตะพาบน้ำ",),
    "茶泡飯": ("오차즈케",),
    "飯糰": ("Onigiri (Rice ball)", "โอนิกิริ",),
    "越南麵包": ("Banh Mi", "반미", "บั๋นหมี่",),
    "東南亞料理": ("东南亚料理", "Southeast Asian", "동남아시아 요리", "อาหารเอเชียตะวันออกเฉียงใต้",),
    "斯里蘭卡料理": ("Sri Lankan", "อาหารศรีลังกา",),
    "南亞料理": ("南亚料理",),
    "商店": ("Shop", "매점", "ร้านค้า",),
    "酒店": ("Hotel", "호텔", "โรงแรม",),
    "仙貝": ("Senbei (Rice cracker)", "เซมเบ้",),
}


def _key(label):
    return " ".join(unicodedata.normalize("NFKC", label).casefold().split())


_TRADITIONAL = {_key(word): label for label, words in _SAME.items() for word in words}


def traditional(label):
    """Tabelog's Traditional Chinese label for the same category, or the label unchanged."""
    return _TRADITIONAL.get(_key(label), label)


_JAPANESE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")


def guest_name(name, original, lang):
    """The one of a place's two names that a guest reads best. The first is the platform's, in Chinese or Latin letters.

    A Japanese guest knows its own name. Others read Latin letters, else the name on the sign: a Chinese translation of
    it is found on no map."""
    if not original or not name or (lang or "").startswith("zh"):
        return name
    if lang == "ja":
        return original if _JAPANESE.search(original) else name
    return original if _JAPANESE.search(name) else name


def in_traditional(labels):
    """A line of labels, with those from another language of Tabelog replaced."""
    return ", ".join(traditional(label.strip()) for label in re.split(r"[,、/]", labels or "") if label.strip())


# Kinds that platforms abroad name in English and Tabelog does not: Traditional Chinese, Korean.
_ABROAD = {
    "mediterranean": ("地中海料理", "지중해 요리"), "austrian": ("奧地利料理", "오스트리아 요리"), "british": ("英國料理", "영국 요리"),
    "swiss": ("瑞士料理", "스위스 요리"), "greek": ("希臘料理", "그리스 요리"), "peruvian": ("秘魯料理", "페루 요리"),
    "cantonese": ("粵菜", "광둥 요리"), "shanghainese": ("上海菜", "상하이 요리"), "malaysian": ("馬來西亞料理", "말레이시아 요리"),
    "malay": ("馬來料理", "말레이 요리"), "lebanese": ("黎巴嫩料理", "레바논 요리"), "filipino": ("菲律賓料理", "필리핀 요리"),
    "roman": ("羅馬料理", "로마 요리"), "sicilian": ("西西里料理", "시칠리아 요리"), "scandinavian": ("北歐料理", "북유럽 요리"),
    "international": ("各國料理", "세계 요리"), "fusion": ("無國界料理", "퓨전 요리"), "western": ("西式料理", "양식"),
    "fine dining": ("高級餐廳", "파인 다이닝"), "brunch": ("早午餐", "브런치"), "breakfast": ("早餐", "아침 식사"),
    "vegetarian": ("素食", "채식"), "vegan": ("純素", "비건"), "hot pot": ("火鍋", "훠궈"), "grill": ("燒烤", "그릴"),
    "dim sum": ("港式點心", "딤섬"), "japanese fusion": ("日式創意料理", "일식 퓨전"), "korean fusion": ("韓式創意料理", "한식 퓨전"),
    "chinese tea house": ("中式茶館", "중국 찻집"), "tea house": ("茶館", "찻집"), "bakery": ("麵包店", "베이커리"),
}
# What a guest calls those cuisines, without 料理, 菜 or 요리 at the end: the English word a search abroad needs.
ABROAD_WORDS = {_key(re.sub(r"(?:料理|菜|\s*요리)$", "", name)): word for word, names in _ABROAD.items() for name in names}
ABROAD_WORDS.update({name: word for word, names in {
    "portuguese": "葡萄牙 葡國 葡国 葡式 포르투갈", "dutch": "荷蘭 荷兰 네덜란드", "belgian": "比利時 比利时 벨기에", "swiss": "瑞士",
    "swedish": "瑞典 스웨덴", "polish": "波蘭 波兰 폴란드", "moroccan": "摩洛哥 모로코", "middle eastern": "中東 中东 중동",
    "ethiopian": "衣索比亞 埃塞俄比亚 에티오피아", "brazilian": "巴西 브라질", "argentinian": "阿根廷 아르헨티나", "australian": "澳洲 호주",
    "british": "英國 英国 英式", "greek": "希臘 希腊 希臘式", "scandinavian": "北歐 北欧", "austrian": "奧地利 奥地利",
}.items() for name in names.split()})
_OTHER_NAMES = {"steakhouse": "steak", "steak house": "steak", "barbecue": "bbq", "burger": "hamburger", "burgers": "hamburger", "taco": "tacos",
                "fish and seafood": "seafood", "seafood donburi": "kaisen-don (seafood bowl)", "chicken": "chicken dishes",
                "japanese": "japanese cuisine", "dessert": "sweets", "coffee shop": "cafe", "café": "cafe", "gastropub": "pub"}
_SHORT = {_key(word.split(" (")[0]): label for label, words in _SAME.items() for word in words if word.isascii()}


def _one_in(label, lang):
    key = _key(label)
    for word in (key, re.sub(r"^(?:modern|contemporary|authentic|new|traditional) | (?:restaurant|cuisine|noodle)$", "", key)):
        if word in _ABROAD:
            return _ABROAD[word][lang == "ko"]
        found = _SHORT.get(_OTHER_NAMES.get(word, word)) or _TRADITIONAL.get(_OTHER_NAMES.get(word, word))
        if found:
            return found.split(" (")[0].split("（")[0] if lang != "ko" else next(
                (word.split("(")[0] for word in _SAME[found] if re.match(r"[가-힣]", word)), label)
    return label


def in_language(labels, lang):
    """A line of kinds of food for a guest who reads `lang`. English ones become Chinese or Korean; "Restaurant" says nothing."""
    words = [word.strip() for word in (labels or "").split(",") if _key(word) not in ("", "restaurant", "takeout")]
    if lang in ("zh-TW", "zh-CN", "ko"):
        words = [_one_in(word, lang) if word.replace("é", "e").isascii() else word for word in words]
    return ", ".join(dict.fromkeys(words))
