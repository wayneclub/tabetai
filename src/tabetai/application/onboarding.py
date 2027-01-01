"""First-run onboarding: one greeting plus five tappable examples, shown once.

The copy lives here so every install says the same thing in all six
languages. Platform wording stays generic: booking platforms differ by
country (Tabelog and friends are Japan), so the greeting never names
one country's platforms as if they were global. The whole greeting is rendered by code into one HTML widget file
(first line carries the Tabi GIF inline at text size; a markdown image in
chat text renders as a bare link, and splitting widget from text makes two
bubbles with a gap). The host shows that widget, turns the labels into chat
options, and marks the guide seen. The seen flag is a local workspace file
with no personal data. Anyone who already has tabetai data (favorites,
bookings, waitlist or preferences) is an existing user and never sees it.
"""

import html
import json
import os
from datetime import datetime, timezone

DEFAULT_FILE = os.path.expanduser("~/workspace/tabetai-onboarding.json")
EXISTING_DATA = (
    "tabetai-favorites.json",
    "tabetai-bookings.json",
    "tabetai-waitlist.json",
    "tabetai-preferences.json",
)

# intent -> what the label starts; SKILL.md owns the follow-up question.
COPY = {
    "zh-TW": {
        "greeting": "嗨嗨，我是 Tabi 🍣\n你也餓了嗎？我剛剛才在想等一下要吃什麼欸。\n想吃什麼跟我說就好，『附近有好吃的嗎』這種也可以，不用想得很完整，剩下的交給我。\n- 你去哪個國家，我就用那邊的訂位平台自動一起比，你不用自己開好幾個網站慢慢看\n- 每家店我都會把重點整理成小卡：評分、大家常點的菜和酒、價錢和位置，一眼就看完\n- 沒登入也能先找店、看有沒有位，要訂的時候再處理就好\n下面挑一個情境玩玩看，或直接告訴我想吃什麼，都可以喔。",
        "note": "※ 日本、韓國、台灣和美國最完整，東南亞、歐洲、中東、加拿大、澳洲等其他地區也能找店",
        "options": [
            ("preference", "我不吃辣和生食、喜歡安靜禁菸的店，先記住，之後推薦自動避開"),
            ("seasonal", "冬天在金澤，什麼季節料理最好吃？順便幫我找店"),
            ("bookable_waitlist", "明天晚上新宿兩個人，只推現在訂得到的，滿了就幫我候補盯位"),
            ("favorites", "這家銀座燒肉先幫我收藏起來，下次去銀座提醒我附近有這家"),
            ("faq", "第一次用會跳允許卡？先看常見問題 Q&A"),
        ],
    },
    "zh-CN": {
        "greeting": "嗨嗨，我是 Tabi 🍣\n你也饿了吗？我刚刚才在想等一下要吃什么欸。\n想吃什么跟我说就好，『附近有好吃的吗』这种也可以，不用想得很完整，剩下的交给我。\n- 你去哪个国家，我就用那边的订位平台自动一起比，你不用自己开好几个网站慢慢看\n- 每家店我都会把重点整理成小卡：评分、大家常点的菜和酒、价钱和位置，一眼就看完\n- 没登录也能先找店、看有没有位，要订的时候再处理就好\n下面挑一个情境玩玩看，或直接告诉我想吃什么，都可以哦。",
        "note": "※ 日本、韩国、台湾和美国最完整，东南亚、欧洲、中东、加拿大、澳洲等其他地区也能找店",
        "options": [
            ("preference", "我不吃辣和生食、喜欢安静禁烟的店，先记住，之后推荐自动避开"),
            ("seasonal", "冬天在金泽，什么季节料理最好吃？顺便帮我找店"),
            ("bookable_waitlist", "明天晚上新宿两个人，只推现在订得到的，满了就帮我候补盯位"),
            ("favorites", "这家银座烧肉先帮我收藏起来，下次去银座提醒我附近有这家"),
            ("faq", "第一次用会跳允许卡？先看常见问题 Q&A"),
        ],
    },
    "en": {
        "greeting": "Hey hey, I'm Tabi 🍣\nHungry too? I was literally just thinking about what to eat next.\nJust tell me what you're craving. \"Anything good nearby?\" totally works, no need to have it all figured out. Leave the rest to me.\n- Whichever country you're in, I automatically compare that country's booking platforms together, so you don't have to open several sites yourself\n- Every place comes as a tidy card with the essentials: rating, the dishes and drinks people actually order, price and location, all at a glance\n- No login needed to browse and check seats first; we only deal with that when you actually book\nPick a scenario below to play with, or just tell me what you feel like eating.",
        "note": "※ Best in Japan, Korea, Taiwan and the US. I can also find places in Southeast Asia, Europe, the Middle East, Canada, Australia and beyond",
        "options": [
            ("preference", "I don't eat spicy food or raw fish and I like quiet, non-smoking places — remember that and steer clear in recommendations"),
            ("seasonal", "Winter in Kanazawa: what's the best seasonal food? Find me a place too"),
            ("bookable_waitlist", "Tomorrow night in Shinjuku, two people — only places I can book now, and if the one I want is full, watch for a seat"),
            ("favorites", "Save this Ginza yakiniku place to my favorites and remind me when I'm near Ginza next time"),
            ("faq", "First search asks to allow websites? See the Q&A first"),
        ],
    },
    "ja": {
        "greeting": "やっほー、Tabiだよ 🍣\nお腹すいてない？私もちょうど次何食べようか考えてたところ。\n食べたいもの、そのまま言ってくれれば大丈夫。「近くにおいしい店ある？」みたいな感じでOK、完璧に考えなくていいよ。あとは任せて。\n- どの国に行っても、その国の予約サイトを自動でまとめて比べるから、自分でいくつもサイトを開かなくて大丈夫\n- お店は要点をカードに整理するよ：評価、みんながよく頼む料理とお酒、値段と場所がひと目で分かる\n- ログインなしでも先にお店探しと空席チェックができる。予約のときに考えればOK\n下のシナリオで遊んでみてもいいし、食べたいものをそのまま言ってくれてもいいよ。",
        "note": "※ 日本・韓国・台湾・アメリカが得意です。東南アジア・ヨーロッパ・中東・カナダ・オーストラリアなど、ほかの地域のお店も探せます",
        "options": [
            ("preference", "辛いものと生ものが苦手で、静かで禁煙の店が好き。覚えておいて、おすすめでは避けて"),
            ("seasonal", "冬の金沢、季節料理で一番おいしいのは？お店も探して"),
            ("bookable_waitlist", "明日の夜、新宿で2人。今すぐ予約できる店だけ。行きたい店が満席なら、空席を裏で見張って"),
            ("favorites", "この銀座の焼肉店をお気に入りに保存して、次に銀座へ行くとき近くにあるって教えて"),
            ("faq", "初めての検索で許可カードが出る？まずQ&Aを見て"),
        ],
    },
    "ko": {
        "greeting": "안녕안녕, Tabi예요 🍣\n배고프죠? 저도 방금 다음에 뭐 먹을지 생각하고 있었어요.\n뭐 먹고 싶은지 그냥 말해줘요. \"근처에 맛있는 거 있어?\" 이런 것도 돼요, 다 정해서 말 안 해도 돼요. 나머지는 저한테 맡겨요.\n- 어느 나라에 가든 그 나라 예약 플랫폼을 자동으로 같이 비교해요. 사이트 여러 개를 직접 열 필요 없어요\n- 가게마다 핵심만 카드로 정리해줘요: 평점, 사람들이 자주 시키는 음식과 술, 가격과 위치를 한눈에 볼 수 있어요\n- 로그인 없이도 먼저 가게 찾고 자리 있는지 볼 수 있어요. 예약할 때 처리하면 돼요\n아래 상황 중 하나 골라서 놀아봐도 좋고, 먹고 싶은 걸 그냥 말해줘도 돼요.",
        "note": "※ 일본, 한국, 대만, 미국을 가장 잘 알아요. 동남아시아, 유럽, 중동, 캐나다, 호주 등 다른 지역의 식당도 찾을 수 있어요",
        "options": [
            ("preference", "매운 거랑 날것은 못 먹고 조용하고 금연인 곳을 좋아해요. 기억해두고 추천할 때 피해줘요"),
            ("seasonal", "겨울 가나자와, 계절 요리 중 뭐가 제일 맛있어요? 가게도 찾아줘요"),
            ("bookable_waitlist", "내일 밤 신주쿠 두 명, 지금 예약 가능한 곳만요. 가고 싶은 곳이 꽉 차면 자리 나는지 지켜봐줘요"),
            ("favorites", "이 긴자 야키니쿠 가게 즐겨찾기에 저장하고, 다음에 긴자 가면 근처에 있다고 알려줘요"),
            ("faq", "처음 검색할 때 허용 카드가 떠요? 먼저 Q&A를 봐요"),
        ],
    },
    "es": {
        "greeting": "¡Hola, hola! Soy Tabi 🍣\n¿Tú también tienes hambre? Justo estaba pensando qué comer después.\nDime qué se te antoja y listo. «¿Hay algo rico cerca?» también vale, no hace falta tenerlo todo pensado. El resto déjamelo a mí.\n- Estés en el país que estés, comparo automáticamente las plataformas de reserva de ese país, para que no tengas que abrir varios sitios tú mismo\n- Cada lugar viene en una tarjeta ordenada con lo esencial: valoración, los platos y bebidas que la gente pide de verdad, precio y ubicación, todo de un vistazo\n- No necesitas iniciar sesión para buscar y revisar mesas primero; eso lo vemos recién cuando reserves\nElige una situación de abajo para probar, o dime directamente qué te apetece comer.",
        "note": "※ Funciono mejor en Japón, Corea, Taiwán y EE. UU. También puedo buscar lugares en el Sudeste Asiático, Europa, Oriente Medio, Canadá, Australia y más",
        "options": [
            ("preference", "No como picante ni pescado crudo y me gustan los lugares tranquilos y sin humo: recuérdalo y evítalo en las recomendaciones"),
            ("seasonal", "Invierno en Kanazawa: ¿cuál es la mejor comida de temporada? Búscame también un lugar"),
            ("bookable_waitlist", "Mañana por la noche en Shinjuku, dos personas: solo lugares que pueda reservar ahora, y si el que quiero está lleno, vigila si se libera una mesa"),
            ("favorites", "Guarda este lugar de yakiniku en Ginza en mis favoritos y recuérdame cuando esté cerca de Ginza la próxima vez"),
            ("faq", "¿La primera búsqueda pide permitir sitios web? Primero mira las preguntas frecuentes Q&A"),
        ],
    },
}

def _seen(path):
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                return bool(json.load(f).get("seen"))
        except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
            return True  # unreadable state: never nag a returning user
    workspace = os.path.dirname(os.path.abspath(path))
    return any(os.path.exists(os.path.join(workspace, name)) for name in EXISTING_DATA)


def _mark(path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"seen": True, "seen_at": stamp}, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _gif_data_uri():
    """The bundled Tabi GIF as a data URI, or None if the asset is missing.

    The repo stores it base64 (text) so every install carries it. The
    90x90 inline version is shown at 30px in the greeting widget.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    for _ in range(5):
        for name in ("tabi-inline-v3.gif.b64", "tabi-inline-chat.gif.b64"):
            for candidate in (
                    os.path.join(here, "assets", "tabi", name),
                    os.path.join(here, "integrations", "muse", "assets",
                                 "tabi", name)):
                if os.path.exists(candidate):
                    with open(candidate, encoding="utf-8") as f:
                        return "data:image/gif;base64," + "".join(f.read().split())
        here = os.path.dirname(here)
    return None


def _greeting_widget(state_path, greeting):
    """Write the whole greeting as one HTML widget file; return its path.

    First line: intro plus the Tabi GIF inline at 30px (the sushi emoji in
    the plain-text copy is replaced by the GIF). Remaining paragraphs and
    bullets stay in the same widget so the greeting is a single bubble.
    Returns None when the GIF asset is missing; the host then sends the
    plain greeting text instead.
    """
    uri = _gif_data_uri()
    if uri is None:
        return None
    lines = [line.strip() for line in greeting.split("\n") if line.strip()]
    intro = lines[0].replace("🍣", "").strip()
    if len(lines) > 1 and not lines[1].startswith("- "):
        intro = intro + " " + lines[1]
        lines = lines[2:]
    else:
        lines = lines[1:]
    img = ('<img src="%s" alt="Tabi" style="height:30px;width:30px;'
           'vertical-align:-8px;display:inline-block">' % uri)
    # GIF sits right after the name when the intro has one, else at the end
    # of the first sentence.
    if "Tabi" in intro:
        head, _, tail = intro.partition("Tabi")
        first = html.escape(head) + "Tabi " + img + html.escape(tail)
    else:
        first = html.escape(intro) + " " + img
    parts = ['<div style="box-sizing:border-box;'
             'color:var(--hatch-widget-text);font-size:16px;'
             'line-height:1.65;padding:2px">',
             "<div>%s</div>" % first]
    bullets = []
    for line in lines:
        if line.startswith("- "):
            bullets.append(line[2:])
            continue
        if bullets:
            parts.append('<ul style="margin:8px 0 0;padding-left:20px">'
                         + "".join("<li>%s</li>" % html.escape(b)
                                   for b in bullets) + "</ul>")
            bullets = []
        parts.append('<div style="margin-top:10px">%s</div>'
                     % html.escape(line))
    if bullets:
        parts.append('<ul style="margin:8px 0 0;padding-left:20px">'
                     + "".join("<li>%s</li>" % html.escape(b)
                               for b in bullets) + "</ul>")
    parts.append("</div>")
    out = os.path.join(os.path.dirname(os.path.abspath(state_path)),
                       "tabetai-onboarding-greeting.html")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(parts) + "\n")
    return out


def onboarding(args):
    """check: should the guide show, with its copy. seen: mark it done."""
    path = args.file or DEFAULT_FILE
    if args.onboarding_cmd == "seen":
        _mark(path)
        return {"seen": True}
    if _seen(path):
        return {"show": False, "seen": True}
    copy = COPY.get(args.lang) or COPY["zh-TW"]
    return {
        "show": True,
        "seen": False,
        "lang": args.lang if args.lang in COPY else "zh-TW",
        "greeting": copy["greeting"],
        "note": copy["note"],
        "options": [{"intent": intent, "label": label} for intent, label in copy["options"]],
        "greeting_widget": _greeting_widget(path, copy["greeting"]),
    }
