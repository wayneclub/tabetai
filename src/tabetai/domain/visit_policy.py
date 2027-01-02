"""Classify going-now choices without turning sparse hours into confirmed opening."""

from datetime import date
import unicodedata

from tabetai.domain.food_hours import closes_on_date, contradicts_seat, restaurant_visit, service_window
from tabetai.domain.closing_dates import closed_down
from tabetai.domain.local_calendar import destination_for, public_holiday, year_end
from tabetai.domain.platforms import MAP_SOURCE

# These are decision margins, not estimated opening probabilities.
EARLY, LATE, CLOSING_MARGIN = 8 * 60, 22 * 60, 30


_CLOSED_NOTICES = {"permanently closed", "temporarily closed", "永久歇業", "永久关闭", "暫停營業", "暂停营业",
                   "閉店", "閉業", "臨時休業", "폐업", "임시 휴업", "cerrado permanentemente", "cerrado temporalmente"}


def reported_closure(page, day=None):
    return (any(closed_down(page.get(key), today=date.fromisoformat(day) if day else None)
                or isinstance(page.get(key), str) and unicodedata.normalize("NFKC", page[key]).strip().casefold() in _CLOSED_NOTICES
                for key in ("hours", "closed"))
            or bool(day and closes_on_date(page.get("hours"), page.get("closed"), day)))


def branch_reported_closure(row, info, day=None):
    """Explicit notices on this branch or its already matched counterparts."""
    pages = (row, info, info.get("google"), *(info.get("counterpart_hours") or ()))
    return any(reported_closure(page, day) for page in pages if isinstance(page, dict))


def _weekly_sources(row, info):
    """The primary branch and already verified counterpart evidence only."""
    yield (info.get("hours") or row.get("hours"), info.get("some_hours") or row.get("some_hours"),
           info.get("hours_provider") or row.get("provider"))
    google = info.get("google") or {}
    if isinstance(google, dict):
        yield google.get("hours"), google.get("some_hours"), MAP_SOURCE
    for page in info.get("counterpart_hours") or ():
        yield page.get("hours"), page.get("some_hours"), page.get("provider")


def _weekly_evidence(row, info, day, minute):
    """Interpret ordinary weekly hours without making a holiday claim."""
    positive, negative = [], False
    for whole, part, source in _weekly_sources(row, info):
        if not isinstance(whole or part, str) or not source:
            continue
        found = service_window(whole or part, day.weekday(), minute, include_close=True)
        if found["status"] == "open":
            evidence = {"source": source, "kind": "ordinary_hours", "observed_at": None,
                        "weekday": day.weekday(), "minutes_to_close": found.get("minutes_to_close"),
                        "minutes_to_last_order": found.get("minutes_to_last_order")}
            if evidence not in positive:
                positive.append(evidence)
        elif found["reason"] in {"listed_closing_day", "after_last_order"} or whole and found["status"] == "closed":
            negative = True
    return positive, negative


def assess_visit(row, info, args):
    """One deterministic assessment used at selection and again before publishing.

    The requested time is the local arrival estimate from the CLI. Evidence
    from a table at that exact time can corroborate service, not walk-in access.
    The evidence tier is independent of restaurant quality and booking rank.
    """
    day, clock = getattr(args, "date", None), getattr(args, "time", None)
    location = destination_for(args)
    visit = restaurant_visit(row, info, day, clock, location)
    result = {"tier": "excluded", "local_arrival": {"date": day, "time": clock},
              "risk_context": [], "reason_codes": [], "evidence": [], "latest_verified_at": None,
              "open_then": visit}
    if not day or not clock or not visit:
        result["reason_codes"] = ["arrival_unknown"]
        return result
    local = date.fromisoformat(day)
    minute = int(clock[:2]) * 60 + int(clock[3:])
    risks = result["risk_context"]
    holiday = public_holiday(local, location)
    if year_end(local, location) or holiday is True:
        risks.append("holiday")
    elif holiday is None:
        risks.append("holiday_calendar_unknown")
    if minute < EARLY:
        risks.append("early")
    elif minute >= LATE:
        risks.append("late")

    # A verified counterpart can also carry an explicit closure notice.
    if branch_reported_closure(row, info, day):
        result["reason_codes"] = ["explicit_closure"]
        return result
    weekly, negative = _weekly_evidence(row, info, local, minute)
    closing = [v for e in weekly for v in (e["minutes_to_close"], e["minutes_to_last_order"]) if v is not None]
    if visit.get("reason") == "special_hours":
        closing = []  # the date-specific timetable overrides the usual week
    for start, end in visit.get("intervals") or ():
        if start <= minute < end:
            closing.append(end - minute)
        elif start <= minute + 1440 < end:
            closing.append(end - minute - 1440)
    if visit.get("minutes_to_last_order") is not None:
        closing.append(visit["minutes_to_last_order"])
    if closing and min(closing) <= CLOSING_MARGIN:
        risks.append("closing_soon")
    reason = visit["reason"]
    drinks = reason == "drinks_only"
    # A food search cannot substitute bar-only service for a meal. A bar
    # requested as such may use its listed drink hours instead.
    drink_request = getattr(args, "genre", None) in {"bar", "cocktail", "wine_bar", "beer"}
    exact = (clock in (row.get("available_times") or ())
             and info.get("online_booking") is not False and row.get("online_booking") is not False)
    if (contradicts_seat(visit) or info.get("_enrich_failed") or reason in {"listed_closing_day", "after_last_order"}
            or drinks and not drink_request):
        result["reason_codes"] = [reason if not info.get("_enrich_failed") else "branch_read_failed"]
        return result
    if visit["status"] == "open" and negative and reason == "listed_open" and not exact:
        result["reason_codes"] = ["ordinary_hours_conflict"]
        return result
    if visit["status"] == "open" or exact:
        if visit["status"] != "open":
            # Retain the exact-service proof used by going-now searches, but
            # never expose it as a guarantee of walk-in seating.
            result["open_then"] = {"status": "open", "reason": "seat_on_sale", "minutes_to_last_order": None}
            result["reason_codes"] = ["time_specific_service"]
            result["evidence"] = [{"source": row.get("seats_from") or row.get("provider"),
                                   "kind": "time_specific_service", "date": day, "observed_at": None}]
        else:
            result["reason_codes"] = [reason]
            result["evidence"] = [{"source": visit.get("source") or visit.get("hours_source") or info.get("hours_provider") or row.get("provider"),
                                   "kind": reason, "date": day, "observed_at": None}]
        result["tier"] = "confirmed"
        return result
    if visit["status"] == "closed" or negative:
        result["reason_codes"] = [reason if visit["status"] == "closed" else "ordinary_hours_not_suitable"]
        return result
    if not weekly:
        result["reason_codes"] = [reason, "no_positive_hours"]
        return result
    # A reported exception or missing special timetable remains unverified.
    # Neither reviews nor a popular cuisine is used as opening evidence.
    result["tier"] = "check_first" if risks else "likely"
    result["reason_codes"] = [reason, "ordinary_hours_only"]
    result["evidence"] = weekly
    return result
