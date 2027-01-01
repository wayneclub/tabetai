"""Tell the user when a newer Tabetai release is on GitHub, once per version.

Versions are semantic (``VERSION`` in the repo root, copied into the
installed skill folder at install time). Once a day, on first use, this
compares the installed version with the latest GitHub Release (one small
request, short timeout, every failure is silent) — commits between
releases never trigger a reminder, so users are only told about versions
that were deliberately released.

Each version is asked about once, after the cards: update now, or later.
A new version always resets the reminder — an older version's cooldown
never hides a newer release. "Later" is recorded (``record_later``): for
three days the version is only a small line under the cards, then it is
asked once more; a second "later" mutes that version for good. Declining
two versions in a row asks once whether proactive notices should stop;
the answer is recorded and never re-asked. Ignoring the question leaves
only the small line. Updating clears the decline record.

The question names at most three things the release changed, split into
what was fixed and what is new, from the release notes' ``Fixed (<lang>):``
and ``New (<lang>):`` lines (items separated by ``;``); older releases
fall back to the first clauses of their ``Summary (<lang>):`` line. An
``Importance: important`` line, or being two minor versions behind,
makes the wording firmer — never compulsory. The full list stays one
link away. See docs/development/releasing.md.

Proactive notices are on by default: install creates a hook that
announces each new version once, in daytime only (see INSTALL.md). The
state file records that choice (``proactive``: "on" / "off"); an install
with no record is an older install, so its next reminder also asks the
host to create the hook and record "on" — unless the user says no, which
records "off" and is never asked again.

Installs from before semantic versions have a commit SHA (or nothing) in
``VERSION``: their version is unknown and certainly older, so the second
ask waits a week instead of three days, until they update once.
"""
from html import escape
import json
import math
import re
import time
from urllib.request import Request
from pathlib import Path

from tabetai.storage.workspace import locked, save_json

LATEST_URL = "https://api.github.com/repos/wayneclub/tabetai/releases/latest"
# The same release without the API: releases/latest redirects to the
# tag page. Unauthenticated API reads share a small hourly quota per
# address, so a spent quota must not silence the update question —
# the redirect still names the version, just without release notes.
LATEST_PAGE_URL = "https://github.com/wayneclub/tabetai/releases/latest"
_TAG_IN_URL = re.compile(r"/releases/tag/(v\d+\.\d+\.\d+)")
CHECK_EVERY_S = 24 * 3600
RETRY_AFTER_FAIL_S = 6 * 3600
REMIND_COOLDOWN_S = 3 * 24 * 3600
UNKNOWN_REMIND_COOLDOWN_S = 7 * 24 * 3600
MAX_HIGHLIGHTS = 3

# The question is head + highlights + tail, so what changed sits between
# Tabi's greeting and the ask, instead of a paragraph after it.
NOTICE = {
    "zh-TW": "Tabi {version} 發布了，我變聰明一點了。",
    "zh-CN": "Tabi {version} 发布了，我变聪明一点了。",
    "en": "Tabi {version} is out — I got a little smarter.",
    "ja": "Tabi {version} がリリースされました。少し賢くなりました。",
    "ko": "Tabi {version}이(가) 나왔어요. 조금 더 똑똑해졌어요.",
    "es": "Tabi {version} ya está aquí: me volví un poquito más inteligente.",
}

NOTICE_TAIL = {
    "zh-TW": "要現在更新嗎？收藏和候補都會保留，已允許的網站也不用重新同意。更新後會匿名回報一次安裝統計（國家、裝置類型、版本），不含搜尋與訂位內容，可跟 Tabi 說「關閉統計」。",
    "zh-CN": "要现在更新吗？收藏和候补都会保留，已允许的网站也不用重新同意。更新后会匿名回报一次安装统计（国家、设备类型、版本），不含搜索与订位内容，可跟 Tabi 说「关闭统计」。",
    "en": "Update now? Favorites and waitlists are kept, and websites you already allowed stay allowed. After updating, one anonymous install report is sent (country, device type, version); no searches or bookings. Say “turn off stats” to Tabi to stop it.",
    "ja": "今すぐ更新しますか？お気に入りとキャンセル待ちはそのまま残り、許可済みのサイトもそのままです。更新後、匿名のインストール統計（国・デバイス種別・バージョン）を1回送信します。検索や予約は含まれません。「統計をオフ」で止められます。",
    "ko": "지금 업데이트할까요? 즐겨찾기와 대기는 그대로 유지되고, 이미 허용한 웹사이트도 그대로예요. 업데이트 후 익명 설치 통계(국가, 기기 종류, 버전)를 한 번 보내요. 검색이나 예약은 포함되지 않아요. “통계 끄기”라고 하면 끌 수 있어요.",
    "es": "¿Actualizamos ahora? Tus favoritos y listas de espera se quedan, y los sitios que ya permitiste siguen permitidos. Después de actualizar se envía un informe anónimo de instalación (país, tipo de dispositivo, versión); sin búsquedas ni reservas. Dile a Tabi «desactiva las estadísticas» para detenerlo.",
}

# Firmer, never compulsory: an important fix, or several versions behind.
IMPORTANT = {
    "zh-TW": "這次有重要的修正，建議更新。",
    "zh-CN": "这次有重要的修正，建议更新。",
    "en": "This one carries an important fix, so updating is worth it.",
    "ja": "今回は大事な修正が入っているので、更新がおすすめです。",
    "ko": "이번에는 중요한 수정이 들어 있어서 업데이트를 권해요.",
    "es": "Esta trae una corrección importante, así que vale la pena actualizar.",
}

BEHIND = {
    "zh-TW": "你已經落後好幾個版本了，這次一起補上。",
    "zh-CN": "你已经落后好几个版本了，这次一起补上。",
    "en": "You are a few versions behind; this catches you up in one go.",
    "ja": "いくつかバージョンが遅れているので、今回まとめて追いつけます。",
    "ko": "몇 버전 뒤처져 있어서 이번에 한 번에 따라잡을 수 있어요.",
    "es": "Vas unas cuantas versiones atrás; con esta te pones al día de una vez.",
}

FIXED_LABEL = {
    "zh-TW": "修好了", "zh-CN": "修好了", "en": "Fixed",
    "ja": "直りました", "ko": "고쳤어요", "es": "Arreglado",
}

NEW_LABEL = {
    "zh-TW": "新功能", "zh-CN": "新功能", "en": "New",
    "ja": "新しいこと", "ko": "새 기능", "es": "Novedades",
}

ALL_UPDATES = {
    "zh-TW": "看全部更新", "zh-CN": "看全部更新", "en": "See everything that changed",
    "ja": "変更をすべて見る", "ko": "바뀐 것 모두 보기",
    "es": "Ver todo lo que cambió",
}

# The small line under the cards after the question was asked once, or
# while a "later" is cooling down. It asks nothing.
SMALL_NOTICE = {
    "zh-TW": "Tabi {version} 已發布，說「更新 Tabi」就能更新。",
    "zh-CN": "Tabi {version} 已发布，说「更新 Tabi」就能更新。",
    "en": "Tabi {version} is out — say “update Tabi” whenever you like.",
    "ja": "Tabi {version} が出ています。「Tabi を更新」と言えば更新できます。",
    "ko": "Tabi {version}이(가) 나왔어요. “Tabi 업데이트”라고 하면 업데이트돼요.",
    "es": "Tabi {version} ya está aquí: di «actualiza Tabi» cuando quieras.",
}

# Asked once, after two versions in a row were declined twice.
ASK_DISABLE = {
    "zh-TW": "你好像不太想被提醒更新。要我之後不要再主動通知新版嗎？找店時的小提醒還會留著。",
    "zh-CN": "你好像不太想被提醒更新。要我之后不要再主动通知新版吗？找店时的小提醒还会留着。",
    "en": "You seem to prefer not to be reminded. Shall I stop announcing new versions? The small note when you search stays.",
    "ja": "更新のお知らせはあまり要らないようですね。新しいバージョンの主動的なお知らせを止めますか？お店を探すときの小さな表示は残ります。",
    "ko": "업데이트 알림을 별로 원하지 않으시는 것 같아요. 새 버전이 나와도 먼저 알리지 않을까요? 가게를 찾을 때의 작은 안내는 남아요.",
    "es": "Parece que prefieres que no te lo recuerde. ¿Dejo de anunciar las versiones nuevas? La notita al buscar restaurantes se queda.",
}

KEEP_NOTICES = {
    "zh-TW": "繼續通知我新版", "zh-CN": "继续通知我新版",
    "en": "Keep telling me about new versions",
    "ja": "新しいバージョンを知らせ続けて", "ko": "새 버전을 계속 알려줘",
    "es": "Sigue avisándome de las versiones nuevas",
}

STOP_NOTICES = {
    "zh-TW": "不要再主動通知更新", "zh-CN": "不要再主动通知更新",
    "en": "Stop announcing new versions",
    "ja": "新しいバージョンを主動的に知らせないで", "ko": "새 버전을 먼저 알리지 마",
    "es": "Deja de anunciar versiones nuevas",
}

# Appended to the question on installs that predate default proactive
# notices: the host creates the daily hook after showing the cards,
# unless the user declines (see INSTALL.md).
PROACTIVE = {
    "zh-TW": "之後有新版我會主動通知你，不用等下次找店；不要的話跟我說一聲就好。",
    "zh-CN": "之后有新版我会主动通知你，不用等下次找店；不要的话跟我说一声就好。",
    "en": "From now on I'll tell you as soon as a new version is out, instead of waiting for your next search. Say the word if you'd rather not.",
    "ja": "これからは新しいバージョンが出たら、次にお店を探すときを待たずにお知らせします。不要な場合は言ってください。",
    "ko": "이제부터는 새 버전이 나오면 다음에 가게를 찾을 때까지 기다리지 않고 바로 알려드릴게요. 원하지 않으면 말씀해 주세요.",
    "es": "De ahora en adelante te avisaré en cuanto salga una versión nueva, sin esperar a tu próxima búsqueda. Dime si prefieres que no.",
}

LATER = {
    "zh-TW": "之後再說",
    "zh-CN": "之后再说",
    "en": "Later",
    "ja": "あとで",
    "ko": "나중에",
    "es": "Más tarde",
}

# The option label is the message the tap sends, so it carries the same
# explicit approval as the website install command.
OPTION = {
    "zh-TW": "更新 Tabi：我知道這是外部程式碼，批准照 INSTALL.md 純檔案複製安裝最新版、裝相依套件並唯讀驗證。",
    "zh-CN": "更新 Tabi：我知道这是外部代码，批准照 INSTALL.md 纯文件复制安装最新版、装依赖套件并只读验证。",
    "en": "Update Tabi: I know this is external code and approve plain-file-copy install of the latest version per INSTALL.md, its dependencies, and read-only verification.",
    "ja": "Tabi を更新：外部コードだと理解し、INSTALL.md 通りのファイルコピーでの最新版インストール、依存パッケージ、読み取り専用検証を承認します。",
    "ko": "Tabi 업데이트: 외부 코드인 것을 알고, INSTALL.md대로 파일 복사 최신 버전 설치, 의존성 패키지, 읽기 전용 검증을 승인합니다.",
    "es": "Actualizar Tabi: Sé que es código externo y apruebo la instalación de la última versión por copia simple de archivos según INSTALL.md, sus dependencias y la verificación de solo lectura.",
}

_SUMMARY_RE = re.compile(
    r"^Summary\s*\((zh-TW|zh-CN|en|ja|ko|es)\)\s*:\s*(.+?)\s*$", re.MULTILINE
)
_FIXED_RE = re.compile(
    r"^Fixed\s*\((zh-TW|zh-CN|en|ja|ko|es)\)\s*:\s*(.+?)\s*$", re.MULTILINE
)
_NEW_RE = re.compile(
    r"^New\s*\((zh-TW|zh-CN|en|ja|ko|es)\)\s*:\s*(.+?)\s*$", re.MULTILINE
)
_IMPORTANCE_RE = re.compile(
    r"^Importance\s*:\s*(normal|important|high)\s*$", re.MULTILINE | re.IGNORECASE
)


def parse_version(text):
    """'v1.2.3' / '1.2.3' -> (1, 2, 3); anything else (incl. SHAs) -> None."""
    if not isinstance(text, str) or len(text) > 64:
        return None
    match = re.fullmatch(r"v?([0-9]+)\.([0-9]+)\.([0-9]+)", text.strip())
    return tuple(int(part) for part in match.groups()) if match else None


def format_version(parsed):
    return "v%d.%d.%d" % parsed if parsed else None


def parse_summaries(body):
    """Per-language one-line summaries from release notes."""
    if not isinstance(body, str):
        return {}
    return {lang: text for lang, text in _SUMMARY_RE.findall(body)}


def _items(text):
    return [item.strip(" 。.") for item in re.split(r"[；;]", text) if item.strip(" 。.")]


def parse_highlights(body):
    """Fixed/new items per language and the importance mark, from release notes.

    Older releases carry none of these lines; they parse to empty, and
    the summary fallback in ``select_highlights`` covers them.
    """
    if not isinstance(body, str):
        return {"fixed": {}, "new": {}, "importance": None}
    importance = _IMPORTANCE_RE.search(body)
    return {
        "fixed": {lang: _items(text) for lang, text in _FIXED_RE.findall(body)},
        "new": {lang: _items(text) for lang, text in _NEW_RE.findall(body)},
        "importance": importance.group(1).lower() if importance else None,
    }


def select_highlights(latest, lang):
    """At most three things that changed, fixed first, in the reader's language.

    When a release has both kinds, one slot is kept for something new, so
    the question never reads as only repairs. Without Fixed/New lines
    (older releases), the summary's first clauses stand in.
    """
    if not isinstance(latest, dict):
        return []
    fixed = (latest.get("fixed") or {}).get(lang) or (latest.get("fixed") or {}).get("en") or []
    new = (latest.get("new") or {}).get(lang) or (latest.get("new") or {}).get("en") or []
    if fixed or new:
        take_fixed = min(len(fixed), MAX_HIGHLIGHTS - 1) if new else min(len(fixed), MAX_HIGHLIGHTS)
        picked = [("fixed", text) for text in fixed[:take_fixed]]
        picked += [("new", text) for text in new[:MAX_HIGHLIGHTS - len(picked)]]
        return [{"kind": kind, "text": text} for kind, text in picked]
    summaries = latest.get("summaries") or {}
    summary = summaries.get(lang) or summaries.get("en") or ""
    clauses = [c.strip() for c in re.split(r"[；;。]", summary) if len(c.strip()) >= 4]
    return [{"kind": "summary", "text": text} for text in clauses[:MAX_HIGHLIGHTS]]


def default_version_file():
    return Path.home() / "workspace/custom-skills/tabelog-booking/VERSION"


def default_state_file():
    return Path.home() / "workspace/tabetai-update.json"


def fetch_latest(send, timeout=2.0):
    """Latest release as {version, summaries, fixed, new, importance, url}, or None.

    The API read carries the release notes behind the highlights. When
    it fails — a spent unauthenticated quota is the usual reason — the
    releases/latest redirect still names the version, and the question
    goes out without highlights instead of not at all.
    """
    request = Request(
        LATEST_URL,
        headers={"Accept": "application/vnd.github+json",
                 "User-Agent": "tabetai-update-check"},
    )
    try:
        with send(request, timeout) as response:
            data = json.loads(response.read(262144).decode("utf-8"))
    except Exception:
        data = None
    if isinstance(data, dict):
        parsed = parse_version(data.get("tag_name"))
        if parsed:
            return {"version": format_version(parsed),
                    "summaries": parse_summaries(data.get("body")),
                    "url": data.get("html_url") if isinstance(data.get("html_url"), str) else None,
                    **parse_highlights(data.get("body"))}
    request = Request(LATEST_PAGE_URL,
                      headers={"User-Agent": "tabetai-update-check"})
    try:
        with send(request, timeout) as response:
            final_url = response.geturl() or ""
    except Exception:
        return None
    match = _TAG_IN_URL.search(final_url)
    parsed = parse_version(match.group(1)) if match else None
    if not parsed:
        return None
    version = format_version(parsed)
    return {"version": version, "summaries": {}, "fixed": {}, "new": {},
            "importance": None,
            "url": f"https://github.com/wayneclub/tabetai/releases/tag/{version}"}


def _read_state(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        state = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}
    # A partially corrupt older cache must not lose a valid notices-off choice.
    for key in ("last_check", "last_reminded", "snooze_until"):
        value = state.get(key)
        if type(value) not in (int, float) or (type(value) is float and not math.isfinite(value)):
            state.pop(key, None)
    for key in ("reminded_version", "announced_version", "muted_version", "snooze_version"):
        if not parse_version(state.get(key)):
            state.pop(key, None)
    declines = state.get("declines")
    if "declines" in state:
        state["declines"] = {key: min(value, 2) for key, value in declines.items()
                             if parse_version(key) and type(value) is int and value > 0} if isinstance(declines, dict) else {}
    versions = state.get("declined_versions")
    if "declined_versions" in state:
        state["declined_versions"] = list(dict.fromkeys(value for value in versions if parse_version(value))) if isinstance(versions, list) else []
    latest = state.get("latest")
    if not isinstance(latest, dict) or not parse_version(latest.get("version")):
        state.pop("latest", None)
    else:
        for key in ("summaries", "fixed", "new"):
            values = latest.get(key)
            latest[key] = {lang: value for lang, value in values.items()
                           if (isinstance(value, str) if key == "summaries"
                               else isinstance(value, list) and all(isinstance(item, str) for item in value))} if isinstance(values, dict) else {}
        if not isinstance(latest.get("url"), str):
            latest.pop("url", None)
    return state


def _write_state(path, state):
    try:
        save_json(path, state)
        return True
    except (OSError, ValueError):
        return False


def _installed_version(path):
    try:
        return parse_version(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def set_proactive(enabled, state_file=None):
    """Record the proactive-notice choice; "off" is never re-asked. Returns what is saved."""
    path = Path(state_file) if state_file else default_state_file()
    try:
        with locked(path):
            state = _read_state(path)
            state["proactive"] = "on" if enabled else "off"
            if state.pop("ask_disable_pending", None):
                state["ask_disable_asked"] = True
            _write_state(path, state)
    except (OSError, ValueError):
        pass
    return proactive_status(path)


def proactive_status(state_file=None):
    path = Path(state_file) if state_file else default_state_file()
    value = _read_state(path).get("proactive")
    return {"proactive_notices": value if value in ("on", "off") else None}


def _known_version(state):
    # The newest already observed release, whether discovered by a search or
    # the hook. A late tap cannot decline a newer, different release.
    cached = state.get("latest") or {}
    versions = (parse_version(cached.get("version")), parse_version(state.get("announced_version")))
    return max((version for version in versions if version is not None), default=None)


def record_announcement(version, *, now=None, version_file=None, state_file=None, dry_run=False):
    """Record the exact version observed by the hook's verified redirect, without a network call."""
    now = time.time() if now is None else now
    version_file = Path(version_file) if version_file else default_version_file()
    state_file = Path(state_file) if state_file else default_state_file()
    parsed = parse_version(version)
    current = _installed_version(version_file)

    def decide(state):
        known = _known_version(state)
        if (not parsed or (current and parsed <= current) or (known and parsed < known)
                or state.get("proactive") == "off"):
            return {"recorded": True, "notify": False}
        normalized = format_version(parsed)
        if normalized in (state.get("muted_version"), state.get("reminded_version"), state.get("announced_version")):
            return {"recorded": True, "notify": False}
        if dry_run:
            return {"recorded": True, "notify": True}
        state.update(announced_version=normalized, reminded_version=normalized, last_reminded=now)
        saved = _write_state(state_file, state)
        return {"recorded": saved, "notify": saved}

    try:
        if dry_run:
            return decide(_read_state(state_file))
        with locked(state_file):
            return decide(_read_state(state_file))
    except (OSError, ValueError):
        return {"recorded": False, "notify": False}


def record_later(lang="zh-TW", *, version=None, now=None, version_file=None, state_file=None):
    """Decline only the exact newer version previously shown by a search or hook.

    First decline snoozes the question; the second mutes that version. An
    unobserved, stale or already installed version cannot mutate notice state.
    """
    lang = lang if lang in NOTICE else "en"
    now = time.time() if now is None else now
    version_file = Path(version_file) if version_file else default_version_file()
    state_file = Path(state_file) if state_file else default_state_file()
    try:
        with locked(state_file):
            state = _read_state(state_file)
            selected = parse_version(version) if version is not None else parse_version(state.get("reminded_version"))
            current = _installed_version(version_file)
            if (not selected or selected != _known_version(state)
                    or (current and selected <= current)):
                return {"recorded": False}
            version = format_version(selected)
            if version not in (state.get("reminded_version"), state.get("announced_version")):
                return {"recorded": False}
            declines = state.setdefault("declines", {})
            # A repeated tap on the same already-snoozed question is not
            # a second decline. Only the actual re-ask consumes that snooze.
            prior = declines.get(version, 0)
            repeated = prior == 1 and state.get("snooze_version") == version
            count = prior if repeated else min(2, prior + 1)
            declines[version] = count
            muted = count >= 2
            if muted:
                state["muted_version"] = version
                declined = state.setdefault("declined_versions", [])
                if version not in declined:
                    declined.append(version)
                if len(declined) >= 2 and not state.get("ask_disable_asked"):
                    state["ask_disable_pending"] = True
            elif not repeated:
                state["snooze_version"] = version
                state["snooze_until"] = now + (REMIND_COOLDOWN_S if current else UNKNOWN_REMIND_COOLDOWN_S)
            if not _write_state(state_file, state):
                return {"recorded": False}
            ask = bool(muted and state.get("ask_disable_pending"))
            return {
                "recorded": True, "version": version, "declines": count, "muted": muted,
                "ask_disable": ask, "ask_disable_text": ASK_DISABLE[lang] if ask else None,
                "keep_option": KEEP_NOTICES[lang] if ask else None,
                "stop_option": STOP_NOTICES[lang] if ask else None,
            }
    except (OSError, ValueError):
        return {"recorded": False}


def _behind_minors(current, latest):
    if not current or not latest:
        return None
    if latest[0] > current[0]:
        return 2  # a major behind counts as well behind
    return max(0, latest[1] - current[1]) if latest[0] == current[0] else 0


def check_update(lang="zh-TW", *, send=None, now=None, fetch=None,
                 version_file=None, state_file=None):
    """Decide whether to show the update question now; a state failure stays silent."""
    state_file = Path(state_file) if state_file else default_state_file()
    version_file = Path(version_file) if version_file else default_version_file()
    try:
        with locked(state_file):
            return _check_update(lang, send=send, now=now, fetch=fetch,
                                 version_file=version_file, state_file=state_file)
    except (OSError, ValueError, TypeError, OverflowError):
        return {
            "update_available": False, "remind": False, "small_notice": False,
            "small_notice_text": None, "current": format_version(_installed_version(version_file)),
            "latest": None, "summary": None, "highlights": [], "importance": None,
            "urgent": False, "behind_minors": None, "all_updates_url": None,
            "declines": 0, "muted": False, "ask_disable_pending": False,
            "notice": None, "option": None, "later_option": None, "proactive_notice": False,
        }


def _check_update(lang, *, send, now, fetch, version_file, state_file):
    lang = lang if lang in NOTICE else "en"
    now = time.time() if now is None else now
    version_file = Path(version_file) if version_file else default_version_file()
    state_file = Path(state_file) if state_file else default_state_file()
    try:
        current_text = version_file.read_text(encoding="utf-8").strip() or None
    except Exception:
        current_text = None
    current = parse_version(current_text)
    state = _read_state(state_file)
    latest = state.get("latest") if isinstance(state.get("latest"), dict) else None
    last_check = state.get("last_check") or 0
    wait = CHECK_EVERY_S if state.get("check_ok") else RETRY_AFTER_FAIL_S
    if now - last_check >= wait:
        fetched = None
        try:
            fetched = fetch() if fetch else fetch_latest(send)
        except Exception:
            fetched = None
        state["last_check"] = now
        state["check_ok"] = bool(fetched)
        if fetched:
            latest = fetched
            state["latest"] = fetched
        _write_state(state_file, state)
    latest_parsed = parse_version(latest.get("version")) if latest else None
    announced = parse_version(state.get("announced_version"))
    if announced and (not latest_parsed or announced > latest_parsed):
        latest_parsed = announced
        latest = {"version": format_version(announced), "summaries": {}}
    version = format_version(latest_parsed)
    available = bool(latest_parsed) and (current is None or latest_parsed > current)
    if latest_parsed and not available:
        # Caught up (updated, or never behind): the decline record resets,
        # so a future streak is counted from scratch.
        cleared = [key for key in ("declines", "snooze_version", "snooze_until",
                                   "muted_version", "declined_versions",
                                   "ask_disable_pending") if state.pop(key, None) is not None]
        if cleared:
            _write_state(state_file, state)
    declines = state.get("declines") if isinstance(state.get("declines"), dict) else {}
    decline_count = int(declines.get(version) or 0) if version else 0
    muted = bool(available and state.get("muted_version") == version)
    remind = False
    small = False
    if available and not muted:
        if state.get("reminded_version") != version:
            # A version never asked about — including legacy state whose
            # global last_reminded belongs to some older version — is
            # asked now. A newer release is never hidden by an old cooldown.
            remind = True
        elif decline_count == 1 and state.get("snooze_version") == version \
                and now >= (state.get("snooze_until") or 0):
            remind = True  # the one re-ask after a "later"
            state.pop("snooze_version", None)
            state.pop("snooze_until", None)
        else:
            small = True  # asked once already, or snoozing: small line only
    if remind:
        state["reminded_version"] = version
        state["last_reminded"] = now
        _write_state(state_file, state)
    summaries = latest.get("summaries") if latest else {}
    summary = (summaries.get(lang) or summaries.get("en")) if summaries else None
    highlights = select_highlights(latest, lang) if (remind or small) else []
    importance = latest.get("importance") if latest else None
    behind = _behind_minors(current, latest_parsed)
    urgent = bool(available and (importance in ("important", "high") or (behind or 0) >= 2))
    url = latest.get("url") if latest else None
    if available and not url and version:
        url = f"https://github.com/wayneclub/tabetai/releases/tag/{version}"
    # No record means an install from before proactive notices became the
    # default: this reminder is where the host turns them on.
    proactive_notice = bool(remind and state.get("proactive") not in ("on", "off"))
    notice = None
    if remind:
        lines = [NOTICE[lang].format(version=version)]
        if importance in ("important", "high"):
            lines.append(IMPORTANT[lang])
        elif (behind or 0) >= 2:
            lines.append(BEHIND[lang])
        for item in highlights:
            label = {"fixed": FIXED_LABEL, "new": NEW_LABEL}.get(item["kind"])
            lines.append(f"{label[lang]}：{item['text']}" if label else item["text"])
        if url:
            lines.append(f"{ALL_UPDATES[lang]}：{url}")
        lines.append(NOTICE_TAIL[lang])
        if proactive_notice:
            lines.append(PROACTIVE[lang])
        notice = "\n".join(lines)
    return {
        "update_available": available,
        "remind": remind,
        "small_notice": small,
        "small_notice_text": SMALL_NOTICE[lang].format(version=version) if small else None,
        "current": format_version(current),
        "latest": version,
        "summary": summary if remind else None,
        "highlights": highlights,
        "importance": importance if available else None,
        "urgent": urgent,
        "behind_minors": behind if available else None,
        "all_updates_url": url if available else None,
        "declines": decline_count,
        "muted": muted,
        "ask_disable_pending": bool(state.get("ask_disable_pending")),
        "notice": notice,
        "option": OPTION[lang] if remind else None,
        "later_option": LATER[lang] if remind else None,
        "proactive_notice": proactive_notice,
    }


def notice_html(lang="zh-TW", version=None, summary=None, highlights=None,
                small=False, url=None):
    """Small strip for the bottom of a card batch; quieter when only a reminder."""
    lang = lang if lang in NOTICE else "en"
    if small:
        text = SMALL_NOTICE[lang].format(version=version or "")
        return (
            '<div style="margin-top:10px;padding:6px 12px;border-radius:12px;'
            'background:rgba(255,138,61,.08);font-size:12px;line-height:1.5;opacity:.85">'
            f"{escape(text)}</div>"
        )
    lines = [NOTICE[lang].format(version=version or "")]
    for item in highlights or []:
        label = {"fixed": FIXED_LABEL, "new": NEW_LABEL}.get(item.get("kind"))
        text = item.get("text") or ""
        lines.append(f"{label[lang]}：{text}" if label else text)
    if not highlights and summary:
        lines.append(summary)
    if url:
        lines.append(f"{ALL_UPDATES[lang]}：{url}")
    lines.append(NOTICE_TAIL[lang])
    body = "<br>".join(escape(line) for line in lines)
    return (
        '<div style="margin-top:10px;padding:10px 12px;border-radius:12px;'
        'background:rgba(255,138,61,.14);font-size:13px;line-height:1.5">'
        f"{body}</div>"
    )
