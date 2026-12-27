"""First-run onboarding: one greeting plus five tappable examples, shown once.

The copy lives here so every install says the same thing in all five
languages; the host only sends the greeting and turns the labels into chat
options. The seen flag is a local workspace file with no personal data.
Anyone who already has tabetai data (favorites, bookings, waitlist or
preferences) is an existing user and never sees the guide.
"""

import base64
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
            ("preference", "先告訴你我的偏好"),
            ("seasonal", "這季節吃什麼好"),
            ("compare_all", "四平台比一比"),
            ("seats_only", "只看有位的"),
            ("waitlist", "候補盯位"),
            ("signature", "大家都點什麼"),
        ],
    },
    "zh-CN": {
        "greeting": "嗨嗨，我是 Tabi 🍣\n你也饿了吗？我刚刚才在想等一下要吃什么欸。\n想吃什么跟我说就好，『附近有好吃的吗』这种也可以，不用想得很完整，剩下的交给我。\n- Tabelog、TableCheck、Ikyu、Hot Pepper 我一起看，只推订得到的，不让你白开心\n- 满了也没关系，我帮你盯着，有位子先抢下来\n- 现在这季节、这个地方什么最好吃，嘿嘿，我心里有数\n啊对，先跟我说你不吃什么哦，我怕推到你讨厌的。过敏、禁烟、喜欢安静一点，都算，我会记住的。",
        "options": [
            ("preference", "先告诉你我的偏好"),
            ("seasonal", "这季节吃什么好"),
            ("compare_all", "四平台比一比"),
            ("seats_only", "只看有位的"),
            ("waitlist", "候补盯位"),
            ("signature", "大家都点什么"),
        ],
    },
    "en": {
        "greeting": "Hey hey, I'm Tabi 🍣\nHungry too? I was literally just thinking about what to eat next.\nJust tell me what you're craving. \"Anything good nearby?\" totally works, no need to have it all figured out. Leave the rest to me.\n- I check Tabelog, TableCheck, Ikyu and Hot Pepper together, and only suggest places you can actually book. No getting your hopes up for nothing\n- Full? No worries, I'll keep watch and snag a seat the moment one opens\n- What's best right now, in this season and this place? Hehe, I've got a pretty good feel for that\nOh right, tell me what you don't eat first, I'd hate to recommend something you can't stand. Allergies, non-smoking, preferring somewhere quiet: it all counts, and I'll remember.",
        "options": [
            ("preference", "Tell you my preferences"),
            ("seasonal", "What's good this season"),
            ("compare_all", "Compare all four"),
            ("seats_only", "Only places with seats"),
            ("waitlist", "Watch for a seat"),
            ("signature", "What everyone orders"),
        ],
    },
    "ja": {
        "greeting": "やっほー、Tabiだよ 🍣\nお腹すいてない？私もちょうど次何食べようか考えてたところ。\n食べたいもの、そのまま言ってくれれば大丈夫。「近くにおいしい店ある？」みたいな感じでOK、完璧に考えなくていいよ。あとは任せて。\n- Tabelog・TableCheck・Ikyu・Hot Pepperをまとめて見て、本当に予約できる店だけおすすめする。期待させてガッカリ、はなしで\n- 満席でも大丈夫、見張っておいて空いたら先に押さえる\n- 今の季節、この場所で何が一番おいしいか、へへ、だいたい分かってる\nあ、そうだ。苦手なもの先に教えてね、嫌いなものおすすめしちゃったら困るから。アレルギー、禁煙、静かな店が好き、全部覚えておくよ。",
        "options": [
            ("preference", "好みを伝える"),
            ("seasonal", "今の季節のおすすめ"),
            ("compare_all", "4サイトで比較"),
            ("seats_only", "空席ありだけ"),
            ("waitlist", "空席待ち"),
            ("signature", "みんなの注文"),
        ],
    },
    "ko": {
        "greeting": "안녕안녕, Tabi예요 🍣\n배고프죠? 저도 방금 다음에 뭐 먹을지 생각하고 있었어요.\n뭐 먹고 싶은지 그냥 말해줘요. \"근처에 맛있는 거 있어?\" 이런 것도 돼요, 다 정해서 말 안 해도 돼요. 나머지는 저한테 맡겨요.\n- Tabelog, TableCheck, Ikyu, Hot Pepper를 같이 보고 실제로 예약 가능한 곳만 추천해요. 괜히 기대하게 안 할게요\n- 꽉 찼어도 괜찮아요, 지켜보다가 자리 나면 먼저 잡아둘게요\n- 지금 이 계절, 이 동네에서 뭐가 제일 맛있는지, 헤헤, 감이 있어요\n아 맞다, 못 먹는 거 먼저 알려줘요. 싫어하는 거 추천하면 안 되니까요. 알레르기, 금연, 조용한 곳 선호, 다 기억해둘게요.",
        "options": [
            ("preference", "내 취향 알려주기"),
            ("seasonal", "이 계절엔 뭐가 맛있어"),
            ("compare_all", "네 곳 비교하기"),
            ("seats_only", "자리 있는 곳만"),
            ("waitlist", "자리 나면 예약"),
            ("signature", "다들 뭐 시켜?"),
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


def _gif(state_path):
    """Decode the bundled Tabi GIF beside the state file; return its path.

    The repo stores it base64 (text) so every install carries it; the host
    attaches the decoded file inline with the greeting.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = []
    for _ in range(5):
        candidates.append(os.path.join(here, "assets", "tabi", "tabi-inline-chat.gif.b64"))
        candidates.append(os.path.join(
            here, "integrations", "muse", "assets", "tabi", "tabi-inline-chat.gif.b64"))
        here = os.path.dirname(here)
    for candidate in candidates:
        if os.path.exists(candidate):
            out = os.path.join(os.path.dirname(os.path.abspath(state_path)),
                               "tabetai-tabi-inline-chat.gif")
            with open(candidate, encoding="utf-8") as f:
                data = base64.b64decode(f.read())
            with open(out, "wb") as f:
                f.write(data)
            return out
    return None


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
        "gif": _gif(path),
    }
