"""Tabetai presentation common."""

import json
import html as htmlmod
import re
import unicodedata
import urllib.parse

from tabetai.domain.cancel_fees import cancel_steps
from tabetai.localization.i18n import _weekday, _lang, _normalize_place, _t
from tabetai.localization.translate import address_gloss, lookup, parse_access, render_access, place_label
from tabetai.domain.ranking import _dist
from tabetai.domain.signals.offers import walk_in_only


def _esc(x): return htmlmod.escape(str(x or ""), quote=True)


def _no_booking_text(args, venue):
    """Queue there, or only no booking online: the user acts on them differently."""
    return _t(args, "walk_in_only" if walk_in_only(venue) else "no_online_booking")


def _tel_html(phone):
    """Phone as a tappable tel: link (opens the phone dialer). Japanese
    numbers are normalized to +81 so dialing works from abroad; display
    text stays as listed. Underlined so it reads as a link."""
    if not phone: return None
    digits = re.sub(r"[^0-9+]", "", str(phone))
    if len(re.sub(r"[^0-9]", "", digits)) < 7: return None  # not a number (e.g. "unknown, awaiting info"): omit the row
    if digits.startswith("0"): digits = "+81" + digits[1:]
    return (f'<a href="tel:{_esc(digits)}" style="color:inherit;'
            f'text-decoration:underline;text-underline-offset:3px">{_esc(phone)}</a>')


def _markup_summary(text):
    """Review-summary markup: **strength** = bold + pale-yellow highlighter (lower
    half), !!weakness!! = soft red bold (no underline). Escape first, then span."""
    t = _esc(text)
    t = re.sub(r"!!(.+?)!!", r'<span class="hl-warn">\1</span>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r'<span class="hl-good">\1</span>', t)
    return t


def _walk_text(args, meters):
    return _t(args, "walk", n=max(1, round(meters / 80)))  # 80m is about 1 minute, so 143m is about a 2-minute walk


def _station_walk(args, r):
    base = place_label(r, _lang(args))
    d = _dist(r)
    base = re.sub(r"\s*\d+\s*m\b", "", base).strip()
    return f"{base} {_walk_text(args, d)}" if d else base


_ICONS = {
    "star": '<path d="M12 2.8l2.8 5.7 6.2.9-4.5 4.4 1 6.2L12 17l-5.5 3 1-6.2L3 9.4l6.2-.9L12 2.8z"/>',
    "walk": '<circle cx="13" cy="4.2" r="1.8"/><path d="M12.5 7.5l-2 5.5 4 3 1.2 4.8M10.5 13l-3.5 3-1 4.8M9 9.5l4-1 3 2.8"/>',
    "chevron": '<path d="M6 9l6 6 6-6"/>',
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
    "card": '<rect x="2.5" y="5.5" width="19" height="13" rx="2"/><path d="M2.5 10h19"/>',
    "yen": '<path d="M7 4l5 7 5-7M12 11v9M8 14h8M8 17.5h8"/>',
    "bill": '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3zM9 8h6M9 12h6"/>',
    "shield": '<path d="M12 3l7.5 3v6c0 4.5-3.2 7.8-7.5 9-4.3-1.2-7.5-4.5-7.5-9V6L12 3z"/>',
    "pin": '<path d="M12 21s-6.5-5.8-6.5-10.5a6.5 6.5 0 1 1 13 0C18.5 15.2 12 21 12 21z"/><circle cx="12" cy="10.5" r="2.2"/>',
    "phone": '<path d="M21 16.5v3a2 2 0 0 1-2.2 2A19 19 0 0 1 3 5.2 2 2 0 0 1 5 3h3l2 5-2.2 1.4a14 14 0 0 0 6.8 6.8L16 14l5 2.5z"/>',
    "users": '<circle cx="9" cy="8" r="3.2"/><path d="M3 19.5c0-3 2.7-5 6-5s6 2 6 5M16 11a2.6 2.6 0 1 0 0-5.2M17.5 14.8c2.1.6 3.5 2.3 3.5 4.7"/>',
    "user": '<circle cx="12" cy="8" r="3.8"/><path d="M5 20c0-3.5 3.1-5.8 7-5.8s7 2.3 7 5.8"/>',
    "check": '<circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.3 2.3 4.8-5.1"/>',
    "alert": '<path d="M12 3.5L2.8 19.5h18.4L12 3.5zM12 10v4.5M12 17h.01"/>',
    "gift": '<rect x="3" y="9" width="18" height="12" rx="1.5"/><path d="M12 9v12M3 13h18"/>',
    "out": '<path d="M14 4h6v6M20 4l-9.5 9.5"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
    "glass": '<path d="M8 3h8l-1 8a3 3 0 0 1-6 0L8 3zM12 14v7M9 21h6"/>',
    "utensils": '<path d="M4 3v7a3 3 0 0 0 6 0V3M7 3v18M17 3v18M17 3c2.5 0 3.5 2.5 3.5 6.5S19.5 14 17 14"/>',
    "heart": '<path d="M20.4 5.2a5.2 5.2 0 0 0-7.4 0L12 6.2l-1-1a5.2 5.2 0 1 0-7.4 7.4L12 21l8.4-8.4a5.2 5.2 0 0 0 0-7.4z"/>',
    "train": '<rect x="5" y="3" width="14" height="14" rx="3"/><path d="M5 11h14M9 14.5h.01M15 14.5h.01M8 17l-2 4M16 17l2 4"/>',
    "share": '<path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8M16 6l-4-4-4 4M12 2v13"/>',
    "moon": '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/>',
    "copy": '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
}


def icon(name, size=12, *, filled=False):
    """One line icon of the set all cards share. Its size is also inline, because the widget can override classes."""
    paint = 'fill="currentColor"' if filled else ('fill="none" stroke="currentColor" stroke-width="1.85" '
                                                  'stroke-linecap="round" stroke-linejoin="round"')
    return (f'<svg class="i" width="{size}" height="{size}" style="width:{size}px;height:{size}px;flex:0 0 auto" '
            f'viewBox="0 0 24 24" {paint} aria-hidden="true">{_ICONS[name]}</svg>')


CHEVRON = ('<svg class="chev" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
           'stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
           f'{_ICONS["chevron"]}</svg>')


def share_button(args, title, text, url=""):
    """A share button that opens plain links. The widget iframe blocks the
    native share sheet and clipboard on desktop, so links are what work."""
    label = _esc(_t(args, "share"))
    full = f"{text}\n{url}" if url else text
    q = urllib.parse.quote(full, safe="")
    links = [
        ("LINE", f"https://social-plugins.line.me/lineit/share?text={q}"),
        ("WhatsApp", f"https://wa.me/?text={q}"),
        ("Email", f"mailto:?subject={urllib.parse.quote(str(title), safe='')}&body={q}"),
    ]
    items = "".join(
        f'<a class="share-item" href="{_esc(href)}" target="_blank" rel="noopener">{name}</a>'
        for name, href in links)
    items += (f'<button type="button" class="share-item share-copy" data-copy="{_esc(text)}" '
              f'data-url="{_esc(url)}">{_esc(_t(args, "share_copy"))}</button>')
    return (f'<span class="share-wrap"><button type="button" class="share-btn" aria-haspopup="true" '
            f'aria-expanded="false" aria-label="{label}" title="{label}">{icon("share", 16)}</button>'
            f'<span class="share-menu" hidden>{items}</span></span>')


def copy_button(args, text, what):
    """Copy one value. The value is on the card too, so it can be selected where the widget blocks copying."""
    label = _esc(_t(args, "copy", what=what.rstrip("：:")))
    return (f'<button type="button" class="copy-btn" data-copy="{_esc(text)}" aria-label="{label}" title="{label}">'
            f'<span>{icon("copy")}</span></button>')


def _beside(value, button):
    return f'<span style="display:flex;align-items:flex-start;gap:8px"><span style="min-width:0">{value}</span>{button}</span>'


def address_html(args, address, maps_url, *, copy=True, display=None):
    """Keep the provider spelling selectable even in script-free cards."""
    if not address or not address.strip():
        return ""
    link = f'<a href="{_esc(maps_url)}" target="_blank" rel="noopener">{_esc(address)}</a>'
    line = _beside(link, copy_button(args, address, _t(args, "address"))) if copy else link
    gloss = address_gloss(address, display) or address_gloss(address, lookup(address, _lang(args), "venue_address"))
    if gloss:
        line += f'<span data-source-label style="display:block;color:var(--c-muted)">{_esc(gloss)}</span>'
    return line


def _mark(state):
    """The sign of a day: a moon when the shop is closed, else a dot for its seats. Both take the same height."""
    if state == "rest":
        return f'<span style="display:inline-flex;height:6px;align-items:center;color:var(--c-muted)">{icon("moon", 12, filled=True)}</span>'
    return f'<i class="dot {state or "none"}"></i>'


def offer_badge(percent):
    return f'<span class="offer">-{percent}%</span>' if percent else ""


def time_slot(button, percent):
    """A start time, with its discount below the button so that every button keeps one size."""
    return f'<span class="avslot">{button}{offer_badge(percent)}</span>' if percent else button


def shown_offers(times, percents):
    """The best discount among the times on the card, and the discounts to print by them: none when all are equal."""
    found = [percents.get(time) or 0 for time in times]
    return max(found, default=0), percents if len(set(found)) > 1 else {}


def day_strip(args, states, chosen, *, pressable=False, offers=None, seller=None, known=None, last=None):
    """One week of days, each with a dot for its seats, and the legend of the dots shown.

    `states` maps each day in order to a state of `domain.seat_days`, or None where nothing was read.
    `known` has every day that a calendar told, for the weeks and months that the reader turns to.
    `offers` maps a day to its best discount in percent on the platform `seller`. Only a day with seats shows it.
    `last` is the last day on sale. Later days, and those without online booking, cannot be chosen, and the legend names it.
    Without scripts the week stays as it is. With them it turns by week and month, and a pressed day sends `calday`."""
    known = {**(known or {}), **states}
    if last:  # a day with seats says more than the page's own limit
        last = max([last, chosen, *(day for day, state in known.items() if state in ("open", "few"))])
    offers = {day: percent for day, percent in (offers or {}).items() if percent and known.get(day) in ("open", "few")}
    words = {state: _esc(_t(args, _SEAT_WORDS.get(state, "avail_tbc"))) for state in (*_SEAT_WORDS, None)}
    cells = ""
    for day, state in states.items():
        kind = f"{'' if state in ('open', 'few') else ' none'}{' sel' if day == chosen else ''}"
        inner = (f'<span class="dw">{_weekday(args, day)}</span><span class="dn">{int(day[8:10])}</span>'
                 + _mark(state) + f'<span class="sr-only">{words[state]}</span>' + offer_badge(offers.get(day)))
        locked = " disabled" if state in _LOCKED or last and day > last else ""
        cells += (f'<button type="button" class="cal-day{kind}" data-day="{day}"{locked} aria-pressed="{str(day == chosen).lower()}">{inner}</button>'
                  if pressable else f'<div class="cal-day{kind}">{inner}</div>')
    offer_key = f'<span><b class="offer">%</b>{_esc(_t(args, "offer_note", name=seller))}</span>' if offers else ""
    legend = "".join(f'<span>{_mark(state)}{words[state]}</span>' for state in words if state in states.values())
    last_key = f'<span>{_esc(last_day_label(args, last))}</span>' if last else ""
    months = "–".join(dict.fromkeys(f"{day[:4]}/{int(day[5:7])}" for day in (min(states), max(states))))
    data = {
        "lang": _lang(args), "first": min(states), "sel": chosen, "press": pressable, "offers": offers, "offerKey": offer_key,
        "last": last or "", "lastKey": last_key, "locked": _LOCKED,
        "states": {day: state for day, state in known.items() if state and day >= min(states)},
        "marks": {state or "": _mark(state) for state in words}, "words": {state or "": word for state, word in words.items()},
        "days": [_weekday(args, f"2027-02-{day:02}") for day in range(7, 14)],  # from Sunday
        "text": {key: _t(args, f"cal_{key}") for key in ("week", "month", "prev", "next")},
    }
    script = CALENDAR_SCRIPT.replace("$data", json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"))
    return (f'<div class="cal"><div class="sec-title"><span>{months}</span></div>'
            f'<div class="cal-strip" style="display:grid;grid-template-columns:repeat({len(states)},minmax(0,1fr))">{cells}</div>'
            f'<div class="cal-legend">{legend}{offer_key if offers.keys() & states.keys() else ""}{last_key}</div>{script}</div>')


def last_day_label(args, day):
    return _t(args, "limit_last", date=f"{int(day[5:7])}/{int(day[8:10])}")


_LOCKED = ("closed", "rest")  # a full day can still be waited for
_SEAT_WORDS = {"open": "seats_open", "few": "seats_few", "full": "seats_full", "empty": "seats_none", "closed": "seats_closed", "rest": "seats_rest"}


_DAY_WORDS = {"open": "ask_times", "few": "ask_times", "full": "seats_full", "empty": "seats_none", "closed": "seats_closed", "rest": "seats_rest"}


def day_hint(args, state, day="{day}"):
    """What a card says of a day whose times it does not have: an icon and a few words. Without `day` a script fills it in."""
    asks = state in ("open", "few")
    shown = f"{int(day[5:7])}/{int(day[8:10])}" if day != "{day}" else day
    return f'{icon("clock" if asks else "info", 13)}<span>{_esc(_t(args, _DAY_WORDS.get(state, "avail_tbc"), **({"day": shown} if asks else {})))}</span>'


def day_hints(args):
    """`day_hint` of every state, for a script."""
    return {state: day_hint(args, state) for state in (*_DAY_WORDS, "")}

# Turns the static week into a calendar. `calday` tells the card which day was pressed, `calgo` shows a day,
# and `calstates` brings the states of the days for another party size.
CALENDAR_SCRIPT = (
    '<script>(function(){var D=$data,root=document.currentScript.parentElement,grid=root.querySelector(".cal-strip"),'
    'legend=root.querySelector(".cal-legend"),old=root.querySelector(".sec-title"),mode="week",panel="",sel=D.sel,start=D.first,ym=D.first.slice(0,7);'
    'function el(tag,cls,html,press){var e=document.createElement(tag);if(tag==="button")e.type="button";e.className=cls;'
    'if(html)e.innerHTML=html;if(press)e.onclick=press;return e;}'
    'function utc(d){return new Date(d+"T12:00:00Z");}'
    'function add(d,n){var x=utc(d);x.setUTCDate(x.getUTCDate()+n);return x.toISOString().slice(0,10);}'
    'function moved(m,n){var x=utc(m+"-01");x.setUTCMonth(x.getUTCMonth()+n);return x.toISOString().slice(0,7);}'
    'function label(d,o){o.timeZone="UTC";return new Intl.DateTimeFormat(D.lang,o).format(utc(d));}'
    'function week(d){return d<=D.first?D.first:add(D.first,Math.floor((utc(d)-utc(D.first))/6048e5)*7);}'
    'function opening(m){return m===sel.slice(0,7)?week(sel):m+"-01"<D.first?D.first:m+"-01";}'
    'var end=moved(ym,12);if(D.last&&D.last.slice(0,7)<end)end=D.last.slice(0,7);var bar=el("div","cal-bar"),foot=el("div","cal-foot"),modes=el("div","view-toggle"),seen;'
    'var prev=el("button","cal-arrow","\u2039",function(){turn(-1);}),next=el("button","cal-arrow","\u203a",function(){turn(1);});'
    'var yb=el("button","cal-title-btn","",function(){open("year");}),mb=el("button","cal-title-btn","",function(){open("month");}),mid=el("div","cal-ym");'
    '(D.lang==="en"?[mb,yb]:[yb,mb]).forEach(function(b){mid.appendChild(b);});[prev,mid,next].forEach(function(b){bar.appendChild(b);});'
    'prev.setAttribute("aria-label",D.text.prev);next.setAttribute("aria-label",D.text.next);old.replaceWith(bar);'
    '["week","month"].forEach(function(m){var b=el("button","",D.text[m],function(){if(m!==mode){if(m==="week")start=opening(ym);mode=m;}panel="";draw();settle();});'
    'b.dataset.mode=m;modes.appendChild(b);});legend.replaceWith(foot);foot.appendChild(legend);foot.appendChild(modes);'
    'function open(p){panel=panel===p?"":p;draw();}'
    'function turn(n){panel="";if(mode==="week"){start=add(start,7*n);if(start<D.first)start=D.first;ym=start.slice(0,7);}else ym=moved(ym,n);draw();settle();}'
    # The times below belong to the chosen day, so a day in view is always the chosen one.
    'function settle(){if(!D.press||grid.querySelector(".sel"))return;var c=grid.querySelector(".cal-day:not(.none):not(.past)")||grid.querySelector(".cal-day:not(.past)");if(c)choose(c.dataset.day);}'
    'function go(m){ym=m<D.first.slice(0,7)?D.first.slice(0,7):m;start=opening(ym);}'
    'function choose(d,keys){sel=d;draw();var c=grid.querySelector(".sel");if(c&&keys)c.focus({preventScroll:true});tell();}'
    'function tell(){root.dispatchEvent(new CustomEvent("calday",{bubbles:true,detail:{day:sel,state:D.states[sel]||""}}));}'
    'function cell(d,inWeek){var s=D.states[d]||"",past=d<D.first||D.last&&d>D.last,on=d===sel,b=el(D.press?"button":"div","cal-day"+(s==="open"||s==="few"?"":" none")+(on?" sel":"")+(past?" past":""),'
    '(inWeek?\'<span class="dw">\'+D.days[utc(d).getUTCDay()]+"</span>":"")+\'<span class="dn">\'+(+d.slice(8))+"</span>");'
    'if(!past){seen[s]=1;b.insertAdjacentHTML("beforeend",D.marks[s]+\'<span class="sr-only">\'+D.words[s]+"</span>");'
    'if(D.offers[d]){seen.offer=1;b.insertAdjacentHTML("beforeend",\'<span class="offer">-\'+D.offers[d]+"%</span>");}}'
    'if(D.press){b.dataset.day=d;b.disabled=past||D.locked.indexOf(s)>=0;b.setAttribute("aria-pressed",on);b.onclick=function(e){choose(d,!e.detail);};}grid.appendChild(b);}'
    'function option(text,on,off,press){var b=el("button","cal-opt"+(on?" on":""),text,press);b.disabled=off;grid.appendChild(b);}'
    'function draw(){seen={};grid.innerHTML="";var i,d,y=ym.slice(0,4),first=D.first.slice(0,7);'
    'grid.classList.toggle("month",mode==="month"&&!panel);grid.style.gridTemplateColumns="repeat("+(panel?4:7)+",minmax(0,1fr))";'
    'yb.textContent=label(ym+"-01",{year:"numeric"});mb.textContent=label(ym+"-01",{month:"long"});'
    'yb.setAttribute("aria-expanded",panel==="year");mb.setAttribute("aria-expanded",panel==="month");'
    'if(panel==="year")[first.slice(0,4),end.slice(0,4)].forEach(function(n){option(label(n+"-01-01",{year:"numeric"}),n===y,false,function(){var m=n+ym.slice(4);go(m>end?end:m);panel="month";draw();});});'
    'else if(panel==="month")for(i=1;i<13;i++)(function(m){option(label(m+"-01",{month:"short"}),m===ym,m<first||m>end,function(){go(m);panel="";draw();settle();});})(y+"-"+("0"+i).slice(-2));'
    'else if(mode==="week")for(i=0;i<7;i++)cell(add(start,i),true);'
    'else{D.days.forEach(function(n){grid.appendChild(el("span","cal-dow",n));});'
    'for(i=utc(ym+"-01").getUTCDay();i>0;i--)grid.appendChild(el("span",""));for(d=ym+"-01";d.slice(0,7)===ym;d=add(d,1))cell(d);}'
    'legend.innerHTML=Object.keys(D.words).filter(function(s){return seen[s];}).map(function(s){return"<span>"+D.marks[s]+D.words[s]+"</span>";}).join("")+(seen.offer?D.offerKey:"")+D.lastKey;'
    'foot.hidden=!!panel;prev.disabled=mode==="week"?start<=D.first:ym<=first;next.disabled=mode==="week"?add(start,7)>(D.last||end+"-31"):ym>=end;'
    'modes.querySelectorAll("button").forEach(function(b){var on=b.dataset.mode===mode;b.classList.toggle("on",on);b.setAttribute("aria-pressed",on);});}'
    'root.addEventListener("calstates",function(e){D.states=e.detail;draw();});'
    'root.addEventListener("calgo",function(e){sel=e.detail;start=week(sel);ym=start.slice(0,7);draw();tell();});start=week(sel);ym=start.slice(0,7);draw();})();</script>'
)


# The last element of a card. A tick appears only when the text really was copied.
COPY_SCRIPT = (
    '<script>(function(){var c=document.currentScript.parentElement;'
    'c.querySelectorAll(".share-wrap").forEach(function(w){var b=w.querySelector(".share-btn"),m=w.querySelector(".share-menu");'
    'b.addEventListener("click",function(e){e.stopPropagation();var open=m.hidden;'
    'c.querySelectorAll(".share-menu").forEach(function(x){x.hidden=true;});m.hidden=!open;'
    'b.setAttribute("aria-expanded",String(open));});'
    'm.addEventListener("click",function(e){e.stopPropagation();});});'
    'document.addEventListener("click",function(){c.querySelectorAll(".share-menu").forEach(function(x){x.hidden=true;});});'
    'function old(t){var a=document.createElement("textarea"),ok=false;a.value=t;a.style.cssText="position:fixed;opacity:0";'
    'document.body.appendChild(a);a.select();try{ok=document.execCommand("copy");}catch(e){}a.remove();return ok;}'
    'c.querySelectorAll("[data-copy]").forEach(function(b){b.addEventListener("click",function(){'
    'var t=b.dataset.copy,u=b.dataset.url,all=u?t+"\\n"+u:t,label=b.textContent;'
    'function done(){b.classList.add("copied");if(b.classList.contains("share-copy")){b.textContent="\\u2713";}'
    'setTimeout(function(){b.classList.remove("copied");b.textContent=label;},1600);}'
    'function fail(){if(b.classList.contains("share-copy")){b.textContent=all;}}'
    'var p=navigator.clipboard&&navigator.clipboard.writeText?navigator.clipboard.writeText(all):Promise.reject();'
    'p.then(done,function(){if(old(all)){done();}else{fail();}});});});})();</script>'
)

SPARKLES = (
    '<svg width="13" height="13" style="width:13px;height:13px;flex:0 0 auto;opacity:.9" '
    'viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">'
    '<path d="M9.5 3.5l1.6 4.7 4.9 1.6-4.9 1.6-1.6 4.7-1.6-4.7-4.9-1.6 4.9-1.6zm'
    '9 9.5l.8 2.4 2.4.8-2.4.8-.8 2.4-.8-2.4-2.4-.8 2.4-.8z"/></svg>'
)


def face_svg(kind):
    """Shared uniform 14px grey stroke smiley/frown icon for pros/cons pill rows."""
    mouth = "M8 14.5c1 1.2 2.4 1.8 4 1.8s3-.6 4-1.8" if kind == "smile" else "M8 16.5c1-1.2 2.4-1.8 4-1.8s3 .6 4 1.8"
    return (
        '<svg width="14" height="14" style="flex:0 0 auto;color:var(--c-muted)" '
        'viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" '
        f'stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/>'
        f'<path d="M8.5 10h.01M15.5 10h.01{mouth}"/></svg>'
    )


def face_row(face, tags):
    """A row of tags after its face. Tags that wrap line up with the first one, and the face stays at mid height."""
    if not tags:
        return ""
    return (f'<div class="face-row" style="display:flex;flex-wrap:nowrap;align-items:center;gap:6px">{face_svg(face) if face else ""}'
            f'<div style="display:flex;flex-wrap:wrap;align-items:center;gap:5px;flex:1 1 auto;min-width:0">{tags}</div></div>')


def info_note(text, label="", sign="info", mark=""):
    """One reminder in words: icon, bold label, plain text. A pill says one short state, see "Pill or note" in DESIGN.md.

    `text` is HTML when a label comes with it, else plain text."""
    words = f"<b>{_esc(label)}</b> · {text}" if label else _esc(text)
    return f'<div class="sell-note"{mark}>{icon(sign)}<span>{words}</span></div>' if text else ""


def time_period_key(hhmm):
    """Classify a HH:MM clock time into a neutral time-of-day bucket key."""
    m = re.match(r"^\s*(\d{1,2}):(\d{2})", str(hhmm or ""))
    if not m:
        return None
    mins = int(m.group(1)) * 60 + int(m.group(2))
    if mins < 5 * 60:
        return "dawn"
    if mins < 11 * 60:
        return "morning"
    if mins < 14 * 60:
        return "midday"
    if mins < 17 * 60:
        return "afternoon"
    if mins < 21 * 60:
        return "evening"
    return "latenight"


_FIRE_SVG = ('<svg width="14" height="14" style="width:14px;height:14px;flex:0 0 auto;display:block" viewBox="0 0 24 24" aria-hidden="true"><path d="M13.5.67s.74 2.65.74 4.8c0 2.06-1.35 3.73-3.41 3.73-2.07 0-3.63-1.67-3.63-3.73l.03-.36C5.21 7.51 4 10.62 4 14c0 4.42 3.58 8 8 8s8-3.58 8-8C20 8.61 17.41 3.8 13.5.67zM11.71 19c-1.78 0-3.22-1.4-3.22-3.14 0-1.62 1.05-2.76 2.81-3.12 1.77-.36 3.6-1.21 4.62-2.58.39 1.29.59 2.65.59 4.04 0 2.65-2.15 4.8-4.8 4.8z"/></svg>')
_MEDAL_SVG = ('<svg width="18" height="18" style="width:18px;height:18px;flex:0 0 auto;display:block" viewBox="0 0 24 24" aria-hidden="true">'
              '<path fill="#c2410c" d="M8.2 2h3.1L12 7.4 10.4 9zM15.8 2h-3.1L12 7.4 13.6 9z"/>'
              '<circle cx="12" cy="15" r="6.4" fill="#f5b301" stroke="#b45309" stroke-width="1.4"/>'
              '<path fill="#fff7e0" d="m12 11.2 1.16 2.35 2.6.38-1.88 1.83.44 2.59L12 17.13l-2.32 1.22.44-2.59-1.88-1.83 2.6-.38z"/></svg>')


def _reviews_plus(n):
    """Compact review count: round down to hundreds with + (800->800+, 547->500+,
    284->200+); under 100 shows the exact number."""
    return f"{n//100*100}+" if n and n >= 100 else str(n or "")


def _station_walk_html(args, r, *, locality=None, access=None):
    from tabetai.localization.access import render_station

    lang = _lang(args)
    parsed = r.get("access_info") or parse_access(access or r.get("access") or "") or {}
    # Match the named station before using a duration. The first route may
    # be to another station, even when it is a shorter walk.
    for segment in parsed.get("segments") or ():
        mins = segment.get("walk_minutes")
        if not isinstance(mins, int) or mins <= 0:
            continue
        for station in segment.get("stations") or ():
            if not station or (locality and render_station(locality, lang) != render_station(station, lang)):
                continue
            label = render_station(station, lang)
            far = " far" if mins > 20 else ""
            return (f'{_esc(label)} <span class="walkic{far}" style="display:inline-flex;align-items:center;gap:3px;white-space:nowrap">'
                    f'{icon("walk")}{_esc(_t(args, "walk_short", n=mins))}</span>')
    base = place_label(r, _lang(args)) if locality is None else (
        lookup(locality, _lang(args), "venue_area") or place_label({**r, "area_genre": locality}, _lang(args)))
    d = _dist(r)
    if not d: return _esc(base)
    mins = max(1, round(d/80))
    if mins > 30:  # nobody walks this far: give the distance for a taxi or a bus
        return f'{_esc(base)} <span class="walkic far" style="white-space:nowrap">{d/1000:.1f} km</span>'
    far = " far" if mins > 20 else ""  # walks over 20 minutes are shown in red
    return (f'{_esc(base)} <span class="walkic{far}" style="display:inline-flex;align-items:center;gap:3px;white-space:nowrap" title="{_esc(_walk_text(args, d))}">{icon("walk")}'
            f'{_esc(_t(args, "walk_short", n=mins))}</span>')


def _access_walk(args, access):
    if not access: return access
    if parse_access(access):  # structured: route/station/exit/minutes via template
        return render_access(access, _lang(args))
    access = _normalize_place(access, _lang(args))
    access = re.sub(r"\s*(?:距离|距離)[^。]*?\d+\s*(?:米|m|メートル)", "", access)
    access = re.sub(r"(\d+)\s*(?:米|メートル|m\b)", lambda m: _walk_text(args, int(m.group(1))), access)
    return access.strip()


def _service_charge_note(args, svc):
    """The same text on its own, where no row label says what it is."""
    text = _service_charge_text(args, svc)
    label = _t(args, "service_charge")
    named = any(it["type"] != "service" for it in svc["items"]) or len(svc["items"]) > 1
    return text if named else f"{label} {text}"


def _service_charge_text(args, svc):
    """Card info-row text: percent/amount note; explicit none shows "none";
    unobtainable shows confirm-at-booking."""
    if svc["has_service_charge"] is None: return _t(args, "avail_tbc")
    if not svc["has_service_charge"]: return _t(args, "svc_none")
    parts = []
    for it in svc["items"]:
        label = _t(args, it["label_key"])
        if it["percent"] is not None:
            v = f"{it['percent']:g}%"
        elif it["amount_jpy"]:
            v = f"¥{it['amount_jpy']:,}" + (_t(args, "per_person") if it["per_person"] else "")
        else:
            v = _t(args, "avail_tbc")
        if it["conditional"]:
            v += _t(args, "svc_conditional")
        parts.append(f"{label} {v}" if it["type"] != "service" or len(svc["items"]) > 1 else v)
    return "；".join(parts)


# One money style on every card, whatever the platform wrote: the sign
# first with no space (¥ ₩ NT$ US$ HK$ S$ ฿), a range with an en dash and
# the sign once (S$50–60), an upper end alone as ≤S$40, a lower end alone
# as S$40+, thousands with commas. Yen and won range edges drop their
# last yen: 8,000 to 9,999 reads ¥8k–10k.
_CURRENCY_SIGNS = {
    "JPY": "¥", "KRW": "₩", "TWD": "NT$", "USD": "US$", "HKD": "HK$",
    "SGD": "S$", "THB": "฿", "EUR": "€", "GBP": "£", "CNY": "CN¥",
    "AUD": "A$", "CAD": "C$", "NZD": "NZ$", "MYR": "RM", "IDR": "Rp",
    "VND": "₫", "PHP": "₱", "INR": "₹", "TRY": "₺",
}
_SIGN_CODES = {
    "NT$": "TWD", "HK$": "HKD", "S$": "SGD", "US$": "USD", "A$": "AUD",
    "AU$": "AUD", "NZ$": "NZD", "C$": "CAD", "CA$": "CAD", "CAN$": "CAD", "¥": "JPY",
    "￥": "JPY", "₩": "KRW", "฿": "THB", "€": "EUR", "£": "GBP",
    "RM": "MYR", "Rp": "IDR", "₫": "VND", "₱": "PHP", "₺": "TRY", "₹": "INR",
    "円": "JPY", "원": "KRW", "บาท": "THB", "baht": "THB",
}
_LOCAL_SIGNS = {"CNY": r"(?:CN|RMB)?[¥￥]|元", "SEK": r"\bkr\b\.?", "DKK": r"\bkr\b\.?", "NOK": r"\bkr\b\.?", "PLN": "zł", "CZK": "Kč",
                "HUF": r"\bFt\b", "CHF": r"\bS?Fr\b\.?", "TRY": r"\bTL\b"}
_NUM = r"\d[\d,]*(?:\.\d+)?"
_MONEY = re.compile(
    rf"(?P<bound>≤|≥|<|>|under|below|up to|over|above|ต่ำกว่า|ไม่เกิน|มากกว่า)?\s*"
    rf"(?P<first>{_NUM})?\s*(?P<sep>[-–—~～〜]|\bto\b)?\s*(?P<second>{_NUM})?\s*"
    rf"(?P<tail>\+|以上|以下|から)?\s*(?P<unit>/\s*(?:person|人)|per person|每人|一人)?",
    re.I)


def market_currency(args):
    """The destination's currency code, for prices a platform wrote with a bare sign."""
    from tabetai.domain.market_directory import MARKET_DIRECTORY
    from tabetai.domain.local_calendar import market_of
    market = market_of(args)
    return MARKET_DIRECTORY.get(market, (None, None))[1]


def _amount(value, code, *, edge=False):
    number = float(value)
    if edge and code in ("JPY", "KRW") and number == int(number):
        whole = int(number) + {99: 1, 1: -1}.get(int(number) % 100, 0)
        if whole >= 1000 and whole % 100 == 0:
            return f"{whole / 1000:g}k"
        return f"{whole:,}"
    return f"{number:,.2f}" if number != int(number) else f"{int(number):,}"


def money_label(text, currency=None):
    """A platform price in the one card style, or None when it is not one price.

    `currency` is the destination's code, used only when the text carries
    a bare "$" or no sign at all; an explicit sign or code always wins."""
    if not isinstance(text, str):
        return None
    value = unicodedata.normalize("NFKC", text).strip()
    for word, sign in (("ต่ำกว่า", "≤"), ("ไม่เกิน", "≤"), ("มากกว่า", "≥"), ("超過", "≥"), ("이상", "+")):
        value = value.replace(unicodedata.normalize("NFKC", word), sign)
    value = re.sub(r"^(.*\d)\s+and (under|over)$", r"\2 \1", value)  # "£30 and under"
    value = re.sub(r"^[$€£¥฿₩]+\s*\((.*\d.*)\)$", r"\1", value)  # "$$$ (Rp 250.000 - 400.000)": the amount says more
    if re.search(r"Rp|IDR|₫|VND", value) or currency in ("IDR", "VND"):
        value = re.sub(r"(?<=\d)\.(?=\d{3}(?!\d))", ",", value)  # a dot marks thousands there
        if re.search(r"\dK$", value):  # Google: "Rp 125–150K"
            value = re.sub(r"\d+", lambda found: f"{int(found[0]) * 1000:,}", value[:-1])
    if not value:
        return None
    if re.fullmatch(r"[$€£¥฿₩]+", value):
        return value  # a price level ($$), not an amount
    local = _LOCAL_SIGNS.get(currency)
    if local:  # "¥" in China and "kr" in Sweden mean the money of that country
        value = re.sub(local, f" {currency} ", value)
    code = None
    for mark in sorted(_SIGN_CODES, key=len, reverse=True):
        if mark in value:
            if code and code != _SIGN_CODES[mark]:
                return None
            code = _SIGN_CODES[mark]
            value = value.replace(mark, " ")
    for found in re.findall(r"(?<![A-Z])[A-Z]{3}(?![A-Z])", value):
        if code and code != found:
            return None
        code = found
        value = value.replace(found, " ")
    if "$" in value:
        code = code or currency or "USD"
        value = value.replace("$", " ")
    found = _MONEY.fullmatch(value.strip())
    if not found or not (found["first"] or found["second"]):
        return None
    code = code or currency
    if not code:
        return None
    sign = _CURRENCY_SIGNS.get(code, code + " ")
    first = float(found["first"].replace(",", "")) if found["first"] else None
    second = float(found["second"].replace(",", "")) if found["second"] else None
    bound, tail = (found["bound"] or "").lower(), found["tail"]
    upper = bound in ("≤", "<", "under", "below", "up to", "ต่ำกว่า", "ไม่เกิน") or tail == "以下"
    lower = bound in ("≥", ">", "over", "above", "มากกว่า") or tail in ("+", "以上", "から")
    unit = " /person" if found["unit"] and "person" in found["unit"] else found["unit"] or ""
    if found["sep"] and not first and second:
        upper, first = True, None  # "- JPY 999", "0円〜1,999円"
    elif found["sep"] and second is None and first:
        lower = True  # "JPY 100,000 -"
    if first == 1 and second and not (upper or lower):
        upper, first = True, None  # Google's lowest band, "€1–10"
    if first and second:
        if second < first or upper or lower:
            return None
        if first == second:
            return f"{sign}{_amount(first, code)}{unit}"
        return f"{sign}{_amount(first, code, edge=True)}–{_amount(second, code, edge=True)}{unit}"
    amount = first or second
    if not amount:
        return None
    if upper and not lower:
        return f"≤{sign}{_amount(amount, code, edge=True)}{unit}"
    if lower and not upper:
        return f"{sign}{_amount(amount, code, edge=True)}+{unit}"
    if upper or lower:
        return None
    return f"{sign}{_amount(amount, code)}{unit}"


def is_price_tier(text):
    """Repeated currency signs describe a platform tier, never a monetary amount."""
    return bool(re.fullmatch(r"[$€£¥₩฿₹]{1,5}(?:\s*[-–]\s*[$€£¥₩฿₹]{1,5})?", str(text).strip()))


def price_label(text, currency=None):
    """One price or range in the card style, or None when the text is something else."""
    return money_label(text, currency)


def foreign_price(text, currency=None):
    """The same normalization, for a stated price that may not parse."""
    return money_label(text, currency) or text


def over_budget_text(args, amount, currency=None):
    """The currency follows the destination, independently of the reader's language."""
    code = currency or market_currency(args) or "JPY"
    number = f"{amount:,.2f}".rstrip("0").rstrip(".")
    return _t(args, "over_budget", n=number).replace("¥", _CURRENCY_SIGNS.get(code, code + " "))


def venue_title(args, name, alias=None):
    """A shop's two names: the reader's language first, the sign's own under it.

    The translated name comes from the host batch translation; without one
    the platform name leads and a differing alias (the other name sellers
    list it under) sits under it. The same name twice shows once."""
    name = str(name or "").strip()
    translated = lookup(name, _lang(args), "venue_name") if name else None
    if translated and translated.strip() and translated.strip() != name:
        return translated.strip(), str(alias or name).strip() if str(alias or "").strip() != translated.strip() else name
    alias = str(alias or "").strip()
    return name, alias if alias and alias != name else None


def _when(args, when, days, clock):
    if when == "before":
        text = _t(args, "cancel_eve") if days == 1 else _t(args, "cancel_before", n=days)
    else:
        text = _t(args, f"cancel_{when}")
    return f"{text} {clock}" if clock else text


def cancel_terms(args, text):
    """The cancellation fees a platform states, one piece of html each. Empty when it states none."""
    steps, whole = cancel_steps(text)
    terms = [f'{_esc(_when(args, when, days, clock))} <b class="fee">{_esc(fee)}</b>' for when, days, clock, fee in steps]
    return terms + [_esc(_t(args, "avail_tbc"))] if steps and not whole else terms
