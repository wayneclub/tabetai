"""Tabetai presentation recommendation."""

import argparse
import json
import os
import re
import urllib.parse

from tabetai.localization.i18n import (
    DEFAULT_LANG,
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
    _access_walk,
    _esc,
    _markup_summary,
    _reviews_plus,
    _service_charge_text,
    _station_walk_html,
    _tel_html,
)
from tabetai.presentation.muse.compare import _write_compare
from tabetai.domain.values import _dedup_photos
from tabetai.domain.ranking import _meal_service
from tabetai.domain.signals import (
    WARN_PILLS,
    _allergy_list,
    _allergy_warnings,
    _avoid_info,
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
    _raw_info,
    _review_pills,
    _service_charge,
    _veg_info,
    _view_info,
)
from tabetai.storage.summaries import _load_summaries
from tabetai.localization.translate import (collect_pending, lint_text,
    save_translations, translate_dish_cached, translate_title_cached)



_NO_ONLINE_PHRASES = ("不可網路訂位", "不可網絡訂位", "No online booking",
                      "ネット予約不可", "온라인 예약 불가")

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


def _render_card(rank, r, info, course, args, reason, review_summary=None, availability_7d=None):
    hero = info.get("hero_photo_url") or r.get("photo_url") or ""
    # Hero/thumbs/menu as CSS background-image, not <img>: the chat widget
    # pre-fetches <img> and tblg/wsrv downloads fail there leaving blanks
    # (onerror never fires); background images load directly in the client.
    # Never hide a broken hero -- background keeps the photo visible.
    times = r.get("available_times") or []
    price = course["price_jpy"] if course else r.get("budget_lunch_low")
    note_parts = []
    _online_booking_val = _online_booking(info, r)
    # No-online-booking shows exactly once on the card: red bold in the
    # booking info row below. Never in the set note / availability / warning.
    if args.budget and price and price > args.budget:
        note_parts.append(_t(args, "over_budget", n=f"{price-args.budget:,}"))
    time_note = None
    if args.time and args.time not in times:
        if times: note_parts.append(_t(args, "no_time", t=args.time))
        elif _online_booking_val is not False: time_note = _t(args, "time_tbc")  # availability TBC: small, de-emphasized
    # Menu-fallback provenance stays in the summary (plan_source); the set
    # note never shows "menu set, confirm in person/at booking".
    _svc = _meal_service(r, info)
    if _svc in ("only_lunch", "only_dinner"): note_parts.append(_t(args, _svc))
    _ayce = _ayce_offer(info, course, r.get("name"))
    if _ayce["food"] and _ayce["drink"]: note_parts.append(_t(args, "ayce_both"))
    elif _ayce["food"]: note_parts.append(_t(args, "ayce_food"))
    elif _ayce["drink"]: note_parts.append(_t(args, "ayce_drink"))
    _child = _child_warning(info, course)
    _rules = _house_rules(info, course)
    _allergies = _allergy_list(args)
    _allergy_warns = _allergy_warnings(info, course, _allergies)
    for _aw in _allergy_warns:
        note_parts.append(_t(args, "allergy_seafood" if _aw["level"] == "category" else "allergy_warn", food=_food_label(args, _aw["allergen"], _aw["label"])))
    if _no_raw(args):
        _ri = _raw_info(r, info, course)
        if _ri["level"] == "primary": note_parts.append(_t(args, "raw_warn"))
        elif _ri["level"] == "present": note_parts.append(_t(args, "raw_present"))
    _avoid_warns = _avoid_info(r, info, course, _avoid_list(args))
    for _vw in _avoid_warns:
        if _vw["level"] == "primary": note_parts.append(_t(args, "avoid_warn", food=_food_label(args, _vw["food"], _vw["label"])))
        elif _vw["level"] == "present": note_parts.append(_t(args, "avoid_present", food=_food_label(args, _vw["food"], _vw["label"])))
    _svc_charge = _service_charge(info, course)
    if _svc_charge["has_service_charge"]:
        note_parts.append(_t(args, "service_charge") + " " + _service_charge_text(args, _svc_charge))
    _pay = _payment_info(info, getattr(args, "genre", None), r.get("name"))
    # Cash warning lives in the red Payment info row + final confirmation,
    # never in the recommended-set note.
    if _view_info(info, course)["has_view"]: note_parts.append(_t(args, "view"))
    if _veg_info(info, course)["has_vegetarian"]: note_parts.append(_t(args, "vegetarian"))
    # dedup recommendation tags against the course name: skip normalized
    # containment either way, try other courses/menu items, omit if none left
    def _norm(x): return re.sub(r"[【】\[\]（）()～~・\s]", "", x or "")
    plan_norm = _norm(course["name"]) if course else ""
    tags = []
    for c in (info.get("courses") or []) + (info.get("lunch_menu") or []):
        n = _norm(c["name"])
        if not n or n in plan_norm or plan_norm in n: continue
        # tags are short keywords shown in full, never truncated: cut a 2-10
        # character segment, skip if none (fewer tags beats clipped tags)
        seg = next((x.strip() for x in re.split(r"[【】《》〈〉「」『』（）()・/／|｜:：,，、~～\-—☆★≪≫«»]", c["name"]) if 2 <= len(x.strip()) <= 10), None)
        if not seg or seg in plan_norm or any(seg in t or t in seg for t in tags): continue
        tags.append(translate_dish_cached(seg, _lang(args)))
        if len(tags) >= 2: break
    revs = []
    for x in info.get("reviews_recent") or []:
        t = (x.get("excerpt") or x.get("title") or "").strip()
        if t and t not in revs: revs.append(t)
        if len(revs) >= 3: break
    pills = _review_pills(info, course, _pref_list(args), r.get("name"))
    # Positive pills first, cautions last (already sorted in _review_pills).
    pills_html = (f'<div class="pills">{"".join(f'<span class="pill{" warn" if t in WARN_PILLS else ""}">{_esc(_pill_text(args, t))}</span>' for t in pills)}</div>' if pills else "")
    revsum_html = ""
    if revs or pills_html or review_summary:
        # No placeholder text on a card: without an agent summary the block
        # shows pills/excerpts only; with nothing at all it is omitted.
        body = _markup_summary(_translate_text(_strip_no_online(review_summary) if _online_booking_val is False else review_summary, _lang(args))) if review_summary else ""
        _items = "".join(
            '<div class="revitem"><div class="revitem-h">'
            + (f'<span class="revitem-r">★ {_esc(x.get("rating"))}</span>' if x.get("rating") else "")
            + (f'<span class="revitem-t">{_esc(translate_title_cached(x.get("title"), _lang(args)))}</span>' if x.get("title") else "")
            + f'</div><div class="revitem-b">{_esc(_translate_text(x.get("excerpt") or "", _lang(args)))}</div></div>'
            for x in (info.get("reviews_recent") or [])[:3] if (x.get("excerpt") or x.get("title")))
        revsum_html = (f'<details class="revsum"><summary style="display:block;list-style:none;background:transparent;color:inherit;text-align:left;padding:0"><div class="revsum-t">{_t(args, "revsum")}</div>'
            f'<!--rs-start-->{f"<div class=\"rev\">{body}</div>" if body else ""}<!--rs-end-->{pills_html}</summary>'
            + (f'<div class="revlist">{_items}</div>' if _items else "") + "</details>")
    avail_html = ""
    if _online_booking_val is False:
        avail_html = ""  # no availability block; flag lives in the info row
    elif availability_7d:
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
    # photo strip: prefer 640px images (swipe, tap for original), fill with small ones
    thumbs = _dedup_photos((info.get("hero_photo_urls") or [])[1:] + (info.get("food_photo_urls") or []) + (info.get("interior_photo_urls") or []) + (info.get("exterior_photo_urls") or []), exclude=[hero])
    _rec_name = course["name"] if course else None
    menu_items = [(c["name"], c.get("price_jpy"), c.get("photo_url"), c.get("summary"), None) for c in (info.get("courses") or [])[:10]]
    menu_items += [(m["name"], m.get("price_jpy"), m.get("photo_url"), m.get("desc"), m.get("source")) for m in ((info.get("lunch_menu") or []) + (info.get("menu") or []))[:10]]
    if course and all(n != _rec_name for n, *_ in menu_items):
        _csrc = "official_menu" if any(m.get("name") == _rec_name and m.get("source") == "official_menu" for m in (info.get("menu") or [])) else None
        menu_items.insert(0, (course["name"], course.get("price_jpy"), course.get("photo_url"), course.get("summary"), _csrc))
    menu_items.sort(key=lambda x: x[0] != _rec_name)
    def _mi(n, p, img, summ=None, src=None):
        rec = n == _rec_name
        n = translate_dish_cached(n, _lang(args))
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
                     "box-sizing:border-box;padding:12px;border-radius:12px;font-size:14px;"
                     + ("border:1.5px solid var(--c-ink,#111);background:var(--c-accent-bg,#eef2ef)" if rec
                        else "border:1px solid var(--c-line,#e3e3e3);background:var(--c-surface,#fff)"))
        return (f'<div class="mi{" rec" if rec else ""}" style="{_mi_style}">'
                + (f'<div role="img" style="flex:0 0 auto;width:56px;height:56px;border-radius:8px;background-image:url(\'{_esc(img)}\');background-size:cover;background-position:center"></div>' if img else "")
                + f'<div class="mb" style="flex:1 1 auto;min-width:0;width:100%;box-sizing:border-box">'
                + f'<div class="mn" title="{_esc(n)}" style="overflow-wrap:anywhere;line-height:1.45;font-weight:600">{_esc(n)}</div>'
                 + ((f'<div class="mrow" style="display:flex;align-items:flex-end;column-gap:12px;row-gap:6px;width:100%;max-width:100%;box-sizing:border-box;margin-top:8px">'
                    + (f'<div class="mp" style="flex:0 0 auto;white-space:nowrap;font-weight:800;color:var(--c-accent,#235c43);text-align:left">¥{p:,}</div>' if p else "")
                    + f'<div class="mflags" style="display:flex;flex-wrap:wrap;justify-content:flex-end;align-items:center;gap:6px;flex:1 1 auto;min-width:0;max-width:100%;margin-left:auto;text-align:right">{flags}</div></div>')
                   if (flags or p) else "") + "</div></div>")
    _menu_links = []
    if info.get("menu_url"):
        _menu_links.append((info["menu_url"], _t(args, "menu_link")))
    if info.get("official_menu_url") or info.get("official_url"):
        _menu_links.append((info.get("official_menu_url") or info["official_url"], _t(args, "official_menu")))
    _links_html = ('<div style="display:flex;gap:8px;width:100%;box-sizing:border-box">' + "".join(
        f'<a href="{_esc(u)}" target="_blank" rel="noopener" style="flex:1 1 0;min-width:0;text-align:center;padding:12px 8px;border:1.5px solid var(--c-ink,#111);border-radius:12px;font-size:14px;font-weight:800;color:var(--c-ink,#111);text-decoration:underline;text-underline-offset:3px;background:var(--c-surface,#fff);white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{_esc(label)} ↗</a>'
        for u, label in _menu_links) + '</div>') if _menu_links else ""
    menu_html = "".join(_mi(n, p, img, summ, src) for n, p, img, summ, src in menu_items) + _links_html
    _course_name = (course.get("name") or "").strip() if course else ""
    meta_bits = [b for b in [_station_walk_html(args, r),
                             _esc(_t(args, "reviews", n=_reviews_plus(r['reviews']))) if r.get("reviews") else None,
                             # No course/menu item fetched (Tabelog "No Menu"):
                             # the budget figure moves to the meta line as an
                             # approximate budget instead of sitting alone in
                             # an otherwise empty Recommended box.
                             _esc(_t(args, "budget_approx", n=f"{price:,}")) if (not _course_name and price) else None,
                             _esc(f"★ {r['rating']}") if (not hero and r.get("rating")) else None] if b]
    _addr = info.get("address")
    _addr_html = (f'<a href="https://maps.google.com/?q={urllib.parse.quote_plus((r.get("name") or "") + " " + _addr)}" '
                  f'target="_blank" rel="noopener">{_esc(_addr)}</a>') if _addr else None
    info_rows = [(k, v) for k, v in [(_t(args, "address"), _addr_html),
        (_t(args, "phone"), _tel_html(info.get("telephone"))),
        (_t(args, "access"), _esc(_access_walk(args, info.get("access"))) if info.get("access") else None),
        # Unknown card-binding/cancellation wording must read as "whether
        # a card is required, confirmed at booking" -- never as a settled
        # requirement or deposit, and never red (red is for a known
        # cancellation policy/fee, e.g. on the booking-success card).
        (_t(args, "booking"), f'<span style="color:var(--c-bad);font-weight:700">{_esc(_t(args, "no_online_booking"))}</span>' if _online_booking_val is False else _esc(_t(args, "booking_unknown"))),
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
    info_html = "".join(f'<div class="irow"><span class="ilabel">{k}</span><span class="ival">{v}</span></div>' for k, v in info_rows)
    # Empty-section rule: a block with no real information is omitted
    # entirely -- no lone title, empty box, or placeholder on the card.
    _notes_html = f'<div class="note">{_esc(" · ".join(note_parts))}</div>' if note_parts else ''
    _time_html = f'<div style="margin-top:4px;font-size:11px;color:var(--c-muted,#777)">{_esc(time_note)}</div>' if time_note else ''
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
    # Menu block only with real items, or an official-menu link worth
    # opening; a lone Tabelog-menu link to a "No Menu" page is omitted.
    _has_official_link = bool(info.get("official_menu_url") or info.get("official_url"))
    menu_block = (f'<details class="menuwrap"><summary>{_t(args, "menu")}</summary>'
                  f'<div class="menu" style="display:flex;flex-direction:column;gap:8px;width:100%;max-width:100%;box-sizing:border-box;padding-top:12px">{menu_html}</div></details>'
                  if (menu_items or _has_official_link) else "")
    hero_block = ""
    if hero:
        hero_block = (f'<div class="hero" style="height:168px;background-image:url(\'{_esc(hero)}\');background-size:cover;background-position:center"><a href="{_esc(hero)}" style="display:block;height:168px" aria-label="photo"></a>'
                      f'<span class="hero-tl" style="position:absolute;top:12px;left:12px;display:flex;align-items:center;gap:6px;flex-wrap:nowrap"><span class="badge badge-rank" style="position:static;white-space:nowrap;flex:0 0 auto">#{rank}</span>'
                      + (f'<span class="badge-fire" style="display:inline-flex;flex:0 0 auto;align-items:center;justify-content:center;width:34px;height:34px" title="{_t(args, 'strong')}" aria-label="{_t(args, 'strong')}">{_FIRE_SVG}</span>' if 'strong' in _quality_tags(r) else '')
                      + f'</span><span class="hero-tr" style="position:absolute;top:12px;right:12px;display:flex;align-items:center;gap:6px;flex-wrap:nowrap"><span class="badge" style="position:static;white-space:nowrap;flex:0 0 auto">★ {r.get('rating') or "-"}</span></span>'
                      + (f'<span class="qbadges"><span class="qbadge excellent">{_t(args, "excellent")}</span></span>' if 'excellent' in _quality_tags(r) else '')
                      + '</div>')
    return render_template("recommendation.html",
        card_css=CARD_CSS,
        hero_block=hero_block,
        venue_name=_esc(r['name']),
        favorite_control=fav_html,
        meta_block=f'<div class="meta">{" · ".join(meta_bits)}</div>' if meta_bits else '',
        review_summary=revsum_html,
        plan_block=plan_block,
        photos=f"""<div class="thumbs">{''.join((f'<a href="{_esc(u)}"><div role="img" style="width:118px;height:88px;border-radius:12px;background-image:url(\'{_esc(u)}\');background-size:cover;background-position:center"></div></a>' for u in thumbs[:8]))}</div>""" if thumbs else '',
        menu_block=menu_block,
        availability=avail_html,
        information=info_html,
        source_url=_esc(r['url']),
        source_label=_t(args, 'orig_page'),
    )


def render_summaries(args):
    """Inject the agent-written 1-2 sentence review summaries into generated cards
    (replacing the pending placeholder; original excerpts stay in details)."""
    with open(args.summary, encoding="utf-8") as f: summary = json.load(f)
    summaries = _load_summaries(args.summaries)
    done, missing = [], []
    for r in (summary.get("restaurants") or []) + (summary.get("more_restaurants") or []):
        text = summaries.get(str(r["rank"])) or summaries.get(r["name"])
        if text and r.get("online_booking") is False: text = _strip_no_online(text)
        if text: text = _translate_text(text, getattr(args, "lang", None) or (summary.get("query") or {}).get("lang") or DEFAULT_LANG)
        if not text:
            missing.append(r["rank"]); continue
        with open(r["card_html"], encoding="utf-8") as f: card_html = f.read()
        _rep = f'<!--rs-start--><div class="rev">{_markup_summary(text)}</div><!--rs-end-->'
        new = re.sub(r"<!--rs-start-->.*?<!--rs-end-->", lambda m: _rep,
                     card_html, flags=re.S)
        if new == card_html:
            missing.append(r["rank"]); continue
        with open(r["card_html"], "w", encoding="utf-8") as f: f.write(new)
        r["review_summary"] = text
        done.append(r["rank"])
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    out = {"injected_ranks": done, "missing_ranks": missing}
    # Compare card is deferred by default: only refresh it when one was
    # already generated (summary compare_html set / file present), never
    # create it as a side effect of injecting summaries.
    _cmp_path = summary.get("compare_html") or os.path.join(
        os.path.dirname(os.path.abspath(args.summary)), "compare-card.html")
    if summary.get("compare_html") or os.path.exists(_cmp_path):
        try:
            out["compare_html"], out["pick"] = _write_compare(
                summary, os.path.dirname(os.path.abspath(args.summary)),
                argparse.Namespace(lang=getattr(args, "lang", None) or (summary.get("query") or {}).get("lang") or DEFAULT_LANG))
        except Exception:
            pass
    return out



def render_translations(args):
    """Inject the agent's ONE batch translation into generated cards and
    the local overlay cache. This step is mandatory before full cards are
    presented: correctness comes from the agent translating, not from
    Tabelog's machine translation and not from the cache (cache = tokens).
    Translations file: {source: translation} or {id: translation} using
    ids from strings-to-translate.json beside the summary."""
    with open(args.summary, encoding="utf-8") as f:
        summary = json.load(f)
    lang = getattr(args, "lang", None) or (summary.get("query") or {}).get("lang") or DEFAULT_LANG
    with open(args.translations, encoding="utf-8") as f:
        raw = json.load(f)
    if isinstance(raw, dict) and "translations" in raw:
        raw = raw["translations"]
    pending_path = os.path.join(os.path.dirname(os.path.abspath(args.summary)),
                                "strings-to-translate.json")
    by_id, fallbacks = {}, {}
    try:
        with open(pending_path, encoding="utf-8") as f:
            for entry in json.load(f).get("strings") or []:
                by_id[entry["id"]] = entry["source"]
                fallbacks[entry["source"]] = entry.get("fallback")
    except Exception:
        pass
    mapping = {}
    for k, v in (raw or {}).items():
        mapping[by_id.get(k, k)] = v
    written = save_translations(mapping, lang)
    replaced, lint = 0, []
    for r in (summary.get("restaurants") or []) + (summary.get("more_restaurants") or []):
        if r.get("plan") in mapping:
            r["plan_display"] = mapping[r["plan"]]
        path = r.get("card_html")
        if not path or not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            html = f.read()
        new = html
        for source, translation in mapping.items():
            fallback = fallbacks.get(source) or source
            if fallback and translation != fallback:
                new = new.replace(_esc(fallback), _esc(translation))
        if new != html:
            replaced += 1
            with open(path, "w", encoding="utf-8") as f:
                f.write(new)
    for source, translation in mapping.items():
        lint += lint_text(translation, lang, "translation")
    remaining = [s for s in fallbacks if s not in mapping] if fallbacks else None
    summary.setdefault("translation", {}).update({
        "pending": len(remaining), "translated": len(mapping),
        "lint_warnings": lint})
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    return {"lang": lang, "translated": len(mapping),
            "cache_written_local_overlay": written, "cards_updated": replaced,
            "remaining_pending": remaining, "lint_warnings": lint}
