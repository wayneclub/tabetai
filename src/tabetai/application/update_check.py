"""Tell the user when a newer Tabetai is on GitHub, at most now and then.

The installed skill is a plain file copy, so nothing updates it by itself.
INSTALL.md writes the installed commit into a VERSION file in the skill
folder. Once a day, on first use, this compares that marker with the latest
commit on GitHub main (one small request, short timeout, every failure is
silent). When a newer version exists, the card batch carries a short notice
and an "Update Tabi" option whose label already contains the install
approval, so one tap in the chat reinstalls. Reminders cool down for days
so nobody is nagged on every search.

Installs from before the VERSION marker existed have no marker: their
version is unknown and certainly older than this check, so they get the
same notice on a longer weekly cooldown instead of silence forever.
"""
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

LATEST_URL = "https://api.github.com/repos/wayneclub/tabetai/commits/main"
CHECK_EVERY_S = 24 * 3600
RETRY_AFTER_FAIL_S = 6 * 3600
REMIND_COOLDOWN_S = 3 * 24 * 3600
UNKNOWN_REMIND_COOLDOWN_S = 7 * 24 * 3600

NOTICE = {
    "zh-TW": "Tabi 有新版了，點下面「更新 Tabi」就能更新，收藏和候補都會保留。",
    "zh-CN": "Tabi 有新版了，点下面「更新 Tabi」就能更新，收藏和候补都会保留。",
    "en": "A newer Tabi is available. Tap “Update Tabi” below to update — favorites and waitlists are kept.",
    "ja": "Tabi の新しいバージョンがあります。下の「Tabi を更新」をタップすると更新でき、お気に入りとキャンセル待ちはそのまま残ります。",
    "ko": "Tabi 새 버전이 있어요. 아래 “Tabi 업데이트”를 누르면 업데이트되고, 즐겨찾기와 대기는 그대로 유지돼요.",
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


def default_version_file():
    return Path.home() / "workspace/custom-skills/tabelog-booking/VERSION"


def default_state_file():
    return Path.home() / "workspace/tabetai-update.json"


def fetch_latest(timeout=2.0):
    """Latest main commit SHA, or None on any failure (including 429)."""
    request = urllib.request.Request(
        LATEST_URL,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "tabetai-update-check"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read(65536).decode("utf-8"))
    except Exception:
        return None
    sha = data.get("sha") if isinstance(data, dict) else None
    return sha if isinstance(sha, str) and len(sha) >= 7 else None


def _read_state(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_state(path, state):
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(state), encoding="utf-8")
    except Exception:
        pass


def check_update(lang="zh-TW", *, now=None, fetch=fetch_latest,
               version_file=None, state_file=None):
    """Decide whether to show the update notice now. Never raises."""
    lang = lang if lang in NOTICE else "en"
    now = time.time() if now is None else now
    version_file = Path(version_file) if version_file else default_version_file()
    state_file = Path(state_file) if state_file else default_state_file()
    try:
        current = version_file.read_text(encoding="utf-8").strip() or None
    except Exception:
        current = None
    state = _read_state(state_file)
    latest = state.get("latest")
    last_check = state.get("last_check") or 0
    wait = CHECK_EVERY_S if state.get("check_ok") else RETRY_AFTER_FAIL_S
    if now - last_check >= wait:
        fetched = None
        try:
            fetched = fetch()
        except Exception:
            fetched = None
        state["last_check"] = now
        state["check_ok"] = bool(fetched)
        if fetched:
            latest = fetched
            state["latest"] = fetched
        _write_state(state_file, state)
    available = bool(latest) and current != latest
    remind = False
    if available:
        cooldown = REMIND_COOLDOWN_S if current else UNKNOWN_REMIND_COOLDOWN_S
        if now - (state.get("last_reminded") or 0) >= cooldown:
            remind = True
            state["last_reminded"] = now
            _write_state(state_file, state)
    return {
        "update_available": available,
        "remind": remind,
        "current": current,
        "latest": latest,
        "notice": NOTICE[lang] if remind else None,
        "option": OPTION[lang] if remind else None,
    }


def notice_html(lang="zh-TW"):
    """Small strip for the bottom of a card batch."""
    text = NOTICE.get(lang, NOTICE["en"])
    return (
        '<div style="margin-top:10px;padding:10px 12px;border-radius:12px;'
        'background:rgba(255,138,61,.14);font-size:13px;line-height:1.5">'
        f"{text}</div>"
    )
