"""Answers from the host's own OpenTable connector, as Tabetai seat states.

The host makes every call. Nothing here opens a connection, and only the fields named here pass on."""

from datetime import datetime
from urllib.parse import urlsplit

from tabetai.domain.values import utc_now_iso
from tabetai.domain.venue import proven_by_contact, related_names, same_place
from tabetai.domain.venue_data import seats

MOST_PEOPLE = 20
_HOSTS = {"www.opentable.jp", "opentable.jp", "www.opentable.com", "opentable.com"}
_NO_ANSWER = {"not_connected": "not_connected", "declined": "not_connected", "rate_limited": "failed", "error": "failed"}


def _rid(record):
    source, _, number = str(record.get("provider_id") or "").partition(":")
    return number if source == "opentable" and number.isascii() and number.isdigit() else None


def _page(record, rid):
    """The restaurant's page without its query, which can hold a short-lived lock."""
    try:
        parts = urlsplit(str(record.get("profile_url") or ""))
    except ValueError:
        parts = urlsplit("")
    if parts.scheme == "https" and parts.netloc in _HOSTS and "/r/" in parts.path:
        return f"https://{parts.netloc}{parts.path}"
    return f"https://www.opentable.jp/restaurant/profile/{rid}"


def match(place, candidates, people):
    """Which connector record is the picked restaurant. Two proven records prove neither."""
    if people > MOST_PEOPLE:
        return {"state": "unsupported_party", "most": MOST_PEOPLE}
    if not isinstance(candidates, list):
        raise ValueError('Send {"candidates": [...]} with the records of the connector lookup')
    proven, possible = {}, {}
    for row in candidates:
        rid = _rid(row) if isinstance(row, dict) else None
        if not rid:
            continue
        venue = {**{k: row.get(k) for k in ("name", "name_ja", "address")}, "telephone": row.get("phone"),
                 "geo": {"lat": row.get("lat"), "lng": row.get("lng")}}
        shown = {"provider_id": f"opentable:{rid}", "name": row.get("name"), "address": row.get("address"),
                 "url": _page(row, rid)}
        same = same_place(place, venue)
        if same is True or proven_by_contact(place, venue):
            proven[rid] = shown
        elif same is None and related_names(place, venue):
            possible[rid] = shown
    if len(proven) == 1:
        return {"state": "proven", **next(iter(proven.values()))}
    unsure = [*proven.values(), *possible.values()]
    return {"state": "possible", "candidates": unsure} if unsure else {"state": "no_match"}


def _slots(answer, date):
    """HH:MM of each time on the asked day, or None when the answer cannot be read."""
    times = answer.get("times")
    if not _rid(answer) or not isinstance(times, list):
        return None
    try:
        read = [datetime.fromisoformat(value) for value in times]
    except (TypeError, ValueError):
        return None
    return sorted({t.strftime("%H:%M") for t in read if t.date().isoformat() == date})


def offer(answer, *, date, time, people):
    """The seat state of one availability answer. No answer is never "full"."""
    asked = {"provider": "opentable", "date": date, "time": time, "people": people}
    if people > MOST_PEOPLE:
        return {**asked, "state": "unsupported_party", "most": MOST_PEOPLE}
    answer = answer if isinstance(answer, dict) else {}
    status = answer.get("status")
    if status in _NO_ANSWER:
        return {**asked, "state": _NO_ANSWER[status], **({"stop": True} if status == "rate_limited" else {})}
    times = _slots(answer, date)
    if times is None:
        return {**asked, "state": "failed"}
    said = answer.get("requested") if isinstance(answer.get("requested"), dict) else {}
    checked_at = answer.get("checked_at") or utc_now_iso()
    # A place that left OpenTable is still listed and answers with no times and no reason.
    full = not answer["times"] and bool(answer.get("no_availability_reasons"))
    seen = seats(
        {"date": said.get("date", date), "people": said.get("party", people), "slots": times, "checked_at": checked_at,
         "availability_status": "unavailable" if full else "checked"},
        date=date, people=people, time=time, as_of=utc_now_iso())
    if time and said.get("time", time) != time:
        seen = {"state": "not_checked"}
    return {**asked, "provider_id": answer["provider_id"], "state": seen["state"], "times": seen.get("times", []),
            "checked_at": checked_at, "cancellation": answer.get("cancellation")}
