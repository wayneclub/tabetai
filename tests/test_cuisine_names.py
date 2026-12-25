"""A cuisine said in the traveller's own words is searched and matched."""
from pathlib import Path
import sys
import io
from contextlib import redirect_stdout
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai import cli
from tabetai.domain.cuisines import CUISINES, cuisine_id, japanese_keyword, japanese_word
from tabetai.domain.regional import FoodIntent
from tabetai.application.dietary import _mentioned, _named, dishes
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import hotpepper, ikyu, tablecheck, tabelog
from tabetai.providers.adapters.tabelog import _search_filters, create_catalog
from tabetai.storage.food_catalog import dish_names, food_catalog


class CuisineNameTest(unittest.TestCase):
    def test_words_in_each_language_become_one_cuisine(self):
        for wanted, words in {
            "tempura": ["天婦羅", "天ぷら", "Tempura", "튀김"],
            "unagi": ["鰻魚", "鰻魚飯", "うなぎ", "eel"],
            "curry": ["咖哩", "咖喱", "カレー"],
            "okonomiyaki": ["大阪燒", "御好燒", "お好み焼き"],
            "yakiniku": ["燒肉", "焼肉", "yakiniku"],
            "gyutan": ["牛舌", "牛タン"],
            "washoku": ["日本料理", "和食", "japanese"],
        }.items():
            for word in words:
                self.assertEqual(cuisine_id(word), wanted, word)

    def test_cuisines_from_the_platforms_own_lists(self):
        def params(genre):
            return _search_filters(SimpleNamespace(area="上野", genre=cuisine_id(genre)))[1]
        for word, name in {"關東煮": "RC0108", "おでん": "RC0108", "法式料理": "french", "西班牙料理": "spain",
                           "越南菜": "RC040202", "章魚燒": "RC010911", "迴轉壽司": "RC010202"}.items():
            self.assertEqual(params(word)["genre_name"], name, word)
        # No such category: the search reads shop names, so the short word inside the parent category.
        self.assertEqual((params("懷石料理")["sw"], params("懷石料理")["genre_name"]), ("懐石", "japanese"))
        self.assertEqual(params("韓國料理")["genre_name"], "korea")
        self.assertNotIn("sw", params("韓國料理"))

    def test_every_platform_code_belongs_to_a_known_cuisine(self):
        for table in (hotpepper._GENRE_PAGES, ikyu._GENRE_FEATURES, tablecheck._CUISINES, tabelog._GENRES, tabelog.GENRE_KEYWORDS):
            self.assertLessEqual(set(table), set(CUISINES))

    def test_dishes_the_platforms_list_are_known(self):
        known = dish_names()
        for name in ("おでん", "ガパオ", "部隊鍋", "羅宋湯", "カルボナーラ", "藁焼き", "打拋飯", "Soup curry"):
            self.assertIn(name, known)
        self.assertEqual(_mentioned(["スパイスが効いた一皿"]), [])
        self.assertEqual(_mentioned(["名物のパイ"]), ["パイ"])

    def test_everyday_japanese_and_yoshoku_dishes_are_known(self):
        known = dish_names()
        for name in """こづゆ しもつかれ 冷汁うどん くさや ぶり大根 へしこ おやき 栗きんとん てこね寿司 ふなずし 岩国寿司
                いきなり団子 ごまだしうどん 筑前煮 きんぴら 南蛮漬け 赤だし 玉子豆腐 葛きり 田作り 幽庵焼き 酒蒸し 松皮造り 野沢菜 茶碗蒸し 若竹煮 桜鍋 柳川鍋 うざく 白焼き 八寸 向付
                ポークソテー チキンカツ カニクリームコロッケ ピラフ チキンライス ミックスフライ ビーフストロガノフ ハムカツ""".split():
            self.assertIn(name, known)

    def test_a_menu_spelling_finds_the_same_dish(self):
        for text in ("カツオのタタキ", "鯖の塩焼", "鶏から揚", "寄せなべ", "だし巻たまご", "みそ汁", "茶わんむし", "焼きとり", "カツ力レー", "鴨南ばん", "つけもの", "出汁巻き"):
            self.assertEqual(_mentioned([text])[0], text)

    def test_an_ingredient_and_a_way_to_cook_it_make_a_dish(self):
        for text in ("メカジキのソテー", "牛肉とナスの炒め物", "海老と明太子の丼", "いわしの梅しそ焼き", "豚の角煮", "函館丼", "親子重", "えのきバター", "岩魚塩焼き", "焼き帆立", "骨付きラム", "オニオンスライス",
                     "蟹丼", "牛レバ刺", "ホルモン4種盛り", "砂肝の串焼き", "牛ハラミのステーキ", "鶏だし豆腐", "上ホルモン", "落花生の塩ゆで", "かんぱちのカルパッチョ", "野菜盛り", "鴨のスモーク", "牡蠣玉", "牛の肩肉"):
            self.assertEqual(_mentioned([f"人気は{text}です"]), [text])

    def test_an_english_review_names_dishes_in_any_case(self):
        self.assertEqual(set(_mentioned(["Great pizza, two BURGERS and spicy tacos"])), {"Pizza", "Burger", "Tacos"})
        self.assertEqual(_mentioned(["A small piece of heaven with great service"]), [])

    def test_everyday_dishes_from_abroad_are_known_in_each_language(self):
        for text in """義大利麵 披薩 漢堡 牛排 塔可 漢堡排 麻辣燙 火鍋 泡菜 布丁 蛋糕 意大利面 比萨 汉堡 汉堡肉 麻辣烫 火锅 泡菜
                パスタ ピザ ハンバーガー ステーキ タコス ハンバーグ マーラータン キムチ プリン ケーキ
                파스타 피자 햄버거 스테이크 타코 함박스테이크 마라탕 훠궈 김치 푸딩 케이크""".split():
            self.assertEqual(_mentioned([text]), [text])

    def test_chinese_french_italian_and_trending_dishes_are_known(self):
        for text in """烤鴨 小籠包 酸辣湯 三杯雞 紅燒肉 培根 歐姆蛋 生蠔 松露 火腿 橄欖 威靈頓牛排 紅酒燉雞 瑪格麗特 米蘭燉飯 可麗餅
                ビスク クイニーアマン ミラノ風カツレツ ポルケッタ カンノーリ パッパルデッレ トリュフパスタ
                麻油雞 薑母鴨 雞肉飯 焢肉飯 滷肉飯 大腸麵線 蛋餅 包子 饅頭 菜包 烤地瓜 愛玉 鳳梨酥
                麻油鶏 ルーローハン ルーロー飯 台湾麺線 ダンビン 中華まん 焼き芋 オーギョーチ パイナップルケーキ
                蔥油餅 蔥油拌麵 炸醬麵 蒸餃 餡餅 酸辣粉 過橋米線 白切雞 ジャージャー麺 熱干麺 シャーピン 짜장면
                ドバイチョコ ヨアジョン 明太フランス ビリヤニ 麻辣湯 アサイーボウル タオルケーキ""".split():
            self.assertEqual(_mentioned([text]), [text])

    def test_dishes_from_every_kind_of_restaurant_are_known(self):
        for text in """タッカルビ テンジャンチゲ カオパット イエローカレー コムタム バインクオン チャナマサラ スリランカカレー エンパナーダ
                プレッツェル グヤーシュ シャクシュカ ドネルケバブ ナシレマ ハワイアンパンケーキ 富山ブラック 汁なし担々麺 信玄餅 カンパーニュ
                ブリオッシュ ザッハトルテ フルーツパフェ""".split():
            self.assertEqual(_mentioned([text]), [text])

    def test_chinese_soups_and_cooked_foods_need_no_entry_each(self):
        for text in ("牛肉湯", "羊肉湯", "番茄排骨湯", "魚片粥", "香煎鮭魚", "炭烤章魚", "清蒸鱸魚", "紅燒牛肉麵"):
            self.assertEqual(_mentioned([f"推薦{text}，很好吃"]), [text])
        for text in ("喝得出是雞湯底", "白酒很貴", "清蒸過頭", "湯頭很好", "服務周到"):
            self.assertEqual(_mentioned([text]), [], text)

    def test_half_width_kana_reads_as_full_width(self):
        self.assertEqual(_mentioned(["ﾎﾟﾃﾄｻﾗﾀﾞ"]), ["ポテトサラダ"])

    def test_a_chinese_review_keeps_its_dishes_apart(self):
        self.assertEqual(set(_mentioned(["豚骨拉麵和天婦羅都好吃"])), {"豚骨拉麵", "天婦羅"})
        self.assertEqual(set(_mentioned(["推薦牛丼與味噌湯"])), {"牛丼", "味噌湯"})
        self.assertEqual(_mentioned(["這碗丼的份量很大"]), [])

    def test_ordinary_prose_names_no_dish(self):
        for text in ("おもしろい店でもちろん満足", "薄くスライスした", "丁寧かつ繊細", "鶏の専門店で天気もよい", "こんがりきつね色", "肉汁があふれる", "魅力ある店", "とりあえず乾杯", "鶏の量が重い", "干し草の香り", "おいしい丼", "肉の専門店", "鳥居の先", "マグロは新鮮で焼きも良い",
                     "高級豆腐店の隣", "鶏のやきもち", "肉の刺し方", "上品な味", "店の上に看板", "おもちゃがある", "マメな接客", "牛のお肉が美味しい", "店のすぐそば", "接客がスムース", "ブルーラグーンを飲んだ",
                     "チェーン店です", "ロマンティックな店", "タブレットで注文", "プロフィール", "オペラを聴いた"):
            self.assertEqual(_mentioned([text]), [], text)

    def test_unknown_words_are_kept_for_the_caller(self):
        self.assertEqual(cuisine_id("ethiopian"), "ethiopian")
        self.assertIsNone(cuisine_id(None))

    def test_the_search_command_accepts_the_word(self):
        with patch("tabetai.providers.registry.Provider.search", return_value={"results": []}) as search, \
                patch.object(sys, "argv", ["tabelog.py", "search", "--area", "上野", "--genre", "咖哩"]), \
                redirect_stdout(io.StringIO()):
            cli.main()
        self.assertEqual(search.call_args.args[0].genre, "curry")

    def test_text_search_providers_get_japanese(self):
        self.assertEqual(japanese_word("yakiniku"), "焼肉")
        self.assertEqual(japanese_word("鰻魚"), "うなぎ")
        self.assertEqual(japanese_word("焼肉 食べ放題"), "焼肉 食べ放題")

    def test_a_drink_names_the_kind_of_place_that_serves_it(self):
        for word, kind in {"調酒": "cocktail_bar", "威士忌": "whisky_bar", "紅酒吧": "wine_bar", "精釀啤酒": "beer_bar", "清酒": "sake_bar",
                           "立ち飲み": "standing_bar", "手沖咖啡": "coffee", "珍珠奶茶": "bubble_tea", "抹茶": "matcha"}.items():
            self.assertEqual(cuisine_id(word), kind)
        self.assertEqual(_search_filters(SimpleNamespace(area=None, genre="wine_bar"))[1]["genre_name"], "BC0103")
        self.assertEqual(_search_filters(SimpleNamespace(area=None, genre="bar"))[1]["genre_name"], "BC0101")
        whisky = _search_filters(SimpleNamespace(area=None, genre="whisky_bar"))[1]
        self.assertEqual((whisky["genre_name"], whisky["sw"]), ("BC01", "ウイスキー"))

    def test_a_wider_label_counts_only_where_the_platform_has_no_narrower_one(self):
        features, aliases, _ = food_catalog()
        for genre, label, fits in (
            ("cocktail_bar", "酒吧", True), ("coffee", "咖啡攤", True), ("whisky_bar", "酒吧", False), ("whisky_bar", "日本酒酒吧", False),
            ("matcha", "咖啡店", False),
            ("bar", "葡萄酒酒吧", True), ("shochu_bar", "燒酒酒吧", True), ("pub", "酒館", True),
            ("wine_bar", "酒吧", False), ("cocktail_bar", "啤酒酒吧", False), ("bubble_tea", "咖啡店", False), ("bar", "漢堡", False),
        ):
            row = {"area_genre": "上野站 1m / " + label}
            self.assertEqual(FoodIntent(genre, features, aliases, {}).matches(row), fits, (genre, label))

    def test_a_shop_found_by_the_word_for_the_cuisine_is_that_cuisine(self):
        features, aliases, _ = food_catalog()
        whisky, plain = FoodIntent("whisky_bar", features, aliases, {}), {"area_genre": "池袋 / 酒吧"}
        self.assertEqual(whisky.nearness({**plain, "word_listed": True}), 0)
        self.assertEqual(whisky.nearness(plain), 1)
        for labels in ("蕎麥麵, 日本酒酒吧", "漢堡排, 酒吧, 西式料理"):
            self.assertEqual(whisky.nearness({"area_genre": "池袋 / " + labels}), 2)

    def test_every_label_that_tabelog_prints_for_a_cuisine_is_known(self):
        features, aliases, _ = food_catalog()
        for genre, label in {
            "kaisendon": "海鮮蓋飯", "kushiyaki": "串燒", "horumon": "內臟類", "mizutaki": "雞肉鍋", "yakisoba": "炒麵", "champon": "什錦麵",
            "teishoku": "食堂", "yoshoku": "西式料理", "german": "德式料理", "russian": "俄式料理", "kissaten": "咖啡館",
            "karaage": "日式炸雞塊", "beer_garden": "啤酒屋", "dessert": "水果聖代", "jingisukan": "蒙古烤肉", "hoto": "餺飥",
        }.items():
            self.assertTrue(FoodIntent(genre, features, aliases, {}).matches({"area_genre": "梅田 / " + label}), genre)
        self.assertEqual(cuisine_id("咖啡館"), "cafe")
        self.assertEqual(_search_filters(SimpleNamespace(area=None, genre="jingisukan"))[1]["genre_name"], "RC1302")

    def test_tablecheck_is_asked_for_its_nearest_code(self):
        for genre, code in {"beer_bar": "beer", "kanmi": "japanese_sweets", "whisky_bar": "bar", "sushi": "sushi"}.items():
            asked = []
            catalog = tablecheck.TableCheckCatalog(request_fn=lambda url, *_: asked.append(url) or {}, use_public_web=True, api_key="", search_key="test")
            catalog.search(SearchQuery(area="渋谷", genre=genre))
            self.assertIn(f"cuisine={code}&", asked[0])
        self.assertEqual(tablecheck._cuisine_words(["bar", "japanese_sweets"]), "バー / 甘味処")

    def test_a_restaurant_that_is_also_a_bar_comes_after_the_bars(self):
        features, aliases, _ = food_catalog()
        for genre, labels, near in (
            ("bar", "酒吧, 咖啡店", 0), ("bar", "啤酒酒吧", 0), ("bar", "漢堡, 咖啡店, 啤酒酒吧", 1), ("bar", "漢堡", 2),
            ("wine_bar", "葡萄酒酒吧, 義大利料理", 0), ("wine_bar", "義大利料理, 葡萄酒酒吧", 1),
            ("cafe", "咖啡館, 蛋糕", 0), ("cafe", "義大利料理, 咖啡店", 1), ("izakaya", "日本料理, 居酒屋 (酒館)", 0),
        ):
            row = {"area_genre": "新宿 / " + labels}
            self.assertEqual(FoodIntent(genre, features, aliases, {}).nearness(row), near, (genre, labels))

    def test_a_keyword_asks_for_the_drink_and_not_the_bar(self):
        for word, sent in {"ワイン": "ワイン", "葡萄酒": "ワイン", "日本酒": "日本酒", "抹茶": "抹茶", "燒肉": "焼肉"}.items():
            self.assertEqual(japanese_keyword(word), sent)

    def test_drinks_are_named_apart_from_dishes(self):
        for text, drinks in {
            "甘王草莓和紅茶奶茶搭配": {"紅茶奶茶"}, "琴通寧很好喝": {"琴通寧"}, "拿鐵和卡布奇諾": {"拿鐵", "卡布奇諾"},
            "ハイボールとモヒートを頼んだ": {"ハイボール", "モヒート"}, "アイスコーヒー": {"アイスコーヒー"},
            "Gin tonic and Negroni": {"Gin Tonic", "Negroni"}, "檸檬沙瓦": {"檸檬沙瓦"}, "珍珠奶茶": {"珍珠奶茶"}, "タピオカミルクティー": {"タピオカミルクティー"}, "莫吉托和康普茶": {"莫吉托", "康普茶"}, "草莓和紅茶": {"紅茶"},
        }.items():
            dish, drink = _named([text])
            self.assertEqual((dish, {d.casefold() for d in drink}), ([], {d.casefold() for d in drinks}), text)
        for text in ("サワークリーム", "チャイナタウンの店", "コーラスが響く", "お水がおいしい"):
            self.assertEqual(_named([text])[1], [], text)

    def test_a_drink_menu_never_counts_as_food_left(self):
        found = dishes({"menu": [{"name": "起司拼盤"}], "drink_menu": [{"name": "山崎12年"}]}, SimpleNamespace())
        self.assertEqual((found["no_conflict_found"], found["drinks"], found["totals"]), (["起司拼盤"], ["山崎12年"], [1, 0]))

    def test_a_drink_with_a_refused_ingredient_is_a_conflict(self):
        args = SimpleNamespace(allergy="milk", avoid=None, no_raw=False)
        found = dishes({"drink_menu": [{"name": "ミルクティー"}, {"name": "緑茶"}]}, args)
        self.assertEqual((list(found["conflict"]), found["drinks"]), (["ミルクティー"], ["緑茶"]))

    def test_only_a_bar_or_cafe_with_a_drink_menu_costs_the_extra_page(self):
        for label, count, read in (("酒吧", 82, True), ("咖啡店", 3, True), ("酒吧", 0, False), ("餐吧, 啤酒酒吧", 82, True), ("燒肉", 82, False)):
            with patch("tabetai.providers.adapters.tabelog.fetch", return_value="") as fetch:
                create_catalog().menus({"url": "https://tabelog.com/tw/tokyo/A1301/A130101/12345678/", "area_genre": "上野站 1m / " + label},
                                       "tw", {"menu_counts": {"drink": count}, "_directory_only": True})
            self.assertEqual(any("dtlmenu/drink/" in call.args[0] for call in fetch.call_args_list), read, (label, count))

    def test_no_word_names_two_cuisines(self):
        words = [word for name, group in CUISINES.items() for word in (name, *group)]
        self.assertEqual(len(words), len(set(words)))
        for word in words:
            self.assertEqual(cuisine_id(word), next(n for n, g in CUISINES.items() if word == n or word in g))

    def test_filter_uses_the_provider_term(self):
        def params(genre):
            return _search_filters(SimpleNamespace(area="上野", genre=genre))[1]
        self.assertEqual(params("curry")["genre_name"], "curry")
        self.assertEqual(params("buffet")["genre_name"], "viking")
        self.assertEqual(params("gyoza")["genre_name"], "gyouza")

    def test_places_with_the_provider_label_match(self):
        features, aliases, _ = food_catalog()
        for genre, label in {
            "curry": "咖喱", "gyoza": "餃子", "okonomiyaki": "大阪燒", "monjayaki": "文字燒",
            "kushiage": "炸串", "motsunabe": "大腸火鍋", "chinese": "中餐", "hamburg_steak": "漢堡排",
            "hamburger": "漢堡", "bistro": "法式小酒館", "bar": "酒吧", "buffet": "西式自助餐",
            "washoku": "日餐", "dessert": "甜食", "ramen": "拉麵/沾麵", "unagi": "鰻魚",
        }.items():
            intent = FoodIntent(genre, features, aliases, {})
            self.assertTrue(intent.matches({"area_genre": "上野站 1m / " + label}), genre)
            self.assertFalse(intent.matches({"area_genre": "上野站 1m / 蕎麥麵"}), genre)


if __name__ == "__main__":
    unittest.main()
