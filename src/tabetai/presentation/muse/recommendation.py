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
    _lang,
    _pill_text,
    _t,
    _translate_dish,
    _translate_text,
    _weekday,
)
from tabetai.presentation.muse.assets import CARD_CSS, render_template
from tabetai.presentation.muse.common import (
    _FIRE_SVG,
    _MEDAL_SVG,
    _access_walk,
    _esc,
    _markup_summary,
    _reviews_plus,
    _service_charge_note, _service_charge_text,
    _station_walk_html,
    price_label,
    _tel_html,
    _no_booking_text,
)
from tabetai.presentation.muse.ratings import GOOGLE, MAIN, home, missing_text, rating_cell, rating_list, ratings
from tabetai.domain.awards import held, labels
from tabetai.domain.course_rules import shown_courses
from tabetai.domain.values import _dedup_photos, no_rating_yet, restaurant_photos, small_photo
from tabetai.domain.ranking import _meal_service, _query_meal, _usual_price
from tabetai.domain.signals import (
    WARN_PILLS,
    _allergy_list,
    _allergy_warnings,
    _avoid_info,
    plan_fit,
    _avoid_list,
    _child_warning,
    _house_rules,
    _ayce_info,
    _ayce_offer,
    _no_raw,
    _online_booking,
    _payment_info,
    _pref_list,
    _quality_tags,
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

_MEAL_WORDS = {"午餐", "晚餐", "早餐", "ランチ", "ディナー", "lunch", "dinner"}


def _names_food(text):
    """Whether part of a plan name says something about it. A date (11/27) or the meal alone does not."""
    return bool(re.search(r"[^\W\d_]{2}", text)) and text.casefold() not in _MEAL_WORDS


def _strip_no_online(text):
    """Review summaries must not repeat the no-online-booking flag: the card
    shows it exactly once, red bold, in the booking info row."""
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
    """Red bold restriction labels (allowed items stay neutral), or None."""
    if not rules: return None
    parts = []
    for ru in rules:
        label = _esc(_t(args, ru["label_key"]))
        if ru["level"] == "restriction":
            parts.append(f'<span style="color:var(--c-bad);font-weight:700">{label}</span>')
        else:
            parts.append(label)
    return "；".join(parts)


# Name and logo. Ikyu, OMAKASE and OpenTable refuse to serve their logo to another
# site, which leaves an empty button, so they show their name instead.
def _platform_badges(r, provider_names):
    """Other-platform links: the logo alone, or the name when there is no logo to load."""
    out = []
    for x in r.get("also_on") or []:
        platform = facts(x["provider"])
        name = platform.badge or provider_names.get(x["provider"], x["provider"])
        icon = platform.icon
        label = _esc(name) + (_esc(f' ★{x["rating"]}') if x.get("rating") else "")
        if icon:
            size, body = "width:48px", (
                f'<span style="display:block;width:32px;height:32px;border-radius:8px;overflow:hidden;'
                f'background-image:url({icon});background-size:contain;'
                f'background-repeat:no-repeat;background-position:center"></span>')
        else:
            size, body = ("padding:0 12px;border:1px solid var(--c-line);color:var(--c-ink);"
                          "font-size:12px;font-weight:700;white-space:nowrap"), _esc(name)
        out.append(
            f'<a href="{_esc(x["url"])}" target="_blank" rel="noopener" title="{label}" aria-label="{label}" '
            f'style="display:inline-flex;align-items:center;justify-content:center;box-sizing:border-box;'
            f'height:48px;flex:0 0 auto;border-radius:12px;text-decoration:none;{size}">{body}</a>')
    return ('<span style="display:flex;flex-wrap:wrap;gap:6px;max-width:100%">'
            + "".join(out) + "</span>") if out else ""

def _google_counts(args, google, dishes=()):
    """How many Google reviews are good, never a mean: of the newest ones, else of all.

    The topics are Google's own count over all reviews, limited to food and drink."""
    union = google.get("review_union") or {}
    newest = (union.get("aggregates") or {}).get("rating_sample") or {}
    every = google.get("histogram") or {}
    count, total = sum(newest.values()), sum(every.values())
    if (union.get("union") or {}).get("sample") == "newest" and count >= 10:
        said = _t(args, "google_newest", n=count, good=newest.get("5", 0) + newest.get("4", 0))
    elif total >= 10:
        good = every.get("5", 0) + every.get("4", 0)
        share = 100 if good == total else min(99, round(100 * good / total))
        said = _t(args, "google_all", n=f"{total:,}", share=share)
    elif total:
        said = _t(args, "google_few", n=total)
    else:
        return ""
    topics = " · ".join(f'{t["label"]} {t["count"]}' for t in (google.get("topics") or ())[:3])
    if not topics:
        # Vocabulary missed every Google topic: still name dishes the reviews praised.
        names = []
        for item in (*(google.get("dish_mentions") or ()), *dishes):
            raw = str(item.get("name") if isinstance(item, dict) else item or "").strip()
            if not raw or raw == "None":
                continue
            named = food_topics([{"label": raw, "count": 1}], _lang(args))
            names.append(named[0]["label"] if named else _translate_dish(raw, _lang(args)))
        topics = " · ".join(list(dict.fromkeys(names))[:3])
    lines = [said, *([_t(args, "google_topics", topics=topics)] if topics else [])]
    return ('<div style="margin-top:8px;color:var(--c-muted);font-size:12px;line-height:1.5">'
            + "<br>".join(map(_esc, lines)) + "</div>")


def _plan_notes(course, r, args, note_parts, times, _online_booking_val, info):
    # No-online-booking shows exactly once on the card: red bold in the
    # booking info row below. Never in the set note / availability / warning.
    cost = course["price_jpy"] if course else _usual_price(r, _query_meal(args))
    if args.budget and cost and cost > args.budget:
        note_parts.append(_t(args, "over_budget", n=f"{cost-args.budget:,}"))
    time_note = None
    if args.time and args.time not in times:
        if times: note_parts.append(_t(args, "no_time", t=args.time))
        elif _online_booking_val is not False: time_note = _t(args, "time_tbc")  # availability TBC: small, de-emphasized
    # Menu-fallback provenance stays in the summary (plan_source); the set
    # note never shows "menu set, confirm in person/at booking".
    _svc = _meal_service(r, info)
    if _svc in ("only_lunch", "only_dinner"): note_parts.append(_t(args, _svc))
    # This note is about the recommended plan. What another plan offers is in the summary pills.
    _ayce = _ayce_info(course.get("name"), course.get("summary")) if course else _ayce_offer(info, None, r.get("name"))
    if _ayce["food"] and _ayce["drink"]: note_parts.append(_t(args, "ayce_both"))
    elif _ayce["food"]: note_parts.append(_t(args, "ayce_food"))
    elif _ayce["drink"]: note_parts.append(_t(args, "ayce_drink"))
    _child = _child_warning(info, course)
    _rules = _house_rules(info, course)
    _allergies = _allergy_list(args)
    _allergy_warns = _allergy_warnings(info, course, _allergies)
    # A warning about the place reads as one about the plan above it, so say when the plan itself names none.
    _plan_text = " ".join(filter(None, ((course or {}).get(k) for k in ("name", "summary", "summary_original"))))
    _unlisted = lambda label: _t(args, "plan_unlisted", food=label)  # noqa: E731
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
    # Cash warning lives in the red Payment info row + final confirmation,
    # never in the recommended-set note.
    if _view_info(info, course)["has_view"]: note_parts.append(_t(args, "view"))
    if _veg_info(info, course)["has_vegetarian"]: note_parts.append(_t(args, "vegetarian"))
    # dedup recommendation tags against the course name: skip normalized
    # containment either way, try other courses/menu items, omit if none left
    return time_note, (_svc_charge, _pay, _rules, _allergy_warns, _avoid_warns)


def _course_tags(course, info, args):
    def _norm(x): return re.sub(r"[【】\[\]（）()～~・\s]", "", x or "")
    plan_norm = _norm(course["name"]) if course else ""
    tags = []
    for c in (info.get("courses") or []) + (info.get("lunch_menu") or []):
        n = _norm(c["name"])
        if not n or n in plan_norm or plan_norm in n: continue
        # tags are short keywords shown in full, never truncated: cut a 2-10
        # character segment, skip if none (fewer tags beats clipped tags)
        seg = next((x.strip() for x in re.split(r"[【】《》〈〉「」『』（）()・/／|｜:：,，、~～\-—☆★≪≫«»]", c["name"]) if 2 <= len(x.strip()) <= 10 and _names_food(x.strip())), None)
        if not seg or seg in plan_norm or any(seg in t or t in seg for t in tags): continue
        tags.append(translate_dish_cached(seg, _lang(args)))
        if len(tags) >= 2: break
    return tags


def _review_section(info, course, args, r, review_summary, _online_booking_val):
    revs = []
    for x in info.get("reviews_recent") or []:
        t = (x.get("excerpt") or x.get("title") or "").strip()
        if t and t not in revs: revs.append(t)
        if len(revs) >= 3: break
    pills = _review_pills(info, course, _pref_list(args), r.get("name"))
    # Positive pills first, cautions last (already sorted in _review_pills).
    from tabetai.presentation.muse.compare import _PILL_ICONS, _PILL_VARIANTS
    def _feat_pill(t):
        _icon_map = {"view": "view", "fresh": "sparkle", "delicious": "utensils", "quiet": "moon",
                     "lively": "sparkle", "returning": "sparkle", "tourists": "camera", "local": "sparkle"}
        icon = _PILL_ICONS.get(_icon_map.get(t, t), "")
        variant = _PILL_VARIANTS.get(t, "tag")
        return (f'<span style="display:inline-flex;align-items:center;gap:4px;height:20px;padding:0 9px;'
                f'border-radius:999px;font-size:12px;font-weight:700;letter-spacing:.02em;white-space:nowrap;'
                f'background:var(--c-pill-tag-bg);border:.5px solid var(--c-pill-tag-bd);color:var(--c-ink)">'
                f'{icon}<span style="transform:translateY(.5px)">{_esc(_pill_text(args, t))}</span></span>')
    _pros = [t for t in pills if t not in WARN_PILLS]
    _cons = [t for t in pills if t in WARN_PILLS]
    def _row(face, items):
        return (f'<div style="display:flex;flex-wrap:wrap;gap:5px;align-items:center;margin-top:6px">{face}'
                f'{"".join(_feat_pill(t) for t in items)}</div>') if items else ""
    pills_html = _row('<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--c-muted)" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M8 14s1.5 2 4 2 4-2 4-2"/><circle cx="9" cy="10" r=".5" fill="var(--c-muted)"/><circle cx="15" cy="10" r=".5" fill="var(--c-muted)"/></svg>', _pros) + _row('<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--c-muted)" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M8 16s1.5-2 4-2 4 2 4 2"/><circle cx="9" cy="10" r=".5" fill="var(--c-muted)"/><circle cx="15" cy="10" r=".5" fill="var(--c-muted)"/></svg>', _cons)
    revsum_html = ""
    google = info.get("google") or {}
    google_entries = [
        {"rating": x.get("rating"), "text": x["text"]}
        for x in (google.get("items") or ())
        if x.get("text")
    ] or [
        {"rating": x.get("rating"), "text": x["excerpt"]}
        for x in (google.get("highlights") or ())
        if x.get("excerpt")
    ]
    counts_html = _google_counts(args, google, info.get("dish_signals") or info.get("recommended_dishes") or ())
    if revs or pills_html or review_summary or google_entries or counts_html:
        # No placeholder text on a card: without an agent summary the block
        # shows pills/excerpts only; with nothing at all it is omitted.
        body = _strip_no_online(review_summary) if _online_booking_val is False else review_summary
        if body and not getattr(args, "muse_assist", None):
            body = _translate_text(body, _lang(args))
        body = _markup_summary(body) if body else ""
        shown = reviews_to_show([{**x, "own": True} for x in (info.get("reviews_shown") or info.get("reviews_recent") or [])[:3]
                                 if x.get("excerpt") or x.get("title")] + google_entries[:2], _lang(args))
        _items = "".join(
            '<div class="revitem"><div class="revitem-h">'
            + (f'<span class="revitem-r">★ {_esc(x.get("rating"))}</span>' if x.get("rating") else "")
            + (f'<span class="revitem-t">{_esc(translate_title_cached(x.get("title"), _lang(args)))}</span>' if x.get("title") else "")
            + f'</div><div class="revitem-b">{_esc(_translate_text(x.get("excerpt") or "", _lang(args)))}</div></div>'
            for x in shown if x.get("own"))
        _items += "".join(
            '<div class="revitem"><div class="revitem-h"><span class="revitem-r">'
            + (f'★ {_esc(x["rating"])}' if x.get("rating") else "") + '</span><span class="revitem-t">Google Maps</span></div>'
            + f'<div class="revitem-b">{_esc(_translate_text(x["text"], _lang(args)))}</div></div>'
            for x in shown if not x.get("own"))
        revsum_html = (f'<details class="revsum"><summary style="display:block;list-style:none;background:transparent;color:inherit;text-align:left;padding:0"><div class="revsum-t">{_t(args, "revsum")}</div>'
            f'<!--rs-start-->{f"<div class=\"rev\">{body}</div>" if body else ""}<!--rs-end-->{pills_html}{counts_html}</summary>'
            + (f'<div class="revlist">{_items}</div>' if _items else "") + "</details>")
    return revsum_html, google


def _availability_section(_online_booking_val, availability_7d, args, r):
    avail_html = ""
    if _online_booking_val is False:
        avail_html = ""  # no availability block; flag lives in the info row
    elif any(day["times"] for day in availability_7d or ()):  # else a line above says to check when booking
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


def _menu_entries(course, info, args):
    _rec_name = course["name"] if course else None
    _courses = shown_courses(info.get("courses") or [], *(getattr(args, k, None) for k in ("date", "time", "people")), market=destination_for(args))
    menu_items = [(c["name"], c.get("price_jpy"), c.get("photo_url"), c.get("summary"), None) for c in _courses[:10]]
    menu_items += [(m["name"], m.get("price_jpy"), m.get("photo_url"), m.get("desc"), m.get("source")) for m in ((info.get("lunch_menu") or []) + (info.get("menu") or []))[:10]]
    if course and all(n != _rec_name for n, *_ in menu_items):
        _csrc = "official_menu" if any(m.get("name") == _rec_name and m.get("source") == "official_menu" for m in (info.get("menu") or [])) else None
        menu_items.insert(0, (course["name"], course.get("price_jpy"), course.get("photo_url"), course.get("summary"), _csrc))
    menu_items.sort(key=lambda x: x[0] != _rec_name)
    def _mi(n, p, img, summ=None, src=None):
        rec = n == _rec_name
        source = n
        n = translate_dish_cached(n, _lang(args))
        reference = ""
        if getattr(args, "muse_assist", None) and n != source:
            reference = (f'<small data-source-label style="display:block;overflow-wrap:anywhere">'
                         f'{_esc(source)}</small>')
        flags = (f'<span class="mflag" style="flex:0 0 auto;white-space:nowrap">{_t(args, "recommended")}</span>' if rec else "")
        flags += (f'<span class="mflag within" style="flex:0 0 auto;white-space:nowrap">{_t(args, "within")}</span>'
                  if p and p >= 1000 and args.budget and p <= args.budget else "")
        _ma = _ayce_info(n, summ)
        _mal = "ayce_both" if (_ma["food"] and _ma["drink"]) else ("ayce_food" if _ma["food"] else ("ayce_drink" if _ma["drink"] else None))
        flags += (f'<span class="mflag ayce" style="flex:0 0 auto;white-space:nowrap">{_t(args, _mal)}</span>' if _mal else "")
        # layout forced fully inline: when the widget environment overrides CSS,
        # class-only .mi/.mb widths shrink to content, right edges misalign and
        # right-aligned pills scatter. Inline width:100%+flex:1 keeps every row
        # the same width with the same right edge.
        _mi_style = ("display:flex;align-items:flex-start;gap:12px;width:100%;max-width:100%;"
                     "box-sizing:border-box;padding:10px 0;font-size:14px;"
                     + "border-bottom:.5px solid var(--c-line,#e3e3e3)")
        return (f'<div class="mi{" rec" if rec else ""}" style="{_mi_style}">'
                + (f'<div role="img" style="flex:0 0 auto;width:56px;height:56px;border-radius:8px;background-image:url(\'{_esc(img)}\');background-size:cover;background-position:center"></div>' if img else "")
                + f'<div class="mb" style="flex:1 1 auto;min-width:0;width:100%;box-sizing:border-box">'
                + f'<div class="mn" title="{_esc(n)}" style="overflow-wrap:anywhere;line-height:1.45;font-weight:600">{_esc(n)}</div>' + reference
                 + ((f'<div class="mrow" style="display:flex;align-items:flex-end;column-gap:12px;row-gap:6px;width:100%;max-width:100%;box-sizing:border-box;margin-top:8px">'
                    + (f'<div class="mp" style="flex:0 0 auto;white-space:nowrap;font-weight:800;color:var(--c-ink);text-align:left">¥{p:,}</div>' if p else "")
                    + f'<div class="mflags" style="display:flex;flex-wrap:wrap;justify-content:flex-end;align-items:center;gap:6px;flex:1 1 auto;min-width:0;max-width:100%;margin-left:auto;text-align:right">{flags}</div></div>')
                   if (flags or p) else "") + "</div></div>")
    _menu_links = []
    if info.get("menu_url"):
        _menu_links.append((info["menu_url"], _t(args, "menu_link")))
    if info.get("official_menu_url") or info.get("official_url"):
        _menu_links.append((info.get("official_menu_url") or info["official_url"], _t(args, "official_menu")))
    _links_html = ('<div style="display:flex;gap:8px;width:100%;box-sizing:border-box">' + "".join(
        f'<a href="{_esc(u)}" target="_blank" rel="noopener" style="flex:1 1 0;min-width:0;text-align:center;padding:12px 8px;border:1.5px solid var(--c-ink,#111);border-radius:12px;font-size:14px;font-weight:800;color:var(--c-ink,#111);text-decoration:underline;text-underline-offset:3px;background:var(--c-surface,#fff);white-space:nowrap">{_esc(label)} ↗</a>'
        for u, label in _menu_links) + '</div>') if _menu_links else ""
    return menu_items, _menu_content(menu_items, args, _links_html, _mi)


def _recommended_dishes(review_summary, info, r, provider_names, args):
    # Recommended dishes/drinks from review evidence, own section at
    # the top of the menu page.
    from tabetai.domain.dishes import extract_dishes, fruit_signals
    _dish_texts = [review_summary] + [f"{x.get('title') or ''} {x.get('excerpt') or ''}"
                              for x in (info.get("reviews_recent") or [])]
    # Its rules read Japanese. In a translated Google review they take any words for a dish.
    _dishes = [] if home(r, provider_names) != MAIN else (extract_dishes(_dish_texts) + fruit_signals(_dish_texts))[:5]
    _drink_words = ("調酒", "雞尾酒", "カクテル", "酒", "ビール", "ワイン", "ハイボール", "ドリンク")
    def _dish_rows(items):
        return ('<div style="display:flex;flex-wrap:wrap;gap:6px">' + "".join(
            f'<span style="display:inline-flex;align-items:center;gap:6px;padding:6px 10px;'
            f'border-radius:999px;font-size:13px;font-weight:700">'
            f'{_esc(x["name"])}'
            f'<span style="color:var(--c-muted);font-size:12px;font-weight:600">'
            f'{_esc(_t(args, "dish_mentions", n=x.get("mentions", 1)))}</span></span>'
            for x in items) + '</div>')
    _dish_html = ""
    for _title_key, _items in (
            ("recommended_drinks", [x for x in _dishes if any(w in x["name"] for w in _drink_words)]),
            ("recommended_food", [x for x in _dishes if not any(w in x["name"] for w in _drink_words)])):
        if _items:
            _dish_html += (f'<div style="font-size:13px;font-weight:800;color:var(--c-ink)">'
                           f'{_t(args, _title_key)}</div>' + _dish_rows(_items))
    return _dish_html, _dishes


def _menu_content(menu_items, args, _links_html, _mi):
    _official_html = ""
    if menu_items:
        _official_html = (f'<div style="font-size:13px;font-weight:800;color:var(--c-ink);margin-top:6px">'
                          f'{_t(args, "official_menu_title")}</div>'
                          + "".join(_mi(n, p, img, summ, src) for n, p, img, summ, src in menu_items))
    menu_html = _official_html + _links_html
    return menu_html


def _stat_strip(r, info, price, _course_name, meta_bits, args, rated, google, _unrated, provider_names):
    # Same stat strip + honour pills as the compare card.
    _walk_min = ((r.get("access_info") or {}).get("segments") or [{}])[0].get("walk_minutes")
    if not _walk_min:
        _m = re.search(r"(\d+)\s*(?:分鐘|分|minutes|min)", str(info.get("access") or r.get("access") or ""))
        _walk_min = int(_m.group(1)) if _m else None
    from tabetai.domain.values import budget_midpoint
    _range_raw = r.get("budget_range") or r.get("budget_dinner") or r.get("budget_lunch")
    _avg = r.get("avg_price_jpy") or budget_midpoint(_range_raw)
    def _stat(label, val, sub=None):
        return (f'<div style="display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:6px 1px;border-radius:8px;min-width:0;'
                f'"><div style="font-size:12px;color:var(--c-muted)">'
                f'{_esc(label)}</div><div style="font-size:13px;font-weight:800;'
                f'font-variant-numeric:tabular-nums;white-space:nowrap">{_esc(val)}</div>'
                + (f'<div style="font-size:12px;color:var(--c-muted)">{_esc(sub)}</div>' if sub else "")
                + '</div>')
    _range = price_label(_range_raw)
    _price_val = _range or (f"¥{_avg:,}" if _avg else None) or info.get("price_text") or r.get("price_text")
    if price and not _course_name and not _price_val:
        # No course and no range: the lowest known budget goes on the meta line.
        meta_bits.insert(0, _esc(_t(args, "budget_approx", n=f"{price:,}")))
    _price_sub = f"{_t(args, 'avg_short')} ¥{_avg:,}" if (_range and _avg) else None
    _count = rated[0].reviews if rated else r.get("reviews")
    _heat = heat_score(r)
    # A long price such as NT$400–1,000 needs more than an equal share.
    _facts = 3 if _heat else 2
    _cols = (f"repeat({_facts},1fr) 1.5fr" if _price_val and len(_price_val) > 9
             else f"repeat({_facts + bool(_price_val)},1fr)")
    _google_link = ""
    if google.get("rating"):
        _comp = google.get("completeness") or {}
        _read_n = _comp.get("collected") if google.get("deep_read_complete") else None
        _read_note = f' · {_esc(_t(args, "google_reviews_read_note", n=_read_n))}' if _read_n else ""
        _google_link = (f'<a href="{_esc(google["url"])}" style="color:inherit" target="_blank" rel="noopener">'
                        f'{_esc(next(x for x in rated if x.platform == GOOGLE).counted)}</a>{_read_note}')
    _stats_html = (f'<div style="display:grid;grid-template-columns:{_cols};gap:4px;margin-top:8px">'
                   + _stat(rating_cell(args, rated), f'★{rated[0].value:.2f}' if rated else "—")
                   + _stat(_t(args, "stat_reviews"), _reviews_plus(_count) if _count else "—")
                   + (_stat(_t(args, "stat_heat"), _heat) if _heat else "")
                   + (_stat(_t(args, "stat_avg"), _price_val, _price_sub) if _price_val else "") + "</div>"
                   # Without any rating the badge says so.
                   + rating_list(args, rated, _unrated, {GOOGLE: _google_link}, home(r, provider_names)))
    return _stats_html, _walk_min


def _honour_strip(r, info, meta_bits, args, _walk_min):
    from tabetai.presentation.muse.compare import _honour_pill, _honour_rank
    _honours = sorted(held(r, info) or [], key=_honour_rank)
    from tabetai.presentation.muse.compare import _PILL_ICONS, _PILL_VARIANTS
    def _pill(text, variant="tag", icon=None):
        bg, fg, bd = _PILL_VARIANTS.get(variant, _PILL_VARIANTS["tag"])
        return (f'<span style="display:inline-flex;align-items:center;gap:4px;height:20px;'
                f'padding:0 8px;border-radius:999px;background:{bg};color:{fg};'
                f'border:.5px solid {bd};font-size:12px;font-weight:700;'
                f'white-space:nowrap;flex:0 0 auto">{_PILL_ICONS.get(icon, "")}'
                f'<span>{_esc(text)}</span></span>')
    _honour_html = ""
    if _honours:
        _honour_html = ('<div style="display:flex;flex-wrap:wrap;gap:4px;margin-top:8px">'
                        + "".join(_honour_pill(args, h, _pill) for h in _honours) + "</div>")
    if r.get("regional_dish"):
        meta_bits.insert(0, _esc(food_alternative_label(args, r)))
    alias = info.get("venue_alias")
    if _walk_min and not (alias and alias != r["name"]):
        meta_bits.insert(0, _station_walk_html(args, r))
    if alias and alias != r["name"] and getattr(args, "lang", None) != "ja":
        meta_bits.insert(0, f'<span data-source-label>{_esc(alias)}</span>'
                        + (f' · {_station_walk_html(args, r)}' if _walk_min else ""))
    return _honour_html


def _information(info, r, args, _online_booking_val, terms, course):
    _svc_charge, _pay, _rules, _allergy_warns, _avoid_warns = terms
    alias = info.get("venue_alias")
    _addr = info.get("address")
    _addr_html = (f'<a href="https://maps.google.com/?q={urllib.parse.quote_plus((alias or r.get("name") or "") + " " + _addr)}" '
                  f'target="_blank" rel="noopener">{_esc(_addr)}</a>') if _addr else None
    info_rows = [(k, v) for k, v in [(_t(args, "address"), _addr_html),
        (_t(args, "phone"), _tel_html(info.get("telephone"))),
        (_t(args, "access"), _esc(_access_walk(args, info.get("access"))) if info.get("access") else None),
        # Unknown card-binding/cancellation wording must read as "whether
        # a card is required, confirmed at booking" -- never as a settled
        # requirement or deposit, and never red (red is for a known
        # cancellation policy/fee, e.g. on the booking-success card).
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
             for _vw in _avoid_warns if _vw["level"] in ("primary", "present")] if x)) or None)] if v]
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
    info_html = "".join(f'<div class="irow"><span class="ilabel">{k}</span><span class="ival">{v}</span></div>' for k, v in info_rows)
    return info_html, fav_html


def _plan_section(note_parts, time_note, tags, _course_name, args, price):
    # Empty-section rule: a block with no real information is omitted
    # entirely -- no lone title, empty box, or placeholder on the card.
    _notes_html = f'<div class="note">{_esc(" · ".join(note_parts))}</div>' if note_parts else ''
    _time_html = f'<div style="margin-top:4px;font-size:12px;color:var(--c-muted,#777)">{_esc(time_note)}</div>' if time_note else ''
    _tags_html = f'<div class="tags">{"".join(f'<span class="tag">{_esc(t)}</span>' for t in tags)}</div>' if tags else ''
    if _course_name:
        plan_block = (f'<div class="planbox"><div class="planbox-t">{_t(args, "plan")}</div>'
                      f'<div class="plan"><div class="pn">{_esc(translate_dish_cached(_course_name, _lang(args)))}</div>'
                      + (f'<div class="price">¥{price:,}</div>' if price else '')
                      + f'</div>{_notes_html}{_time_html}{_tags_html}</div>')
    elif _notes_html or _time_html or _tags_html:
        # Warnings/tags still show, but without the Recommended title/price.
        plan_block = f'<div>{_notes_html}{_time_html}{_tags_html}</div>'
    else:
        plan_block = ""
    return plan_block


def _menu_section(info, menu_items, _dishes, args, menu_html):
    # Menu block only with real items, or an official-menu link worth
    # opening; a lone Tabelog-menu link to a "No Menu" page is omitted.
    _has_official_link = bool(info.get("official_menu_url") or info.get("official_url"))
    menu_block = (f'<details class="menuwrap"><summary>{_t(args, "menu")}</summary>'
                  f'<div class="menu" style="display:flex;flex-direction:column;gap:8px;width:100%;max-width:100%;box-sizing:border-box;padding-top:12px">{menu_html}</div></details>'
                  if (menu_items or _dishes or _has_official_link) else "")
    return menu_block


def _hero_section(hero, rank, _rating_badge, r, args):
    hero_block = ""
    if hero:
        hero_block = (f'<div class="hero" style="height:168px;background-image:url(\'{_esc(hero)}\');background-size:cover;background-position:center"><a href="{_esc(hero)}" style="display:block;height:168px" aria-label="photo"></a>'
                      f'<span class="hero-tl" style="position:absolute;top:12px;left:12px;display:flex;align-items:center;gap:6px;flex-wrap:nowrap"><span class="badge badge-rank" style="position:static;white-space:nowrap;flex:0 0 auto">#{rank}</span>'
                      + f'</span><span class="hero-tr" style="position:absolute;top:12px;right:12px;display:flex;align-items:center;gap:6px;flex-wrap:nowrap"><span class="badge" style="position:static;white-space:nowrap;flex:0 0 auto">{_rating_badge}</span></span>'
                      + (f'<span class="qbadges"><span class="qbadge excellent">{_t(args, "excellent")}</span></span>' if 'excellent' in _quality_tags(r) else '')
                      + '</div>')
    return hero_block


def _render_card(rank, r, info, course, args, reason, review_summary=None, availability_7d=None, *, provider_names=None):
    provider_names = provider_names or {}
    hero = next(iter(restaurant_photos(info, r.get("photo_url"))), "")
    # Hero/thumbs/menu as CSS background-image, not <img>: the chat widget
    # pre-fetches <img> and downloads fail there leaving blanks (onerror never
    # fires). The final media pass replaces each URL with verified bytes.
    times = r.get("available_times") or []
    price = course["price_jpy"] if course else r.get("budget_lunch_low")
    note_parts = []
    _online_booking_val = _online_booking(info, r)
    time_note, terms = _plan_notes(course, r, args, note_parts, times, _online_booking_val, info)
    tags = _course_tags(course, info, args)
    revsum_html, google = _review_section(info, course, args, r, review_summary, _online_booking_val)
    avail_html = _availability_section(_online_booking_val, availability_7d, args, r)
    # photo strip: prefer 640px images (swipe, tap for original), fill with small ones
    thumbs = _dedup_photos(restaurant_photos(info), exclude=[hero])
    menu_items, menu_html = _menu_entries(course, info, args)
    _dish_html, _dishes = _recommended_dishes(review_summary, info, r, provider_names, args)
    _course_name = (course.get("name") or "").strip() if course else ""
    rated = ratings(r, provider_names, google)
    _unrated = no_rating_yet(r, info)
    _rating_badge = _esc(rated[0]) if rated else _esc(missing_text(args, _unrated, home(r, provider_names)))
    meta_bits = [_rating_badge] if not hero and _rating_badge else []
    _stats_html, _walk_min = _stat_strip(r, info, price, _course_name, meta_bits, args, rated, google, _unrated, provider_names)
    _honour_html = _honour_strip(r, info, meta_bits, args, _walk_min)
    info_html, fav_html = _information(info, r, args, _online_booking_val, terms, course)
    plan_block = _plan_section(note_parts, time_note, tags, _course_name, args, price)
    menu_block = _menu_section(info, menu_items, _dishes, args, menu_html)
    hero_block = _hero_section(hero, rank, _rating_badge, r, args)
    return render_template("recommendation.html",
        card_css=CARD_CSS,
        hero_block=hero_block,
        venue_name=_esc(r['name']),
        favorite_control=fav_html,
        meta_block=(f'<div class="meta">{" · ".join(meta_bits)}</div>' if meta_bits else '') + _stats_html + _honour_html + (f'<div style="margin-top:10px;display:flex;flex-direction:column;gap:6px">{_dish_html}</div>' if _dish_html else ''),
        review_summary=revsum_html,
        plan_block=plan_block,
        photos=f"""<div class="thumbs">{''.join((f'<a href="{_esc(u)}"><div role="img" style="width:118px;height:88px;border-radius:12px;background-image:url(\'{_esc(small_photo(u))}\');background-size:cover;background-position:center"></div></a>' for u in thumbs[:8]))}</div>""" if thumbs else '',
        menu_block=menu_block,
        availability=avail_html,
        information=info_html,
        source_url=_esc(r['url']),
        source_label=_platform_badges({"also_on": [{"provider": r.get("provider") or DEFAULT, "url": r["url"]}] + (r.get("also_on") or [])}, provider_names),
    )
