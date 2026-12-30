"""Privacy-sanitized bug reporting for user-consented issue submission."""
import json
import os
import platform
import re
from functools import partial
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_REPO = "wayneclub/tabetai"
DEFAULT_RELAY_URL = "https://tabetai-bug-report.throbbing-morning-8c2b.workers.dev"

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+81[-\s]?|0)\d{1,4}[-\s]?\d{1,4}[-\s]?\d{3,4}(?!\d)")
_TOKEN_RE = re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|Bearer\s+[A-Za-z0-9._-]{12,})\b", re.I)
_COOKIE_HDR_RE = re.compile(r"(?im)^((?:cookie|set-cookie|authorization)\s*:\s*)(.+)$")
_HOME_PATH_RE = re.compile(r"(?:/Users|/home)/[^/\s\"'`:]+")


def sanitize_text(text: str | None) -> str:
    """Remove emails, phone numbers, tokens/cookies, and OS usernames from diagnostic text."""
    if not text:
        return ""
    cleaned = str(text)
    cleaned = _COOKIE_HDR_RE.sub(r"\1[REDACTED_HEADER]", cleaned)
    cleaned = _TOKEN_RE.sub("[REDACTED_TOKEN]", cleaned)
    cleaned = _EMAIL_RE.sub("[REDACTED_EMAIL]", cleaned)
    cleaned = _PHONE_RE.sub("[REDACTED_PHONE]", cleaned)
    cleaned = _HOME_PATH_RE.sub("~", cleaned)
    return cleaned.strip()


_AREA_RULES = [
    ("waitlist", ("waitlist", "候補")),
    ("favorites", ("favorite", "favourite", "收藏")),
    ("onboarding", ("onboarding", "first-run", "新手引導")),
    ("update", ("update", "更新")),
    ("compare", ("compare", "comparison", "比較")),
    ("itinerary", ("itinerary", "trip-plan", "行程")),
    ("booking", ("booking", "book", "reserve", "cancel", "change-reservation", "訂位", "取消")),
    ("recommendation", ("recommend", "search", "discover", "place", "推薦", "搜尋")),
]

_TYPE_RULES = [
    ("rate-limit", ("429", "rate limit", "rate-limit", "too many requests")),
    ("timeout", ("timeout", "timed out", "deadline exceeded")),
    ("not-found", ("404", "not found", "no such")),
    ("permission", ("401", "403", "permission", "unauthorized", "forbidden", "denied")),
    ("parse", ("parse", "json decode", "invalid json", "unexpected token", "malformed")),
    ("http-5xx", ("http 5", "status 5", "500", "502", "503", "504")),
    ("http-4xx", ("http 4", "status 4", "400", "409", "422")),
    ("network", ("network", "connection", "dns", "ssl", "certificate", "unreachable", "econn")),
]


def classify_report(command: str = "", provider: str = "", error: str = "", title: str = "", notes: str = "") -> dict:
    """Auto-classify a bug report into provider/area/type/severity labels.

    Deterministic keyword rules so the maintainer never has to triage by hand.
    Unknown dimensions are omitted rather than guessed.
    """
    haystack = f"{command} {title}".lower()
    area = next((name for name, keys in _AREA_RULES if any(k in haystack for k in keys)), None)

    err = f"{error} {title}".lower()
    err_type = next((name for name, keys in _TYPE_RULES if any(k in err for k in keys)), None) if error else None

    high_keys = ("payment", "cancel", "booking", "reserve", "traceback", "crash", "付款", "取消", "訂位")
    if any(k in f"{command} {title} {error}".lower() for k in high_keys):
        severity = "high"
    elif error:
        severity = "medium"
    else:
        severity = "low"

    labels = ["user-report"]
    provider_label = re.sub(r"[^a-z0-9-]", "-", provider.strip().lower()).strip("-") if provider else ""
    if provider_label:
        labels.append(f"provider:{provider_label}")
    if area:
        labels.append(f"area:{area}")
    if err_type:
        labels.append(f"type:{err_type}")
    labels.append(f"severity:{severity}")
    return {
        "provider": provider_label or None,
        "area": area,
        "type": err_type,
        "severity": severity,
        "labels": labels,
    }


def _validate_relay_url(url: str | None) -> str | None:
    if not url:
        return None
    raw = url.strip()
    if not raw:
        return None
    parts = urllib.parse.urlsplit(raw)
    if parts.scheme != "https" or not parts.hostname or parts.username is not None or parts.password is not None:
        raise ValueError("Bug report relay URL must be an HTTPS URL without embedded credentials.")
    return raw


def _post(send, url: str, payload: dict, timeout: float = 15.0) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "tabetai-bug-report/1.0"},
        method="POST",
    )
    try:
        with send(req, timeout) as resp:
            raw = resp.read(256 * 1024).decode("utf-8", "replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as err:
        err.close()
        raise OSError(f"Bug report relay HTTP {err.code}") from err


def build_bug_report(args, *, send=None, post_fn=None) -> dict:
    """Build a sanitized bug report preview, or submit to relay with explicit consent."""
    title = sanitize_text(getattr(args, "title", None))
    if not title:
        raise ValueError("bug-report needs a non-empty --title")
    title = title[:140]

    command = sanitize_text(getattr(args, "command", None))
    provider = sanitize_text(getattr(args, "provider", None))
    error_text = sanitize_text(getattr(args, "error", None))
    notes = sanitize_text(getattr(args, "notes", None))
    locale = getattr(args, "locale", "tw")
    repo = getattr(args, "repo", None) or DEFAULT_REPO

    sections = [
        "### Environment",
        f"- OS: {platform.system()} {platform.release()}",
        f"- Python: {platform.python_version()}",
        f"- Locale: {locale}",
    ]
    if provider:
        sections.append(f"- Provider: {provider}")
    classification = classify_report(command, provider, error_text, title, notes)
    sections.extend([
        "",
        "### Classification (auto)",
        f"- Provider: {classification['provider'] or 'unknown'}",
        f"- Area: {classification['area'] or 'unknown'}",
        f"- Type: {classification['type'] or 'unknown'}",
        f"- Severity: {classification['severity']}",
        f"- Labels: {', '.join(classification['labels'])}",
    ])
    if command:
        sections.extend(["", "### Command", f"```text\n{command[:400]}\n```"])
    if error_text:
        sections.extend(["", "### Error / Log (sanitized)", f"```text\n{error_text[:3000]}\n```"])
    if notes:
        sections.extend(["", "### Notes", notes[:1000]])

    body = "\n".join(sections).strip()
    issue_qs = urllib.parse.urlencode({"title": title, "body": body[:3500], "labels": ",".join(classification["labels"])})
    prefilled_url = f"https://github.com/{repo}/issues/new?{issue_qs}"

    relay_url = _validate_relay_url(
        getattr(args, "relay_url", None) or os.environ.get("TABETAI_BUG_REPORT_URL") or DEFAULT_RELAY_URL
    )

    if not getattr(args, "submit", False):
        return {
            "status": "preview",
            "consent_required": True,
            "title": title,
            "body": body,
            "prefilled_issue_url": prefilled_url,
            "classification": classification,
            "labels": classification["labels"],
            "relay_configured": bool(relay_url),
            "note": "Show the sanitized title and body to the user and get explicit consent before running --submit --consent.",
        }

    if not getattr(args, "consent", False):
        raise ValueError("bug-report --submit requires --consent after user approval")

    if not relay_url:
        return {
            "status": "no_relay",
            "title": title,
            "body": body,
            "prefilled_issue_url": prefilled_url,
            "classification": classification,
            "labels": classification["labels"],
            "note": "TABETAI_BUG_REPORT_URL is not configured; open prefilled_issue_url or share the sanitized body.",
        }

    post = post_fn or partial(_post, send)
    resp = post(relay_url, {"title": title, "body": body, "labels": classification["labels"], "classification": classification})
    return {
        "status": "submitted",
        "title": title,
        "classification": classification,
        "labels": classification["labels"],
        "issue_number": resp.get("issue_number"),
        "issue_url": resp.get("issue_url"),
    }
