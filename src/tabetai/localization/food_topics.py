"""Google's review topics, kept only when they name something to eat or drink.

Google's topics are single words from all reviews: also "stairs", "luggage" and words it translated
wrongly ("ホルモン" as hormones). So the Japanese label is looked up here and shown in our own words.
A label that is not listed is left out, unless it is a dish or ingredient in FOOD-TOPOLOGY.json
or a dish name in the glossary. Generic glossary words such as lunch or queue stay out.
The word list was collected from 127 places on 2026-12-28.
"""
import json
from pathlib import Path

from tabetai.localization.i18n import GLOSSARY
from tabetai.localization.translate import to_simplified

# Japanese spellings | Traditional Chinese | English | Korean
_WORDS = """
寿司,握り寿司,回転寿司|壽司|sushi|초밥
刺身,sashimi|生魚片|sashimi|회
ウニ,うに,雲丹,バフンウニ,ムラサキウニ|海膽|sea urchin|성게
いくら,筋子|鮭魚卵|salmon roe|연어알
マグロ,ツナ|鮪魚|tuna|참치
大トロ|大腹肉|fatty tuna|참치 대뱃살
中トロ|中腹肉|medium fatty tuna|참치 중뱃살
ネギトロ|蔥花鮪魚|minced tuna|네기토로
穴子|星鰻|sea eel|붕장어
鰻重,白焼き,うなぎ,鰻|鰻魚|eel|장어
肝吸い|鰻肝湯|eel liver soup|장어 간국
鯛|鯛魚|sea bream|도미
鰆|鰆魚|Spanish mackerel|삼치
カツオ|鰹魚|bonito|가다랑어
カンパチ|紅魽|amberjack|잿방어
鮭,銀鮭|鮭魚|salmon|연어
秋刀魚|秋刀魚|saury|꽁치
ニシン,にしんそば|鯡魚|herring|청어
ホッケ|花魚|atka mackerel|임연수어
しらす,シラス|魩仔魚|whitebait|시라스
赤貝|赤貝|ark clam|피조개
帆立|扇貝|scallop|가리비
牡蠣|牡蠣|oyster|굴
鮑,アワビ|鮑魚|abalone|전복
しじみ|蜆|freshwater clam|재첩
車海老,ウシエビ|明蝦|prawn|보리새우
牡丹海老,ボタンエビ|牡丹蝦|botan shrimp|모란새우
桜海老|櫻花蝦|sakura shrimp|벚꽃새우
エビの天ぷら|炸蝦天婦羅|shrimp tempura|새우튀김
ロブスター|龍蝦|lobster|랍스터
蟹肉,kani,カニ,蟹|螃蟹|crab|게
毛蟹|毛蟹|hairy crab|털게
タラバガニ,タラバ蟹|帝王蟹|king crab|킹크랩
ズワイガニ|松葉蟹|snow crab|대게
上海蟹|大閘蟹|Shanghai crab|상하이 게
蟹味噌,カニの卵|蟹膏|crab roe|게 내장
タコ|章魚|octopus|문어
ホタルイカ|螢烏賊|firefly squid|반딧불오징어
ふぐ|河豚|fugu|복어
ヒレ酒,ひれ酒|河豚鰭酒|fugu fin sake|복지느러미술
白子|白子|milt|이리
鱧|海鰻|pike conger|갯장어
フカヒレ|魚翅|shark fin|샥스핀
キャビア|魚子醬|caviar|캐비아
明太子|明太子|spicy cod roe|명란
海鮮丼|海鮮丼|seafood bowl|해산물 덮밥
ウニ丼|海膽丼|sea urchin bowl|성게 덮밥
いくら丼|鮭魚卵丼|salmon roe bowl|연어알 덮밥
海苔|海苔|nori|김
もずく|水雲|mozuku seaweed|큰실말
海ぶどう|海葡萄|sea grapes|바다포도
わさび,ワサビ|山葵|wasabi|와사비
和牛,黒毛和牛,A5ランク和牛,宮崎牛,但馬牛,近江牛,米沢牛|和牛|wagyu|와규
神戸牛,神戸ビーフ|神戶牛|Kobe beef|고베규
松坂牛|松阪牛|Matsusaka beef|마쓰자카규
焼肉|燒肉|yakiniku|야키니쿠
タン,牛タン|牛舌|beef tongue|우설
カルビ|牛五花|short rib|갈비
ハラミ,横隔膜|橫膈膜肉|skirt steak|안창살
ロース,リブロース|里肌|loin|등심
サーロイン|沙朗|sirloin|설로인
イチボ|臀蓋肉|rump cap|이치보
シャトーブリアン|夏多布里昂牛排|chateaubriand|샤토브리앙
ツラミ|牛頰肉|beef cheek|볼살
テール,オックステールスープ|牛尾|oxtail|소꼬리
ハツ,心臓|心|heart|염통
ホルモン,てっちゃん,内臓|烤內臟|offal|곱창
熟成肉|熟成肉|aged beef|숙성육
ローストビーフ|烤牛肉|roast beef|로스트비프
ステーキサンドイッチ|牛排三明治|steak sandwich|스테이크 샌드위치
ハンバーグ|漢堡排|hamburg steak|함박스테이크
バーガー|漢堡|burger|버거
牛カツ|炸牛排|beef cutlet|규카츠
すき焼き,割下|壽喜燒|sukiyaki|스키야키
しゃぶしゃぶ,しゃぶ|涮涮鍋|shabu-shabu|샤부샤부
鍋|鍋物|hot pot|전골
火鍋,hot pot|火鍋|hot pot|훠궈
焼き鳥|烤雞串|yakitori|야키토리
つくね|雞肉丸|chicken meatball|츠쿠네
手羽先|雞翅|chicken wings|닭날개
唐揚げ,フライドチキン|炸雞|fried chicken|닭튀김
鴨|鴨肉|duck|오리
かつ丼|豬排丼|katsudon|가츠동
ヒレカツ|腰內豬排|pork fillet cutlet|히레카츠
カツライス,cutlet|炸豬排|pork cutlet|돈가스
済州黒豚|濟州黑豬|Jeju black pork|제주 흑돼지
豚バラ肉|五花肉|pork belly|삼겹살
スペアリブ|豬肋排|spare ribs|돼지갈비
角煮,東坡肉,ラフテー,紅焼肉|滷五花肉|braised pork belly|동파육
チャーシュー|叉燒|char siu|차슈
ソーセージ|香腸|sausage|소시지
ベーコン|培根|bacon|베이컨
天ぷら,野菜の天ぷら|天婦羅|tempura|덴푸라
かき揚げ|炸什錦|kakiage|가키아게
串カツ,串料理|炸串|kushikatsu|구시카츠
お好み焼き,ねぎ焼き,とんぺい焼き|大阪燒|okonomiyaki|오코노미야키
たこ焼き|章魚燒|takoyaki|다코야키
明石焼き|明石燒|akashiyaki|아카시야키
たこせん|章魚燒仙貝|takoyaki cracker|다코센
焼きそば|炒麵|yakisoba|야키소바
どて焼き|味噌燉牛筋|miso beef tendon|도테야키
もやし|豆芽菜|bean sprouts|콩나물
ラーメン,拉麺,チキンラーメン|拉麵|ramen|라멘
担々麺|擔擔麵|dandan noodles|탄탄멘
ちゃんぽん|強棒麵|champon|짬뽕
ワンタン,紅油ワンタン|餛飩|wonton|완탕
蕎麦,そば,せいろ,天ぷらそば|蕎麥麵|soba|소바
うどん,カルボナーラうどん|烏龍麵|udon|우동
沖縄そば|沖繩麵|Okinawa soba|오키나와 소바
ソーキ|沖繩排骨|soki ribs|소키
カルグクス|韓式刀削麵|kalguksu|칼국수
出汁,かつお出汁,魚の出汁|高湯|dashi|다시
つゆ|沾麵醬汁|dipping sauce|쓰유
とろろ,山芋|山藥泥|grated yam|마즙
油揚げ|油豆腐皮|fried tofu|유부
スープ,チキンスープ,コンソメ,清湯|湯|soup|수프
ポタージュ|濃湯|potage|포타주
ヴィシソワーズ|馬鈴薯冷湯|vichyssoise|비시수아즈
味噌汁,赤だし|味噌湯|miso soup|된장국
豚汁|豬肉味噌湯|pork miso soup|돈지루
カレー,ポークカツカレー,チキンカレー,カレースープ|咖哩|curry|카레
グリーンカレー|綠咖哩|green curry|그린 커리
カレーパン|咖哩麵包|curry bread|카레빵
おにぎり|飯糰|rice ball|주먹밥
卵かけご飯,TKG|生蛋拌飯|egg over rice|날계란밥
お茶漬け|茶泡飯|chazuke|오차즈케
雑炊|雜炊|rice porridge|죽
お粥|粥|congee|죽
釜飯,炊き込みご飯,土鍋|釜飯|pot rice|솥밥
チャーハン,卵チャーハン|炒飯|fried rice|볶음밥
麦飯|麥飯|barley rice|보리밥
玄米|糙米|brown rice|현미
だし巻き玉子,卵焼き|玉子燒|rolled omelet|계란말이
茶碗蒸し|茶碗蒸|savory egg custard|자완무시
オムレツカレー,チーズオムレツ|歐姆蛋|omelet|오믈렛
胡麻豆腐|胡麻豆腐|sesame tofu|참깨두부
ゆし豆腐|沖繩嫩豆腐|yushi tofu|유시두부
ジーマミー豆腐|花生豆腐|peanut tofu|땅콩두부
湯葉|豆皮|yuba|유바
生麩|生麩|wheat gluten|나마후
おばんざい|京都家常菜|obanzai|오반자이
焼き魚|烤魚|grilled fish|생선구이
煮込み|燉煮|stew|조림
シチュー|燉菜|stew|스튜
松茸|松茸|matsutake|송이버섯
トリュフ|松露|truffle|트러플
ポルチーニ|牛肝菌|porcini|포르치니
しいたけ|香菇|shiitake|표고버섯
アスパラ|蘆筍|asparagus|아스파라거스
茄子|茄子|eggplant|가지
大根|白蘿蔔|daikon|무
ごぼう,ゴボウ|牛蒡|burdock|우엉
蓮根|蓮藕|lotus root|연근
ゴーヤ|苦瓜|bitter melon|고야
チャンプルー|沖繩炒什錦|champuru|찬푸루
テビチ|滷豬腳|braised pig's feet|족발
ミミガー|豬耳朵|pig's ear|돼지 귀
空芯菜|空心菜|water spinach|공심채
キムチ,カクテキ|泡菜|kimchi|김치
水キムチ,ムルキムチ|水泡菜|water kimchi|물김치
チヂミ,キムチジョン|韓式煎餅|Korean pancake|전
カンジャンケジャン|醬油蟹|soy-marinated crab|간장게장
サンナクチ,踊り食い|活章魚|live octopus|산낙지
テンジャンクク|韓式大醬湯|soybean paste soup|된장국
クッパ|韓式湯飯|gukbap|국밥
小籠包,盛園絲瓜小籠湯包|小籠包|soup dumplings|샤오롱바오
点心|點心|dim sum|딤섬
焼売|燒賣|shumai|슈마이
揚げ餃子,餃子|餃子|gyoza|교자
北京ダック|北京烤鴨|Peking duck|베이징덕
酢豚|糖醋肉|sweet and sour pork|탕수육
麻婆豆腐|麻婆豆腐|mapo tofu|마파두부
よだれ鶏|口水雞|chilled chili chicken|구수계
棒々鶏|棒棒雞|bang bang chicken|방방지
酔鶏|醉雞|drunken chicken|취계
排骨,無錫排骨|排骨|pork ribs|돼지갈비
大根餅|蘿蔔糕|turnip cake|무떡
搾菜,ザーサイ|榨菜|zha cai|자차이
杏仁豆腐|杏仁豆腐|almond jelly|안닌도후
ピザ,ニューヨーク風ピッツァ,ピザ一切れ,最高のピザ|披薩|pizza|피자
カルボナーラ|培根蛋麵|carbonara|카르보나라
ペペロンチーノ|蒜香辣椒麵|aglio e olio|페페론치노
カッペリーニ|天使麵|capellini|카펠리니
ニョッキ|麵疙瘩|gnocchi|뇨키
リゾット|燉飯|risotto|리소토
ジェノベーゼ|青醬|pesto|제노베제
カプレーゼ|卡布里沙拉|caprese|카프레제
ブッラータ|布拉塔起司|burrata|부라타
モッツァレラ|莫札瑞拉起司|mozzarella|모차렐라
チーズ|起司|cheese|치즈
アクアパッツァ|義式水煮魚|acqua pazza|아쿠아파차
グラタン|焗烤|gratin|그라탱
ポワレ|香煎魚肉|pan-seared fish or meat|푸알레
サンド,パニーニ,ホットサンド,クロックムッシュ|三明治|sandwich|샌드위치
エッグベネディクト|班尼迪克蛋|eggs Benedict|에그 베네딕트
パン,食パン,カンパーニュ|麵包|bread|빵
クロワッサン|可頌|croissant|크루아상
メロンパン|菠蘿麵包|melon bread|멜론빵
クリームパン|奶油麵包|cream bun|크림빵
シナモンロール|肉桂捲|cinnamon roll|시나몬 롤
デニッシュ,ペストリー|丹麥麵包|pastry|페이스트리
スコーン|司康|scone|스콘
フレンチトースト|法式吐司|French toast|프렌치토스트
抹茶パンケーキ,日本のパンケーキ,ふわふわパンケーキ|鬆餅|pancake|팬케이크
抹茶|抹茶|matcha|말차
抹茶アイス|抹茶冰淇淋|matcha ice cream|말차 아이스크림
抹茶ラテ|抹茶拿鐵|matcha latte|말차 라테
抹茶プリン|抹茶布丁|matcha pudding|말차 푸딩
ほうじ茶|焙茶|roasted green tea|호지차
煎茶|煎茶|sencha|센차
紅茶|紅茶|black tea|홍차
カフェラテ|拿鐵|latte|카페라테
エスプレッソ|濃縮咖啡|espresso|에스프레소
コーヒー,スペシャルティコーヒー,ブルーマウンテン,ゲイシャ|咖啡|coffee|커피
豆乳|豆漿|soy milk|두유
スムージー|冰沙|smoothie|스무디
ソフトクリーム|霜淇淋|soft-serve|소프트아이스크림
シャーベット|雪酪|sherbet|셔벗
かき氷|刨冰|shaved ice|빙수
パフェ|聖代|parfait|파르페
プリン|布丁|pudding|푸딩
パンナコッタ|義式奶酪|panna cotta|판나코타
クリームブリュレ|焦糖布蕾|crème brûlée|크렘 브륄레
モンブラン,マロンクリーム,栗のデザート|蒙布朗|Mont Blanc|몽블랑
ミルフィーユ|千層酥|mille-feuille|밀푀유
シュークリーム|泡芙|cream puff|슈크림
シフォン|戚風蛋糕|chiffon cake|시폰케이크
バスクチーズケーキ|巴斯克起司蛋糕|Basque cheesecake|바스크 치즈케이크
チョコレートケーキ|巧克力蛋糕|chocolate cake|초콜릿 케이크
デザート|甜點|dessert|디저트
和菓子|和菓子|wagashi|화과자
あんみつ|餡蜜|anmitsu|안미쓰
ぜんざい|紅豆湯|sweet red bean soup|단팥죽
わらび餅,わらび粉|蕨餅|warabi mochi|와라비모치
くず餅|葛餅|kuzu mochi|구즈모치
白玉|白玉湯圓|rice dumplings|시라타마
ずんだ餅|毛豆麻糬|edamame mochi|즌다모치
もち|麻糬|mochi|모찌
ところてん|石花凍|tokoroten|우무
フルーツ|水果|fruit|과일
いちご|草莓|strawberry|딸기
マンゴー|芒果|mango|망고
りんご|蘋果|apple|사과
バナナ|香蕉|banana|바나나
柚子|柚子|yuzu|유자
日本酒,お酒,酒|清酒|sake|사케
熱燗|熱清酒|hot sake|따뜻한 사케
泡盛|泡盛|awamori|아와모리
焼酎|燒酎|shochu|소주
紹興酒|紹興酒|Shaoxing wine|소흥주
甘酒|甘酒|amazake|아마자케
ワイン,ブルゴーニュ|葡萄酒|wine|와인
シャンパン|香檳|champagne|샴페인
カクテル|調酒|cocktail|칵테일
ウイスキー,ウィスキー|威士忌|whisky|위스키
ハイボール,highball|高球|highball|하이볼
ジン,ジントニック|琴酒|gin|진
マティーニ|馬丁尼|martini|마티니
テキーラ|龍舌蘭|tequila|테킬라
ウォッカ|伏特加|vodka|보드카
ビール,サッポロ黒ラベル,エール|啤酒|beer|맥주
おつまみ,つまみ,アテ|下酒菜|bar snacks|안주
お焦げ|鍋巴|crispy rice|누룽지
牛すじ|牛筋|beef tendon|소 힘줄
もつ鍋|內臟鍋|offal hot pot|모쓰나베
親子丼|親子丼|chicken and egg bowl|오야코동
"""
_LANGS = ("zh-TW", "en", "ko")
_NAMES = {}
for _line in _WORDS.strip().splitlines():
    _spellings, *_shown = _line.split("|")
    for _word in _spellings.split(","):
        _NAMES.setdefault(_word.casefold(), (_spellings.split(",")[0], dict(zip(_LANGS, _shown, strict=True))))


def _topology_path():
    """FOOD-TOPOLOGY.json sits beside the skill files, in the repo or the installed skill."""
    root = Path(__file__).resolve().parents[3]
    bundled = root / "integrations/muse/FOOD-TOPOLOGY.json"
    return bundled if bundled.is_file() else root / "FOOD-TOPOLOGY.json"


_PLACES = {"屋台", "居酒屋", "ファミリーレストラン"}  # where one eats, not what


def _topology_names():
    """Dish and ingredient labels from the food graph, keyed by every spelling."""
    path = _topology_path()
    if not path.is_file():
        return {}
    try:
        nodes = json.loads(path.read_text(encoding="utf-8")).get("nodes") or []
    except (OSError, ValueError):
        return {}
    found = {}
    for node in nodes:
        if node.get("type") not in ("dish", "ingredient"):
            continue
        labels = node.get("label") or {}
        japanese = str(labels.get("ja") or "").strip()
        if not japanese or japanese in _PLACES:
            continue
        shown = {
            "zh-TW": str(labels.get("zh-TW") or japanese),
            "en": str(labels.get("en") or japanese),
            "ko": str(labels.get("ko") or labels.get("en") or japanese),
        }
        entry = (japanese, shown)
        for spelling in (japanese, *labels.values()):
            word = str(spelling or "").strip()
            if word:
                found.setdefault(word.casefold(), entry)
    return found


_TOPOLOGY = _topology_names()
# Glossary dish rows also hold taste, portion and service words. Those are not Google food topics.
_GLOSSARY_SKIP = {
    "〆", "あっさり", "こってり", "コスパ", "コース", "セット", "ディナー", "ドリンク", "ランチ",
    "ボリューム満点", "ボリューム満点の", "並ぶ", "並盛り", "中盛", "中盛り", "丼", "丼ぶり", "丼物",
    "予約", "全部のせ", "全部乗せ", "具材", "単品", "厚切り", "売り切れ", "大盛", "大盛り", "小盛",
    "小盛り", "店内", "接客", "旨味", "旬", "替え玉", "替え玉無料", "替玉", "汁", "濃さ", "濃厚",
    "炙り", "焼", "焼き", "現金のみ", "盛り", "盛り付け", "肉汁", "脂の量", "自家製", "自家製麺",
    "行列", "辛", "辛い", "辛さ", "野菜", "限定", "雰囲気", "食べ放題", "食券", "飲み放題",
    "食べ飲み放題", "たべごろ", "食べ頃", "麺", "麺の硬さ", "塩", "塩味", "かつ",
}
_GLOSSARY_SKIP_SHOWN = {
    "收尾", "清爽", "濃厚油潤", "性價比", "套餐", "晚餐", "飲料", "午餐", "份量十足", "份量十足的",
    "排隊", "普通份", "中份", "丼飯", "預約", "全部配料", "配料", "單品", "厚切", "售完", "大份",
    "小份", "店內", "服務", "鮮味", "當季", "加麵", "免費加麵", "湯汁", "濃度", "濃郁", "炙燒",
    "燒", "只收現金", "份量", "擺盤", "肉汁", "油脂量", "自製", "自製麵條", "限定", "氛圍",
    "吃到飽", "餐券", "喝到飽", "吃喝到飽", "最佳品嚐", "辣", "辣度", "麵", "麵條硬度", "鹽味",
    "豬排",
}


def _glossary_names():
    """Dish spellings from the glossary, without taste, portion or service words."""
    found = {}
    for entry in GLOSSARY:
        if entry.get("category") != "dish":
            continue
        source = str(entry.get("source") or "").strip()
        shown_tw = str(entry.get("zh-TW") or source)
        if not source or source in _GLOSSARY_SKIP or shown_tw in _GLOSSARY_SKIP_SHOWN:
            continue
        shown = {
            "zh-TW": shown_tw,
            "en": str(entry.get("en") or source),
            "ko": str(entry.get("ko") or entry.get("en") or source),
        }
        found.setdefault(source.casefold(), (source, shown))
    return found


_GLOSSARY = _glossary_names()


def food_topics(topics, lang):
    """[{label, count}] of the topics that name food or drink, in `lang`, most frequent first."""
    kept = {}
    for topic in topics or ():
        key = str(topic.get("label") or "").strip().casefold()
        known = _NAMES.get(key) or _TOPOLOGY.get(key) or _GLOSSARY.get(key)
        if not known:
            continue
        word, names = known
        label = word if lang == "ja" else to_simplified(names["zh-TW"]) if lang == "zh-CN" else names.get(lang, names["en"])
        # Two spellings of one food: keep the larger count, because one review can hold both.
        kept[label] = max(kept.get(label, 0), topic.get("count") or 0)
    return [{"label": label, "count": count} for label, count in sorted(kept.items(), key=lambda x: -x[1])]
