"""Market-scoped search names. The first spelling is the local search label."""

PLACES = {
    "CA": {"toronto": ("Toronto", "Toronto, ON", "多倫多", "多伦多", "トロント", "토론토")},
    "AU": {
        "sydney": ('Sydney', '雪梨', '悉尼', 'シドニー', '시드니'),
    },
    "FR": {
        "paris": ('Paris', '巴黎', 'パリ', '파리'),
    },
    "GB": {
        "london": ('London', '倫敦', '伦敦', 'ロンドン', '런던'),
    },
    "HK": {
        "hong_kong": ('Hong Kong', '香港', '홍콩', 'ホンコン', 'hongkong'),
        "kowloon": ('Kowloon', '九龍', '九龙'),
        "central": ('Central', '中環', '中环', 'lan kwai fong', '蘭桂坊'),
        "causeway_bay": ('Causeway Bay', '銅鑼灣', '铜锣湾'),
        "tsim_sha_tsui": ('Tsim Sha Tsui', '尖沙咀', '尖沙嘴', 'tst'),
        "wan_chai": ('Wan Chai', '灣仔', '湾仔', 'wanchai'),
        "mong_kok": ('Mong Kok', '旺角', 'mongkok'),
        "sheung_wan": ('Sheung Wan', '上環', '上环'),
        "admiralty": ('Admiralty', '金鐘', '金钟'),
        "north_point": ('North Point', '北角'),
        "quarry_bay": ('Quarry Bay', '鰂魚涌'),
        "tai_koo": ('Tai Koo', '太古'),
        "sha_tin": ('Sha Tin', '沙田'),
        "tsuen_wan": ('Tsuen Wan', '荃灣', '荃湾'),
        "tuen_mun": ('Tuen Mun', '屯門'),
        "yuen_long": ('Yuen Long', '元朗'),
        "kwun_tong": ('Kwun Tong', '觀塘'),
        "hung_hom": ('Hung Hom', '紅磡'),
        "jordan": ('Jordan', '佐敦'),
        "yau_ma_tei": ('Yau Ma Tei', '油麻地'),
        "prince_edward": ('Prince Edward', '太子'),
        "sham_shui_po": ('Sham Shui Po', '深水埗'),
        "sai_kung": ('Sai Kung', '西貢'),
        "stanley": ('Stanley', '赤柱'),
        "aberdeen": ('Aberdeen', '香港仔'),
        "kennedy_town": ('Kennedy Town', '堅尼地城'),
        "sai_ying_pun": ('Sai Ying Pun', '西營盤'),
        "tin_hau": ('Tin Hau', '天后'),
        "fortress_hill": ('Fortress Hill', '炮台山'),
        "tai_hang": ('Tai Hang', '大坑'),
        "happy_valley": ('Happy Valley', '跑馬地'),
    },
    "JP": {
        "ginza": ('Ginza', '銀座', '银座', 'ぎんざ', '긴자'),
        "umeda": ('Umeda', '梅田'),
        "kyoto": ('Kyoto', '京都', 'きょうと', '교토'),
        "shinjuku": ('Shinjuku', '新宿', '신주쿠'),
        "tokyo": ('Tokyo', '東京', '东京', 'とうきょう', '도쿄'),
        "osaka": ('Osaka', '大阪', 'おおさか', '오사카'),
        "shibuya": ('Shibuya', '渋谷', '涉谷', '涩谷', '시부야'),
    },
    "KR": {
        "seoul": ('서울', '서울특별시', '首爾', '首尔', 'ソウル', 'seoul'),
        "gangnam": ('강남', '江南', 'gangnam'),
        "seoul_forest": ('서울숲', 'seoul forest', '서울의숲'),
        "busan": ('부산', 'busan', '釜山', 'プサン'),
        "incheon": ('인천', 'incheon', '仁川'),
        "jeju": ('제주', 'jeju', '濟州', '济州'),
        "seongsu": ('성수동', 'seongsu', '성수', '聖水', '聖水洞'),
        "hongdae": ('홍대', 'hongdae', '弘大', 'hongik'),
        "myeongdong": ('명동', 'myeongdong', '明洞'),
        "itaewon": ('이태원', 'itaewon', '梨泰院'),
        "jongno": ('종로', 'jongno', '鍾路', '钟路'),
    },
    "MY": {"kuala_lumpur": ("Kuala Lumpur", "吉隆坡", "クアラルンプール", "쿠알라룸푸르")},
    "VN": {"hanoi": ("Hanoi", "Hà Nội", "河內", "河内", "ハノイ", "하노이"),
           "ho_chi_minh_city": ("Ho Chi Minh City", "Ho Chi Minh", "Hồ Chí Minh", "Saigon", "胡志明市", "胡志明", "ホーチミン", "호찌민")},
    "ID": {"jakarta": ("Jakarta", "雅加達", "雅加达", "ジャカルタ"), "bali": ("Bali", "峇里島", "巴厘岛")},
    "PH": {"manila": ("Manila", "Metro Manila", "馬尼拉", "马尼拉", "マニラ")},
    "SG": {
        "singapore": ('Singapore', '新加坡', '싱가포르', 'シンガポール'),
    },
    "TH": {
        "bangkok": ('Bangkok', '曼谷', '방콕', 'バンコク', 'กรุงเทพ', 'กรุงเทพมหานคร'),
        "chiang_mai": ('Chiang Mai', 'chiangmai', '清邁', '清迈', 'เชียงใหม่', 'チェンマイ'),
        "phuket": ('Phuket', '普吉', 'ภูเก็ต', 'プーケット'),
        "pattaya": ('Pattaya', '芭達雅', '芭堤雅', 'พัทยา'),
        "chonburi": ('Chonburi', 'chon buri', 'ชลบุรี'),
        "hua_hin": ('Hua Hin', 'hua-hin', '華欣', 'หัวหิน'),
        "chiang_rai": ('Chiang Rai', '清萊', 'เชียงราย'),
        "krabi": ('Krabi', '甲米', 'กระบี่'),
        "samui": ('Samui', 'koh samui', '蘇梅', 'เกาะสมุย'),
        "hat_yai": ('Hat Yai', 'hatyai', '合艾', 'หาดใหญ่'),
        "ayutthaya": ('Ayutthaya', '大城', 'อยุธยา'),
        "khon_kaen": ('Khon Kaen', '孔敬', 'ขอนแก่น'),
        "nakhon_ratchasima": ('Nakhon Ratchasima', 'korat', '呵叻'),
        "udon_thani": ('Udon Thani', '烏隆'),
        "sukhumvit": ('Sukhumvit',),
        "thonglor": ('Thonglor', 'thong lor', 'thonglo'),
        "silom": ('Silom',),
        "siam": ('Siam',),
        "ari": ('Ari',),
        "ekkamai": ('Ekkamai',),
        "asok": ('Asok', 'asoke'),
        "thailand": ('Thailand', '泰國', '泰国', 'タイ', '태국'),
    },
    "TW": {
        "taipei": ('台北市', 'Taipei', '台北', '臺北', '臺北市', '타이베이'),
        "new_taipei": ('新北市', 'New Taipei', '新北'),
        "taichung": ('台中市', 'Taichung', '台中', '臺中', '臺中市'),
        "tainan": ('台南市', 'Tainan', '台南', '臺南', '臺南市'),
        "kaohsiung": ('高雄市', 'Kaohsiung', '高雄'),
        "hsinchu": ('新竹市', 'Hsinchu', '新竹'),
        "taoyuan": ('桃園市', 'Taoyuan', '桃園'),
        "chiayi": ('嘉義市', 'Chiayi', '嘉義'),
        "wanhua": ('萬華區', '西門町', '西门町', 'Ximending', '萬華', '万华', '西門', 'wanhua'),
        "keelung": ('基隆市', '基隆', 'keelung'),
        "新竹縣": ('新竹縣',),
        "嘉義縣": ('嘉義縣',),
        "yilan": ('宜蘭縣', '宜蘭', 'yilan'),
        "hualien": ('花蓮縣', '花蓮', 'hualien'),
        "台東縣": ('台東縣', '臺東縣', '台東'),
        "屏東縣": ('屏東縣', '屏東'),
        "彰化縣": ('彰化縣', '彰化'),
        "南投縣": ('南投縣', '南投'),
        "苗栗縣": ('苗栗縣', '苗栗'),
        "雲林縣": ('雲林縣', '雲林'),
        "澎湖縣": ('澎湖縣', '澎湖'),
        "金門縣": ('金門縣', '金門'),
        "中正區": ('中正區',),
        "大同區": ('大同區',),
        "中山區": ('中山區',),
        "松山區": ('松山區',),
        "daan": ('大安區', 'daan', "da'an"),
        "xinyi": ('信義區', 'xinyi'),
        "士林區": ('士林區',),
        "北投區": ('北投區',),
        "內湖區": ('內湖區',),
        "南港區": ('南港區',),
        "文山區": ('文山區',),
        "板橋區": ('板橋區',),
        "三重區": ('三重區',),
        "中和區": ('中和區',),
        "永和區": ('永和區',),
        "新莊區": ('新莊區',),
        "新店區": ('新店區',),
        "土城區": ('土城區',),
        "蘆洲區": ('蘆洲區',),
        "汐止區": ('汐止區',),
        "樹林區": ('樹林區',),
        "淡水區": ('淡水區',),
    },
    "US": {
        "nyc": ('New York', 'new york city', 'nyc', '紐約', '纽约', 'ニューヨーク', '뉴욕'),
        "la": ('Los Angeles', '洛杉磯', '洛杉矶', 'ロサンゼルス', '로스앤젤레스'),
    },
}


_TW_NEW_TAIPEI = frozenset("板橋區 三重區 中和區 永和區 新莊區 新店區 土城區 蘆洲區 汐止區 樹林區 淡水區".split())


def district_city(district):
    """The Taiwanese district index currently covers Taipei and New Taipei."""
    return "新北市" if district in _TW_NEW_TAIPEI else "台北市"


# Districts that people name without their city. A place that is not listed is not assumed to be in the main city.
DISTRICTS = {
    ("TH", "bangkok"): (
        "sukhumvit", "素坤逸", "thonglor", "thong lor", "thong lo", "thonglo", "通羅", "通罗", "ekkamai", "ekamai", "silom", "是隆", "席隆",
        "sathorn", "sathon", "沙吞", "siam", "暹羅", "暹罗", "ari", "asok", "asoke", "阿索克", "phrom phong", "澎蓬", "yaowarat",
        "耀華力", "khao san", "khaosan", "考山", "ratchathewi", "pratunam", "水門", "ratchada", "rama 9", "lat phrao",
        "chatuchak", "恰圖恰", "charoenkrung", "ploenchit", "chidlom", "victory monument", "on nut", "phaya thai",
        "ทองหล่อ", "เอกมัย", "พร้อมพงษ์", "สุขุมวิท", "สีลม", "สาทร", "สยาม", "อารีย์", "เยาวราช"),
    ("ID", "jakarta"): (
        "scbd", "senopati", "kemang", "menteng", "kuningan", "sudirman", "thamrin", "pondok indah", "pantai indah kapuk", "pik", "kelapa gading",
        "blok m", "cikini", "senayan", "gunawarman"),
    ("ID", "bali"): (
        "ubud", "烏布", "乌布", "seminyak", "水明漾", "canggu", "長谷", "倉古", "kuta", "庫塔", "库塔", "sanur", "沙努爾", "uluwatu", "烏魯瓦圖",
        "jimbaran", "金巴蘭", "nusa dua", "努沙杜瓦", "legian", "denpasar", "登巴薩", "巴厘", "峇里"),
}


def aliases(market, keys=None):
    """An exact alias maps to one place within a market. Never infer a parent city."""
    rows = PLACES[market]
    result = {}
    for key in rows if keys is None else keys:
        for name in rows[key]:
            if result.setdefault(name.casefold(), key) != key:
                raise ValueError(f"Ambiguous place in {market}: {name}")
    return result


def local_names(market, keys=None):
    return {alias: PLACES[market][key][0] for alias, key in aliases(market, keys).items()}
