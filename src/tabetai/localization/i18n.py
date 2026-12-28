"""Tabetai i18n."""

import json
import re
from pathlib import Path

_LOCALE = Path(__file__).with_name("locale")
_STRINGS = json.loads((_LOCALE / "strings.json").read_text(encoding="utf-8"))
# Single-source glossary (locale/glossary.json): common-confusables seed
# vocabulary integrating every accumulated correction (dish names, place
# machine-translation fixes, food/pill labels, booking terms). Program
# fallback, seed cache and agent batch-translation hints all read this one
# file -- never maintain a second copy. It is a seed, not exhaustive
# correction; new terms arrive via local overlay + export-translations PR.
GLOSSARY = json.loads((_LOCALE / "glossary.json").read_text(encoding="utf-8"))["entries"]



# Traditional -> simplified script conversion (zh-CN). Covers the UI /
# glossary vocabulary plus common characters; script conversion only,
# wording differences (訂位/预订) are handled in the zh-CN strings.
_T2S_PAIRS = (
    "綜综網网連結啟启曆历乾干備备價价優优兒儿內内務务單单噴喷嚐尝圍围堅坚場场壽寿婦妇學学寧宁寬宽寵宠"
    "帶带幫帮幾几廂厢廣广強强慶庆戶户揚扬換换擇择擔担擠挤擺摆攜携敞敞數数時时曆历"
    "會会業业極极樂乐橋桥機机橫横氣气涼凉淨净淺浅湯汤溏溏溫温滿满漢汉潤润澀涩濃浓"
    "濱滨瀨濑為为烏乌無无熱热燒烧營营現现環环當当盤盘確确碼码祝祝窮穷範范約约結结"
    "綁绑綜综綠绿綱纲網网綾绫線线編编總总羅罗華华菸烟葉叶葡葡蔥葱蔬蔬蕎荞薑姜薦荐"
    "藏藏藝艺號号蝦虾蟹蟹裝装裡里製制見见規规親亲觀观訂订訪访評评話话認认請请論论"
    "講讲變变豬猪貝贝費费車车軍军較较輪轮連连過过適适選选鄰邻醬酱銀银錢钱錦锦鍋锅"
    "鐘钟鐵铁長长門门開开間间隊队雞鸡離离難难電电靜静項项預预頭头額额類类飛飞飯饭"
    "飲饮飽饱餃饺餅饼餐餐餛馄駒驹鬧闹魚鱼鮮鲜鰹鲣鰻鳗鴨鸭鶴鹤鹽盐麥麦麵面點点齋斋"
    "齡龄龍龙東东樂乐難难涩涩濱滨錦锦葉叶廣广內内銀银門门綾绫學学藝艺綱纲橫横國国"
    "這这們们個个為为來来關关見见長长鶴鹤綠绿齋斋雲云風风氣气電电話话號号場场區区"
    "縣县島岛灣湾宮宫館馆廳厅樓楼層层間间點点鐘钟飯饭麵面湯汤燒烧雞鸡魚鱼蝦虾貝贝"
    "豬猪鴨鸭鹽盐醬酱價价萬万圓圆總总無无現现實实應应該该還还進进遠远運运達达邊边"
    "過过線线車车離离鐵铁橋桥歡欢愛爱國国圖图圓圆團团園园圍围報报壓压塵尘夢梦奮奋"
    "奪夺獎奖婦妇媽妈嬰婴孫孙學学宮宫實实寬宽寶宝將将專专尋寻導导屆届屬属屢屢層层"
    "岡冈島岛嶽岳巖岩幣币幫帮幹干幾几庫库應应廟庙廢废廣广廠厂彈弹強强彌弥彎弯彙汇"
    "後后徑径從从復复徵征徹彻恆恒悅悦惡恶惱恼愛爱態态慘惨慣惯慶庆憂忧憐怜憑凭憶忆"
    "應应懷怀懶懒懸悬懼惧戀恋戰战戲戏戶户拋抛擔担據据擠挤擬拟擴扩擺摆攝摄攜携敗败"
    "敵敌數数斂敛斃毙斷断於于時时晉晋曬晒曆历曉晓書书會会朧胧東东條条棄弃業业極极"
    "樂乐樞枢標标樣样樸朴樹树橋桥機机橫横欄栏權权歡欢歐欧歷历殘残殼壳毀毁氣气決决"
    "沒没況况涼凉淚泪淨净淺浅測测港港湯汤準准溫温滿满漢汉潤润澀涩濃浓濱滨瀨濑灣湾"
    "災灾為为烏乌無无熱热燒烧營营爺爷爾尔牆墙獲获獸兽現现環环產产畫画異异當当疊叠"
    "療疗發发盜盗盡尽監监盤盘盧卢礦矿碼码礎础祿禄禍祸種种稱称穀谷窮穷窯窑競竞筆笔"
    "範范築筑簡简糧粮紀纪約约紅红納纳紐纽純纯紙纸級级紛纷素素索索細细終终組组結结"
    "絕绝給给統统絲丝經经綜综綠绿緊紧緒绪線线緯纬編编緣缘繩绳繪绘繼继續续纏缠纖纤"
    "羅罗罰罚罷罢聖圣聞闻聯联聰聪聲声肅肃脅胁脈脉腦脑臘腊臟脏臺台與与舊旧莊庄華华"
    "萬万葉叶著著葡葡蔥葱蕭萧蕎荞薑姜薦荐藏藏藝艺藥药蘇苏蘭兰處处虛虚號号蝦虾蟹蟹"
    "蠟蜡術术衛卫衝冲裝装裡里製制複复見见規规視视親亲覺觉覽览觀观訂订計计訊讯討讨"
    "訓训記记訪访設设許许訴诉診诊詞词試试詩诗話话該该詳详認认語语誠诚誤误說说誰谁"
    "課课調调談谈請请論论諭谕諮咨諸诸諾诺謀谋謝谢謠谣謹谨證证識识譯译議议護护譽誉"
    "讀读變变讓让讚赞豈岂豬猪貝贝負负財财貢贡貧贫貨货販贩貪贪貫贯責责貯贮貴贵買买"
    "貸贷費费貼贴貿贸賀贺賄贿賃赁資资賈贾賊贼賓宾賜赐賞赏賠赔賢贤賣卖賦赋質质賬账"
    "賭赌賴赖賺赚購购賽赛贊赞贈赠贍赡贏赢贓赃趙赵趕赶趨趋跡迹踐践踴踊車车軍军軟软"
    "軸轴較较載载輔辅輕轻輛辆輝辉輩辈輪轮輯辑輸输轄辖轉转轟轰辭辞農农迴回連连週周"
    "進进遊游運运過过達达違违遙遥適适遲迟選选遺遗遼辽邁迈還还邊边邏逻鄰邻鄭郑鄧邓"
    "醫医醬酱釋释裡里重重鈔钞鉛铅銀银銅铜銘铭銳锐銷销鋁铝鋪铺鋼钢錄录錦锦錫锡錢钱"
    "錯错鍋锅鍛锻鍵键鎖锁鎮镇鏡镜鐘钟鐵铁鑄铸鑑鉴鑰钥鑲镶長长門门閃闪閉闭開开閏闰"
    "閒闲間间閣阁閱阅隊队階阶際际隨随險险隱隐隸隶隻只雙双雜杂雞鸡離离難难雲云電电"
    "靈灵靜静非非靠靠面面韋韦韓韩響响頁页頂顶項项順顺須须頌颂預预頑顽頒颁頓顿領领"
    "頗颇頭头頰颊頸颈頻频題题額额顏颜願愿類类顧顾顫颤顯显風风飛飞飄飘飯饭飲饮飽饱"
    "飾饰餃饺餅饼養养餌饵餐餐餓饿餘余餡馅館馆餾馏饅馒饋馈饑饥饒饶饗飨馬马馭驭馮冯"
    "馳驰駁驳駐驻駒驹駕驾駝驼駛驶駭骇駱骆駿骏騎骑騁骋騙骗騷骚驃骠驕骄驗验驚惊驛驿"
    "驟骤驢驴驥骥驪骊髒脏體体髖髋髮发鬆松鬍胡鬧闹鬱郁魚鱼魯鲁鮮鲜鯉鲤鯊鲨鯨鲸鰹鲣"
    "鰻鳗鱷鳄鱸鲈鳥鸟鳩鸠鳳凤鳴鸣鴨鸭鴻鸿鴿鸽鵝鹅鵬鹏鶴鹤鷹鹰鷺鹭鸚鹦鸞鸾鹹咸"
    "鹽盐麗丽麥麦麵面麻麻麼么黃黄黑黑點点黨党齊齐齋斋齒齿齡龄龍龙龜龟"
    "檳槟櫻樱滷卤漿浆濟济燉炖籠笼糰团紹绍縮缩義义腸肠膽胆蓋盖蓮莲蔔卜薩萨蘆芦蘋苹蘿萝蜆蚬螢萤蠣蛎閘闸飩饨鮑鲍鮪鲔鮭鲑鯛鲷鯡鲱鰭鳍麩麸捲卷沖冲"
)
_T2S = str.maketrans({a: b for a, b in zip(_T2S_PAIRS[::2], _T2S_PAIRS[1::2])})


def to_simplified(text):
    return text.translate(_T2S) if text else text


DEFAULT_LANG = "en"  # UI fallback; agents pass --lang from the user's chat language.


def _glossary_pairs(categories):
    out = {}
    for e in GLOSSARY:
        if e["category"] not in categories:
            continue
        for lang in ("zh-TW", "en", "ko"):
            if e.get(lang) and e[lang] != e["source"]:
                out.setdefault(lang, []).append([e["source"], e[lang]])
        # zh-CN derives from the zh-TW value by script conversion, except
        # place_mt_correction whose source is already simplified/mistranslated
        # Chinese: there the correction itself converts (東京 -> 东京).
        if e.get("zh-TW"):
            cn = to_simplified(e["zh-TW"])
            if cn != e["source"]:
                out.setdefault("zh-CN", []).append([e["source"], cn])
    return out


# Dish/course/menu fallback dictionary, built from the glossary.
DISH_I18N = _glossary_pairs({"dish", "booking"})

# Place-name safety net (last resort only; structured template rendering in
# translate.py is the primary path): Tabelog's localized pages mistranslate
# station/line names (日比谷線 -> 日比穀線, 御徒町 -> 禦徒町) and leak
# simplified forms. Addresses/restaurant names never pass through here.
PLACE_I18N = _glossary_pairs({"place_mt_correction"})


def _normalize_place(text, lang):
    if not text or lang == "ja": return text
    out = text
    for wrong, right in sorted(PLACE_I18N.get(lang or DEFAULT_LANG, []),
                               key=lambda e: len(e[0]), reverse=True):
        out = out.replace(wrong, right)
    return out


def _counter(text, lang):
    """Japanese counters are not Chinese: N品 (dishes) -> N道 / N items /
    N가지. Pattern, not enumeration; 単品 (single item) has no digit and
    is untouched."""
    unit = {"zh-TW": " 道", "zh-CN": " 道", "en": " items", "ko": "가지"}.get(lang)
    if not unit:
        return text
    return re.sub(r"(\d+)\s*品", r"\1" + unit, text)


def _translate_dish(name, lang):
    """Translate a course/dish name fully into the user language.

    Tabelog's localized pages half-translate names (e.g. 比內雞蕎麥中,
    煮干SOBA), so the dictionary covers Japanese originals and those
    mangled mixed forms alike, longest match first. The card shows the
    translated name only — no original in parentheses, which would put
    the untranslated text right back on the card; the summary keeps the
    original course name for booking. No dictionary hit keeps the
    original, never invented."""
    if not name or lang == "ja": return name
    out = name
    for ja, tr in sorted(DISH_I18N.get(lang or DEFAULT_LANG, []),
                         key=lambda e: len(e[0]), reverse=True):
        out = out.replace(ja, tr)
    out = _counter(out, lang)
    out = re.sub(r"^[）)]\s*", "", out).strip()
    out = out.replace("蕎麥麵麵", "蕎麥麵").replace("麵麵", "麵").replace("丼飯飯", "丼飯")
    out = re.sub(r"[がを]$", "", out).strip()
    return out or name


def _japanese_prose(text):
    """Whole sentences in Japanese. Chinese reviews quote Japanese names, so a little hiragana is not enough."""
    letters = len(re.findall(r"[^\W\d_]", text))
    return len(re.findall(r"[ぁ-ゖ]", text)) * 4 >= letters > 0


def _translate_text(text, lang):
    """Translate descriptive prose (review summary, compare reason, review
    excerpt) with the same fixed dictionary. Agent-written summaries and
    Tabelog's half-translated excerpts leak Japanese terms into otherwise
    Chinese text (煮干湯頭, 自家製細麵, 中華麵, 和え玉); those are not
    Chinese and must not reach the card — 煮干 becomes 小魚乾, 自家製
    becomes 自製. Prose-safe: no name-only trimming, **good** / !!caution!!
    markup is preserved. Restaurant names are never passed through here.

    Japanese sentences stay as written: swapping words inside them turns
    丁寧かつ上質 into 丁寧Cutlet上質, which nobody can read."""
    if not text or lang == "ja" or _japanese_prose(text): return text
    out = text
    for ja, tr in sorted(DISH_I18N.get(lang or DEFAULT_LANG, []),
                         key=lambda e: len(e[0]), reverse=True):
        out = out.replace(ja, tr)
    out = out.replace("蕎麥麵麵", "蕎麥麵").replace("麵麵", "麵").replace("丼飯飯", "丼飯")
    out = _normalize_place(_counter(out, lang), lang)
    return to_simplified(out) if lang == "zh-CN" else out


# Fixed UI-text i18n dictionaries (saves tokens: the agent never re-translates
# fixed text). Restaurant/course names stay original; the agent writes review
# summaries in the user's language. --lang selects the dictionary.

I18N = _STRINGS["I18N"]


# Food labels for allergy / avoided-ingredient warnings, keyed by canonical key.

FOOD_I18N = {e["key"]: {k: e[k] for k in ("zh-TW", "en", "ja", "ko") if e.get(k)} | ({"zh-CN": to_simplified(e["zh-TW"])} if e.get("zh-TW") else {})
             for e in GLOSSARY if e["category"] == "food_label"}


def _food_label(args, key, fallback=None):
    return FOOD_I18N.get(key, {}).get(_lang(args)) or fallback or key



PILL_I18N = {e["key"]: {k: e[k] for k in ("zh-TW", "en", "ja", "ko") if e.get(k)} | ({"zh-CN": to_simplified(e["zh-TW"])} if e.get("zh-TW") else {})
             for e in GLOSSARY if e["category"] == "pill_label"}


def _lang(args):
    lang = getattr(args, "lang", None) or DEFAULT_LANG
    return lang if lang in I18N else DEFAULT_LANG


def _t(args, key, **kw):
    return I18N[_lang(args)][key].format(**kw)



WEEKDAYS = _STRINGS["WEEKDAYS"]


def _weekday(args, iso_date):
    import datetime
    return WEEKDAYS[_lang(args)][datetime.date.fromisoformat(iso_date).weekday()]


def _pill_text(args, pill):
    return PILL_I18N.get(pill, {}).get(_lang(args), pill)


def food_alternative_label(args, row):
    """Distinguish documented regional associations from nearby similar food."""
    key = "regional_" + row["regional_dish"]
    if (row.get("food_evidence") or {}).get("source") and key in I18N[_lang(args)]:
        return _t(args, key)
    return _t(args, "nearby_food", dish=row["category_evidence"])
