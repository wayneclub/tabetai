"""The dates one shop is closed on, by its own notices and by the special days that Google lists."""

from datetime import date

from tabetai.domain.closing_dates import closes_at_new_year, closing_dates


def _notices(info, row):
    for source in (info, row or {}):
        yield source.get("hours"), False
        yield source.get("closed"), True


def shop_closing_dates(info, row=None, *, today=None):
    """Every closed date from today on, in order."""
    today = today or date.today()
    found = {day for text, field in _notices(info, row) for day in closing_dates(text, field=field, today=today)}
    google = (info.get("google") or {}).get("dated_hours") or info.get("dated_hours") or (row or {}).get("dated_hours")
    for day, change in (google if isinstance(google, dict) else {}).items():
        if change.get("status") == "closed":
            found.add(date.fromisoformat(day))
    return sorted(day for day in found if day >= today)


def closes_without_dates(info, row=None, *, today=None):
    """Whether, near the new year, the shop says it closes then and no source gives the dates."""
    return not shop_closing_dates(info, row, today=today) and any(
        closes_at_new_year(text, field=field, today=today) for text, field in _notices(info, row))
