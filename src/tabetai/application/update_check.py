"""Tell the user when a newer Tabetai release is on GitHub, at most now and then.

Versions are semantic (``VERSION`` in the repo root, copied into the
installed skill folder at install time). Once a day, on first use, this
compares the installed version with the latest GitHub Release (one small
request, short timeout, every failure is silent) — commits between
releases never trigger a reminder, so users are only told about versions
that were deliberately released. When a newer release exists, the card
batch carries a short question naming the version and that release's
one-line summary in the user's language (release notes carry
``Summary (<lang>): ...`` lines; see docs/development/releasing.md): update
now, or later. The "Update Tabi" option's label already contains the install
approval, so one tap in the chat reinstalls; "later" just closes the
question. Reminders cool down for days so nobody is nagged on every search.

Proactive notices are on by default: install creates a daily hook that
announces each new version once (see INSTALL.md). The state file records
that choice (``proactive``: "on" / "off"); an install with no record is an
older install, so its next reminder also asks the host to create the hook
and record "on" — unless the user says no, which records "off" and is
never asked again.

Installs from before semantic versions have a commit SHA (or nothing) in
``VERSION``: their version is unknown and certainly older, so they get the
same notice on a longer weekly cooldown until they update once.
"""
from html import escape
import json
import re
import time
from urllib.request import Request
from pathlib import Path

LATEST_URL = "https://api.github.com/repos/wayneclub/tabetai/releases/latest"
CHECK_EVERY_S = 24 * 3600
RETRY_AFTER_FAIL_S = 6 * 3600
REMIND_COOLDOWN_S = 3 * 24 * 3600
UNKNOWN_REMIND_COOLDOWN_S = 7 * 24 * 3600

NOTICE = {
    "zh-TW": "Tabi {version} 發布了，要現在更新嗎？收藏和候補都會保留，已允許的網站也不用重新同意。更新後會匿名回報一次安裝統計（國家、裝置類型、版本），不含搜尋與訂位內容，可跟 Tabi 說「關閉統計」。",
    "zh-CN": "Tabi {version} 发布了，要现在更新吗？收藏和候补都会保留，已允许的网站也不用重新同意。更新后会匿名回报一次安装统计（国家、设备类型、版本），不含搜索与订位内容，可跟 Tabi 说「关闭统计」。",
    "en": "Tabi {version} is out. Update now? Favorites and waitlists are kept, and websites you already allowed stay allowed. After updating, one anonymous install report is sent (country, device type, version); no searches or bookings. Say “turn off stats” to Tabi to stop it.",
    "ja": "Tabi {version} がリリースされました。今すぐ更新しますか？お気に入りとキャンセル待ちはそのまま残り、許可済みのサイトもそのままです。更新後、匿名のインストール統計（国・デバイス種別・バージョン）を1回送信します。検索や予約は含まれません。「統計をオフ」で止められます。",
    "ko": "Tabi {version}이(가) 나왔어요. 지금 업데이트할까요? 즐겨찾기와 대기는 그대로 유지되고, 이미 허용한 웹사이트도 그대로예요. 업데이트 후 익명 설치 통계(국가, 기기 종류, 버전)를 한 번 보내요. 검색이나 예약은 포함되지 않아요. “통계 끄기”라고 하면 끌 수 있어요.",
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
}

LATER = {
    "zh-TW": "之後再說",
    "zh-CN": "之后再说",
    "en": "Later",
    "ja": "あとで",
    "ko": "나중에",
}

# The option label is the message the tap sends, so it carries the same
# explicit approval as the website install command.
OPTION = {
    "zh-TW": "更新 Tabi：我知道這是外部程式碼、之後會在我的 Muse 裡執行，我批准照 INSTALL.md 純檔案複製安裝最新版、安裝 INSTALL.md 列出的相依套件，並執行唯讀驗證（--help／語法編譯）。",
    "zh-CN": "更新 Tabi：我知道这是外部代码、之后会在我的 Muse 里执行，我批准照 INSTALL.md 纯文件复制安装最新版、安装 INSTALL.md 列出的依赖套件，并执行只读验证（--help／语法编译）。",
    "en": "Update Tabi: I understand this is external code that will later run in my Muse, and I approve installing the latest version by plain file copying per INSTALL.md, installing the dependencies listed in INSTALL.md, and running read-only verification (--help / syntax compile).",
    "ja": "Tabi を更新：これは外部コードであり、後で私の Muse 内で実行されることを理解しています。INSTALL.md に従ったファイルコピーのみの最新版インストール、INSTALL.md に記載された依存パッケージのインストール、読み取り専用の検証（--help／構文コンパイル）の実行を承認します。",
    "ko": "Tabi 업데이트: 이는 외부 코드이며 나중에 제 Muse 안에서 실행된다는 것을 알고 있습니다. INSTALL.md에 따른 파일 복사만으로 최신 버전을 설치하는 것, INSTALL.md에 나열된 의존성 패키지를 설치하는 것, 읽기 전용 검증(--help/문법 컴파일) 실행을 승인합니다.",
}

_SUMMARY_RE = re.compile(
    r"^Summary\s*\((zh-TW|zh-CN|en|ja|ko)\)\s*:\s*(.+?)\s*$", re.MULTILINE
)


def parse_version(text):
    """'v1.2.3' / '1.2.3' -> (1, 2, 3); anything else (incl. SHAs) -> None."""
    if not isinstance(text, str):
        return None
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text.strip())
    return tuple(int(part) for part in match.groups()) if match else None


def format_version(parsed):
    return "v%d.%d.%d" % parsed if parsed else None


def parse_summaries(body):
    """Per-language one-line summaries from release notes."""
    if not isinstance(body, str):
        return {}
    return {lang: text for lang, text in _SUMMARY_RE.findall(body)}


def default_version_file():
    return Path.home() / "workspace/custom-skills/tabelog-booking/VERSION"


def default_state_file():
    return Path.home() / "workspace/tabetai-update.json"


def fetch_latest(send, timeout=2.0):
    """Latest release as {version, summaries}, or None on any failure."""
    request = Request(
        LATEST_URL,
        headers={"Accept": "application/vnd.github+json",
                 "User-Agent": "tabetai-update-check"},
    )
    try:
        with send(request, timeout) as response:
            data = json.loads(response.read(262144).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    parsed = parse_version(data.get("tag_name"))
    if not parsed:
        return None
    return {"version": format_version(parsed),
            "summaries": parse_summaries(data.get("body"))}


def _read_state(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_state(path, state):
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(state, ensure_ascii=False),
                              encoding="utf-8")
    except Exception:
        pass


def set_proactive(enabled, state_file=None):
    """Record the proactive-notice choice; "off" is never re-asked. Returns what is saved, so a failed save shows."""
    path = Path(state_file) if state_file else default_state_file()
    state = _read_state(path)
    state["proactive"] = "on" if enabled else "off"
    _write_state(path, state)
    return proactive_status(path)


def proactive_status(state_file=None):
    path = Path(state_file) if state_file else default_state_file()
    value = _read_state(path).get("proactive")
    return {"proactive_notices": value if value in ("on", "off") else None}


def check_update(lang="zh-TW", *, send=None, now=None, fetch=None,
                 version_file=None, state_file=None):
    """Decide whether to show the update notice now. Never raises. `send` opens one request."""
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
    available = bool(latest_parsed) and (current is None or latest_parsed > current)
    remind = False
    if available:
        cooldown = REMIND_COOLDOWN_S if current else UNKNOWN_REMIND_COOLDOWN_S
        if now - (state.get("last_reminded") or 0) >= cooldown:
            remind = True
            state["last_reminded"] = now
            _write_state(state_file, state)
    version = format_version(latest_parsed)
    summaries = latest.get("summaries") if latest else {}
    summary = (summaries.get(lang) or summaries.get("en")) if summaries else None
    notice = None
    # No record means an install from before proactive notices became the
    # default: this reminder is where the host turns them on.
    proactive_notice = bool(remind and state.get("proactive") not in ("on", "off"))
    if remind:
        notice = NOTICE[lang].format(version=version)
        if summary:
            notice = f"{notice} {summary}"
        if proactive_notice:
            notice = f"{notice} {PROACTIVE[lang]}"
    return {
        "update_available": available,
        "remind": remind,
        "current": format_version(current),
        "latest": version,
        "summary": summary if remind else None,
        "notice": notice,
        "option": OPTION[lang] if remind else None,
        "later_option": LATER[lang] if remind else None,
        "proactive_notice": proactive_notice,
    }


def notice_html(lang="zh-TW", version=None, summary=None):
    """Small strip for the bottom of a card batch."""
    text = NOTICE.get(lang, NOTICE["en"]).format(version=version or "")
    if summary:
        text = f"{text} {escape(summary)}"
    return (
        '<div style="margin-top:10px;padding:10px 12px;border-radius:12px;'
        'background:rgba(255,138,61,.14);font-size:13px;line-height:1.5">'
        f"{text}</div>"
    )
