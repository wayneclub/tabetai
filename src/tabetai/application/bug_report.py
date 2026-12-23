"""Privacy-sanitized bug reporting for user-consented issue submission."""
import json
import os
import platform
import re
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


def _default_post(url: str, payload: dict, timeout: float = 15.0) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "tabetai-bug-report/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(256 * 1024).decode("utf-8", "replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as err:
        err.close()
        raise OSError(f"Bug report relay HTTP {err.code}") from err


def build_bug_report(args, *, post_fn=None) -> dict:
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
    if command:
        sections.extend(["", "### Command", f"```text\n{command[:400]}\n```"])
    if error_text:
        sections.extend(["", "### Error / Log (sanitized)", f"```text\n{error_text[:3000]}\n```"])
    if notes:
        sections.extend(["", "### Notes", notes[:1000]])

    body = "\n".join(sections).strip()
    issue_qs = urllib.parse.urlencode({"title": title, "body": body[:3500], "labels": "user-report"})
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
            "note": "TABETAI_BUG_REPORT_URL is not configured; open prefilled_issue_url or share the sanitized body.",
        }

    sender = post_fn or _default_post
    resp = sender(relay_url, {"title": title, "body": body, "labels": ["user-report"]})
    return {
        "status": "submitted",
        "title": title,
        "issue_number": resp.get("issue_number"),
        "issue_url": resp.get("issue_url"),
    }
