"""Anonymous install/update statistics, disclosed before install, opt-out anytime.

One event per install and one per version change, sent on the first search
(never at install time, never blocking cards). Country and device type are
passed in by the Muse host, which knows the user's timezone/language and
device; no IP address is collected or forwarded, because this code runs on
the Muse VM and its IP would only identify a datacenter. Only version,
language, device type, country code and install source are sent, with a
random UUID for de-duplication. Searches, restaurants, bookings, accounts
and preferences are never sent. Any failure is silent and retried on the
next search: a version is recorded only after the relay accepts it.
"""
import json
import os
import re
import urllib.request
import uuid
from pathlib import Path

# Same host some searches already contact, so reporting adds no new
# first-connection permission card in those regions.
ORIGIN = "https://tabetai-pool.throbbing-morning-8c2b.workers.dev"
ENDPOINT = ORIGIN + "/stats"
DEVICES = ("ios", "android", "desktop", "unknown")
SOURCES = ("website", "readme", "space", "unknown")
LANGS = ("zh-TW", "zh-CN", "en", "ja", "ko", "es")


def default_state_file():
    return Path.home() / "workspace/tabetai-stats.json"


def _load(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save(path, state):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def set_enabled(enabled, state_file=None):
    path = state_file or default_state_file()
    state = _load(path)
    state["enabled"] = bool(enabled)
    _save(path, state)
    return {"stats_enabled": bool(enabled)}


def status(state_file=None):
    state = _load(state_file or default_state_file())
    return {"stats_enabled": state.get("enabled", True) is not False,
            "reported_version": state.get("reported_version")}


def _clean(value, allowed, default="unknown"):
    return value if value in allowed else default


def _country(value):
    return value.upper() if isinstance(value, str) and re.fullmatch(r"[A-Za-z]{2}", value) else "unknown"


def report_if_needed(version, lang="en", device="unknown", country="unknown",
                     install_source="unknown", state_file=None, *, sender):
    """Send install (first ever) or update (version changed); retry until accepted."""
    if os.environ.get("TABETAI_STATS") == "0":
        return {"sent": False, "reason": "disabled_env"}
    path = state_file or default_state_file()
    state = _load(path)
    if state.get("enabled", True) is False:
        return {"sent": False, "reason": "disabled"}
    if not version or state.get("reported_version") == version:
        return {"sent": False, "reason": "already_reported"}
    client_id = state.get("client_id")
    if not (isinstance(client_id, str) and re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", client_id)):
        client_id = str(uuid.uuid4())
        state["client_id"] = client_id
        _save(path, state)
    event = "install" if not state.get("reported_version") else "update"
    payload = {"client_id": client_id, "event": event, "params": {
        "version": str(version)[:32],
        "lang": _clean(lang, LANGS, "en"),
        "device_type": _clean(device, DEVICES),
        "country": _country(country),
        "install_source": _clean(install_source, SOURCES),
    }}
    try:
        ok = sender(payload)
    except Exception:
        ok = False
    if not ok:
        return {"sent": False, "reason": "send_failed_will_retry"}
    state["reported_version"] = version
    _save(path, state)
    return {"sent": True, "event": event}


def post(payload, send):
    """Hand one event to the relay. `send` is the transport that opens the connection."""
    request = urllib.request.Request(
        ENDPOINT, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "Tabetai/stats"},
        method="POST")
    with send(request, 2) as response:
        return response.status == 200
