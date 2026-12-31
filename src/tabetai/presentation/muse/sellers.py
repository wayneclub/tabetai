"""The platforms that can take one visit, side by side. A tapped time chooses its platform, as a chat option does."""

import json
import re

from tabetai.domain.seat_days import best_of, week_from
from tabetai.localization.i18n import _t, _weekday
from tabetai.presentation.muse.assets import CARD_CSS, platform_logo_html, render_template
from tabetai.presentation.muse.common import DAY_WORDS, _esc, cancel_terms, day_strip, icon, offer_badge, shown_offers, time_slot, venue_title


_TIMES = 8  # start times of a platform on the card


def _points(args, earned):
    if not earned:
        return None
    key = "seller_points" if earned["amount"] else "seller_points_unknown"
    text = _t(args, key, name=earned["name"], n=earned["amount"])
    return text + _t(args, "seller_some_shops") if earned["some_shops_only"] else text


def _slot_times(found, provider):
    """The times this platform listed, as HH:MM. A row can be a time or a record with one."""
    rows = ((found.get("providers") or {}).get(provider) or {}).get("slots") or ()
    times = (row.get("time") if isinstance(row, dict) else row for row in rows)
    return sorted({t for t in times if isinstance(t, str) and re.fullmatch(r"\d{2}:\d{2}", t)})


def _slot_offers(found, provider):
    """The discount of each time that this platform gives one."""
    rows = ((found.get("providers") or {}).get(provider) or {}).get("slots") or ()
    return {row.get("time"): row["discount_percent"] for row in rows if isinstance(row, dict) and row.get("discount_percent")}


def _offer_days(found, provider, best):
    """The days with a discount, in the row of the one platform that gives it: the week above is for all of them."""
    offers = ((found.get("providers") or {}).get(provider) or {}).get("day_offers") or {}
    by_percent = {}
    offers = {**offers, **({} if best is None else {found["date"]: best})}
    for day in week_from(found["date"]):  # the platform may tell three months
        if percent := offers.get(day):
            by_percent.setdefault(percent, []).append(f"{int(day[5:7])}/{int(day[8:10])}")
    if not by_percent:
        return ""
    days = " · ".join(f'{offer_badge(percent)} {", ".join(dates)}' for percent, dates in sorted(by_percent.items(), reverse=True))
    return f'<div class="sell-note">{icon("calendar")}<span>{days}</span></div>'


def _row(args, found, choice, label):
    provider, wanted = choice["provider"], found.get("time")
    free, login = choice.get("free_until"), choice.get("login_required")
    earned = _points(args, choice.get("points"))
    times = _slot_times(found, provider)
    if wanted in times and len(times) > _TIMES:  # the asked one must not be off the edge of the card
        first = max(0, min(times.index(wanted) - 2, len(times) - _TIMES))
        times = times[first:first + _TIMES]
    if choice.get("request"):
        state = _pill(_t(args, "seller_request"), "caution")
    elif choice.get("day_only"):
        state = _pill(_t(args, "seller_day_only", t=wanted, name=label), "caution")
    elif times and (not wanted or wanted in times):
        state = ""  # the times below say it
    else:
        state = _pill(_t(args, "bookable", t=wanted) if wanted else _t(args, "seller_day"), "veg")
    pills = state + "".join(_pill(text, kind) for text, kind in (
        (earned, "gold-line"),
        (_t(args, "seller_course") if choice.get("course_required") else None, "caution"),
        (None if login is None else _t(args, "seller_login" if login else "seller_guest"), "tag"),
    ) if text)
    best, badges = shown_offers(times, _slot_offers(found, provider)) if times else (None, {})
    chips = "".join(time_slot(f'<button type="button" class="avchip{" sel" if t == wanted else ""}" data-provider="{_esc(provider)}" data-time="{t}">{t}</button>', badges.get(t)) for t in times)
    terms = [_esc(_t(args, "seller_free", when=free))] if free else []
    terms += cancel_terms(args, choice.get("cancellation"))
    if not terms:
        terms.append(_esc(_t(args, "seller_terms")))
    return (
        f'<div class="sell-row"><div class="sell-top" style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px 8px">'
        f'<span class="sell-brand">{platform_logo_html(provider, label, size=22)}<span>{_esc(label)}</span></span>'
        f'<span class="sell-facts" style="display:flex;flex-wrap:wrap;gap:5px">{pills}</span></div>'
        + (f'<div class="avchips">{chips}</div>' if chips else "") + _offer_days(found, provider, best)
        + f'<div class="sell-note">{icon("info")}<span><b>{_esc(_t(args, "cancel_terms"))}</b> · {" · ".join(terms)}</span></div></div>'
    )


def _pill(text, kind):
    return f'<span class="pill {kind}">{_esc(text)}</span>'


def _week(args, found):
    """The week from the visit, by the calendars of the platforms that show one. Nothing when none does."""
    known = best_of(row.get("day_states") or {} for row in (found.get("providers") or {}).values())
    if known.get(found["date"]) not in ("open", "few") and any(_slot_times(found, choice["provider"]) for choice in found["choices"]):
        known[found["date"]] = "open"  # a time on sale says more than a calendar that ends before the visit
    states = {day: known.get(day) for day in week_from(found["date"])}
    if sum(state is not None for day, state in states.items() if day != found["date"]) < 1:
        return ""
    return f'<div class="sell-week">{day_strip(args, states, found["date"], pressable=True, known=known)}</div>'


_DIRECT_LABELS = {
    "zenchef": "Zenchef",
    "covermanager": "CoverManager",
    "dish": "DISH",
    "resdiary": "ResDiary",
    "resty": "Resty",
    "toreta": "Toreta",
}


_MOST_PEOPLE = 12  # as in the picker


def _count(args, n):
    return _t(args, "picker_people_one") if n == 1 else _t(args, "picker_people_format", n=n)


def _stepper(args, people):
    """The party size. Its buttons need the script, so they stay hidden without one."""
    def button(step, key, sign):
        return f'<button type="button" class="guest-btn" data-step="{step}" aria-label="{_esc(_t(args, key))}" hidden>{sign}</button>'

    return (f'<div class="sell-people" role="group" aria-label="{_esc(_t(args, "picker_people"))}">{button(-1, "picker_people_minus", "−")}'
            f'<span aria-live="polite">{_esc(_count(args, people))}</span>{button(1, "picker_people_plus", "+")}</div>')


def _visit_script(args, found):
    """A tapped time is saved like one of a recommendation card, with its platform. The times belong to the checked day
    and party size, so with another one they fade and the card says how to get the new ones."""
    people = found["people"]
    data = {"name": found["venue"].get("name") or "", "n": people, "day": found["date"], "time": found.get("time"),
            "counts": {n: _count(args, n) for n in range(1, max(_MOST_PEOPLE, people) + 1)},
            "note": _t(args, "seller_recheck", old=_count(args, people), new="{new}"),
            "week": [_weekday(args, f"2027-02-{n:02}") for n in range(7, 14)],  # from Sunday
            "days": {state: _t(args, key) for state, key in DAY_WORDS.items()}}
    return _VISIT_SCRIPT.replace("$data", json.dumps(data, ensure_ascii=False).replace("<", "\\u003c"))


_VISIT_SCRIPT = (
    '<script>(function(){var D=$data,card=document.currentScript.parentElement,n=D.n,day=D.day,state="",time=D.time,box=card.querySelector(".sell-people"),'
    'note=card.querySelector(".sell-recheck"),buttons=box.querySelectorAll("button"),chips=card.querySelectorAll(".avchip"),'
    'week=card.querySelector(".sell-week"),body=card.querySelector(".sell-body");'
    'function read(){return window.hatchWidget.getState({favorites:[],selections:{}});}'
    'function fade(e,on){if(e){e.classList.toggle("sell-stale",on);e.inert=on;}}'
    'function show(){var other=n!==D.n;card.querySelector(".sell-date").textContent=day.replace(/-/g,"/")+" ("+D.week[new Date(day+"T12:00:00Z").getUTCDay()]+")"+(time?" "+time:"");box.querySelector("span").textContent=D.counts[n];'
    'buttons.forEach(function(b){b.hidden=false;b.disabled=!D.counts[n+Number(b.dataset.step)];});'
    'note.textContent=other?D.note.replace("{new}",D.counts[n]):day!==D.day?D.days[state]||D.days[""]:"";note.hidden=!note.textContent;'
    'fade(week,other);fade(body,other||day!==D.day);}'
    # A time chosen for another day or party size no longer counts.
    'function save(choice){try{var s=read();s.date=day;if(time)s.time=time;s.people=n;s.selections=s.selections||{};'
    'if(choice)s.selections[D.name]=choice;else if(n!==D.n||day!==D.day)delete s.selections[D.name];window.hatchWidget.setState(s);}catch(e){}}'
    'function pick(p,t){chips.forEach(function(c){c.classList.toggle("sel",c.dataset.provider===p&&c.dataset.time===t);});}'
    'buttons.forEach(function(b){b.onclick=function(){n+=Number(b.dataset.step);show();save(picked());};});'
    'card.addEventListener("calday",function(e){day=e.detail.day;state=e.detail.state;show();save(picked());});'
    'var last=null;function picked(){return n===D.n&&day===D.day?last:null;}'
    'chips.forEach(function(c){c.onclick=function(){time=c.dataset.time;last={date:day,time:time,provider:c.dataset.provider};pick(last.provider,time);show();save(last);};});'
    'try{var s=(read().selections||{})[D.name];if(s&&s.date===D.day&&s.provider){last=s;time=s.time;pick(s.provider,s.time);}}catch(e){}show();})();</script>'
)


def render_sellers(args, found, labels):
    """`found` is a platform comparison with its `choices`."""
    all_labels = {**_DIRECT_LABELS, **(labels or {})}
    rows = "".join(_row(args, found, choice, all_labels.get(choice["provider"], choice["provider"])) for choice in found["choices"])
    closed = "".join(
        f'<div class="sell-note">{icon("calendar")}<span>'
        f'{_esc(_t(args, "seller_not_open" if until else "seller_not_open_day", name=all_labels.get(name, name), date=until))}</span></div>'
        for name, until in (found.get("not_open_yet") or {}).items()
    )
    day = f'{found["date"].replace("-", "/")} ({_weekday(args, found["date"])})'
    main, other = venue_title(args, found["venue"].get("name"), found["venue"].get("venue_alias"))
    return render_template("sellers.html", card_css=CARD_CSS,
                           venue_name=_esc(main) + (f'<div data-source-label style="font-size:12px;font-weight:500;color:var(--c-muted)">{_esc(other)}</div>' if other else ""),
                           visit=_esc(" ".join(filter(None, (day, found.get("time"))))),
                           people=_stepper(args, found["people"]), visit_script=_visit_script(args, found), week=_week(args, found), rows=rows, closed=closed)


def write_sellers(args, found, labels, path):
    """Write the card when there are at least two platforms to choose from. Returns its path or None."""
    if len(found["choices"]) < 2:
        return None
    path.write_text(render_sellers(args, found, labels), encoding="utf-8")
    return str(path)
