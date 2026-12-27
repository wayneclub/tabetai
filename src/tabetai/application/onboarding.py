"""First-run onboarding: one greeting plus five tappable examples, shown once.

The copy lives here so every install says the same thing in all five
languages. The whole greeting is rendered by code into one HTML widget file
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
        "greeting": "嗨嗨，我是 Tabi 🍣\n你也餓了嗎？我剛剛才在想等一下要吃什麼欸。\n想吃什麼跟我說就好，『附近有好吃的嗎』這種也可以，不用想得很完整，剩下的交給我。\n- Tabelog、TableCheck、Ikyu、Hot Pepper 我一起看，只推訂得到的，不讓你白開心\n- 滿了也沒關係，我幫你盯著，有位子先搶下來\n- 現在這季節、這個地方什麼最好吃，嘿嘿，我心裡有數\n啊對，先跟我說你不吃什麼喔，我怕推到你討厭的。過敏、禁菸、喜歡安靜一點，都算，我會記住的。",
        "options": [
            ("preference", "我不吃辣和生食、喜歡安靜禁菸的店，先記住我的偏好"),
            ("seasonal", "冬天在金澤，什麼季節料理最好吃？順便幫我找店"),
            ("seats_only", "明天晚上新宿兩個人，只推薦現在訂得到位的"),
            ("waitlist", "銀座那家八席板前壽司週六 19:00 兩個人滿了，有位子幫我候補盯位直接訂"),
            ("favorites", "這家銀座燒肉先幫我收藏起來，下次去銀座提醒我附近有這家"),
        ],
    },
    "zh-CN": {
        "greeting": "嗨嗨，我是 Tabi 🍣\n你也饿了吗？我刚刚才在想等一下要吃什么欸。\n想吃什么跟我说就好，『附近有好吃的吗』这种也可以，不用想得很完整，剩下的交给我。\n- Tabelog、TableCheck、Ikyu、Hot Pepper 我一起看，只推订得到的，不让你白开心\n- 满了也没关系，我帮你盯着，有位子先抢下来\n- 现在这季节、这个地方什么最好吃，嘿嘿，我心里有数\n啊对，先跟我说你不吃什么哦，我怕推到你讨厌的。过敏、禁烟、喜欢安静一点，都算，我会记住的。",
        "options": [
            ("preference", "我不吃辣和生食、喜欢安静禁烟的店，先记住我的偏好"),
            ("seasonal", "冬天在金泽，什么季节料理最好吃？顺便帮我找店"),
            ("seats_only", "明天晚上新宿两个人，只推荐现在订得到位的"),
            ("waitlist", "银座那家八席板前寿司周六 19:00 两个人满了，有位子帮我候补盯位直接订"),
            ("favorites", "这家银座烧肉先帮我收藏起来，下次去银座提醒我附近有这家"),
        ],
    },
    "en": {
        "greeting": "Hey hey, I'm Tabi 🍣\nHungry too? I was literally just thinking about what to eat next.\nJust tell me what you're craving. \"Anything good nearby?\" totally works, no need to have it all figured out. Leave the rest to me.\n- I check Tabelog, TableCheck, Ikyu and Hot Pepper together, and only suggest places you can actually book. No getting your hopes up for nothing\n- Full? No worries, I'll keep watch and snag a seat the moment one opens\n- What's best right now, in this season and this place? Hehe, I've got a pretty good feel for that\nOh right, tell me what you don't eat first, I'd hate to recommend something you can't stand. Allergies, non-smoking, preferring somewhere quiet: it all counts, and I'll remember.",
        "options": [
            ("preference", "I don't eat spicy food or raw fish and I like quiet, non-smoking places — remember my preferences"),
            ("seasonal", "Winter in Kanazawa: what's the best seasonal food? Find me a place too"),
            ("seats_only", "Tomorrow night in Shinjuku, two people — only recommend places I can actually book now"),
            ("waitlist", "The eight-seat counter sushi place in Ginza is full Saturday 19:00 for two — if a seat opens, grab it and book it for me"),
            ("favorites", "Save this Ginza yakiniku place to my favorites and remind me when I'm near Ginza next time"),
        ],
    },
    "ja": {
        "greeting": "やっほー、Tabiだよ 🍣\nお腹すいてない？私もちょうど次何食べようか考えてたところ。\n食べたいもの、そのまま言ってくれれば大丈夫。「近くにおいしい店ある？」みたいな感じでOK、完璧に考えなくていいよ。あとは任せて。\n- Tabelog・TableCheck・Ikyu・Hot Pepperをまとめて見て、本当に予約できる店だけおすすめする。期待させてガッカリ、はなしで\n- 満席でも大丈夫、見張っておいて空いたら先に押さえる\n- 今の季節、この場所で何が一番おいしいか、へへ、だいたい分かってる\nあ、そうだ。苦手なもの先に教えてね、嫌いなものおすすめしちゃったら困るから。アレルギー、禁煙、静かな店が好き、全部覚えておくよ。",
        "options": [
            ("preference", "辛いものと生ものが苦手で、静かで禁煙の店が好き。好みを覚えておいて"),
            ("seasonal", "冬の金沢、季節料理で一番おいしいのは？お店も探して"),
            ("seats_only", "明日の夜、新宿で2人。今予約できる店だけおすすめして"),
            ("waitlist", "銀座の8席カウンター寿司、土曜19:00に2人が満席。空席が出たら押さえて予約して"),
            ("favorites", "この銀座の焼肉店をお気に入りに保存して、次に銀座へ行くとき近くにあるって教えて"),
        ],
    },
    "ko": {
        "greeting": "안녕안녕, Tabi예요 🍣\n배고프죠? 저도 방금 다음에 뭐 먹을지 생각하고 있었어요.\n뭐 먹고 싶은지 그냥 말해줘요. \"근처에 맛있는 거 있어?\" 이런 것도 돼요, 다 정해서 말 안 해도 돼요. 나머지는 저한테 맡겨요.\n- Tabelog, TableCheck, Ikyu, Hot Pepper를 같이 보고 실제로 예약 가능한 곳만 추천해요. 괜히 기대하게 안 할게요\n- 꽉 찼어도 괜찮아요, 지켜보다가 자리 나면 먼저 잡아둘게요\n- 지금 이 계절, 이 동네에서 뭐가 제일 맛있는지, 헤헤, 감이 있어요\n아 맞다, 못 먹는 거 먼저 알려줘요. 싫어하는 거 추천하면 안 되니까요. 알레르기, 금연, 조용한 곳 선호, 다 기억해둘게요.",
        "options": [
            ("preference", "매운 거랑 날것은 못 먹고 조용하고 금연인 곳을 좋아해요. 제 취향 기억해줘요"),
            ("seasonal", "겨울 가나자와, 계절 요리 중 뭐가 제일 맛있어요? 가게도 찾아줘요"),
            ("seats_only", "내일 밤 신주쿠 두 명, 지금 예약 가능한 곳만 추천해줘요"),
            ("waitlist", "긴자의 8석 카운터 스시집 토요일 19:00 두 명 자리가 꽉 찼어요. 자리 나면 잡아서 바로 예약해줘요"),
            ("favorites", "이 긴자 야키니쿠 가게 즐겨찾기에 저장하고, 다음에 긴자 가면 근처에 있다고 알려줘요"),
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
        "options": [{"intent": intent, "label": label} for intent, label in copy["options"]],
        "greeting_widget": _greeting_widget(path, copy["greeting"]),
    }
