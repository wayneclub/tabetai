"""Automatic browser session-sync flow (planner, no network, no cookies).

Wayne's requested flow (2026-12-22): open the browser, check whether the
user is logged in to Tabelog, ask the user to log in only if they are
not, and after login sync automatically to the plain-HTTP tool without
asking again.

Honest mechanics: the session cookie itself cannot be extracted from
the Muse browser (HttpOnly, no sanctioned host handoff yet), so
"auto-sync cookies" is implemented as auto-sync of the *session data*:
the already-logged-in browser deep-links to the account page and hands
its innerText to the plain-HTTP parser on stdin (``--text-stdin``);
the cookie never leaves the browser and nothing is stored. If a host
ever exposes a sanctioned cookie handoff, the same flow switches to
``--cookie-stdin`` and the plain-HTTP tool fetches directly.

This module is the deterministic state machine the host agent follows.
It performs no I/O: given consent + observed browser login state it
returns the next action, the exact browser URL to open, how to tell
logged-in from logged-out, the login options to offer (only when
logged out), and the exact plain-HTTP command to pipe the sync into.
"""

PURPOSES = {
    "history": {
        "check_url": "https://s.tabelog.com/smartphone/booking/mypage/index?noreturn=1",
        "sync_command": "tabelog.py history --consent --text-stdin",
        "sync_command_cookie": "tabelog.py history --consent --cookie-stdin",
        "consent_scope": "visit-history analysis (visited only, cancelled excluded)",
    },
    "visited-list": {
        # reviewer id is discovered from the profile/mypage link, never guessed
        "check_url": "https://s.tabelog.com/smartphone/booking/mypage/index?noreturn=1",
        "sync_command": "tabelog.py history --consent --text-stdin --visited-list",
        "sync_command_cookie": "tabelog.py history --consent --cookie-stdin",
        "consent_scope": "visit-history analysis (visited only, cancelled excluded)",
    },
    "points": {
        "check_url": "https://tabelog.com/setting/tpoint/history/",
        "sync_command": "tabelog.py points --text-stdin",
        "sync_command_cookie": "tabelog.py points --cookie-stdin",
        "consent_scope": "V-point balance/expiry read",
    },
    "login-state": {
        "check_url": "https://tabelog.com/",
        "sync_command": None,
        "sync_command_cookie": None,
        "consent_scope": "login-state check only",
    },
}

LOGIN_URL = "https://tabelog.com/"

# Markers observed on Tabelog pages. Logged-out wins only when no
# logged-in marker is present (account pages can still contain a
# generic login link in a footer).
LOGGED_OUT_MARKERS = ("無料会員登録・ログイン", "無料会員登録", "ログインしてください")
LOGGED_IN_MARKERS = ("マイページ", "ログアウト", "予約一覧", "行った", "保有Vポイント", "Vポイント履歴")


def detect_login_state(text):
    """Classify browser innerText as logged_in / logged_out / unknown."""
    if not text:
        return "unknown"
    if any(m in text for m in LOGGED_IN_MARKERS):
        return "logged_in"
    if any(m in text for m in LOGGED_OUT_MARKERS):
        return "logged_out"
    return "unknown"


def plan_sync(purpose="history", consent=False, browser_state="unknown",
              browser="auto", host_cookie_handoff=False):
    """Return the next step of the auto-sync flow as a JSON-ready dict.

    States: consent_required -> check_login_in_browser ->
    (login_required -> user logs in -> re-check) -> ready_to_sync.
    Consent given once covers the whole flow including the post-login
    sync; the user is never re-asked after logging in.
    """
    if purpose not in PURPOSES:
        raise ValueError(f"unknown purpose: {purpose}")
    if browser_state not in ("unknown", "logged_in", "logged_out"):
        raise ValueError(f"unknown browser_state: {browser_state}")
    spec = PURPOSES[purpose]
    base = {
        "purpose": purpose,
        "consent_scope": spec["consent_scope"],
        "browser": browser,  # device = phone browser where the login lives; cloud otherwise; auto = try device first
        "cookie_handling": ("host handoff via stdin, in memory only, never stored"
                            if host_cookie_handoff else
                            "cookie never leaves the browser; only page innerText is synced, nothing stored"),
        "read_only": True,
    }
    if not consent:
        return {**base, "status": "consent_required", "next_action": "ask_consent",
                "steps": ["Ask once, in the user's language, whether Tabi may use their "
                          "Tabelog account for this purpose; explain it stays in their "
                          "own Muse and is never uploaded.",
                          "Declined or no answer: do not open the browser, do not sync; "
                          "continue with current information only and say so once."]}
    if browser_state == "unknown":
        return {**base, "status": "check_login_in_browser",
                "next_action": "open_browser_check_login",
                "browser_url": spec["check_url"],
                "steps": ["Open the browser in the background (device/phone browser if the "
                          "Tabelog login lives there, cloud browser otherwise) and deep-link "
                          "straight to browser_url; no screenshots, no navigation tour.",
                          "Read innerText only and classify it (logged-in markers: "
                          + ", ".join(LOGGED_IN_MARKERS) + "; logged-out markers: "
                          + ", ".join(LOGGED_OUT_MARKERS) + ").",
                          "Re-run session-sync with --browser-state logged_in or logged_out. "
                          "Do not ask the user anything yet."]}
    if browser_state == "logged_out":
        return {**base, "status": "login_required", "next_action": "ask_user_login",
                "login_required": True, "login_url": LOGIN_URL,
                "login_options": ["sso_in_browser", "secure_credential_card"],
                "steps": ["Only now ask the user to log in, on Tabelog's official page in "
                          "the same browser: SSO (LINE/Google/Apple/Yahoo!/X) or the secure "
                          "credential card. Never ask for a password or code in chat, never "
                          "create an account for them.",
                          "Wait for the login to finish in that browser; the flow keeps its "
                          "place. Guest bookings have no account history: say so instead of "
                          "pushing a login when the purpose is history and they booked as guest.",
                          "After login, automatically re-open browser_url, re-check, and sync "
                          "without asking for consent again (same consented purpose).",
                          "User declines to log in: stop the sync, continue with current "
                          "information only, do not re-ask in this conversation."],
                "after_login": {"next_action": "recheck_then_sync_automatically",
                                "browser_url": spec["check_url"]}}
    # logged_in: sync now, automatically
    command = spec["sync_command_cookie"] if host_cookie_handoff else spec["sync_command"]
    return {**base, "status": "ready_to_sync", "next_action": "sync_to_plain_http",
            "browser_url": spec["check_url"], "sync_command": command,
            "steps": (["Already logged in: do not show a login prompt, do not re-ask consent.",
                       "Host hands only tabelog.com cookies to the plain-HTTP tool on stdin "
                       "(--cookie-stdin), in memory for this one invocation, never stored; "
                       "the tool fetches read-only over plain HTTP."] if host_cookie_handoff else
                      ["Already logged in: do not show a login prompt, do not re-ask consent.",
                       "In the same browser page, take innerText only and pipe it to "
                       "sync_command on stdin; the plain-HTTP tool parses/aggregates locally. "
                       "The cookie itself never leaves the browser and raw account text is "
                       "never written to disk."]),
            "stop_conditions": ["429/403 from Tabelog: stop, report, no retry storm.",
                                "Parse failure: report parse_warning, never invent history/balance.",
                                "User revokes: stop syncing; history --revoke deletes the profile."]}


def session_sync(args):
    """CLI entry: `session-sync --purpose history [--consent]
    [--browser-state unknown|logged_in|logged_out] [--browser auto|device|cloud]
    [--host-cookie-handoff]`."""
    return plan_sync(purpose=args.purpose, consent=args.consent,
                     browser_state=args.browser_state, browser=args.browser,
                     host_cookie_handoff=args.host_cookie_handoff)
