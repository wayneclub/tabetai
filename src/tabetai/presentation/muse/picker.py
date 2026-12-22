"""Date/time/party picker widget (fixed generator, DESIGN.md).

The agent never hand-writes this UI: `tabelog.py picker` renders it, the
agent shows it with widget.create_html_file_widget, and reads the choice
back from widget state ({date, time, people}) after the user taps the
confirm option. Past dates are disabled in Japan time.
"""
import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from tabetai.localization.i18n import I18N, WEEKDAYS, _lang, _t
from tabetai.presentation.muse.assets import CARD_CSS, render_template
from tabetai.presentation.muse.common import _esc

LUNCH_TIMES = [f"{h:02d}:{m:02d}" for h in range(11, 15) for m in (0, 30)] + ["15:00"]
DINNER_TIMES = [f"{h:02d}:{m:02d}" for h in range(17, 22) for m in (0, 30)] + ["22:00"]


def _today_japan():
    return datetime.now(ZoneInfo("Asia/Tokyo")).date()


def render_picker(lang="en", date=None, time=None, people=2, today=None):
    """Render the picker HTML fragment for one language.

    Defaults: tomorrow in Japan time, 19:00, 2 people. A past or invalid
    default date falls back to tomorrow; people is clamped to 1..9
    (9 means "9+", which routes to the phone-booking rule).
    """
    args = SimpleNamespace(lang=lang)
    lang = _lang(args)
    today = today or _today_japan()
    default_date = date or (today + timedelta(days=1)).isoformat()
    try:
        if datetime.strptime(default_date, "%Y-%m-%d").date() < today:
            default_date = (today + timedelta(days=1)).isoformat()
    except (TypeError, ValueError):
        default_date = (today + timedelta(days=1)).isoformat()
    default_time = time if time in LUNCH_TIMES + DINNER_TIMES else "19:00"
    try:
        people = min(9, max(1, int(people or 2)))
    except (TypeError, ValueError):
        people = 2

    def options(times):
        return "".join(
            f'<option value="{t}"{" selected" if t == default_time else ""}>{t}</option>'
            for t in times)

    people_options = "".join(
        f'<option value="{n}"{" selected" if n == people else ""}>'
        f'{"9+" if n == 9 else n}</option>'
        for n in range(1, 10))

    return render_template(
        "picker.html",
        card_css=CARD_CSS,
        lang=lang,
        title=_esc(_t(args, "picker_title")),
        date_label=_esc(_t(args, "picker_date")),
        time_label=_esc(_t(args, "picker_time")),
        people_label=_esc(_t(args, "picker_people")),
        lunch_label=_esc(_t(args, "picker_lunch")),
        dinner_label=_esc(_t(args, "picker_dinner")),
        nine_note=_esc(_t(args, "picker_nine_note")),
        prev_label=_esc(_t(args, "picker_prev_month")),
        next_label=_esc(_t(args, "picker_next_month")),
        selected_template=json.dumps(I18N[lang]["picker_selected"],
                                     ensure_ascii=False),
        weekdays_json=json.dumps(list(WEEKDAYS[lang]), ensure_ascii=False),
        today=today.isoformat(),
        default_date=default_date,
        default_time=default_time,
        default_people=str(people),
        lunch_options=options(LUNCH_TIMES),
        dinner_options=options(DINNER_TIMES),
        people_options=people_options,
    )


def write_picker(args):
    """CLI entry: write the picker HTML and report where it went."""
    today = _today_japan()
    html = render_picker(lang=getattr(args, "lang", None),
                         date=getattr(args, "date", None),
                         time=getattr(args, "time", None),
                         people=getattr(args, "people", None) or 2,
                         today=today)
    out = Path(getattr(args, "out", None) or "picker.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return {"picker_html": str(out), "lang": _lang(args),
            "today_japan": today.isoformat(),
            "state_keys": ["date", "time", "people"]}
