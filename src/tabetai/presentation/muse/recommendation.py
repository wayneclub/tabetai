"""Tabetai presentation recommendation."""

import json
import re
import urllib.parse

from tabetai.domain.local_calendar import destination_for
from tabetai.domain.food_hours import restaurant_visit
from tabetai.domain.platforms import DEFAULT, MAP_SOURCE, facts
from tabetai.localization.food_topics import food_topics
from tabetai.localization.i18n import (
    reviews_to_show,
    food_alternative_label,
    _food_label,
    _japanese_prose,
    _lang,
    _pill_text,
    _t,
    _translate_dish,
    _translate_text,
    _weekday,
)
from tabetai.presentation.muse.assets import CARD_CSS, platform_logo_html, render_template
from tabetai.presentation.muse.common import (
    _access_walk,
    _esc,
    _markup_summary,
    _reviews_plus,
    _service_charge_note,
    _service_charge_text,
    _station_walk_html,
    price_label,
    _tel_html,
    _no_booking_text,
    face_svg,
)
from tabetai.presentation.muse.ratings import GOOGLE, MAIN, home, missing_text, rating_cell, ratings
from tabetai.domain.awards import held
from tabetai.domain.course_rules import shown_courses
from tabetai.domain.values import no_rating_yet, restaurant_photos, small_photo
from tabetai.domain.ranking import _meal_service, _query_meal, _usual_price
from tabetai.domain.signals import (
    WARN_PILLS,
    _allergy_list,
    _allergy_warnings,
    _avoid_info,
    plan_fit,
    _avoid_list,
    _house_rules,
    _ayce_info,
    _ayce_offer,
    _no_raw,
    _online_booking,
    _payment_info,
    _pref_list,
    heat_score,
    _raw_info,
    _review_pills,
    _service_charge,
    _veg_info,
    _view_info,
)
from tabetai.localization.translate import translate_dish_cached, translate_title_cached


_NO_ONLINE_PHRASES = ("不可網路訂位", "不可網絡訂位", "No online booking",
                      "ネット予約不可", "온라인 예약 불가")


def _strip_no_online(text):
    if not text: return text
    for phrase in _NO_ONLINE_PHRASES:
        text = re.sub(r"!!\s*" + re.escape(phrase) + r"\s*!!", "", text)
        text = re.sub(r"\*\*\s*" + re.escape(phrase) + r"\s*\*\*", "", text)
        text = text.replace(phrase, "")
    text = re.sub(r"[、,，]\s*!!", "!!", text)
    text = re.sub(r"!!\s*[、,，;；]\s*", "!!", text)
    text = re.sub(r"[。．.、,，;；]\s*(?=[。．.、,，;；]|$)", "", text)
    text = re.sub(r"^\s*[。．.、,，;；]\s*", "", text)
    cleaned = text.strip(" 。．.、,，;；")
    return cleaned + ("。" if cleaned and (cleaned.endswith("!!") or not cleaned.endswith(("。", ".", "!", "！", "?", "？"))) else "")


def _house_rules_html(args, rules):
    if not rules: return None
    parts = []
    for ru in rules:
        label = _esc(_t(args, ru["label_key"]))
        if ru["level"] == "restriction":
            parts.append(f'<span style="color:var(--c-bad);font-weight:700">{label}</span>')
        else:
            parts.append(label)
    return "；".join(parts)


def _platform_badges(r, provider_names):
    """Centered bare row of crisp offline official platform logos (no text label)."""
    seen = set()
    out = []
    for x in r.get("also_on") or []:
        p = x.get("provider")
        u = x.get("url")
        if not p or not u or p in seen:
            continue
        seen.add(p)
        platform = facts(p)
        name = platform.badge or provider_names.get(p, p)
        label = _esc(name) + (_esc(f' ★{x["rating"]}') if x.get("rating") else "")
        logo = platform_logo_html(p, name, size=24, radius=6)
        out.append(
            f'<a href="{_esc(u)}" target="_blank" rel="noopener" title="{label}" aria-label="{label}" '
            f'style="display:inline-flex;align-items:center;justify-content:center;width:36px;height:36px;'
            f'border-radius:10px;text-decoration:none;flex:0 0 auto">{logo}</a>'
        )
    return "".join(out)


def _good_share(histogram):
    """The percentage of all Google reviews that give 4 stars or more. None below ten reviews."""
    total = sum(histogram.values())
    if total < 10:
        return None
    good = histogram.get("5", 0) + histogram.get("4", 0)
    return 100 if good == total else min(99, round(100 * good / total))


def _google_good_pill(args, google):
    share = _good_share(google.get("histogram") or {})
    if share is None:
        return ""
    return (
        f'<span style="display:inline-flex;align-items:center;height:19px;padding:0 6px;'
        f'border-radius:999px;font-size:12px;font-weight:700;background:var(--c-accent-bg);'
        f'color:var(--c-accent);border:.5px solid var(--c-accent-bd);white-space:nowrap">'
        f'{_esc(_t(args, "google_good", share=share))}</span>'
    )


def _google_note(args, google, share_shown):
    """How the newest Google reviews lean and what they often mention, never a mean.

    The share of all reviews is said here only when the rating ledger does not show it as a pill."""
    union = google.get("review_union") or {}
    newest = (union.get("aggregates") or {}).get("rating_sample") or {}
    every = google.get("histogram") or {}
    count, total, share = sum(newest.values()), sum(every.values()), _good_share(every)
    lines = []
    if (union.get("union") or {}).get("sample") == "newest" and count >= 10:
        lines.append(_t(args, "google_newest", n=count, good=newest.get("5", 0) + newest.get("4", 0)))
    elif share is not None:
        if not share_shown:
            lines.append(_t(args, "google_all", n=f"{total:,}", share=share))
    elif total:
        lines.append(_t(args, "google_few", n=total))
    else:
        return ""
    # Google's own count over all reviews, limited to food and drink.
    topics = " · ".join(f'{t["label"]} {t["count"]}' for t in (google.get("topics") or ())[:3])
    if not topics:
        # Vocabulary missed every Google topic: still name dishes the reviews praised.
        names = []
        for item in google.get("dish_mentions") or ():
            raw = str(item.get("name") if isinstance(item, dict) else item or "").strip()
            if not raw or raw == "None":
                continue
            named = food_topics([{"label": raw, "count": 1}], _lang(args))
            names.append(named[0]["label"] if named else _translate_dish(raw, _lang(args)))
        topics = " · ".join(list(dict.fromkeys(names))[:3])
    if topics:
        lines.append(_t(args, "google_topics", topics=topics))
    return ('<div style="margin-top:8px;color:var(--c-muted);font-size:12px;line-height:1.5">'
            + "<br>".join(map(_esc, lines)) + "</div>") if lines else ""


def _has_ledger(rated, main):
    """Whether there is more to open than the rating the closed card shows."""
    return bool(rated) and [x.platform for x in rated] != [main]


def _rating_ledger(args, r, rated, google, _unrated, provider_names):
    """Collapsed multi-platform rating ledger with overlapping real logos & flat hairline rows."""
    main = home(r, provider_names)
    if not _has_ledger(rated, main):
        return ""

    stack = []
    for i, x in enumerate(rated[:4]):
        ml = "margin-left:-5px;" if i else ""
        stack.append(f'<span style="display:inline-flex;{ml}border-radius:6px;box-shadow:0 0 0 1.5px var(--c-surface)">'
                     f'{platform_logo_html(x.provider, x.platform, size=18, radius=5)}</span>')

    ledger_rows = []
    if main == MAIN and rated[0].platform != main:
        ledger_rows.append(f'<div style="padding:8px 0;font-size:12px;color:var(--c-muted)">{_esc(missing_text(args, _unrated))}</div>')
    read = (google.get("completeness") or {}).get("collected") if google.get("deep_read_complete") else None
    for i, x in enumerate(rated):
        logo = platform_logo_html(x.provider, x.platform, size=18, radius=5)
        is_g = x.platform == GOOGLE
        good_pill = _google_good_pill(args, google) if is_g else ""
        cnt = f"{x.reviews:,}" if x.reviews else ""
        name_html = _esc(x.platform)
        if is_g and google.get("url"):
            name_html = f'<a href="{_esc(google["url"])}" target="_blank" rel="noopener" style="color:inherit;text-decoration:none">{name_html}</a>'
        b_top = "border-top:1px solid var(--c-line-soft);" if ledger_rows else ""
        ledger_rows.append(
            f'<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;'
            f'padding:8px 0;{b_top}font-size:12.5px;line-height:1.35">'
            f'<span style="display:inline-flex;align-items:center;gap:7px;min-width:0;color:var(--c-ink-2);font-weight:600">'
            f'{logo}<span style="overflow-wrap:anywhere">{name_html}</span>{good_pill}</span>'
            f'<span style="display:inline-flex;align-items:center;gap:8px;white-space:nowrap;font-variant-numeric:tabular-nums">'
            + (f'<span style="color:var(--c-muted);font-size:12px">{_esc(cnt)}</span>' if cnt else "")
            + f'<b style="color:var(--c-ink)">★ {x.value:.2f}</b></span></div>'
        )
        if is_g and read:
            ledger_rows.append(f'<div style="padding:0 0 8px 25px;font-size:12px;color:var(--c-muted)">'
                               f'{_esc(_t(args, "google_reviews_read_note", n=read))}</div>')

    expand_lbl = _esc(_t(args, "expand"))
    collapse_lbl = _esc(_t(args, "collapse"))
    return (
        f'<details class="ratemore" style="margin:6px -16px 0;border-top:1px solid var(--c-line-soft)">'
        f'<summary style="display:flex;align-items:center;justify-content:space-between;gap:8px;'
        f'list-style:none;cursor:pointer;padding:8px 16px;background:transparent;color:var(--c-muted);font-size:12px;font-weight:650">'
        f'<span style="display:inline-flex;align-items:center;gap:7px">'
        f'<span style="display:inline-flex;align-items:center">{"".join(stack)}</span>'
        f'<span>{_esc(_t(args, "platform_ratings", n=len(rated)))}</span></span>'
        f'<span style="display:inline-flex;align-items:center;gap:4px">'
        f'<span class="t-exp">{expand_lbl}</span><span class="t-col">{collapse_lbl}</span>'
        f'<svg class="t-chev" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>'
        f'</span></summary>'
        f'<div style="padding:0 16px 6px">{"".join(ledger_rows)}</div></details>'
    )


def _plan_notes(course, r, args, note_parts, times, _online_booking_val, info):
    cost = course["price_jpy"] if course else _usual_price(r, _query_meal(args))
    if args.budget and cost and cost > args.budget:
        note_parts.append(_t(args, "over_budget", n=f"{cost-args.budget:,}"))
    time_note = None
    if args.time and args.time not in times:
        if times: note_parts.append(_t(args, "no_time", t=args.time))
        elif _online_booking_val is not False: time_note = _t(args, "time_tbc")
    _svc = _meal_service(r, info)
    if _svc in ("only_lunch", "only_dinner"): note_parts.append(_t(args, _svc))
    _ayce = _ayce_info(course.get("name"), course.get("summary")) if course else _ayce_offer(info, None, r.get("name"))
    if _ayce["food"] and _ayce["drink"]: note_parts.append(_t(args, "ayce_both"))
    elif _ayce["food"]: note_parts.append(_t(args, "ayce_food"))
    elif _ayce["drink"]: note_parts.append(_t(args, "ayce_drink"))
    _rules = _house_rules(info, course)
    _allergies = _allergy_list(args)
    _allergy_warns = _allergy_warnings(info, course, _allergies)
    _plan_text = " ".join(filter(None, ((course or {}).get(k) for k in ("name", "summary", "summary_original"))))
    _unlisted = lambda label: _t(args, "plan_unlisted", food=label)
    for _aw in _allergy_warns:
        _label = _food_label(args, _aw["allergen"], _aw["label"])
        note_parts.append(_t(args, "allergy_seafood" if _aw["level"] == "category" else "allergy_warn", food=_label))
        if _plan_text and plan_fit(_plan_text, allergy=[_aw["allergen"]]) is not None:
            note_parts.append(_unlisted(_label))
    if _no_raw(args):
        _ri = _raw_info(r, info, course)
        if _ri["level"] == "primary": note_parts.append(_t(args, "raw_warn"))
        elif _ri["level"] == "present": note_parts.append(_t(args, "raw_present"))
    _avoid_warns = _avoid_info(r, info, course, _avoid_list(args))
    for _vw in _avoid_warns:
        if _vw["level"] == "none": continue
        _label = _food_label(args, _vw["food"], _vw["label"])
        if _vw["level"] == "primary": note_parts.append(_t(args, "avoid_warn", food=_label))
        if _plan_text and plan_fit(_plan_text, avoid=[_vw["food"]]) is not None: note_parts.append(_unlisted(_label))
        elif _vw["level"] == "present": note_parts.append(_t(args, "avoid_present", food=_label))
    _svc_charge = _service_charge(info, course)
    if _svc_charge["has_service_charge"]:
        note_parts.append(_service_charge_note(args, _svc_charge))
    _pay = _payment_info(info, getattr(args, "genre", None), r.get("name"))
    if _view_info(info, course)["has_view"]: note_parts.append(_t(args, "view"))
    if _veg_info(info, course)["has_vegetarian"]: note_parts.append(_t(args, "vegetarian"))
    return time_note, (_svc_charge, _pay, _rules, _allergy_warns, _avoid_warns)


def _review_section(info, course, args, r, review_summary, _online_booking_val, share_shown):
    revs = []
    for x in info.get("reviews_recent") or []:
        t = (x.get("excerpt") or x.get("title") or "").strip()
        if t and t not in revs: revs.append(t)
        if len(revs) >= 3: break
    pills = _review_pills(info, course, _pref_list(args), r.get("name"))
    from tabetai.presentation.muse.compare import _PILL_ICONS
    def _feat_pill(t):
        _icon_map = {"view": "view", "fresh": "sparkle", "delicious": "utensils", "quiet": "moon",
                     "lively": "sparkle", "returning": "sparkle", "tourists": "camera", "local": "sparkle"}
        icon = _PILL_ICONS.get(_icon_map.get(t, t), "")
        return (f'<span style="display:inline-flex;align-items:center;gap:4px;height:20px;padding:0 9px;'
                f'border-radius:999px;font-size:12px;font-weight:700;letter-spacing:.02em;white-space:nowrap;'
                f'background:var(--c-pill-tag-bg);border:.5px solid var(--c-pill-tag-bd);color:var(--c-ink)">'
                f'{icon}<span style="transform:translateY(.5px)">{_esc(_pill_text(args, t))}</span></span>')
    _pros = [t for t in pills if t not in WARN_PILLS]
    _cons = [t for t in pills if t in WARN_PILLS]
    def _row(face, items):
        return (f'<div style="display:flex;flex-wrap:wrap;gap:5px;align-items:center;margin-top:6px">{face}'
                f'{"".join(_feat_pill(t) for t in items)}</div>') if items else ""
    pills_html = (
        _row(face_svg("smile"), _pros)
        + _row(face_svg("frown"), _cons)
    )
    google = info.get("google") or {}
    google_note = _google_note(args, google, share_shown)
    google_entries = [
        {"rating": x.get("rating"), "text": x["text"]}
        for x in (google.get("items") or ())
        if x.get("text")
    ] or [
        {"rating": x.get("rating"), "text": x["excerpt"]}
        for x in (google.get("highlights") or ())
        if x.get("excerpt")
    ]
    revsum_html = ""
    if revs or pills_html or review_summary or google_entries or google_note:
        body = _strip_no_online(review_summary) if _online_booking_val is False else review_summary
        if body and not getattr(args, "muse_assist", None):
            body = _translate_text(body, _lang(args))
        body = _markup_summary(body) if body else ""
        shown = reviews_to_show(
            [{**x, "own": True} for x in (info.get("reviews_shown") or info.get("reviews_recent") or [])[:3]
             if x.get("excerpt") or x.get("title")] + google_entries[:2],
            _lang(args),
        )
        own_logo = platform_logo_html(r.get("provider") or DEFAULT, "", size=16, radius=4)
        g_logo = platform_logo_html(MAP_SOURCE, "Google Maps", size=16, radius=4)
        _items = "".join(
            f'<div class="revitem"><div class="revitem-h">{own_logo}'
            + (f'<span class="revitem-r">★ {_esc(x.get("rating"))}</span>' if x.get("rating") else "")
            + (f'<span class="revitem-t">{_esc(translate_title_cached(x.get("title"), _lang(args)))}</span>' if x.get("title") else "")
            + f'</div><div class="revitem-b">{_esc(_translate_text(x.get("excerpt") or "", _lang(args)))}</div></div>'
            for x in shown if x.get("own")
        )
        _items += "".join(
            f'<div class="revitem"><div class="revitem-h">{g_logo}<span class="revitem-r">'
            + (f'★ {_esc(x["rating"])}' if x.get("rating") else "") + '</span><span class="revitem-t">Google Maps</span></div>'
            + f'<div class="revitem-b">{_esc(_translate_text(x["text"], _lang(args)))}</div></div>'
            for x in shown if not x.get("own")
        )
        raw_toggle = ""
        if shown:
            raw_toggle = (
                f'<span style="display:inline-flex;align-items:center;gap:4px;font-size:12px;'
                f'font-weight:600;color:var(--c-muted)">{_esc(_t(args, "raw_reviews", n=len(shown)))}'
                f'<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg></span>'
            )
        revsum_html = (
            f'<details class="revsum"><summary style="display:block;list-style:none;background:transparent;color:inherit;text-align:left;padding:0">'
            f'<div class="revsum-t"><span>{_esc(_t(args, "revsum"))}</span>{raw_toggle}</div>'
            f'<!--rs-start-->{f"<div class=\"rev\">{body}</div>" if body else ""}<!--rs-end-->{pills_html}{google_note}</summary>'
            + (f'<div class="revlist">{_items}</div>' if _items else "") + "</details>"
        )
    return revsum_html


def _availability_section(_online_booking_val, availability_7d, args, r):
    avail_html = ""
    if _online_booking_val is False:
        return ""
    if any(day["times"] for day in availability_7d or ()):
        def _avrow(a):
            target = " target" if a["date"] == args.date else ""
            none = "" if a["times"] else " none"
            _ts = a["times"]
            chips = (f'<span class="avchips">{"".join(f'<button type="button" class="avchip{" sel" if t == args.time and target else ""}" data-date="{a["date"]}" data-time="{t}">{t}</button>' for t in _ts)}</span>'
                     if _ts else f'<span class="avnone">{_t(args, "avail_tbc")}</span>')
            return (f'<div class="avrow{target}{none}"><span class="avday">{int(a["date"][5:7])}/{int(a["date"][8:10])}'
                    f' <span class="wd">{_weekday(args, a["date"])}</span></span>{chips}</div>')
        _more = availability_7d[3:]
        avail_html = (f'<details class="availwrap"><summary>{_t(args, "avail_title")}</summary>'
                      + '<div class="availbox">'
                      + "".join(_avrow(a) for a in availability_7d[:3])
                      + (f'<details class="avmore"><summary>{_t(args, "more_dates")}</summary>'
                         + "".join(_avrow(a) for a in _more) + "</details>" if _more else "")
                      + '<script>(function(){var box=document.currentScript.parentElement;var name=' + json.dumps(r["name"], ensure_ascii=False).replace("<","\\u003c") + ';'
                      + 'function apply(d,t){box.querySelectorAll(".avchip").forEach(function(c){c.classList.toggle("sel",c.dataset.date===d&&c.dataset.time===t)});}'
                      + 'try{var st=window.hatchWidget.getState({favorites:[],selections:{}});var sel=(st.selections||{})[name];if(sel)apply(sel.date,sel.time);}catch(e){}'
                      + 'box.querySelectorAll(".avchip").forEach(function(c){c.onclick=function(){apply(c.dataset.date,c.dataset.time);'
                      + 'try{var st=window.hatchWidget.getState({favorites:[],selections:{}});st.selections=st.selections||{};st.selections[name]={date:c.dataset.date,time:c.dataset.time};window.hatchWidget.setState(st);}catch(e){}};});})();</script>'
                      + "</div></details>")
    return avail_html


def _item_pills(args, name, price, summ, *, rec=False, meal=None):
    """Unified ordered pill row: 推薦 → 預算內/超預算 → 喝到飽/吃到飽 → 時段/屬性."""
    pills = []
    if rec:
        pills.append(f'<span class="mflag rec">{_esc(_t(args, "recommended"))}</span>')
    if price and price >= 1000 and args.budget:
        if price <= args.budget:
            pills.append(f'<span class="mflag within">{_esc(_t(args, "within"))}</span>')
        else:
            pills.append(f'<span class="mflag warn">{_esc(_t(args, "over_budget_pill"))}</span>')
    _ma = _ayce_info(name, summ)
    if _ma["food"] and _ma["drink"]:
        pills.append(f'<span class="mflag ayce">{_esc(_t(args, "ayce_both"))}</span>')
    elif _ma["food"]:
        pills.append(f'<span class="mflag ayce">{_esc(_t(args, "ayce_food"))}</span>')
    elif _ma["drink"]:
        pills.append(f'<span class="mflag ayce">{_esc(_t(args, "ayce_drink"))}</span>')
    if meal in ("lunch", "dinner"):
        pills.append(f'<span class="mflag">{_esc(_t(args, meal))}</span>')
    return "".join(pills)


def _unified_plan_menu(course, info, args, note_parts, time_note, r, provider_names):
    """Unified featured recommended course + collapsed other menu items (zero duplication)."""
    _rec_name = (course.get("name") or "").strip() if course else ""
    _courses = shown_courses(info.get("courses") or [], *(getattr(args, k, None) for k in ("date", "time", "people")), market=destination_for(args))
    all_items = [
        (c["name"], c.get("price_jpy"), c.get("photo_url"), c.get("summary"), c.get("meal"))
        for c in _courses[:10]
    ]
    all_items += [
        (m["name"], m.get("price_jpy"), m.get("photo_url"), m.get("desc"), m.get("meal"))
        for m in ((info.get("lunch_menu") or []) + (info.get("menu") or []))[:10]
    ]
    if _rec_name and all(n != _rec_name for n, *_ in all_items):
        all_items.insert(0, (_rec_name, course.get("price_jpy"), course.get("photo_url"), course.get("summary"), course.get("meal")))

    # Featured recommended course stays visible at the top; excluded from 其他菜單.
    featured = None
    others = []
    for item in all_items:
        if _rec_name and item[0] == _rec_name and featured is None:
            featured = item
        else:
            others.append(item)
    # Sort photo items first; no gray placeholder or "無圖片" label for text-only items.
    others.sort(key=lambda x: not bool(x[2]))

    def _render_item(n, p, img, summ, meal, *, rec=False):
        source = n
        disp = translate_dish_cached(n, _lang(args))
        ref = (f'<small data-source-label style="display:block;font-size:12px;color:var(--c-muted);'
               f'overflow-wrap:anywhere">{_esc(source)}</small>') if (getattr(args, "muse_assist", None) and disp != source) else ""
        pills_html = _item_pills(args, source, p, summ, rec=rec, meal=meal)
        desc_html = (f'<div style="font-size:12.5px;line-height:1.45;color:var(--c-muted);'
                     f'margin-top:3px;overflow-wrap:anywhere">{_esc(summ)}</div>') if summ else ""
        row_style = (
            "display:flex;align-items:center;gap:12px;width:100%;max-width:100%;"
            "box-sizing:border-box;padding:12px 16px;"
            + ("box-shadow:inset 3px 0 0 var(--c-accent);background:transparent;" if rec else "border-bottom:1px solid var(--c-line-soft);")
        )
        photo_html = (
            f'<div role="img" aria-label="{_esc(disp)}" style="flex:0 0 54px;width:54px;height:54px;border-radius:8px;'
            f'background-image:url(\'{_esc(img)}\');background-size:cover;background-position:center"></div>'
            if img else ""
        )
        # 3 unified rows: title full-width, description, [pills left | price right]
        price_html = (
            f'<b style="flex:0 0 auto;margin-left:auto;font-size:13.5px;font-weight:800;white-space:nowrap;'
            f'color:var(--c-ink);font-variant-numeric:tabular-nums">¥{p:,}</b>'
            if p else ""
        )
        bottom_html = (
            f'<div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;'
            f'gap:6px 8px;margin-top:7px;width:100%">'
            + (f'<div style="display:flex;flex-wrap:wrap;align-items:center;gap:4px;min-width:0">{pills_html}</div>' if pills_html else "")
            + f'{price_html}</div>'
            if (pills_html or price_html) else ""
        )
        return (
            f'<div style="{row_style}">{photo_html}'
            f'<div style="flex:1 1 auto;min-width:0;width:100%;box-sizing:border-box">'
            f'<div style="font-size:14px;font-weight:750;line-height:1.35;color:var(--c-ink);overflow-wrap:anywhere">{_esc(disp)}</div>'
            f'{ref}{desc_html}{bottom_html}</div></div>'
        )

    featured_html = ""
    if featured:
        featured_html = _render_item(*featured, rec=True)
    elif _rec_name:
        price = course.get("price_jpy") if course else None
        featured_html = _render_item(_rec_name, price, course.get("photo_url") if course else None,
                                     course.get("summary") if course else None,
                                     course.get("meal") if course else None, rec=True)

    _notes_html = (f'<div style="padding:0 16px 10px;font-size:12px;color:var(--c-muted);line-height:1.45">'
                   f'{_esc(" · ".join(note_parts))}</div>') if note_parts else ""
    _time_html = (f'<div style="padding:0 16px 10px;font-size:12px;color:var(--c-muted)">'
                  f'{_esc(time_note)}</div>') if time_note else ""

    expand_lbl = _esc(_t(args, "expand"))
    collapse_lbl = _esc(_t(args, "collapse"))
    others_html = ""
    if others:
        others_html = (
            f'<details class="menuwrap" style="margin:0;border-top:1px dashed var(--c-line-soft)">'
            f'<summary style="list-style:none;display:flex;align-items:center;justify-content:space-between;gap:8px;'
            f'min-height:38px;padding:0 16px;background:transparent;color:var(--c-ink-2);font-size:12.5px;font-weight:650;cursor:pointer">'
            f'<span>{_esc(_t(args, "other_menu"))}（{len(others)}）</span>'
            f'<span style="display:inline-flex;align-items:center;gap:4px;color:var(--c-muted);font-size:12px">'
            f'<span class="t-exp">{expand_lbl}</span><span class="t-col">{collapse_lbl}</span>'
            f'<svg class="t-chev" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg>'
            f'</span></summary>'
            f'<div class="menu">{"".join(_render_item(*it, rec=False) for it in others)}</div></details>'
        )

    _menu_links = []
    if info.get("official_menu_url") or info.get("official_url"):
        _menu_links.append((info.get("official_menu_url") or info["official_url"], _t(args, "official_menu"), ""))
    if info.get("menu_url"):
        owner = info.get("menu_provider") or r.get("provider") or DEFAULT
        label = _t(args, "menu_link") if owner == DEFAULT else f'{provider_names.get(owner, owner)} {_t(args, "menu")}'
        _menu_links.append((info["menu_url"], label, platform_logo_html(owner, provider_names.get(owner, ""), size=15, radius=4)))
    links_html = ""
    if _menu_links and (featured or others or info.get("official_menu_url") or info.get("official_url")):
        cells = []
        for i, (u, lbl, logo) in enumerate(_menu_links):
            bl = "border-left:1px solid var(--c-line-soft);" if i else ""
            cells.append(
                f'<a href="{_esc(u)}" target="_blank" rel="noopener" '
                f'style="flex:1 1 0;min-width:0;display:inline-flex;align-items:center;justify-content:center;gap:5px;'
                f'padding:10px 8px;{bl}font-size:12.5px;font-weight:700;color:var(--c-ink-2);text-decoration:none;'
                f'white-space:nowrap">{logo}<span>{_esc(lbl)} ↗</span></a>'
            )
        links_html = (
            f'<div style="display:flex;width:100%;border-top:1px solid var(--c-line-soft);box-sizing:border-box">'
            f'{"".join(cells)}</div>'
        )

    if not (featured_html or _notes_html or _time_html or others_html or links_html):
        return ""
    return (
        f'<div style="margin:12px -16px 0;border-top:1px solid var(--c-line-soft){"" if featured_html else ";padding-top:10px"}">'
        f'{featured_html}{_notes_html}{_time_html}{others_html}{links_html}</div>'
    )


def _must_order_section(review_summary, info, r, provider_names, args):
    """2-column Food | Drink must-order mention bars (above 評價). Uses 2-color sentiment split only when real counts exist."""
    from tabetai.domain.dishes import extract_dishes, fruit_signals
    _dish_texts = [review_summary] + [f"{x.get('title') or ''} {x.get('excerpt') or ''}"
                                      for x in (info.get("reviews_recent") or [])]
    _dishes = [] if home(r, provider_names) != MAIN else (extract_dishes(_dish_texts) + fruit_signals(_dish_texts))[:6]
    if not _dishes:
        return ""
    _drink_words = ("調酒", "雞尾酒", "カクテル", "酒", "ビール", "ワイン", "ハイボール", "ドリンク")
    drinks = [x for x in _dishes if any(w in x["name"] for w in _drink_words)]
    foods = [x for x in _dishes if not any(w in x["name"] for w in _drink_words)]

    def _sentiment_counts(x):
        pos = x.get("positive", x.get("pos"))
        neg = x.get("negative", x.get("neg", x.get("mixed")))
        if isinstance(pos, (int, float)) or isinstance(neg, (int, float)):
            return max(0, int(pos or 0)), max(0, int(neg or 0))
        return None

    has_sentiment = any(_sentiment_counts(x) is not None for x in _dishes)
    max_n = max((
        (sum(_sentiment_counts(x)) if _sentiment_counts(x) is not None else x.get("mentions", 1))
        for x in _dishes
    ), default=1)
    max_n = max(max_n, 1)

    def _col(title, items):
        if not items:
            return ""
        rows = []
        for x in items[:4]:
            sc = _sentiment_counts(x)
            if sc is not None:
                pos, neg = sc
                n = pos + neg
                pct = max(14, min(100, round(100 * n / max_n)))
                pos_w = round(100 * pos / n) if n > 0 else 100
                neg_w = 100 - pos_w
                bar = (
                    f'<div style="display:flex;height:100%;width:{pct}%;border-radius:999px;overflow:hidden;gap:1px">'
                    + (f'<div style="width:{pos_w}%;background:var(--c-pos)"></div>' if pos_w > 0 else "")
                    + (f'<div style="width:{neg_w}%;background:var(--c-neg)"></div>' if neg_w > 0 else "")
                    + '</div>'
                )
                neg_cls = "var(--c-neg)" if neg > 0 else "var(--c-muted)"
                rows.append(
                    f'<details style="margin-top:5px">'
                    f'<summary style="list-style:none;cursor:pointer">'
                    f'<div style="display:flex;align-items:baseline;justify-content:space-between;gap:6px;font-size:12.5px">'
                    f'<span style="color:var(--c-ink);font-weight:600;overflow-wrap:anywhere;min-width:0">{_esc(x["name"])}</span>'
                    f'<span style="color:var(--c-muted);font-size:12px;font-weight:700;white-space:nowrap;font-variant-numeric:tabular-nums">{n}</span></div>'
                    f'<div style="height:4px;border-radius:999px;background:var(--c-soft);overflow:hidden;margin-top:3px">{bar}</div>'
                    f'</summary>'
                    f'<div style="margin-top:3px;font-size:12px;color:var(--c-muted);font-variant-numeric:tabular-nums">'
                    f'{_esc(_t(args, "said_good"))} <b style="color:var(--c-pos)">{pos}</b> · '
                    f'{_esc(_t(args, "said_mixed"))} <b style="color:{neg_cls}">{neg}</b></div>'
                    f'</details>'
                )
            else:
                n = x.get("mentions", 1)
                pct = max(14, min(100, round(100 * n / max_n)))
                bar = f'<div style="height:100%;width:{pct}%;border-radius:999px;background:var(--c-pos)"></div>'
                rows.append(
                    f'<div style="margin-top:5px">'
                    f'<div style="display:flex;align-items:baseline;justify-content:space-between;gap:6px;font-size:12.5px">'
                    f'<span style="color:var(--c-ink);font-weight:600;overflow-wrap:anywhere;min-width:0">{_esc(x["name"])}</span>'
                    f'<span style="color:var(--c-muted);font-size:12px;white-space:nowrap;font-variant-numeric:tabular-nums">{n}</span></div>'
                    f'<div style="height:4px;border-radius:999px;background:var(--c-soft);overflow:hidden;margin-top:3px">{bar}</div></div>'
                )
        return (
            f'<div style="flex:1 1 0;min-width:0">'
            f'<div style="font-size:12px;font-weight:700;color:var(--c-muted)">{_esc(title)}</div>'
            f'{"".join(rows)}</div>'
        )

    cols = [c for c in (_col(_t(args, "food"), foods), _col(_t(args, "drink"), drinks)) if c]
    if not cols:
        return ""
    legend = (
        f'<span style="display:inline-flex;align-items:center;gap:8px;font-size:12px;font-weight:600;color:var(--c-muted)">'
        f'<span style="display:inline-flex;align-items:center;gap:4px"><span style="width:7px;height:7px;border-radius:50%;background:var(--c-pos)"></span>{_esc(_t(args, "said_good"))}</span>'
        f'<span style="display:inline-flex;align-items:center;gap:4px"><span style="width:7px;height:7px;border-radius:50%;background:var(--c-neg)"></span>{_esc(_t(args, "said_mixed"))}</span></span>'
        if has_sentiment else ""
    )
    return (
        f'<div style="margin-top:12px;padding-top:12px;border-top:1px solid var(--c-line-soft)">'
        f'<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px">'
        f'<span style="font-size:12px;font-weight:700;letter-spacing:.02em;color:var(--c-muted)">{_esc(_t(args, "must_order"))}</span>'
        f'{legend}</div>'
        f'<div style="display:flex;gap:14px;align-items:flex-start">{"".join(cols)}</div></div>'
    )


def _stat_strip(r, info, args, rated, google, _unrated, provider_names):
    """Strictly 2-line stat strip: 評分 | 評論 | 熱度 | 均消 (only real avg_price_jpy, never fabricated midpoint)."""
    _avg = r.get("avg_price_jpy")
    _count = rated[0].reviews if rated else r.get("reviews")
    _heat = heat_score(r)

    def _stat(label, val, *, first=False):
        bl = "" if first else "border-left:1px solid var(--c-line-soft);"
        return (
            f'<div style="flex:1 1 0;min-width:0;text-align:center;padding:8px 4px;{bl}">'
            f'<div style="font-size:12px;color:var(--c-muted);line-height:1.25;white-space:nowrap">{_esc(label)}</div>'
            f'<div style="font-size:14px;font-weight:800;color:var(--c-ink);line-height:1.3;margin-top:2px;'
            f'font-variant-numeric:tabular-nums;white-space:nowrap">{_esc(val)}</div></div>'
        )

    items = [
        (rating_cell(args, rated), f'★{rated[0].value:.2f}' if rated else "—"),
        (_t(args, "stat_reviews"), _reviews_plus(_count) if _count else "—"),
    ]
    if _heat:
        items.append((_t(args, "stat_heat"), str(_heat)))
    if _avg:
        items.append((_t(args, "avg_short"), f"¥{_avg:,}"))

    strip = (
        f'<div style="display:flex;align-items:stretch;margin:10px -16px 0;'
        f'border-top:1px solid var(--c-line-soft)">'
        + "".join(_stat(lbl, val, first=(i == 0)) for i, (lbl, val) in enumerate(items))
        + "</div>"
    )
    ledger = _rating_ledger(args, r, rated, google, _unrated, provider_names)
    if not rated:
        strip += (f'<div style="padding:0 0 8px;text-align:center;font-size:12px;color:var(--c-muted)">'
                  f'{_esc(missing_text(args, _unrated, home(r, provider_names)))}</div>')
    return strip + ledger


def _meta_and_honours(r, info, args, _walk_min, course):
    """Meta (station+walk + price range) → Honour pills → optional 1-line expandable intro."""
    from tabetai.presentation.muse.compare import _honour_pill, _honour_rank, _PILL_ICONS, _PILL_VARIANTS
    bits = []
    if r.get("regional_dish"):
        bits.append(_esc(food_alternative_label(args, r)))
    alias = info.get("venue_alias")
    if alias and alias != r["name"] and getattr(args, "lang", None) != "ja":
        bits.append(f'<span data-source-label>{_esc(alias)}</span>')
    if _walk_min:
        bits.append(_station_walk_html(args, r))
    _range_raw = r.get("budget_range") or r.get("budget_dinner") or r.get("budget_lunch")
    _range = price_label(_range_raw) or info.get("price_text") or r.get("price_text")
    if not _range and not course and not r.get("avg_price_jpy") and r.get("budget_lunch_low"):
        _range = _t(args, "budget_approx", n=f"{r['budget_lunch_low']:,}")
    if _range:
        bits.append(_esc(_range))
    meta_html = (f'<div class="meta">{" · ".join(bits)}</div>') if bits else ""

    _honours = sorted(held(r, info) or [], key=_honour_rank)
    def _pill(text, variant="tag", icon=None):
        bg, fg, bd = _PILL_VARIANTS.get(variant, _PILL_VARIANTS["tag"])
        return (f'<span style="display:inline-flex;align-items:center;gap:4px;height:20px;'
                f'padding:0 8px;border-radius:999px;background:{bg};color:{fg};'
                f'border:.5px solid {bd};font-size:12px;font-weight:700;'
                f'white-space:nowrap;flex:0 0 auto">{_PILL_ICONS.get(icon, "")}'
                f'<span>{_esc(text)}</span></span>')
    honour_html = (
        '<div style="display:flex;flex-wrap:wrap;gap:5px;margin-top:7px">'
        + "".join(_honour_pill(args, h, _pill) for h in _honours) + "</div>"
    ) if _honours else ""

    intro = str(info.get("description") or r.get("description") or "").strip()
    # The dictionary cannot translate a Japanese sentence, so only a Japanese card shows one.
    intro = "" if _lang(args) != "ja" and _japanese_prose(intro) else _translate_text(intro, _lang(args))
    intro_html = ""
    if intro:
        intro_html = (
            f'<details class="intro" style="margin-top:8px"><summary style="list-style:none;cursor:pointer;'
            f'border-left:2px solid var(--c-accent);padding-left:8px;font-size:12.5px;'
            f'line-height:1.5;color:var(--c-muted)">{_esc(intro)}</summary></details>'
        )
    return meta_html + honour_html + intro_html


def _information(info, r, args, _online_booking_val, terms, course):
    _svc_charge, _pay, _rules, _allergy_warns, _avoid_warns = terms
    alias = info.get("venue_alias")
    _addr = info.get("address")
    _addr_html = (f'<a href="https://maps.google.com/?q={urllib.parse.quote_plus((alias or r.get("name") or "") + " " + _addr)}" '
                  f'target="_blank" rel="noopener">{_esc(_addr)}</a>') if _addr else None
    info_rows = [(k, v) for k, v in [
        (_t(args, "address"), _addr_html),
        (_t(args, "phone"), _tel_html(info.get("telephone"))),
        (_t(args, "access"), _esc(_access_walk(args, info.get("access"))) if info.get("access") else None),
        (_t(args, "booking"), f'<span style="color:var(--c-bad);font-weight:700">{_esc(_no_booking_text(args, info))}</span>' if _online_booking_val is False else _esc(_t(args, "booking_unknown"))),
        (_t(args, "service_charge"), (f'<span style="color:var(--c-bad);font-weight:700">{_esc(_service_charge_text(args, _svc_charge))}</span>' if _svc_charge["has_service_charge"] else _esc(_t(args, "confirm_in_person")) if _online_booking_val is False and _svc_charge["has_service_charge"] is None else _esc(_service_charge_text(args, _svc_charge)))),
        (_t(args, "payment"), (f'<span style="color:var(--c-bad);font-weight:700">{_esc(_t(args, _pay["cash_warning"]))}</span>' if _pay["cash_warning"] else None)),
        (_t(args, "rules"), _house_rules_html(args, _rules)),
        (_t(args, "warning"), _esc("；".join(x for x in [] +
            [_t(args, "allergy_seafood" if _aw["level"] == "category" else "allergy_warn", food=_food_label(args, _aw["allergen"], _aw["label"]))
             + (f"（{_aw['evidence']}）" if _aw.get("evidence") else "") for _aw in _allergy_warns] +
            ([_t(args, "raw_warn") + (f"（{_raw_info(r, info, course)['evidence']}）" if _raw_info(r, info, course).get("evidence") else "")]
             if _no_raw(args) and _raw_info(r, info, course)["level"] == "primary" else
             [_t(args, "raw_present")] if _no_raw(args) and _raw_info(r, info, course)["level"] == "present" else []) +
            [_t(args, "avoid_warn" if _vw["level"] == "primary" else "avoid_present", food=_food_label(args, _vw["food"], _vw["label"]))
             + (f"（{_vw['evidence']}）" if _vw.get("evidence") else "")
             for _vw in _avoid_warns if _vw["level"] in ("primary", "present")] if x)) or None),
    ] if v]

    fav_html = ('<button type="button" class="favbtn" aria-label="favorite">'
        '<svg width="19" height="19" style="width:19px;height:19px;flex:0 0 auto;display:block" viewBox="0 0 24 24"><path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z"/></svg></button>'
        '<script>(function(){var name=' + json.dumps(r["name"], ensure_ascii=False).replace("<","\\u003c") + ';'
        'var btn=document.currentScript.parentElement.querySelector(".favbtn");'
        'function paint(favs){btn.classList.toggle("on",favs.indexOf(name)>=0);}'
        'function load(){try{var st=window.hatchWidget.getState({favorites:[]});'
        'if(st&&st.then){st.then(function(v){paint((v&&v.favorites)||[]);});}else{paint((st&&st.favorites)||[]);}}catch(e){}}'
        'btn.addEventListener("click",function(ev){ev.preventDefault();ev.stopPropagation();'
        'try{var st=window.hatchWidget.getState({favorites:[]});'
        'var apply=function(v){var favs=((v&&v.favorites)||[]).slice();var i=favs.indexOf(name);'
        'if(i>=0){favs.splice(i,1);}else{favs.push(name);}paint(favs);'
        'v.favorites=favs;window.hatchWidget.setState(v);};'
        'if(st&&st.then){st.then(apply);}else{apply(st);}}catch(e){btn.classList.toggle("on");}});'
        'load();})();</script>')
    day = getattr(args, "date", None)
    if day:
        visit = restaurant_visit(r, info, day, getattr(args, "time", None), destination_for(args))
        if visit and visit.get("source") == MAP_SOURCE:
            def clock(minute):
                return f"{minute // 60:02d}:{minute % 60:02d}"

            text = " / ".join(f"{clock(a)}–{clock(b)}" for a, b in visit.get("intervals", []))
            if not text:
                text = _t(args, "special_day_closed" if visit["status"] == "closed" else "trip_hours_unknown")
            info_rows.insert(0, ("Google Maps", _esc(f"{day} · {text}")))
        elif visit and visit.get("reason") in ("holiday_hours_unconfirmed", "year_end_hours_unconfirmed"):
            info_rows.insert(0, (_esc(day), _esc(_t(args, "trip_hours_unknown"))))
    rows = "".join(f'<div class="irow"><span class="ilabel">{k}</span><span class="ival">{v}</span></div>' for k, v in info_rows)
    info_block = f'<div class="info">{rows}</div>' if rows else ""
    return info_block, fav_html


_DOTS_SCRIPT = (
    '<script>(function(){var h=document.currentScript.parentElement,t=h.querySelector(".hc-track"),'
    'd=h.querySelector(".hc-dots"),n=t.children.length;if(n<2){return;}'
    'for(var i=0;i<n;i++){d.appendChild(document.createElement("span"));}'
    'function p(){var k=Math.round(t.scrollLeft/(t.clientWidth||1));'
    'for(var i=0;i<n;i++){d.children[i].className=i===k?"on":"";}}'
    'd.style.display="flex";p();t.addEventListener("scroll",p,{passive:true});})();</script>'
)


def _hero_section(photos, rank, rated, r, args):
    if not photos:
        return ""
    score = r.get("score")
    if isinstance(score, (int, float)):
        badge = _t(args, "rec_score", n=round(score))
    else:
        badge = str(rated[0]) if rated else ""  # the strip below says when there is none
    overlays = (
        f'<span class="hero-tl" style="position:absolute;top:12px;left:12px;display:flex;align-items:center;gap:6px;flex-wrap:nowrap;z-index:3">'
        f'<span class="badge badge-rank" style="position:static;white-space:nowrap;flex:0 0 auto">#{rank}</span></span>'
        + (f'<span class="hero-tr" style="position:absolute;top:12px;right:12px;display:flex;align-items:center;gap:6px;flex-wrap:nowrap;z-index:3">'
           f'<span class="badge badge-rec" style="position:static;white-space:nowrap;flex:0 0 auto">{_esc(badge)}</span></span>' if badge else "")
    )
    if len(photos) == 1:
        hero = photos[0]
        return (
            f'<div class="hero" style="height:178px;background-image:url(\'{_esc(hero)}\');'
            f'background-size:cover;background-position:center">'
            f'<a href="{_esc(hero)}" target="_blank" rel="noopener" style="display:block;height:178px" aria-label="photo"></a>'
            f'{overlays}</div>'
        )
    # Each slide paints a `div role="img"`, the form the media pass embeds or removes together with its link.
    # The dots count the slides that are left, so they are drawn in the browser.
    slides = "".join(
        f'<a href="{_esc(u)}" target="_blank" rel="noopener" aria-label="photo {i}" '
        f'style="flex:0 0 100%;width:100%;height:178px;scroll-snap-align:start;display:block">'
        f'<div role="img" style="height:178px;background-image:url(\'{_esc(u if i == 1 else small_photo(u))}\');'
        f'background-size:cover;background-position:center"></div></a>'
        for i, u in enumerate(photos, 1)
    )
    return (
        f'<div class="hero" style="position:relative;height:178px;overflow:hidden;background-color:var(--c-soft)">'
        f'<div class="hc-track" style="display:flex;overflow-x:auto;scroll-snap-type:x mandatory;'
        f'scrollbar-width:none;height:178px">{slides}</div>'
        f'{overlays}<div class="hc-dots" aria-hidden="true"></div>{_DOTS_SCRIPT}</div>'
    )


def _render_card(rank, r, info, course, args, reason, review_summary=None, availability_7d=None, *, provider_names=None):
    provider_names = provider_names or {}
    # A card embeds five photos in page order: leave one for the recommended course.
    photos = restaurant_photos(info, r.get("photo_url"))[:4 if course and course.get("photo_url") else 5]
    times = r.get("available_times") or []
    note_parts = []
    google = info.get("google") or {}
    rated = ratings(r, provider_names, google)
    _online_booking_val = _online_booking(info, r)
    time_note, terms = _plan_notes(course, r, args, note_parts, times, _online_booking_val, info)
    revsum_html = _review_section(info, course, args, r, review_summary, _online_booking_val,
                                  _has_ledger(rated, home(r, provider_names)) and any(x.platform == GOOGLE for x in rated))
    avail_html = _availability_section(_online_booking_val, availability_7d, args, r)
    must_order_html = _must_order_section(review_summary, info, r, provider_names, args)
    plan_menu_block = _unified_plan_menu(course, info, args, note_parts, time_note, r, provider_names)
    _unrated = no_rating_yet(r, info)

    _walk_min = ((r.get("access_info") or {}).get("segments") or [{}])[0].get("walk_minutes")
    if not _walk_min:
        _m = re.search(r"(\d+)\s*(?:分鐘|分|minutes|min)", str(info.get("access") or r.get("access") or ""))
        _walk_min = int(_m.group(1)) if _m else None

    meta_block = (
        _meta_and_honours(r, info, args, _walk_min, course)
        + _stat_strip(r, info, args, rated, google, _unrated, provider_names)
    )
    info_block, fav_html = _information(info, r, args, _online_booking_val, terms, course)
    hero_block = _hero_section(photos, rank, rated, r, args)

    return render_template("recommendation.html",
        card_css=CARD_CSS,
        hero_block=hero_block,
        venue_name=_esc(r['name']),
        favorite_control=fav_html,
        meta_block=meta_block,
        must_order_block=must_order_html,
        review_summary=revsum_html,
        plan_menu_block=plan_menu_block,
        availability=avail_html,
        information_block=info_block,
        source_label=_platform_badges(
            {"also_on": [{"provider": r.get("provider") or DEFAULT, "url": r["url"]}] + (r.get("also_on") or [])},
            provider_names,
        ),
    )
