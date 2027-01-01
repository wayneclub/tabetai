"""The kinds of food that listings print in Chinese or Japanese, in the guest's language."""
import re

from tabetai.localization.i18n import in_traditional_script, to_simplified

# Names a listing uses | Japanese | Korean | English | Spanish
_TABLE = """
居酒屋|居酒屋|이자카야|Izakaya|Izakaya
立飲,立飲居酒屋|立ち飲み|서서 마시는 술집|Standing bar|Bar de pie
壽司,寿司,鮨,棒壽司|寿司|초밥|Sushi|Sushi
迴轉壽司,回転寿司|回転寿司|회전초밥|Conveyor-belt sushi|Sushi en cinta
燒肉,焼肉|焼肉|야키니쿠|Yakiniku|Yakiniku
內臟類,ホルモン|ホルモン|호르몬(내장구이)|Offal grill|Casquería a la parrilla
牛舌,牛タン|牛タン|규탄(우설)|Beef tongue|Lengua de res
蒙古烤肉,ジンギスカン|ジンギスカン|징기스칸(양고기구이)|Lamb barbecue|Cordero a la parrilla
日本料理,和食|日本料理|일식|Japanese|Japonesa
鄉土料理,郷土料理|郷土料理|향토 요리|Regional Japanese|Japonesa regional
懷石料理,懐石料理,懐石・会席料理,會席料理|懐石料理|가이세키|Kaiseki|Kaiseki
割烹,割烹・小料理|割烹|갓포|Kappo|Kappo
拉麵,ラーメン|ラーメン|라멘|Ramen|Ramen
沾麵,つけ麺|つけ麺|츠케멘|Tsukemen|Tsukemen
擔擔麵,担担麵,担々麺,乾擔擔麵|担々麺|탄탄멘|Dandan noodles|Fideos dandan
烏龍麵,うどん|うどん|우동|Udon|Udon
咖哩烏龍麵|カレーうどん|카레 우동|Curry udon|Udon al curry
蕎麥麵,そば|そば|소바|Soba|Soba
炒麵,焼きそば|焼きそば|야키소바|Yakisoba|Yakisoba
天婦羅,天ぷら|天ぷら|덴푸라|Tempura|Tempura
炸豬排,とんかつ|とんかつ|돈카츠|Tonkatsu|Tonkatsu
炸串,串炸,串揚げ・串かつ|串カツ|쿠시카츠|Kushikatsu|Kushikatsu
炸雞,唐揚げ|唐揚げ|가라아게|Fried chicken|Pollo frito
鰻魚,うなぎ|うなぎ|장어|Eel|Anguila
大阪燒,お好み焼き|お好み焼き|오코노미야키|Okonomiyaki|Okonomiyaki
文字燒,もんじゃ焼き|もんじゃ焼き|몬자야키|Monjayaki|Monjayaki
章魚燒,たこ焼き|たこ焼き|타코야키|Takoyaki|Takoyaki
鐵板燒,鉄板焼き|鉄板焼き|철판구이|Teppanyaki|Teppanyaki
烤雞肉串,烤雞串,焼鳥,焼き鳥|焼き鳥|야키토리|Yakitori|Yakitori
串燒,串焼き|串焼き|꼬치구이|Skewers|Brochetas
爐端燒,炉端焼き|炉端焼き|로바타야키|Robatayaki|Robatayaki
雞肉料理,鳥料理|鳥料理|닭 요리|Chicken|Pollo
豬肉料理,豚肉料理|豚料理|돼지고기 요리|Pork|Cerdo
牛肉料理|牛料理|소고기 요리|Beef|Res
肉類料理,肉料理|肉料理|고기 요리|Meat|Carne
野味料理,ジビエ料理|ジビエ|지비에(야생 고기)|Game|Caza
牛排,ステーキ|ステーキ|스테이크|Steak|Filete
漢堡排,ハンバーグ|ハンバーグ|함박스테이크|Hamburg steak|Filete hamburgués
漢堡,ハンバーガー|ハンバーガー|햄버거|Hamburgers|Hamburguesas
海鮮|海鮮|해산물|Seafood|Mariscos
螃蟹,かに|かに|게|Crab|Cangrejo
河豚,ふぐ|ふぐ|복어|Fugu|Fugu
牡蠣|牡蠣|굴|Oysters|Ostras
火鍋,鍋,火鍋餐廳|鍋|전골|Hotpot|Olla caliente
日式火鍋|鍋|전골|Hotpot|Olla caliente
涮涮鍋,しゃぶしゃぶ,涮涮鍋餐廳|しゃぶしゃぶ|샤부샤부|Shabu-shabu|Shabu-shabu
壽喜燒,すき焼き|すき焼き|스키야키|Sukiyaki|Sukiyaki
大腸火鍋,內臟鍋,もつ鍋|もつ鍋|모츠나베|Offal hotpot|Olla caliente de casquería
關東煮,おでん|おでん|오뎅|Oden|Oden
蓋飯,丼飯,丼もの|丼もの|덮밥|Rice bowls|Cuencos de arroz
海鮮丼,海鮮蓋飯|海鮮丼|해산물 덮밥|Seafood rice bowls|Cuencos de arroz con mariscos
食堂,定食|食堂|정식|Set meals|Menús del día
咖喱,咖哩,カレー|カレー|카레|Curry|Curry
印度咖哩|インドカレー|인도 카레|Indian curry|Curry indio
湯咖哩,スープカレー|スープカレー|수프 카레|Soup curry|Curry de sopa
餃子|餃子|교자|Gyoza|Gyoza
沖繩料理,沖縄料理|沖縄料理|오키나와 요리|Okinawan|Okinawense
豆腐料理|豆腐料理|두부 요리|Tofu|Tofu
創新,創新料理,イノベーティブ|イノベーティブ|이노베이티브|Innovative|Innovadora
創作料理,創意料理|創作料理|창작 요리|Creative|Creativa
洋食|洋食|경양식|Japanese-style Western|Occidental japonesa
法式料理,法國料理,フランス料理,フレンチ|フレンチ|프렌치|French|Francesa
義大利料理,義式料理,イタリアン,イタリア料理|イタリアン|이탈리안|Italian|Italiana
義大利麵,パスタ|パスタ|파스타|Pasta|Pasta
披薩,ピザ|ピザ|피자|Pizza|Pizza
西班牙料理,スペイン料理|スペイン料理|스페인 요리|Spanish|Española
美國料理|アメリカ料理|미국 요리|American|Estadounidense
餐酒館,小酒館,ビストロ|ビストロ|비스트로|Bistro|Bistró
中華料理,中式料理,中餐,中菜館,中華|中華料理|중화요리|Chinese|China
四川料理|四川料理|사천요리|Sichuan|Sichuanesa
粵菜,粵菜館,広東料理,廣東料理|広東料理|광둥요리|Cantonese|Cantonesa
台灣菜,台灣料理,台湾料理|台湾料理|대만 요리|Taiwanese|Taiwanesa
韓國料理,韓国料理,韓國餐廳|韓国料理|한식|Korean|Coreana
泰國料理,タイ料理|タイ料理|태국 요리|Thai|Tailandesa
越南料理,ベトナム料理|ベトナム料理|베트남 요리|Vietnamese|Vietnamita
印度料理,インド料理|インド料理|인도 요리|Indian|India
吃到飽,西式自助餐,ビュッフェ|ビュッフェ|뷔페|Buffet|Bufé
酒吧,バー|バー|바|Bar|Bar
餐酒吧,ダイニングバー|ダイニングバー|다이닝 바|Dining bar|Bar con cocina
葡萄酒酒吧,ワインバー|ワインバー|와인 바|Wine bar|Bar de vinos
日本酒酒吧,日本酒バー|日本酒バー|사케 바|Sake bar|Bar de sake
咖啡廳,咖啡店,カフェ|カフェ|카페|Cafe|Café
喫茶店|喫茶店|킷사텐(옛 다방)|Kissaten|Kissaten
甜點,甜食,甜品店,甜品餐廳,スイーツ|スイーツ|디저트|Desserts|Postres
蛋糕,ケーキ|ケーキ|케이크|Cake|Tarta
麵包,パン|パン|빵|Bakery|Panadería
冰品飲料|かき氷・ドリンク|빙수·음료|Ices and drinks|Helados y bebidas
早餐|朝食|아침 식사|Breakfast|Desayuno
港式點心,點心|点心|딤섬|Dim sum|Dim sum
港式|香港料理|홍콩 요리|Hong Kong|Hongkonesa
酒樓|中華レストラン|중식당|Cantonese restaurant|Restaurante cantonés
茶餐廳|香港式食堂|차찬텡|Cha chaan teng|Cha chaan teng
燒味|焼味|홍콩식 구이|Siu mei roasts|Asados siu mei
糖水|中華スイーツ|중식 디저트|Chinese desserts|Postres chinos
粉麵,粉麵店,米線|麺料理|면 요리|Noodles|Fideos
輕食|軽食|가벼운 식사|Light meals|Comidas ligeras
素食|ベジタリアン|채식|Vegetarian|Vegetariana
快餐店,速食|ファストフード|패스트푸드|Fast food|Comida rápida
潮州菜|潮州料理|차오저우 요리|Teochew|Teochew
西式,西餐,西式料理|洋食|양식|Western|Occidental
多國菜|多国籍料理|다국적 요리|International|Internacional
韓式酒館|韓国居酒屋|요리주점|Korean pub|Bar coreano
啤酒屋|ビアホール|맥주집|Beer hall|Cervecería
主題咖啡廳|テーマカフェ|테마카페|Themed cafe|Café temático
貓咖啡廳|猫カフェ|고양이카페|Cat cafe|Café de gatos
烤牛肉|牛焼肉|소고기구이|Grilled beef|Res a la parrilla
烤豬肉|豚焼肉|돼지고기구이|Grilled pork|Cerdo a la parrilla
烤腸|ホルモン焼き|곱창|Grilled intestines|Tripas a la parrilla
盲鰻|ヌタウナギ|곰장어|Hagfish|Pez bruja
韓式炸雞|韓国チキン|치킨|Korean fried chicken|Pollo frito coreano
甜辣炸雞|タッカンジョン|닭강정|Sweet and spicy fried chicken|Pollo frito dulce y picante
辣炒雞|タッカルビ|닭갈비|Dakgalbi|Dakgalbi
韓式小吃|韓国軽食|분식|Korean snacks|Aperitivos coreanos
韓式路邊攤|ポジャンマチャ|포장마차|Korean tent bar|Bar carpa coreano
刀切麵|カルグクス|칼국수|Kalguksu|Kalguksu
韓式餃子|マンドゥ|만두|Korean dumplings|Empanadillas coreanas
麵食|麺料理|국수|Noodles|Fideos
冷麵|冷麺|냉면|Naengmyeon|Naengmyeon
湯飯|クッパ|국밥|Gukbap|Gukbap
短爪章魚|イイダコ料理|주꾸미|Webfoot octopus|Pulpo de patas cortas
韓式家常飯|韓国家庭料理|백반|Korean home cooking|Cocina casera coreana
韓定食|韓定食|한정식|Korean table d'hôte|Hanjeongsik
韓式豬腳|チョッパル|족발|Jokbal|Jokbal
菜包肉|ポッサム|보쌈|Bossam|Bossam
生魚片|刺身|회|Raw fish|Pescado crudo
越南河粉|フォー|쌀국수|Pho|Pho
西班牙小菜|タパス|타파스|Tapas|Tapas
西班牙小菜吧|タパスバー|타파스 바|Tapas bar|Bar de tapas
加泰隆尼亞料理|カタルーニャ料理|카탈루냐 요리|Catalan|Catalana
地中海料理|地中海料理|지중해 요리|Mediterranean|Mediterránea
歐洲料理|ヨーロッパ料理|유럽 요리|European|Europea
英國料理|イギリス料理|영국 요리|British|Británica
希臘料理|ギリシャ料理|그리스 요리|Greek|Griega
葡萄牙料理|ポルトガル料理|포르투갈 요리|Portuguese|Portuguesa
德國料理,德式料理|ドイツ料理|독일 요리|German|Alemana
羅馬料理|ローマ料理|로마 요리|Roman|Romana
黎巴嫩料理|レバノン料理|레바논 요리|Lebanese|Libanesa
土耳其料理|トルコ料理|튀르키예 요리|Turkish|Turca
中東料理|中東料理|중동 요리|Middle Eastern|De Oriente Medio
墨西哥料理|メキシコ料理|멕시코 요리|Mexican|Mexicana
秘魯料理|ペルー料理|페루 요리|Peruvian|Peruana
澳洲料理|オーストラリア料理|호주 요리|Australian|Australiana
亞洲料理|アジア料理|아시아 요리|Asian|Asiática
東南亞料理|東南アジア料理|동남아시아 요리|Southeast Asian|Del sudeste asiático
亞洲創意料理|アジアンフュージョン|아시안 퓨전|Asian fusion|Fusión asiática
無國界料理|フュージョン料理|퓨전 요리|Fusion|Fusión
馬來西亞料理|マレーシア料理|말레이시아 요리|Malaysian|Malasia
馬來料理|マレー料理|말레이 요리|Malay|Malaya
印尼料理|インドネシア料理|인도네시아 요리|Indonesian|Indonesia
菲律賓料理|フィリピン料理|필리핀 요리|Filipino|Filipina
新加坡料理|シンガポール料理|싱가포르 요리|Singaporean|Singapurense
斯里蘭卡料理|スリランカ料理|스리랑카 요리|Sri Lankan|De Sri Lanka
小販攤位|ホーカー（屋台）|호커(노점)|Hawker stall|Puesto de comida callejera
法式小餐館|ブラッスリー|브라스리|Brasserie|Brasserie
燒烤餐廳|グリル|그릴|Grill|Parrilla
酒吧與燒烤|バー＆グリル|바 앤 그릴|Bar & grill|Bar y parrilla
早午餐|ブランチ|브런치|Brunch|Brunch
海鮮市場|海鮮市場|수산시장|Seafood market|Mercado de mariscos
生蠔吧|オイスターバー|굴 요리 바|Oyster bar|Bar de ostras
珍珠奶茶店|タピオカドリンク店|버블티 전문점|Bubble tea store|Tienda de té de burbujas
外帶壽司|持ち帰り寿司|테이크아웃 초밥|Sushi takeaway|Sushi para llevar
雞尾酒吧|カクテルバー|칵테일 바|Cocktail bar|Bar de cócteles
酒館|パブ|펍|Pub|Pub
純素|ヴィーガン|비건|Vegan|Vegana
清真|ハラール|할랄|Halal|Halal
健康餐|ヘルシー料理|건강식|Healthy|Saludable
美食廣場|フードコート|푸드코트|Food court|Patio de comidas
歐陸料理|コンチネンタル料理|콘티넨털 요리|Continental|Continental
飲料|ドリンク|음료|Beverages|Bebidas
手指小食|フィンガーフード|핑거푸드|Finger food|Comida para picar
印度式中華料理|インド風中華|인도식 중화요리|Indo-Chinese|Indo-china
波斯料理|ペルシャ料理|페르시아 요리|Persian|Persa
燒烤|バーベキュー|바비큐|Barbecue|Barbacoa
沙拉|サラダ|샐러드|Salad|Ensalada
街頭小吃|ストリートフード|길거리 음식|Street food|Comida callejera
阿拉伯料理|アラブ料理|아랍 요리|Arabic|Árabe
阿聯料理|エミラティ料理|에미리트 요리|Emirati|Emiratí
北印度料理|北インド料理|북인도 요리|North Indian|Del norte de la India
南印度料理|南インド料理|남인도 요리|South Indian|Del sur de la India
蒙兀兒料理|ムガル料理|무굴 요리|Mughlai|Mogol
海德拉巴料理|ハイデラバード料理|하이데라바드 요리|Hyderabadi|De Hyderabad
喀拉拉料理|ケララ料理|케랄라 요리|Kerala|De Kerala
巴基斯坦料理|パキスタン料理|파키스탄 요리|Pakistani|Pakistaní
印度香飯|ビリヤニ|비리야니|Biryani|Biryani
三明治|サンドイッチ|샌드위치|Sandwiches|Sándwiches
咖啡|コーヒー|커피|Coffee|Café
茶飲|お茶|차|Tea|Té
果汁|ジュース|주스|Juices|Zumos
冰淇淋|アイスクリーム|아이스크림|Ice cream|Helado
黎凡特料理|レバント料理|레반트 요리|Levantine|Levantina
摩洛哥料理|モロッコ料理|모로코 요리|Moroccan|Marroquí
埃及料理|エジプト料理|이집트 요리|Egyptian|Egipcia
敘利亞料理|シリア料理|시리아 요리|Syrian|Siria
拉丁美洲料理|ラテンアメリカ料理|라틴아메리카 요리|Latin American|Latinoamericana
巴西料理|ブラジル料理|브라질 요리|Brazilian|Brasileña
俄羅斯料理|ロシア料理|러시아 요리|Russian|Rusa
當代料理|コンテンポラリー|컨템퍼러리|Contemporary|Contemporánea
現代歐洲料理|モダンヨーロピアン|모던 유러피언|Modern European|Europea moderna
阿富汗料理|アフガニスタン料理|아프가니스탄 요리|Afghan|Afgana
尼泊爾料理|ネパール料理|네팔 요리|Nepalese|Nepalesa
烤肉串|ケバブ|케밥|Kebab|Kebab
沙威瑪|シャワルマ|샤와르마|Shawarma|Shawarma
下酒小食|バーフード|바 푸드|Bar food|Comida de bar
高級餐飲|ファインダイニング|파인 다이닝|Fine dining|Alta cocina
土耳其小酒館|メイハネ|메이하네|Meyhane|Meyhane
家常菜|家庭料理|가정식|Home cooking|Cocina casera
東亞料理|東アジア料理|동아시아 요리|Far Eastern|Del Lejano Oriente
愛琴海料理|エーゲ海料理|에게해 요리|Aegean|Del Egeo
鄂圖曼料理|オスマン料理|오스만 요리|Ottoman|Otomana
"""
# Other names for the rows above: how Korean listings write them, and those listings' own Chinese.
_ALIASES = """
肉類料理|肉类,肉類,육류,고기
韓國料理|韩食,韩餐,韓食
韓式酒館|料理酒店,술집
啤酒屋|扎啤,호프,맥주
咖啡廳|咖啡厅,커피전문점
主題咖啡廳|主题咖啡厅
甜點|디저트카페
烤豬肉|烤猪肉,삼겹살
烤腸|牛肠,막창
鰻魚|鳗鱼,민물장어
盲鰻|盲鳗菜
韓式炸雞|炸鸡
甜辣炸雞|辣炸鸡丁
雞肉料理|鸡肉料理,닭요리
豬肉料理|猪肉料理
日本料理|日餐堂
拉麵|일본식라면
炸豬排|돈까스
涮涮鍋|샤브샤브
海鮮|해물,생선,해산물요리
韓式小吃|综合面食,떡볶이
韓式路邊攤|包装马车,실내포장마차
刀切麵|刀切面
韓式餃子|饺子
麵食|面条
短爪章魚|短蛸料理
韓式家常飯|家常饭,가정식
麵包|面包店,제과,베이커리
蛋糕|蛋糕专门
義大利料理|意大利饮食
泰國料理|อาหารไทย,ร้านอาหารไทย,ภัตตาคารอาหารไทย
印度料理|印度饮食
披薩|比萨
中華料理|중식
酒吧|칵테일바
西班牙小菜吧|Tapas Bars
加泰隆尼亞料理|Catalonian
越南河粉|Pho restaurant,Phở
葡萄牙料理|葡萄牙餐廳,葡國菜
壽司|Sushi Bar,Sushi Bars,Sushi restaurant
披薩|Pizzeria
漢堡|Burger,Burgers,Burger Joint
牛排|Steakhouse,Steakhouses,Steak house
酒館|Pubs,Pub grub
羅馬料理|Romano
法式小餐館|Brasseries
早午餐|Breakfast & Brunch
馬來料理|Malay Restaurant
日本料理|Authentic Japanese
澳洲料理|Modern Australian
四川料理|Szechuan
印尼料理|印尼风味餐馆,印尼巴东风味餐馆
中華料理|中餐馆
泰國料理|泰国风味餐馆
吃到飽|自助餐馆
多國菜|International
海鮮|Fish and seafood
海鮮市場|Seafood Markets
亞洲料理|아시아
火鍋|Hot Pot
義大利麵|Pasta Shops
波斯料理|Iranian
燒烤|BBQ
沙拉|Salads
健康餐|Healthy Food
三明治|Sandwich
亞洲料理|Pan Asian,Pan-Asian
阿富汗料理|Afghani
甜點|Dessert
輕食|Cafe Food
烤肉串|Kebabs,Kebab shop,Doner kebab restaurant
純素|Vegan
"""
# How Turkish listings write them. An English reader gets the English name, also for those without a Turkish letter.
_TURKISH_ALIASES = """
肉類料理|Et
燒烤餐廳|Kebap,Ocakbaşı
土耳其料理|Türk Mutfağı
海鮮|Balık ve Deniz Ürünleri
地中海料理|Akdeniz Mutfağı
亞洲料理|Asya Mutfağı
日本料理|Japon Mutfağı
義大利料理|İtalyan Mutfağı
多國菜|Dünya Mutfağı
義大利料理|İtalyan
法式料理|Fransız Mutfağı
中華料理|Çin Mutfağı
墨西哥料理|Meksika Mutfağı
印度料理|Hint Mutfağı
西班牙料理|İspanyol Mutfağı
東亞料理|Uzak Doğu Mutfağı
愛琴海料理|Ege Mutfağı
鄂圖曼料理|Osmanlı Mutfağı
家常菜|Ev Yemekleri
街頭小吃|Sokak Lezzetleri
義大利麵|Makarna
咖啡|Kahve
早餐|Kahvaltı
甜點|Tatlı
沙拉|Salata
壽司|Suşi
素食|Vejetaryen
"""
# Chinese names that a Chinese reader keeps, for the other languages only.
_CHINESE_ALIASES = """
中華料理|中菜外賣
西班牙料理|西班牙菜
港式點心|點心輕食
台灣菜|台式
四川料理|川菜,四川菜
日本料理|日本菜,日式料理,日式
韓國料理|韓國菜,韓式
泰國料理|泰國菜,泰式料理,泰式
越南料理|越南菜,越式
義大利料理|意大利菜,意式
法式料理|法國菜,法式
印度料理|印度菜
吃到飽|自助餐
麵包|餅店,麵包店
甜點|甜品/糖水
"""
_COLUMN = {"ja": 1, "ko": 2, "en": 3, "es": 4}
_ROWS = [row.split("|") for row in _TABLE.strip().splitlines()]
_KINDS = {name: row for row in _ROWS for name in (*row[0].split(","), *row[1:])}
_OTHER = {name: _KINDS[known] for known, names in (row.split("|") for row in (_ALIASES + _TURKISH_ALIASES + _CHINESE_ALIASES).split("\n") if row) for name in names.split(",")}
_TURKISH = {name for row in _TURKISH_ALIASES.split("\n") if row for name in row.split("|")[1].split(",")}
_KEPT = {name for row in _CHINESE_ALIASES.split("\n") if row for name in row.split("|")[1].split(",")}
_LATIN = {name.casefold(): row for name, row in [*_OTHER.items(), *_KINDS.items()] if name.isascii()}
# These say that the place serves food, or rents a room. A guest learns nothing from them.
_EMPTY = frozenset({"restaurant", "restaurants", "takeout", "takeout restaurant", "takeaway", "food", "family", "small plates", "餐馆",
                    "venues & event spaces"})
_HANGUL = re.compile(r"[\uac00-\ud7a3]")
_VENUE = re.compile(r"(?:餐館|餐廳|店)$")
_FOREIGN = re.compile(r"[\u0e00-\u0e7f\u3040-\u30ff\uac00-\ud7a3]")
_UNREAD = {"ja": re.compile(r"[\u0e00-\u0e7f\u4e00-\u9fff\uac00-\ud7a3]"), "ko": re.compile(r"[\u0e00-\u0e7f\u3040-\u30ff\u4e00-\u9fff]"),
           "en": re.compile(r"[\u0e00-\u0e7f\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7a3]"),
           "es": re.compile(r"[\u0e00-\u0e7f\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7a3]")}


def kind_name(label, lang):
    """One kind of food for a list that must not lose any: unknown ones stay as the listing has them."""
    return kinds_text(label, lang) or label


def _named(label, lang):
    """The table's name for one kind, or None when the table does not know it."""
    label = label.strip()
    if lang == "ko" and _HANGUL.search(label):
        return label
    for name in (label, re.sub(r"\s*[(（].*?[)）]$", "", label)):
        row = _KINDS.get(name) or _OTHER.get(name) or _LATIN.get(name.casefold())
        if name.isascii() and lang == "en":
            return row[_COLUMN["en"]] if name in _TURKISH else label if row else None
        if row and name.isascii() and lang not in _COLUMN:
            chinese = row[0].split(",")[0]
            return to_simplified(chinese) if lang == "zh-CN" else chinese
        if row and lang in _COLUMN:
            return row[_COLUMN[lang]]
        # A Chinese reader keeps the listing's own Chinese. Korean, Japanese and a Korean site's Chinese are replaced.
        if row and not name.isascii():
            chinese = row[0].split(",")[0] if name in _OTHER and name not in _KEPT or _FOREIGN.search(name) else label
            return to_simplified(chinese) if lang == "zh-CN" else chinese
    if (plain := _VENUE.sub("", _in_traditional(label))) not in ("", label) and _KINDS.get(plain):
        return _named(plain, lang)  # 越南河粉餐馆 is a place for 越南河粉
    return None


def _in_traditional(label):
    """A kind in Simplified Chinese with Traditional characters. One that Japanese can write stays, since it may be Japanese."""
    try:
        label.encode("shift_jis")
        return label
    except UnicodeEncodeError:
        return in_traditional_script(label)


def _labels(text):
    return [label.strip() for label in re.split(r"[,、，]|\s/\s", text or "")
            if label.strip() and label.strip().casefold() not in _EMPTY]


def _joined(names, lang):
    return ("、" if lang == "ja" else ", ").join(dict.fromkeys(names))


def known_kinds(text, lang):
    """The kinds of food when the table names every one of them, else None. Such a line needs no translator.

    "Restaurant" alone gives "": it names no kind, so there is nothing to show or to translate."""
    if (text or "").strip() and not _labels(text):
        return ""
    names = [_named(label, lang) for label in _labels(text)]
    return _joined(names, lang) if names and all(names) else None


def kinds_text(text, lang, translate=None):
    """A listing's kinds of food as a guest reads them. A kind without a known name in that language is left out.

    `translate` may name a kind that the table does not know."""
    if lang not in _COLUMN:
        return ", ".join(dict.fromkeys(
            _named(label, lang) or (_in_traditional(label) if lang == "zh-TW" else label) for label in _labels(text)))
    shown = []
    for label in _labels(text):
        name = _named(label, lang)
        if not name:
            name = translate(label) if translate else label
            if _UNREAD[lang].search(name) and not (lang == "ja" and re.search(r"[\u3040-\u30ff]", name)):
                continue
        shown.append(name)
    return _joined(shown, lang)
