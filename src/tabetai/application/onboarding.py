"""First-run onboarding: one greeting plus five tappable examples, shown once.

The copy lives here so every install says the same thing in all five
languages; the host only sends the greeting and turns the labels into chat
options. The seen flag is a local workspace file with no personal data.
Anyone who already has tabetai data (favorites, bookings, waitlist or
preferences) is an existing user and never sees the guide.
"""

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
        "greeting": "嗨，我是 Tabi。\n肚子餓了嗎？想吃什麼、在哪裡，跟我說一聲就好。\n我能幫你的：\n- 同時看 Tabelog、TableCheck、Ikyu、Hot Pepper，只挑真的訂得到的\n- 滿了幫你候補盯位，有空位就先訂下來\n- 知道哪裡現在什麼最好吃、什麼是當季的\n- 記住你的偏好：不吃什麼、過敏、禁菸、喜歡安靜還是熱鬧，下次不用再說\n點一個試試，或直接打字像『新宿燒肉，2個人，明天晚上』。",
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
        "greeting": "嗨，我是 Tabi。\n肚子饿了吗？想吃什么、在哪里，跟我说一声就好。\n我能帮你的：\n- 同时看 Tabelog、TableCheck、Ikyu、Hot Pepper，只挑真的订得到的\n- 满了帮你候补盯位，有空位就先订下来\n- 知道哪里现在什么最好吃、什么是当季的\n- 记住你的偏好：不吃什么、过敏、禁烟、喜欢安静还是热闹，下次不用再说\n点一个试试，或直接打字像『新宿烧肉，2个人，明天晚上』。",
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
        "greeting": "Hi, I'm Tabi.\nHungry? Tell me what you're craving and where, that's all I need.\nHere's what I can do:\n- Check Tabelog, TableCheck, Ikyu and Hot Pepper all at once, and only pick places you can actually book\n- If your pick is full, watch for a seat and grab it when one opens\n- Know what's best where, and what's in season right now\n- Remember your preferences: what you don't eat, allergies, non-smoking, quiet or lively, so you never repeat yourself\nTap one to try, or type something like \"Shinjuku yakiniku, 2 people, tomorrow night.\"",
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
        "greeting": "やっほー、Tabiです。\nお腹すいてますか？食べたいものと場所を一言くれれば大丈夫。\nできることは：\n- Tabelog・TableCheck・Ikyu・Hot Pepperを同時にチェックして、本当に予約できる店だけ選ぶ\n- 満席なら空席を見張って、出たら先に押さえる\n- 今どこで何が一番おいしいか、旬のものを知ってる\n- 好みを覚える：苦手なもの、アレルギー、禁煙、静かな店か賑やかな店か。次から言わなくて大丈夫\nタップして試すか、「新宿で焼肉、2人、明日の夜」みたいに打ってください。",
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
        "greeting": "안녕, Tabi예요.\n배고프죠? 뭐 먹고 싶은지, 어디인지 한마디만 해주세요.\n제가 할 수 있는 건요:\n- Tabelog, TableCheck, Ikyu, Hot Pepper를 한 번에 확인해서 실제로 예약 가능한 곳만 골라요\n- 자리가 꽉 찼으면 지켜보다가 빈자리 나면 먼저 잡아둘게요\n- 지금 어디서 뭐가 제일 맛있는지, 제철 음식이 뭔지 알아요\n- 취향을 기억해요: 못 먹는 것, 알레르기, 금연, 조용한 곳이 좋은지 시끌벅적한 곳이 좋은지. 다음엔 또 말 안 해도 돼요\n눌러서 해보거나 \"신주쿠 야키니쿠, 2명, 내일 밤\"처럼 입력해 보세요.",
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
    }
