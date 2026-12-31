"""The platforms that can take one visit, side by side. A tapped time chooses its platform, as a chat option does."""

import json
import re

from tabetai.domain.seat_days import best_of, week_from
from tabetai.localization.i18n import _t, _weekday
from tabetai.presentation.muse.assets import CARD_CSS, platform_logo_html, render_template
from tabetai.presentation.muse.common import _esc, cancel_terms, day_hints, day_strip, icon, info_note, last_day_label, offer_badge, shown_offers, time_slot, venue_title


_TIMES = 8  # start times of a platform on the card


def _points(args, earned):
    if not earned:
        return None
    key = "seller_points" if earned["amount"] else "seller_points_unknown"
    text = _t(args, key, name=earned["name"], n=earned["amount"])
    return _t(args, "seller_some_shops", text=text) if earned["some_shops_only"] else text


def _note(sign, label, text, mark=""):
    return info_note(text, label, sign, mark)


def _slot_times(found, provider):
    """The times this platform listed, as HH:MM. A row can be a time or a record with one."""
    rows = ((found.get("providers") or {}).get(provider) or {}).get("slots") or ()
    times = (row.get("time") if isinstance(row, dict) else row for row in rows)
    return sorted({t for t in times if isinstance(t, str) and re.fullmatch(r"\d{2}:\d{2}", t)})


def _slot_offers(found, provider):
    """The discount of each time that this platform gives one."""
    rows = ((found.get("providers") or {}).get(provider) or {}).get("slots") or ()
    return {row.get("time"): row["discount_percent"] for row in rows if isinstance(row, dict) and row.get("discount_percent")}


def _offer_days(args, found, provider, best):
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
    return _note("gift", _t(args, "seller_offer"), days, f' data-n="{found["people"]}"')


def _state_pill(args, choice, wanted, listed):
    """The one pill of a platform: what stands between the reader and a table there. Everything else is a note."""
    if choice.get("none"):
        return ""
    if choice.get("other_time") and wanted:
        return _pill(_t(args, "seller_other_time", t=wanted), "caution")
    if choice.get("request"):
        return _pill(_t(args, "seller_request"), "caution")
    if choice.get("day_only"):
        return _pill(_t(args, "seller_day"), "caution")
    if choice.get("course_required"):
        return _pill(_t(args, "seller_course"), "caution")
    if listed:
        return ""  # the times below say it
    return _pill(_t(args, "bookable", t=wanted) if wanted else _t(args, "seller_day"), "veg")


def _login_words(args, choice):
    """What a login earns here, else whether one is needed. The points hold for the asked visit only."""
    login, earned = choice.get("login_required"), _esc(_points(args, choice.get("points")) or "")
    need = "" if login is None else _esc(_t(args, "seller_login" if login else "seller_guest"))
    if not earned:
        return need
    if login is False:  # points for a login already say that it is a choice
        return f'<span data-asked>{earned}</span><span data-asked="no" hidden>{need}</span>'
    return need + f'<span data-asked>{" · " if need else ""}{earned}</span>'


def _short_date(text):
    """`2027-01-13 05:59 JST` as `1/13 05:59 JST`, like every other date below the times."""
    return re.sub(r"\b\d{4}-(\d{2})-(\d{2})\b", lambda day: f"{int(day[1])}/{int(day[2])}", text or "")


def _cancel_note(args, choice):
    """The terms that this platform told. What nobody told is said once, at the end of the card."""
    free, general = choice.get("free_until"), " · ".join(cancel_terms(args, choice.get("cancellation")))
    label = _t(args, "cancel_terms")
    if not free:
        return _note("info", label, general)
    until = _esc(_t(args, "seller_free", when=_short_date(free)))  # holds for the asked day only
    if not general:
        return _note("info", label, until, ' data-day="asked"')
    return _note("info", label, f'<span data-day="asked">{until} · </span>{general}')


def _row_top(provider, label, state):
    return (f'<div class="sell-top"><span class="sell-brand">{platform_logo_html(provider, label, size=22)}<span>{_esc(label)}</span></span>'
            f'<span class="sell-state">{state}</span></div>')


def _row(args, found, choice, label):
    provider, wanted = choice["provider"], found.get("time")
    times, percents = _slot_times(found, provider), _slot_offers(found, provider)
    state = _state_pill(args, choice, wanted, bool(times) and (not wanted or wanted in times))
    if state and not choice.get("course_required"):  # what holds for the asked party only goes away with it
        state = f'<span data-asked>{state}</span>'
    chips = _visit_times(args, found, provider, {} if choice.get("none") else {time: percents.get(time) for time in times}, choice.get("none"))
    best = max((percents.get(time) or 0 for time in times), default=0) if times else None
    check = _t(args, "seller_check", t=wanted, name=label) if choice.get("day_only") and wanted else ""
    course = _t(args, "seller_course") if choice.get("course_required") and (choice.get("request") or choice.get("day_only")) else ""
    notes = (
        _note("clock", _t(args, "seller_time"), _esc(check), " data-asked")
        + _note("utensils", _t(args, "seller_plan"), _esc(course))
        + _offer_days(args, found, provider, best)
        + _note("users", _t(args, "seller_limits"), _limit_text(args, found, provider))
        + _note("user", _t(args, "seller_account"), _login_words(args, choice), " data-asked" if choice.get("login_required") is None else "")
        + _cancel_note(args, choice)
    )
    return (
        f'<div class="sell-row" data-provider="{_esc(provider)}">'
        + _row_top(provider, label, state + '<span class="pill warn sell-shut" hidden></span>')
        + chips + (f'<div class="sell-notes">{notes}</div>' if notes else "") + "</div>"
    )


def _visit_times(args, found, provider, percents, none):
    """The times of the asked visit. The script puts in those of another day or party size."""
    times, wanted = list(percents), found.get("time")
    if wanted in times and len(times) > _TIMES:  # the asked one must not be off the edge of the card
        first = max(0, min(times.index(wanted) - 2, len(times) - _TIMES))
        times = times[first:first + _TIMES]
    badges = shown_offers(times, percents)[1]
    chips = "".join(time_slot(f'<button type="button" class="avchip{" sel" if t == wanted else ""}" data-provider="{_esc(provider)}" data-time="{t}">{t}</button>', badges.get(t)) for t in times)
    return (f'<div class="avchips"{"" if chips else " hidden"}>{chips}</div>'
            f'<div class="sell-none"{"" if none else " hidden"}>{_esc(_none_words(args, found, provider))}</div>')


def _none_words(args, found, provider):
    words, day = _t(args, "seller_none", n=_count(args, found["people"])), _next_day(found, provider)
    return f'{words} · {_t(args, "seller_near", date=_short_date(day))}' if day else words


def _grid(found, provider):
    """`{day: {party size: {time: discount}}}` of what was read of this platform, see `integration/seat_grid.py`."""
    return (found.get("seat_grid") or {}).get(provider) or {}


def _others(found):
    """The platforms that answered no for the asked visit but have a table at another time, for another size or on another day."""
    chosen, people, day = {choice["provider"] for choice in found["choices"]}, found["people"], found["date"]
    return [name for name in found.get("seat_grid") or {} if name not in chosen and people in (_grid(found, name).get(day) or {})
            and (any(_grid(found, name)[day].values()) or _next_day(found, name))]


def _next_day(found, provider):
    """The nearest day after the visit, else before it, on which this platform has a table for the party."""
    days = sorted(day for day, sizes in _grid(found, provider).items() if sizes.get(found["people"]))
    return next((day for day in days if day > found["date"]), days[0] if days else None)


def _calendar_day(found, provider):
    """The next day with a seat by the calendar of a platform that is full on the asked day and listed no times."""
    result = (found.get("providers") or {}).get(provider) or {}
    if result.get("availability_status") != "unavailable":
        return None
    return min((day for day, state in (result.get("day_states") or {}).items() if day > found["date"] and state in ("open", "few")), default=None)


def _without_times(found):
    """The platforms that may have a seat although none of their times is known: a later day, or days behind a login."""
    return [name for name, result in (found.get("providers") or {}).items() if name not in _shown_providers(found)
            and (_calendar_day(found, name) or (result.get("public_seats") or {}).get("state") in ("open", "login"))]


def _told_line(args, found, provider):
    """What stands where another platform has its times. The script swaps it when the day passes the last one on sale."""
    told = ((found.get("providers") or {}).get(provider) or {}).get("public_seats") or {}
    closed, state = found.get("not_open_yet") or {}, told.get("state")
    until, day = told.get("until") or closed.get(provider), _calendar_day(found, provider)
    now = _t(args, "seats_public_until" if state == "open" and until else f"seats_public_{state}", date=_short_date(until)) if state in ("open", "none", "waiting") else ""
    if until:
        late = found["date"] > until
        return (f'<span data-until="{until}"{" hidden" if late else ""}>{_esc(now)}</span>'
                f'<span data-after="{until}"{"" if late else " hidden"}>{_esc(_t(args, "seller_not_open", date=_short_date(until)))}</span>')
    if provider in closed and not now:
        return f'<span data-asked>{_esc(_t(args, "seller_not_open_day"))}</span>'
    return _esc(now or (_t(args, "seller_near", date=_short_date(day)) if day else ""))


def _told_row(args, found, provider, label):
    """The row of a platform without times on the card. It looks like every other row, but nothing in it can be chosen."""
    told, limits = ((found.get("providers") or {}).get(provider) or {}).get("public_seats") or {}, _limits(found, provider)
    refused = not limits.get("min_people", 1) <= found["people"] <= limits.get("max_people", found["people"])
    line, more = _told_line(args, found, provider), told.get("next_sale")
    if not (line or told or refused and _limit_words(args, limits)):
        return ""
    state = _pill(_t(args, "seats_behind_login"), "caution") if told.get("state") in ("open", "login") else ""
    notes = (_note("calendar", _t(args, "seats_next_sale"), _esc(f"{_short_date(more)} JST" if more else ""))
             + _note("users", _t(args, "seller_limits"), _limit_text(args, found, provider)))
    ends = f' data-out data-least="{limits.get("min_people", 1)}" data-most="{limits.get("max_people", 99)}"' if refused else ""
    return (f'<div class="sell-row sell-told" data-provider="{_esc(provider)}"{ends}>{_row_top(provider, label, state)}'
            + (f'<div class="sell-line">{line}</div>' if line else "") + (f'<div class="sell-notes">{notes}</div>' if notes else "") + "</div>")


def _shown_providers(found):
    return [*(choice["provider"] for choice in found["choices"]), *_others(found)]


def _day_states(found, people, told):
    """The state of each day for a party of `people`. `told` is what the calendars say for the asked party.

    A day is `empty` only when every platform of the card answered for it and none has a time."""
    grids = [_grid(found, provider) for provider in _shown_providers(found)]
    states = {day: state for day, state in told.items() if people == found["people"] or state in ("closed", "rest")}
    for day in {day for grid in grids for day in grid}:
        times = [(grid.get(day) or {}).get(people) for grid in grids]
        if any(times):
            states[day] = "open" if states.get(day) != "few" else "few"
        elif None not in times and states.get(day) not in ("closed", "rest", "full"):
            states[day] = "empty"
    return states


def _limits(found, provider):
    return ((found.get("providers") or {}).get(provider) or {}).get("booking_limits") or {}


def _shared_last_day(found):
    """The day after which no platform of the card sells a table, when each of them told its own last day."""
    days = [_limits(found, choice["provider"]).get("last_day") for choice in found["choices"]]
    return max(days) if days and all(days) else None


def _limit_words(args, limits):
    """The party sizes that a platform takes, in a few words, or None when the stepper never reaches the limit."""
    least, most = limits.get("min_people"), limits.get("max_people")
    most = most if most and most <= _MOST_PEOPLE else None
    if least and most:
        return _count(args, most) if least == most else _t(args, "picker_people_format", n=f"{least}–{most}")
    return _t(args, "limit_least", n=_count(args, least)) if least else _t(args, "limit_most", n=_count(args, most)) if most else None


def _limit_text(args, found, provider):
    """What this platform refuses. The script turns the part red that the choice breaks."""
    limits = _limits(found, provider)
    size, last, parts = _limit_words(args, limits), limits.get("last_day"), []
    if size:
        ends = "".join(f' data-{key}="{limits[name]}"' for key, name in (("least", "min_people"), ("most", "max_people")) if limits.get(name))
        parts.append(f'<span class="limit"{ends}>{_esc(size)}</span>')
    if last and last != _shared_last_day(found):  # else the calendar says it for all
        parts.append(f'<span class="limit" data-last="{last}">{_esc(last_day_label(args, last))}</span>')
    return " · ".join(parts)


def _pill(text, kind):
    return f'<span class="pill {kind}">{_esc(text)}</span>'


def _known_days(found):
    """What the calendars of the platforms say about each day, for the asked party."""
    known = best_of(row.get("day_states") or {} for row in (found.get("providers") or {}).values())
    calendars = [((found.get("providers") or {}).get(choice["provider"]) or {}).get("day_states") or {} for choice in found["choices"]]
    # One platform that sells nothing that day does not speak for the others.
    known = {day: state for day, state in known.items() if state != "closed" or all(day in calendar for calendar in calendars)}
    if known.get(found["date"]) not in ("open", "few") and any(_slot_times(found, choice["provider"]) for choice in found["choices"]):
        known[found["date"]] = "open"  # a time on sale says more than a calendar that ends before the visit
    return known


def _week(args, found):
    """The week from the visit, by the calendars and the times of the platforms. Nothing when none told of another day."""
    known = _day_states(found, found["people"], _known_days(found))
    states = {day: known.get(day) for day in week_from(found["date"])}
    if sum(state is not None for day, state in states.items() if day != found["date"]) < 1:
        return ""
    return f'<div class="sell-week">{day_strip(args, states, found["date"], pressable=True, known=known, last=_shared_last_day(found))}</div>'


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


def _packed_grid(found):
    """The grid for the script: `[lists, {platform: {size: {day: index of its list}}}]`. Many days have the same times."""
    lists, packed = [], {}
    for provider in _shown_providers(found):
        for day, sizes in _grid(found, provider).items():
            for size, percents in sizes.items():
                times = [[time, percent] if percent else time for time, percent in percents.items()]
                if times not in lists:
                    lists.append(times)
                packed.setdefault(provider, {}).setdefault(size, {})[day] = lists.index(times)
    return lists, packed


def _visit_script(args, found):
    """Another day or party size shows the times that were read before the card was made, for each platform apart: one can
    have a table for four when another has none. What nobody read fades, and the card says how to get it. A tapped time is
    saved like one of a recommendation card, with its platform."""
    people, told = found["people"], [_limits(found, provider) for provider in _shown_providers(found)]
    # The widest limits of the platforms: a size that one of them takes can still be asked for.
    least = min([people, *(one.get("min_people", 1) for one in told)])
    most = max([people, *(min(one.get("max_people", _MOST_PEOPLE), _MOST_PEOPLE) for one in told)])
    shut = {provider: {day: _t(args, f"seats_{state}") for day, state in (((found.get("providers") or {}).get(provider) or {}).get("day_states") or {}).items()
                       if state in ("full", "closed", "rest")} for provider in _shown_providers(found)}
    lists, grid = _packed_grid(found)
    known = _known_days(found)
    data = {"name": found["venue"].get("name") or "", "n": people, "day": found["date"], "time": found.get("time"),
            "lists": lists, "grid": grid, "states": {n: _day_states(found, n, known) for n in {0, people, *(size for sizes in grid.values() for size in sizes)}},
            "shut": {name: days for name, days in shut.items() if days}, "full": _t(args, "seats_full"),
            "none": _t(args, "seller_none", n="{n}"), "near": _t(args, "seller_near", date="{date}"), "counts": {n: _count(args, n) for n in range(least, most + 1)},
            "week": [_weekday(args, f"2027-02-{n:02}") for n in range(7, 14)],  # from Sunday
            "party": f'{icon("users", 13)}<span>{_esc(_t(args, "seller_recheck", new="{new}"))}</span>', "days": day_hints(args)}
    return _VISIT_SCRIPT.replace("$data", json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"))


_VISIT_SCRIPT = (
    '<script>(function(){var D=$data,card=document.currentScript.parentElement,n=D.n,day=D.day,state="",time=D.time,last=null,box=card.querySelector(".sell-people"),'
    'note=card.querySelector(".sell-recheck"),buttons=box.querySelectorAll("button"),cal=card.querySelector(".cal"),rows=[].slice.call(card.querySelectorAll(".sell-row:not(.sell-told)"));'
    'rows.forEach(function(r){r.first=r.querySelector(".avchips").innerHTML;});'
    'function read(){return window.hatchWidget.getState({favorites:[],selections:{}});}'
    # The times that this platform has for a day and size, or undefined when nobody read them.
    'function told(p,size,d){var i=((D.grid[p]||{})[size]||{})[d];return i===undefined?i:D.lists[i];}'
    # The nearest day with a table, later ones first, as on the server.
    'function near(p){var g=(D.grid[p]||{})[n]||{},ds=Object.keys(g).filter(function(d){return D.lists[g[d]].length;}).sort(),d=ds.filter(function(d){return d>day;})[0]||ds[0];return d?" · "+D.near.replace("{date}",+d.slice(5,7)+"/"+ +d.slice(8)):"";}'
    # A discount is printed by a time only when the times differ, as on the server.
    'function chips(p,times){var c=times.map(function(t){return typeof t==="string"?t:t[0];}),at=c.findIndex(function(t){return t>=(time||"");});'
    'if(times.length>'+str(_TIMES)+'){at=Math.max(0,Math.min((at<0?times.length:at)-2,times.length-'+str(_TIMES)+'));times=times.slice(at,at+'+str(_TIMES)+');}var all=times.map(function(t){return t[1]&&typeof t!=="string"?t[1]:0;}),same=all.every(function(x){return x===all[0];});'
    'return times.map(function(t,i){var c=typeof t==="string"?t:t[0],b=\'<button type="button" class="avchip" data-provider="\'+p+\'" data-time="\'+c+\'">\'+c+"</button>";'
    'return all[i]&&!same?\'<span class="avslot">\'+b+\'<span class="offer">-\'+all[i]+"%</span></span>":b;}).join("");}'
    'function show(){var other=n!==D.n,moved=day!==D.day,date=+day.slice(5,7)+"/"+ +day.slice(8),ask=false;'
    'card.querySelector(".sell-date").textContent=day.replace(/-/g,"/")+" ("+D.week[new Date(day+"T12:00:00Z").getUTCDay()]+")"+(time?" "+time:"");box.querySelector("span").textContent=D.counts[n];'
    'buttons.forEach(function(b){b.hidden=false;b.disabled=!D.counts[n+Number(b.dataset.step)];});'
    # Each platform answers for itself: what it refuses, its times for this visit, or that nobody read them.
    'rows.forEach(function(row){var p=row.dataset.provider,asked=!other&&!moved,times=told(p,n,day),no=false,shut=row.querySelector(".sell-shut"),list=row.querySelector(".avchips"),none=row.querySelector(".sell-none"),'
    'word=moved&&!(times&&times.length)&&(D.shut[p]||{})[day]||"";if(other&&word===D.full)word="";shut.hidden=!word;shut.textContent=date+" "+word;'
    'row.querySelectorAll(".limit").forEach(function(e){var l=e.dataset,hit=n<l.least||n>l.most||day>l.last;e.classList.toggle("hit",hit);no=no||hit;});no=no||!!word;'
    'var known=asked||!!times,html=no?"":asked||!known?row.first:chips(p,times);if(list.shown!==html){list.innerHTML=html;list.shown=html;}list.hidden=!html;'
    'none.hidden=no||!known||!!html||asked&&!times;none.textContent=D.none.replace("{n}",D.counts[n])+near(p);'
    'row.querySelectorAll("[data-asked]").forEach(function(e){e.hidden=asked===(e.dataset.asked==="no");});row.querySelectorAll("[data-n]").forEach(function(e){e.hidden=other;});'
    'row.querySelectorAll("[data-day]").forEach(function(e){e.hidden=(e.dataset.day==="other")!==moved;});'
    'if(!known&&!no)ask=true;var old=no||!known;row.classList.toggle("sell-stale",old);row.inert=old;});'
    # A platform without times only follows the day and the party size.
    'card.querySelectorAll(".sell-told").forEach(function(row){row.querySelectorAll("[data-asked]").forEach(function(e){e.hidden=other||moved;});'
    'row.querySelectorAll(".limit").forEach(function(e){var l=e.dataset;e.classList.toggle("hit",n<l.least||n>l.most||day>l.last);});'
    'row.querySelectorAll("[data-until]").forEach(function(e){e.hidden=day>e.dataset.until;});row.querySelectorAll("[data-after]").forEach(function(e){e.hidden=day<=e.dataset.after;});});'
    'if(other)card.querySelectorAll("[data-out]").forEach(function(e){if(n>=+e.dataset.least&&n<=+e.dataset.most)ask=true;});mark();'
    # A changed party is asked for again together with a changed day: "1/18 3 guests".
    'var shut=moved&&["full","closed","rest"].indexOf(state)>=0;note.hidden=!shut&&!ask;'
    'note.innerHTML=shut?D.days[state]:!ask?"":other?D.party.replace("{new}",(moved?date+" ":"")+D.counts[n]):(D.days[state]&&state!=="empty"?D.days[state]:D.days.open).replace("{day}",date);}'
    'function mark(){card.querySelectorAll(".avchip").forEach(function(c){c.classList.toggle("sel",c.dataset.time===(last?last.time:time)&&(!last||c.dataset.provider===last.provider));});}'
    # A time chosen for another day or party size no longer counts.
    'function save(){try{var s=read();s.date=day;if(time)s.time=time;s.people=n;s.selections=s.selections||{};'
    'if(last)s.selections[D.name]=last;else delete s.selections[D.name];window.hatchWidget.setState(s);}catch(e){}}'
    'function paint(){if(cal)cal.dispatchEvent(new CustomEvent("calstates",{detail:D.states[n]||D.states[0]}));state=(D.states[n]||D.states[0])[day]||"";}'
    'buttons.forEach(function(b){b.onclick=function(){if(!D.counts[n+Number(b.dataset.step)])return;n+=Number(b.dataset.step);last=null;paint();show();save();};});'
    'card.addEventListener("calday",function(e){if(e.detail.day===day)return;day=e.detail.day;state=e.detail.state;last=null;show();save();});'
    'card.addEventListener("click",function(e){var c=e.target.closest(".avchip");if(!c)return;time=c.dataset.time;last={date:day,time:time,provider:c.dataset.provider};show();save();});'
    'try{var kept=read(),s=(kept.selections||{})[D.name],m=kept.people||D.n,had=s&&s.provider&&(s.date===D.day&&m===D.n||told(s.provider,m,s.date));'
    'if(had&&D.counts[m]){n=m;day=s.date;last=s;time=s.time;if(cal&&day!==D.day)cal.dispatchEvent(new CustomEvent("calgo",{detail:day}));if(n!==D.n)paint();}}catch(e){}show();})();</script>'
)


def render_sellers(args, found, labels):
    """`found` is a platform comparison with its `choices`."""
    all_labels = {**_DIRECT_LABELS, **(labels or {})}
    others = [{"provider": name, "none": not _slot_times(found, name), "other_time": True} for name in _others(found)]
    choices = [*found["choices"], *others]
    rows = "".join(_row(args, found, choice, all_labels.get(choice["provider"], choice["provider"])) for choice in choices)
    shown = {choice["provider"] for choice in choices}
    rows += "".join(_told_row(args, found, name, all_labels.get(name, name))
                    for name in dict.fromkeys([*(found.get("providers") or {}), *(found.get("not_open_yet") or {})]) if name not in shown)
    closed = _note("info", _t(args, "cancel_terms"), _esc(_t(args, "seller_terms"))) if any(not cancel_terms(args, choice.get("cancellation")) for choice in choices) else ""
    day = f'{found["date"].replace("-", "/")} ({_weekday(args, found["date"])})'
    main, other = venue_title(args, found["venue"].get("name"), found["venue"].get("venue_alias"))
    return render_template("sellers.html", card_css=CARD_CSS,
                           venue_name=_esc(main) + (f'<div data-source-label style="font-size:12px;font-weight:500;color:var(--c-muted)">{_esc(other)}</div>' if other else ""),
                           visit=_esc(" ".join(filter(None, (day, found.get("time"))))),
                           people=_stepper(args, found["people"]), visit_script=_visit_script(args, found), week=_week(args, found), rows=rows,
                           closed=f'<div class="sell-notes sell-foot">{closed}</div>' if closed else "")


def write_sellers(args, found, labels, path):
    """Write the card when two platforms have a seat or may have one, and one of them has times. Returns its path or None."""
    shown = _shown_providers(found)
    if not shown or len(shown) + len(_without_times(found)) < 2:
        return None
    path.write_text(render_sellers(args, found, labels), encoding="utf-8")
    return str(path)
