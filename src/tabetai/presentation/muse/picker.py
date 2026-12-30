"""Date/time/party picker widget (fixed generator, DESIGN.md).

Wayne chose this orange liquid-glass design on 2026-12-22. The agent
never hand-writes this UI: `tabelog.py picker` renders it, the agent
shows it with widget.create_html_file_widget plus a chat options
button as the trigger, and reads the choice back from widget state
({date, time, people}, saved on every change) after the user taps
that button. There is no in-picker CTA: the widget bridge has no
trigger API and widget fetch is blocked (both verified live
2026-12-22), so the chat button is the reliable trigger. Past dates
are disabled by the date at the restaurant.
"""
import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from tabetai.domain.local_day import HOME_ZONE, today_in
from tabetai.localization.i18n import I18N, WEEKDAYS, _lang, _t
from tabetai.presentation.muse.assets import CARD_CSS, render_template
from tabetai.presentation.muse.common import _esc

LUNCH_TIMES = [f"{h:02d}:{m:02d}" for h in range(11, 15) for m in (0, 30)] + ["15:00"]
DINNER_TIMES = [f"{h:02d}:{m:02d}" for h in range(17, 22) for m in (0, 30)] + ["22:00"]
MAX_PEOPLE = 12


def _today_japan():
    return today_in(HOME_ZONE)


def render_picker(lang="en", date=None, time=None, people=2, today=None,
                  name=None, rating=None, abroad=False):
    """Render the picker HTML fragment for one language.

    No date is preselected unless a valid future `date` is given (the
    summary line shows "select a date first" until the user picks).
    Default time 19:00; people is clamped to 1..12 (9+ routes to the
    phone-booking rule). `name`/`rating` fill the header; without a name
    the localized picker title is shown instead.
    """
    args = SimpleNamespace(lang=lang)
    lang = _lang(args)
    today = today or _today_japan()
    default_date = ""
    if date:
        try:
            if datetime.strptime(date, "%Y-%m-%d").date() >= today:
                default_date = date
        except (TypeError, ValueError):
            default_date = ""
    default_time = time if time in LUNCH_TIMES + DINNER_TIMES else "19:00"
    try:
        people = min(MAX_PEOPLE, max(1, int(people or 2)))
    except (TypeError, ValueError):
        people = 2

    header_name = _esc(name) if name else _esc(_t(args, "picker_title"))
    rating_pill = ""
    if name and rating is not None:
        try:
            rating_pill = ('<span class="pk-rating">&#9733; '
                           f"{float(rating):.2f}</span>")
        except (TypeError, ValueError):
            rating_pill = ""

    # WEEKDAYS is Monday-first; the calendar row is Sunday-first.
    weekdays = list(WEEKDAYS[lang])
    weekdays = weekdays[-1:] + weekdays[:-1]

    strings = {key: I18N[lang][key] for key in (
        "picker_cta_idle", "picker_people_format",
        "picker_people_one", "picker_selected")}

    return render_template(
        "picker.html",
        card_css=CARD_CSS,
        lang=lang,
        header_name=header_name,
        rating_pill=rating_pill,
        meta_label=_esc(_t(args, "picker_meta_local" if abroad else "picker_meta")),
        date_label=_esc(_t(args, "picker_date")),
        time_label=_esc(_t(args, "picker_time")),
        time_title=_esc(_t(args, "picker_time_title_local" if abroad else "picker_time_title")),
        people_label=_esc(_t(args, "picker_people")),
        lunch_label=_esc(_t(args, "picker_lunch")),
        dinner_label=_esc(_t(args, "picker_dinner")),
        nine_note=_esc(_t(args, "picker_nine_note")),
        prev_label=_esc(_t(args, "picker_prev_month")),
        next_label=_esc(_t(args, "picker_next_month")),
        minus_label=_esc(_t(args, "picker_people_minus")),
        plus_label=_esc(_t(args, "picker_people_plus")),
        strings_json=json.dumps(strings, ensure_ascii=False),
        weekdays_json=json.dumps(weekdays, ensure_ascii=False),
        lunch_json=json.dumps(LUNCH_TIMES),
        dinner_json=json.dumps(DINNER_TIMES),
        today=today.isoformat(),
        default_date=default_date,
        default_time=default_time,
        default_people=str(people),
    )


def write_picker(args, zone=HOME_ZONE):
    """CLI entry: write the picker HTML and report where it went. `zone` is the restaurant's, None when unknown."""
    today = today_in(zone)
    html = render_picker(lang=getattr(args, "lang", None),
                         date=getattr(args, "date", None),
                         time=getattr(args, "time", None),
                         people=getattr(args, "people", None) or 2,
                         today=today,
                         name=getattr(args, "name", None),
                         rating=getattr(args, "rating", None),
                         abroad=zone != HOME_ZONE)
    out = Path(getattr(args, "out", None) or "picker.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return {"picker_html": str(out), "lang": _lang(args),
            "today": today.isoformat(),
            "state_keys": ["date", "time", "people"]}
