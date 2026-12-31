"""Automatic browser session-sync flow (planner, no network, no cookies).

Wayne's requested flow (2026-12-22): open the browser, check whether the
user is logged in to Tabelog, ask the user to log in only if they are
not, and after login sync automatically without asking again.

Honest mechanics, re-checked 2026-12-22: the Muse host exposes no
cookie handoff (``--cookie-stdin`` is tabetai's own receiving
end, waiting for a host surface that does not exist today), and the
browser planner has no in-page JS evaluation, so there is no
same-origin fetch oracle either. The cookie therefore never leaves the
browser. What shipped instead is data-sync v2, the structured
*envelope*: one browser task returns one JSON envelope (per page:
final_url, title, visible_text, links[{text,href}], optional rows) and
the CLI validates it (Tabelog hosts only, caps, login detection,
de-duplication) before parsing. That fixes innerText's real losses --
hrefs (pagination 次へ, visited-list discovery), row structure, final
URL (login redirects) -- and the planner below folds login check +
collection into a single browser task, combining purposes (e.g.
points+history) into that same task when both are consented.

This module is the deterministic state machine the host agent follows.
It performs no I/O.
"""

from tabetai.providers.accounts.point_programs import PROGRAMS
from tabetai.providers.profiles import SESSION_SITES

PURPOSES = {
    "history": {
        "check_url": "https://s.tabelog.com/smartphone/booking/mypage/index?noreturn=1",
        "sync_command": "tabelog.py history --consent --envelope-stdin",
        "fallback_command": "tabelog.py history --consent --text-stdin",
        "sync_command_cookie": "tabelog.py history --consent --cookie-stdin",
        "consent_scope": "visit-history analysis (visited only, cancelled excluded)",
        "max_pages": 5,
        "follow_links": [
            {"text_any": ["予約一覧", "予約履歴", "予約確認", "来店履歴"],
             "why": "reservation/visit history list"},
            {"text_any": ["行った"],
             "href_contains": "visited_restaurants",
             "why": "visited-restaurants list (rows count as visited; "
                    "tag those pages purpose=visited-list)"},
            {"text_any": ["次へ", "次のページ"],
             "why": "pagination, until no next link or 5 pages total"},
        ],
    },
    "visited-list": {
        # reviewer id is discovered from the profile/mypage link, never guessed
        "check_url": "https://s.tabelog.com/smartphone/booking/mypage/index?noreturn=1",
        "sync_command": "tabelog.py history --consent --envelope-stdin --visited-list",
        "fallback_command": "tabelog.py history --consent --text-stdin --visited-list",
        "sync_command_cookie": "tabelog.py history --consent --cookie-stdin",
        "consent_scope": "visit-history analysis (visited only, cancelled excluded)",
        "max_pages": 5,
        "follow_links": [
            {"text_any": ["行った"],
             "href_contains": "visited_restaurants",
             "why": "visited-restaurants list; discover the reviewer "
                    "link on the page, never guess the id"},
            {"text_any": ["次へ", "次のページ"],
             "why": "pagination, until no next link or 5 pages total"},
        ],
    },
    "points": {
        "check_url": "https://tabelog.com/setting/tpoint/history/",
        "sync_command": "tabelog.py points --envelope-stdin",
        "fallback_command": "tabelog.py points --text-stdin",
        "sync_command_cookie": "tabelog.py points --cookie-stdin",
        "consent_scope": "V-point balance/expiry read",
        "max_pages": 2,
        "follow_links": [],
    },
    "login-state": {
        "check_url": "https://tabelog.com/",
        "sync_command": None,
        "fallback_command": None,
        "sync_command_cookie": None,
        "consent_scope": "login-state check only",
        "max_pages": 1,
        "follow_links": [],
    },
    "booking": {
        "check_url": "https://tabelog.com/",
        "sync_command": "tabetai booking-check --url <booking_url>",
        "fallback_command": "tabetai vacancy --url <booking_url>",
        "sync_command_cookie": "tabetai booking-check --url <booking_url> --cookie-stdin",
        "consent_scope": "authenticated booking flow in user's own browser (or host cookie handoff)",
        "max_pages": 1,
        "follow_links": [],
    },
}

SSO_PROVIDERS = ("LINE", "Google", "Apple", "Yahoo! JAPAN", "X",
                 "docomo", "au", "SoftBank", "価格.com ID")

# Markers observed on Tabelog pages. Logged-out wins only when no
# logged-in marker is present (account pages can still contain a
# generic login link in a footer).
LOGGED_OUT_MARKERS = ("無料会員登録・ログイン", "無料会員登録", "ログインしてください")
LOGGED_IN_MARKERS = ("マイページ", "ログアウト", "予約一覧", "行った", "保有Vポイント", "Vポイント履歴")

RETURN_FIELDS = ["final_url", "title", "visible_text",
                 "links[{text,href}]", "rows (optional cell arrays)",
                 "purpose (tag each page)"]

STOP_CONDITIONS = [
    "403/429 or a bot check: stop the task, report it, no retry storm.",
    "Final URL is a login page: return that page only; do not keep "
    "navigating account pages.",
    "Page cap reached or no next link: stop paginating; a partial "
    "envelope with has_next_page is reported honestly, never padded.",
    "Parse/validation failure in the CLI (envelope_error / "
    "parse_warning): report it, never invent history or balance.",
    "User revokes consent: stop syncing; history --revoke deletes "
    "the derived profile.",
]


def detect_login_state(text, provider="tabelog"):
    """Classify browser innerText as logged_in / logged_out / unknown."""
    if not text:
        return "unknown"
    site = SESSION_SITES.get(provider, SESSION_SITES["tabelog"])
    if any(m in text for m in site["logged_in_markers"]):
        return "logged_in"
    if any(m in text for m in site["logged_out_markers"]):
        return "logged_out"
    return "unknown"


def parse_purposes(purpose):
    """'history' or combined 'points+history' -> ordered unique list."""
    parts = [p.strip() for p in str(purpose).split("+") if p.strip()]
    if not parts or any(p not in PURPOSES for p in parts):
        raise ValueError(f"unknown purpose: {purpose}")
    seen, out = set(), []
    for p in parts:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _browser_plan(purposes, host_cookie_handoff=False):
    """Deterministic one-task browser plan for the consented purposes."""
    if host_cookie_handoff:
        return None
    pages = []
    for purpose in purposes:
        spec = PURPOSES[purpose]
        pages.append({
            "purpose": purpose,
            "start_url": spec["check_url"],
            "max_pages": spec["max_pages"],
            "return_fields": RETURN_FIELDS,
            "follow_links": spec["follow_links"],
        })
    commands = [PURPOSES[p]["sync_command"] for p in purposes
                if PURPOSES[p]["sync_command"]]
    return {
        "browser_tasks": 1,
        "instruction": (
            "One browser task total: open each start_url in order in "
            "the already-logged-in browser, follow only the listed "
            "links, and return ONE JSON envelope "
            "{\"version\":1,\"pages\":[...]} with every page tagged "
            "by purpose. No screenshots, no navigation tour, no "
            "cookie/token fields. Then pipe that same envelope to "
            "each command in after_return (stdin, in memory only)."),
        "pages": pages,
        "after_return": commands,
        "fallback_commands": [PURPOSES[p]["fallback_command"]
                              for p in purposes
                              if PURPOSES[p]["fallback_command"]],
        "stop_conditions": STOP_CONDITIONS,
    }


def _program_plan(provider, consent, browser_state, browser):
    """The points plan of a platform other than Tabelog: same states, that platform's own pages."""
    program, site = PROGRAMS[provider], SESSION_SITES[provider]
    command = f"tabetai points --provider {provider} --envelope-stdin"
    plan = {
        "browser_tasks": 1,
        "instruction": (
            "Open start_url in the already-logged-in browser, follow only the listed links, and "
            "return ONE JSON envelope {\"version\":1,\"pages\":[...]} with each page tagged points. "
            "No screenshots, no cookie or token fields. Then pipe the envelope to after_return "
            "(stdin, in memory only)."),
        "pages": [{"purpose": "points", "start_url": program.start_url, "max_pages": 2,
                   "return_fields": RETURN_FIELDS, "follow_links": list(program.follow_links)}],
        "after_return": [command],
        "fallback_commands": [f"tabetai points --provider {provider} --text-stdin"],
        "stop_conditions": STOP_CONDITIONS[:4],
    }
    base = {"provider": provider, "purpose": "points", "purposes": ["points"],
            "consent_scope": f"{program.name} balance/expiry read", "browser": browser,
            "cookie_handling": "cookie never leaves the browser; only a structured "
                               "page envelope is synced, nothing stored",
            "read_only": True, "browser_plan": plan}
    if not consent:
        return {**base, "status": "consent_required", "next_action": "ask_consent", "browser_plan": None,
                "steps": [f"Ask once whether Tabi may read the points in the user's {site['name']} account; "
                          "it stays in their own Muse.",
                          "Declined or no answer: do not open the browser."]}
    if browser_state == "logged_out":
        return {**base, "status": "login_required", "next_action": "ask_user_login",
                "login_required": True, "login_url": program.login_url or program.start_url,
                "steps": ["Ask the user to log in on the official page that login_url opens, in the same "
                          "browser. Never ask for a password or code in chat.",
                          "After login, continue the same browser_plan without asking for consent again.",
                          "User declines: stop, and do not ask again in this conversation."],
                "after_login": {"next_action": "continue_browser_plan_automatically",
                                "browser_url": program.start_url}}
    if browser_state == "unknown":
        return {**base, "status": "check_login_in_browser", "next_action": "open_browser_check_login",
                "browser_url": program.start_url,
                "steps": ["Open browser_url in ONE background browser task. A login page, or a public page with a "
                          "login link, means logged out.",
                          "Logged in: finish browser_plan in the SAME task, then run after_return.",
                          "Logged out: run session-sync again with --browser-state logged_out."]}
    return {**base, "status": "ready_to_sync", "next_action": "run_browser_plan",
            "browser_url": program.start_url, "sync_command": command, "sync_commands": [command],
            "steps": ["Run browser_plan as ONE browser task and pipe the envelope to sync_command on stdin.",
                      "If the browser can only return innerText, use fallback_commands."],
            "stop_conditions": STOP_CONDITIONS[:4]}


def plan_sync(purpose="history", consent=False, browser_state="unknown",
              browser="auto", host_cookie_handoff=False, provider="tabelog"):
    """Return the next step of the auto-sync flow as a JSON-ready dict.

    States: consent_required -> check_login_in_browser ->
    (login_required -> user logs in -> same task continues) ->
    ready_to_sync. Consent given once covers the whole flow including
    the post-login sync; the user is never re-asked after logging in.
    Combined purposes ('points+history') share one browser task and
    one envelope; consent must cover every listed purpose.
    """
    if provider not in SESSION_SITES:
        raise ValueError(f"unknown provider: {provider}")
    purposes = parse_purposes(purpose)
    if browser_state not in ("unknown", "logged_in", "logged_out"):
        raise ValueError(f"unknown browser_state: {browser_state}")
    if purposes == ["points"] and provider in PROGRAMS:
        return _program_plan(provider, consent, browser_state, browser)
    if provider != "tabelog" and any(p not in ("login-state", "booking") for p in purposes):
        raise ValueError(f"purpose {purpose!r} is not supported for {provider}")
    site = SESSION_SITES[provider]
    first = dict(PURPOSES[purposes[0]])
    if provider != "tabelog":
        first["check_url"] = site["check_url"]
    plan = _browser_plan(purposes, host_cookie_handoff)
    if plan and provider != "tabelog":
        for page in plan["pages"]:
            page["start_url"] = site["check_url"]
    commands = [PURPOSES[p]["sync_command_cookie"]
                if host_cookie_handoff else PURPOSES[p]["sync_command"]
                for p in purposes if PURPOSES[p]["sync_command"]]
    if provider != "tabelog" and "booking" in purposes:
        commands = ["tabetai vacancy --url <booking_url>"]
    base = {
        "provider": provider,
        "purpose": "+".join(purposes),
        "purposes": purposes,
        "consent_scope": "; ".join(PURPOSES[p]["consent_scope"]
                                   for p in purposes),
        "browser": browser,  # device = phone browser where the login lives; cloud otherwise; auto = try device first
        "cookie_handling": ("host handoff via stdin, in memory only, never stored"
                            if host_cookie_handoff else
                            "cookie never leaves the browser; only a structured "
                            "page envelope is synced, nothing stored"),
        "read_only": "booking" not in purposes,
        "browser_plan": plan,
    }
    if not consent:
        return {**base, "status": "consent_required",
                "next_action": "ask_consent", "browser_plan": None,
                "steps": ["Ask once, in the user's language, whether Tabi may use their "
                          "Tabelog account for every listed purpose; explain it stays "
                          "in their own Muse and is never uploaded.",
                          "Declined or no answer: do not open the browser, do not sync; "
                          "continue with current information only and say so once."]}
    if browser_state == "unknown":
        return {**base, "status": "check_login_in_browser",
                "next_action": "open_browser_check_login",
                "browser_url": first["check_url"],
                "steps": ["Open ONE background browser task (device/phone browser if the "
                          "Tabelog login lives there, cloud browser otherwise) and "
                          "deep-link straight to browser_url; no screenshots, no "
                          "navigation tour, do not ask the user anything yet.",
                          "Classify login state from the final URL + visible text "
                          "(logged-in markers: " + ", ".join(LOGGED_IN_MARKERS)
                          + "; logged-out markers: "
                          + ", ".join(LOGGED_OUT_MARKERS)
                          + "; a login-page final URL means logged out).",
                          "Already logged in: continue in the SAME task -- collect "
                          "every page in browser_plan and return one envelope, then "
                          "run after_return. Do not end the task just to re-plan.",
                          "Logged out: return that state only and re-run session-sync "
                          "with --browser-state logged_out."]}
    if browser_state == "logged_out":
        return {**base, "status": "login_required",
                "next_action": "ask_user_login",
                "login_required": True, "login_url": site["login_url"],
                # Tabelog has no account+password login, so there is
                # nothing for a credential card to store: SSO or the
                # email verification code, on Tabelog's own page only.
                "login_options": ["sso_in_browser",
                                  "email_verification_code_in_browser"],
                "sso_providers": list(SSO_PROVIDERS),
                "steps": ["Only now ask the user to log in, on Tabelog's official page "
                          "in the same browser: linked-account SSO ("
                          + "/".join(SSO_PROVIDERS) + ") or the email verification "
                          "code entered on that page. Tabelog has no account+password "
                          "login -- never pop a Secure Vault / secure-credential card, "
                          "never ask for a password or code in chat, never create an "
                          "account for them. With consent, a freshly sent code may be "
                          "read from the connected mailbox and filled on the page.",
                          "Wait for the login to finish in that browser; the flow keeps "
                          "its place. Guest bookings have no account history or V "
                          "points: say so instead of pushing a login when they booked "
                          "as guest.",
                          "After login, automatically continue the same browser_plan "
                          "and sync without asking for consent again (same consented "
                          "purposes).",
                          "User declines to log in: stop the sync, continue with "
                          "current information only, do not re-ask in this "
                          "conversation."],
                "after_login": {"next_action": "continue_browser_plan_automatically",
                                "browser_url": first["check_url"]}}
    # logged_in: sync now, automatically
    return {**base, "status": "ready_to_sync",
            "next_action": "sync_to_plain_http",
            "browser_url": first["check_url"],
            "sync_command": commands[0] if commands else None,
            "sync_commands": commands,
            "steps": (["Already logged in: do not show a login prompt, do not re-ask consent.",
                       "Host hands only tabelog.com cookies to the plain-HTTP tool on "
                       "stdin (--cookie-stdin), in memory for this one invocation, "
                       "never stored; the tool fetches read-only over plain HTTP."]
                      if host_cookie_handoff else
                      ["Already logged in: do not show a login prompt, do not re-ask consent.",
                       "Run browser_plan as ONE browser task and pipe the returned "
                       "envelope to each sync_commands entry on stdin; the CLI "
                       "validates hosts/caps/login state and parses rows before "
                       "text. The cookie itself never leaves the browser and the "
                       "raw envelope is never written to disk.",
                       "If the browser can only return innerText, fall back to "
                       "browser_plan.fallback_commands (--text-stdin) and say "
                       "pagination/visited-list discovery may be incomplete."]),
            "stop_conditions": STOP_CONDITIONS}


def session_sync(args):
    """CLI entry: `session-sync [--provider NAME]
    --purpose history|points|points+history|login-state|booking
    [--consent] [--browser-state unknown|logged_in|logged_out]
    [--browser auto|device|cloud] [--host-cookie-handoff]`."""
    return plan_sync(purpose=args.purpose, consent=args.consent,
                     browser_state=args.browser_state, browser=args.browser,
                     host_cookie_handoff=args.host_cookie_handoff,
                     provider=getattr(args, "provider", "tabelog"))
