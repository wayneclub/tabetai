"""Tabetai presentation recommendation."""

from datetime import date, timedelta
import json
import re
import urllib.parse

from tabetai.domain.spend import listing_spend, states_spend
from tabetai.presentation.muse.common import day_hint, day_hints, is_price_tier, over_budget_text
from tabetai.domain.local_calendar import destination_for, market_of
from tabetai.domain.food_hours import restaurant_visit, with_seat
from tabetai.domain.platforms import DEFAULT, MAP_SOURCE, facts
from tabetai.localization.food_topics import food_topics
from tabetai.domain.labels import in_language
from tabetai.domain.cuisines import cuisine_id
from tabetai.domain.market_food import matches_label
from tabetai.localization.kinds import kinds_text, known_kinds
from tabetai.domain.dishes import extract_dishes, fruit_signals, merge_dishes
from tabetai.localization.card_text import card_scope, ref as text_ref
from tabetai.localization.translate import to_simplified, to_traditional
from tabetai.storage.dish_mentions import card_dishes, dish_line
from tabetai.domain.seat_days import week_from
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
    weekday_name,
)
from tabetai.presentation.muse.assets import CARD_CSS, dietary_card_css, platform_logo_html, render_template
from tabetai.presentation.muse.common import (
    CHEVRON,
    COPY_SCRIPT,
    address_html,
    SPARKLES,
    day_strip,
    _access_walk,
    _esc,
    _markup_summary,
    _reviews_plus,
    _service_charge_note,
    _service_charge_text,
    _station_walk,
    _station_walk_html,
    foreign_price,
    market_currency,
    money_label,
    price_label,
    venue_title,
    _tel_html,
    _no_booking_text,
    face_row,
    icon,
    shown_offers,
    time_slot,
    share_button,
    cancel_terms,
)
from tabetai.presentation.muse.compare import _compare_pill, _honour_pill, _honour_rank, _tag_icon, review_topic_rows
from tabetai.presentation.muse.ratings import GOOGLE, MAIN, home, missing_text, rating_cell, ratings
from tabetai.presentation.muse.review_evidence import provisional_context_row, review_rows
from tabetai.presentation.muse.dietary_confirmation import confirmation_alert
from tabetai.domain.awards import held
from tabetai.domain.course_rules import shown_courses
from tabetai.domain.values import (
    card_menu_items, full_menu_items, menu_description, venue_branch,
    by_guest, menu_price_range, no_rating_yet, card_photos, photo_link, venue_address, venue_labels, stated_price,
)
from tabetai.domain.shop_closing import closes_without_dates, shop_closing_dates
from tabetai.domain.week_hours import runs, week_hours
from tabetai.domain.ranking import _meal_service, _query_meal, _usual_price, visit_budget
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
from tabetai.localization.translate import lookup, translate_description_cached, translate_dish_cached, translate_title_cached


_KANA = re.compile(r"[ぁ-ゖァ-ヺ]")
_CJK = re.compile(r"[ぁ-ゖァ-ヺ一-鿿]")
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
    stop = "。" if _CJK.search(cleaned) else "."
    return cleaned + (stop if cleaned and (cleaned.endswith("!!") or not cleaned.endswith(("。", ".", "!", "！", "?", "？"))) else "")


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
    return "" if share is None else f'<span class="mp-ctx">{_esc(_t(args, "google_good", share=share))}</span>'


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
    if not topics and not (union.get("aggregates") or {}).get("guest_dishes"):  # else the dish bars below say it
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
    return f'<div class="rev-note">{"<br>".join(map(_esc, lines))}</div>' if lines else ""


def _has_ledger(rated, main):
    """Whether there is more to open than the rating the closed card shows."""
    return bool(rated) and [x.platform for x in rated] != [main]


def _rating_ledger(args, r, rated, google, _unrated, provider_names):
    """The closed line under the figures. It opens every platform's rating with its logo and exact count."""
    main = home(r, provider_names)
    if not _has_ledger(rated, main):
        return ""
    stack = "".join(f'<span>{platform_logo_html(x.provider, x.platform, size=20, radius=6)}</span>' for x in rated[:4])
    rows = []
    if main == MAIN and rated[0].platform != main and market_of(args) in (None, "JP"):
        rows.append(f'<div class="mp-note">{_esc(missing_text(args, _unrated))}</div>')
    read = (google.get("completeness") or {}).get("collected") if google.get("deep_read_complete") else None
    urls = {item.get("provider"): item.get("url") for item in r.get("also_on") or []}
    urls[r.get("provider") or DEFAULT] = r.get("url")
    for x in rated:
        is_g = x.platform == GOOGLE
        link = google.get("url") if is_g else urls.get(x.provider)
        tag, href = ("a", f' href="{_esc(link)}" target="_blank" rel="noopener"') if link else ("div", "")
        rows.append(
            f'<{tag} class="mp-item"{href}><span class="mp-l">{platform_logo_html(x.provider, x.platform, size=18, radius=5)}'
            f'<span>{_esc(x.platform)}</span>{_google_good_pill(args, google) if is_g else ""}</span>'
            f'<span class="mp-r"><b>{x.text}</b>'
            + (f'<span>{_esc(_t(args, "reviews_n", n=f"{x.reviews:,}"))}</span>' if x.reviews else "")
            + f'</span></{tag}>'
        )
        if is_g and read:
            rows.append(f'<div class="mp-note" style="padding-top:0">{_esc(_t(args, "google_reviews_read_note", n=read))}</div>')
    return (
        f'<details class="ratemore"><summary><span><span class="logo-stack">{stack}</span>'
        f'{_esc(_t(args, "platform_ratings", n=len(rated)))}</span><span><span class="t-exp">{_esc(_t(args, "expand"))}</span>'
        f'<span class="t-col">{_esc(_t(args, "collapse"))}</span>{CHEVRON}</span></summary>'
        f'<div class="mp-panel">{"".join(rows)}</div></details>'
    )


def _plan_notes(course, r, args, note_parts, times, _online_booking_val, info, days=()):
    cost = course.get("price_jpy") if course else _usual_price(r, _query_meal(args))
    if args.budget and (not course or course.get("source") == "menu_fallback"):
        spend = listing_spend(r, _query_meal(args), getattr(args, "market", None))
        if spend is not None:
            cost = spend.budget_price(args.budget)
    if args.budget and cost and cost > args.budget:
        note_parts.append(over_budget_text(args, cost - args.budget, r.get("budget_evidence", {}).get("currency")))
    time_note = None
    if args.time and args.time not in times:
        if times: note_parts.append(_t(args, "no_time", t=args.time))
        elif _online_booking_val is not False:
            why = next((day.get("reason") or "" for day in days or () if day["date"] == args.date), "")
            time_note = _t(args, "trip_seat_party" if why.startswith("party_") else
                           "no_online_booking" if why == "no_online_booking" else "time_tbc")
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
    _pay = _payment_info(info, getattr(args, "genre", None), r.get("name"), market_of(args))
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
    def _row(face, items, variant):
        shown = "".join(_compare_pill(_pill_text(args, t), variant, _tag_icon(t)) for t in items)
        return face_row(face, shown)
    pills_html = (_row("smile", [t for t in pills if t not in WARN_PILLS], "tag")
                  + _row("frown", [t for t in pills if t in WARN_PILLS], "caution"))
    pills_html += review_topic_rows(args, info.get("review_topics"))
    google = info.get("google") or {}
    pills_html += review_rows(args, r, info, _compare_pill)
    pills_html += provisional_context_row(args, info, _compare_pill)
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
        own = [{**x, "own": True} for x in (info.get("reviews_shown") or info.get("reviews_recent") or [])[:3]
               if x.get("excerpt") or x.get("title")]
        told = {_opening(x.get("excerpt")) for x in own}  # a place that Google lists has its reviews in both
        shown = reviews_to_show(
            own + [x for x in google_entries if _opening(x["text"]) not in told][:2],
            _lang(args),
        )
        own_logo = platform_logo_html(r.get("provider") or DEFAULT, "", size=16, radius=4)
        g_logo = platform_logo_html(MAP_SOURCE, "Google Maps", size=16, radius=4)
        _items = "".join(
            f'<div class="revitem"><div class="revitem-h">{own_logo}'
            + (f'<span class="revitem-r">★ {_esc(x.get("rating"))}</span>' if x.get("rating") else "")
            + (f'<span class="revitem-t" data-translation-id="{text_ref(x.get("title"),"review_title",item=x).key(_lang(args))[:32]}">{_esc(translate_title_cached(x.get("title"), _lang(args), item=x))}</span>'  if x.get("title") else "")
            + f'</div><div class="revitem-b">{_esc(_translate_text(x.get("excerpt") or "", _lang(args)))}</div></div>'
            for x in shown if x.get("own")
        )
        _items += "".join(
            f'<div class="revitem"><div class="revitem-h">{g_logo}<span class="revitem-r">'
            + (f'★ {_esc(x["rating"])}' if x.get("rating") else "") + '</span><span class="revitem-t">Google Maps</span></div>'
            + f'<div class="revitem-b">{_esc(_translate_text(x["text"], _lang(args)))}</div></div>'
            for x in shown if not x.get("own")
        )
        raw_toggle = f'<span>{_esc(_t(args, "raw_reviews", n=len(shown)))}{CHEVRON}</span>' if shown else ""
        revsum_html = (
            f'<details class="revsum"><summary><div class="sec-title"><span>{_esc(_t(args, "revsum"))}</span>{raw_toggle}</div>'
            f'<!--rs-start-->{f"<div class=\"rev\">{body}</div>" if body else ""}<!--rs-end-->{pills_html}{google_note}</summary>'
            + (f'<div class="revlist">{_items}</div>' if _items else "") + "</details>"
        )
    return revsum_html


def _opening(text):
    return re.sub(r"\W", "", text or "")[:40]


_SEATS_SCRIPT = (
    '<script>(function(){var box=document.currentScript.parentElement,name=$name;'
    'var cal=box.querySelector(".cal"),words=$words,other=box.querySelector(".avother");'
    'function all(q,f){box.querySelectorAll(q).forEach(f);}'
    'cal.addEventListener("calday",function(e){var d=e.detail.day,found=false;'
    'all(".avrow[data-day]",function(row){row.hidden=row.dataset.day!==d;found=found||!row.hidden;});'
    'other.hidden=found;other.firstChild.innerHTML=(words[e.detail.state]||words[""]).replace("{day}",+d.slice(5,7)+"/"+ +d.slice(8));});'
    'function pick(d,t){all(".avchip",function(c){c.classList.toggle("sel",c.dataset.date===d&&c.dataset.time===t);});}'
    'function read(){return window.hatchWidget.getState({favorites:[],selections:{}});}'
    'try{var s=(read().selections||{})[name];if(s&&box.querySelector(\'.avrow[data-day="\'+s.date+\'"]\')){cal.dispatchEvent(new CustomEvent("calgo",{detail:s.date}));pick(s.date,s.time);}}catch(e){}'
    'all(".avchip",function(c){c.onclick=function(){pick(c.dataset.date,c.dataset.time);'
    'try{var st=read();st.selections=st.selections||{};st.selections[name]={date:c.dataset.date,time:c.dataset.time,provider:c.dataset.provider};'
    'window.hatchWidget.setState(st);}catch(e){}};});})();</script>'
)


def _clock_label(time):
    """A booking page may count past midnight: 25:15 is 01:15 on the next day."""
    hour, _, minute = time.partition(":")
    return f"{int(hour) - 24:02d}:{minute} +1" if hour.isdigit() and int(hour) >= 24 else _esc(time)


def _availability_section(_online_booking_val, availability_7d, args, r, info, provider_names=None):
    """The week as a calendar strip, and the times of the chosen day.

    Times come from the days that were read. The platform's own calendar gives the state of the others."""
    read = {day["date"]: day["times"] for day in availability_7d or ()}
    known, rest = r.get("day_states") or {}, {day.isoformat() for day in shop_closing_dates(info, r)}
    if _online_booking_val is False or not read:
        return ""
    # A read day without times for this meal is not called open, whatever the calendar says of the whole day.
    states = {day: "open" if read.get(day) else known.get(day) if day not in read or known.get(day) != "open" else None
              for day in week_from(min(read)) if day in read or day in known or day in rest}
    states.update({day: "rest" for day in rest & states.keys() if not read.get(day)})  # a time on sale says more than a notice
    if "open" not in states.values() and "few" not in states.values():
        return ""
    chosen = args.date if args.date in states else next(day for day, state in states.items() if state in ("open", "few"))
    offers = r.get("seat_offers") or {}
    # A discount belongs to the platform that gives it, so only the times of that platform carry one.
    sellers = {day["date"]: day.get("provider") or r.get("provider") for day in availability_7d}
    seller = f' data-provider="{_esc(offers["provider"])}"' if offers else ""  # the choice of a discounted time names it
    rows, by_day = "", dict(offers.get("days") or {})
    for day, state in states.items():
        percents, badges = {}, {}
        if offers and read.get(day) and sellers.get(day) == offers["provider"]:
            percents = (offers.get("times") or {}).get(day) or {}
            by_day[day], badges = shown_offers(read[day], percents)  # the day never promises more than its times
        chips = "".join(time_slot(f'<button type="button" class="avchip{" sel" if t == args.time and day == args.date else ""}" '
                        f'data-date="{day}" data-time="{t}"{seller if percents.get(t) else ""}>{_clock_label(t)}</button>', badges.get(t)) for t in read.get(day) or ())
        rows += (f'<div class="avrow" data-day="{day}"{"" if day == chosen else " hidden"}>'
                 + (f'<div class="avchips">{chips}</div>' if chips
                    else f'<span class="avnone">{day_hint(args, state, day)}</span>') + "</div>")
    rows += '<div class="avrow avother" hidden><span class="avnone"></span></div>'  # a day of another week, by its state
    script = _SEATS_SCRIPT.replace("$words", json.dumps(day_hints(args), ensure_ascii=False).replace("<", "\\u003c")).replace("$name", json.dumps(r["name"], ensure_ascii=False).replace("<", "\\u003c"))
    strip = day_strip(args, states, chosen, pressable=True, offers=by_day, known={**known, **dict.fromkeys(rest - read.keys(), "rest")},
                      last=(r.get("booking_limits") or {}).get("last_day"),
                      seller=(provider_names or {}).get(offers["provider"], offers["provider"]) if offers else None)
    return (f'<section class="availwrap" aria-label="{_esc(_t(args, "avail_title"))}">'
            f'{strip}{rows}{script}</section>')


def _item_pills(args, name, price, summ, *, meal=None):
    """Pills of one menu row: budget, all-you-can-eat, meal."""
    pills = []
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


def _price_words(item, args=None, *, source_menu=False):
    """The price of a dish in a currency other than the yen, in the card money style."""
    text = next((x for x in (item.get("price_text"), item.get("price")) if isinstance(x, str) and
                 (re.search(r"\d", x) or re.fullmatch(r"(?i)M\.?P\.?|Market Price", x.strip()))), None)
    if not text and source_menu and isinstance(item.get("price"), (int, float)) and not isinstance(item["price"], bool):
        text = str(item["price"]) + (f' {item["currency"]}' if item.get("currency") else "")
    if not text or len(text) > 150:
        return None
    if item.get("price_currency_status") in ("not_stated", "symbol_only") or source_menu and not item.get("currency"):
        return text.strip()
    return money_label(text, item.get("currency") or (market_currency(args) if args else None)) or text.strip()


def _unified_plan_menu(course, info, args, note_parts, time_note, r, provider_names):
    """Unified featured recommended course + collapsed other menu items (zero duplication)."""
    _rec_name = (course.get("name") or "").strip() if course else ""
    _courses = shown_courses(info.get("courses") or [], *(getattr(args, k, None) for k in ("date", "time", "people")), market=destination_for(args))
    all_items = [
        (c["name"], c.get("price_jpy") or _price_words(c, args), c.get("photo_url"), menu_description(c), c.get("meal"), "course", c, "course")
        for c in _courses[:10]
    ]
    all_items += [
        (m["name"], m.get("price_jpy") or _price_words(m, args, source_menu=True), m.get("photo_url"), menu_description(m), m.get("meal"), "menu_item", m, "menu")
        for m in card_menu_items(info)
    ]
    if _rec_name and all(n != _rec_name for n, *_ in all_items):
        all_items.insert(0, (_rec_name, course.get("price_jpy") or _price_words(course, args), course.get("photo_url"), menu_description(course), course.get("meal"), "course", course, "course"))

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

    def _render_item(n, p, img, summ, meal, context, item, origin, *, rec=False):
        text_id=text_ref(n,context,item=item,origin=origin).key(_lang(args))[:32]
        desc_id=text_ref(summ,"description",item=item,origin=origin).key(_lang(args))[:32]
        source, img = n, None if by_guest(img) else img
        disp = translate_dish_cached(n, _lang(args), context=context,item=item,origin=origin)
        ref = (f'<small data-source-label style="display:block;font-size:12px;color:var(--c-muted);'
               f'overflow-wrap:anywhere">{_esc(source)}</small>') if (disp != source) else ""
        pills_html = _item_pills(args, source, None if isinstance(p, str) else p, summ, meal=meal)
        summ = translate_description_cached(summ, _lang(args), item=item,origin=origin) if summ else summ
        desc_html = (f'<div style="font-size:12px;line-height:1.45;color:var(--c-muted);'
                     f'margin-top:3px;overflow-wrap:anywhere"><span data-translation-id="{desc_id}">{_esc(summ)}</span></div>') if summ else ""
        row_style = (
            "display:flex;align-items:center;gap:12px;width:100%;max-width:100%;"
            "box-sizing:border-box;padding:12px 16px;"
            + ("box-shadow:inset 3px 0 0 var(--c-accent);" if rec else "")
        )
        photo_html = (
            f'<div role="img" aria-label="{_esc(disp)}" style="flex:0 0 54px;width:54px;height:54px;border-radius:8px;'
            f'background-image:url(\'{_esc(img)}\');background-size:cover;background-position:center"></div>'
            if img else ""
        )
        rec_label = f' <span class="m-rec">{_esc(_t(args, "recommended"))}</span>' if rec else ""
        # 3 unified rows: title full-width, description, [pills left | price right]
        price_html = (
            f'<b style="flex:0 0 auto;margin-left:auto;font-size:13.5px;font-weight:800;white-space:nowrap;'
            f'color:var(--c-ink);font-variant-numeric:tabular-nums">{_esc(p) if isinstance(p, str) else f"¥{p:,}"}</b>'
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
            f'<div style="font-size:14px;font-weight:750;line-height:1.35;color:var(--c-ink);overflow-wrap:anywhere"><span data-translation-id="{text_id}">{_esc(disp)}</span>{rec_label}</div>'
            f'{ref}{desc_html}{bottom_html}</div></div>'
        )

    featured_html = ""
    if featured:
        featured_html = _render_item(*featured, rec=True)
    elif _rec_name:
        price = course.get("price_jpy") if course else None
        featured_html = _render_item(_rec_name, price, course.get("photo_url") if course else None,
                                     menu_description(course) if course else None,
                                     course.get("meal") if course else None, "course",course,"course", rec=True)

    _notes_html = f'<div class="m-note">{_esc(" · ".join(note_parts))}</div>' if note_parts else ""
    _time_html = f'<div class="m-note">{_esc(time_note)}</div>' if time_note else ""

    _menu_links = []
    # Tripadvisor's menu link of some shops opens their booking desk.
    official_menu, menu_url = (url if url and not _BOOKING_PAGE.search(url) else None
                               for url in (info.get("official_menu_url"), info.get("menu_url")))
    if official_menu or info.get("official_url"):
        _menu_links.append((official_menu, _t(args, "official_menu"), "") if official_menu
                           else (info["official_url"], _own_page(info["official_url"], args), icon("out")))
    owner = info.get("menu_provider") or r.get("provider") or DEFAULT
    label = _t(args, "menu_link") if owner == DEFAULT else f'{provider_names.get(owner, owner)} {_t(args, "menu")}'
    logo = platform_logo_html(owner, provider_names.get(owner, ""), size=15, radius=4)
    links = {menu_url: label} if menu_url and menu_url != official_menu else {}
    for extra in [*(info.get("menu_links") or []), *(info.get("menu_files") or [])]:
        url = extra.get("url") if isinstance(extra, dict) else extra
        title = (extra.get("name") or extra.get("label")) if isinstance(extra, dict) else None
        if isinstance(url, str) and url.startswith("https://") and url != official_menu:
            links.setdefault(url, translate_dish_cached(title, _lang(args),context="menu_link",item=extra) if title else f"{label} {len(links) + 1}")
    for index, url in enumerate(dict.fromkeys([*(info.get("menu_photos") or []),*(info.get("menu_board_urls") or [])]), start=1):
        if isinstance(url, str) and url.startswith("https://") and url != official_menu:
            links.setdefault(url, f'{_t(args, "menu_photo")} {index}')
    sources=info.get("menu_asset_sources") or {}
    for url,title in links.items():
        source=sources.get(url) or {}
        asset_provider=source.get("provider")
        if asset_provider and asset_provider!=owner:
            source_title=provider_names.get(asset_provider,asset_provider)
            _menu_links.append((url,f"{source_title} · {title}",platform_logo_html(asset_provider,source_title,size=15,radius=4)))
        else:
            _menu_links.append((url,title,logo))
    links_html = ""
    if _menu_links:
        links_html = '<div class="m-actions">' + "".join(
            f'<a class="m-action" href="{_esc(u)}" target="_blank" rel="noopener">{logo or icon("utensils")}<span>{_esc(lbl)} ↗</span></a>'
            for u, lbl, logo in _menu_links
        ) + "</div>"
    if others:  # the links close the opened list, or stand alone when there is no list
        others_html = (
            f'<details class="menuwrap"><summary>{icon("utensils")}<span>{_esc(_t(args, "menu_preview") if len(card_menu_items(info, limit=None)) > 10 or len(_courses) > 10 else _t(args, "menu_observed" if info.get("menu_status") or info.get("menu_scope") else "other_menu"))}（{len(others)}）</span>{CHEVRON}</summary>'
            f'<div class="menu">{"".join(_render_item(*it, rec=False) for it in others)}</div>{links_html}</details>'
        )
    else:
        others_html = links_html

    # Keep the lightweight preview, but make every observed menu row accessible
    # in a second collapsed, source-grouped text list. No thumbnail downloads
    # or inferred translation/price are required for the full list.
    full = full_menu_items(info)
    full_html = ""
    if len(full) > len(card_menu_items(info)) or any(row.get("menu_group") in ("drink_menu", "supplemental_menu") for row in full):
        groups = {}
        for item in full:
            context = item.get("menu") or ({"drink_menu": _t(args, "drink"),
                                          "lunch_menu": _t(args, "lunch"),
                                          "supplemental_menu": _t(args, "official_menu")}.get(item.get("menu_group")))
            section = item.get("section")
            title = " / ".join(dict.fromkeys(v for v in (context, section) if v)) or _t(args, "menu")
            groups.setdefault(title, []).append(item)
        blocks = []
        for title, rows in groups.items():
            body = "".join(_render_item(item["name"], _price_words(item, args, source_menu=True) or item.get("price_jpy"),
                                        None, menu_description(item), item.get("meal"), "menu_item",item,"menu",rec=False)
                           for item in rows)
            blocks.append(f'<div style="font-weight:750;padding:8px 16px">{_esc(title)}</div>{body}')
        full_html = (f'<details class="menuwrap"><summary>{icon("utensils")}<span>'
                     f'{_esc(_t(args, "menu_observed"))}（{len(full)}）</span>{CHEVRON}</summary>'
                     f'<div class="menu">{"".join(blocks)}</div></details>')
    content = featured_html + _notes_html + _time_html + others_html + full_html
    return f'<div class="menu-box">{content}</div>' if content else ""


_BOOKING_PAGE = re.compile(r"//(?:booking|reserve|reservations?|yoyaku)\.|/(?:webrsv|reserve|reservations?|booking)(?:[/?]|$)", re.I)
_SOCIAL = {"facebook.com": "Facebook", "instagram.com": "Instagram"}


def _own_page(url, args):
    """What the restaurant's own link opens. It is a menu only when the source says so."""
    host = ".".join((urllib.parse.urlsplit(url).hostname or "").split(".")[-2:])
    return _SOCIAL.get(host) or _t(args, "official_site")


# Only for dishes: 条 and 头 are also Japanese or parts of place names.
_DISH_FORMS = str.maketrans("乌龙饺馄饨炖锅馒头条凤冻丝肠鹅鲍萝饼酿卤面", "烏龍餃餛飩燉鍋饅頭條鳳凍絲腸鵝鮑蘿餅釀滷麵")


def _dish_name(dish, lang):
    """A named dish in the guest's language, or as the menu writes it when nobody translated it."""
    labels = dish.get("labels")
    if not labels:
        return dish_line(translate_dish_cached(dish["name"], lang,context="review_dish",item=dish,origin="review_mention"))
    if dish.get("written") and lang.startswith("zh") and to_simplified(dish["written"]) != to_simplified(labels.get("zh-TW") or ""):
        return to_simplified(dish["written"]) if lang == "zh-CN" else to_traditional(dish["written"]).translate(_DISH_FORMS)
    return labels.get(lang) or labels.get("en") or dish["name"]


def _must_order_section(review_summary, info, r, provider_names, args):
    """2-column Food | Drink must-order mention bars (below 評價). The two colours are the rated reviews that name the dish."""
    counted = [{**x, "name": _dish_name(x, _lang(args))} for x in card_dishes(r, info)]
    _dishes = []
    if facts(r.get("provider") or DEFAULT).mine_reviews:  # praise wording is read in Japanese and Chinese only
        recent = info.get("reviews_recent") or []
        texts = [review_summary] + [f"{x.get('title') or ''} {x.get('excerpt') or ''}" for x in recent]
        stars = [None] + [x.get("rating") for x in recent]
        _dishes = [x for x in extract_dishes(texts, stars) + fruit_signals(texts, stars)
                   if _lang(args) != "ja" or any(x["name"] in (text or "") and _KANA.search(text) for text in texts)]
    for x in (info.get("google") or {}).get("dish_mentions") or ():
        # Google's reviews join only with their ratings, and under a name the guest can read.
        if isinstance(x, dict) and "positive" in x:
            named = food_topics([{"label": x["name"], "count": 1}], _lang(args))
            name = named[0]["label"] if named else _translate_dish(x["name"], _lang(args))
            if _lang(args) == "ja" or not _KANA.search(name):
                _dishes.append({**x, "name": name})
    # A dish found by its name is certain. Praise wording adds only what no name covers.
    known = [x["name"] for x in counted]
    _dishes = merge_dishes(counted + [x for x in _dishes if not any(x["name"] in name or name in x["name"] for name in known)])
    drink_names = {x["name"] for x in counted if x.get("drink")}
    if not _dishes:
        return ""
    _drink_words = ("調酒", "雞尾酒", "カクテル", "酒", "ビール", "ワイン", "ハイボール", "ドリンク")
    drinks = [x for x in _dishes if x["name"] in drink_names or any(w in x["name"] for w in _drink_words) and x["name"] not in known]
    foods = [x for x in _dishes if x not in drinks][:4]
    drinks = drinks[:4 if not foods else 2]
    _dishes = foods + drinks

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

    def _item(x):
        counts = _sentiment_counts(x)
        n = sum(counts) if counts else x.get("mentions", 1)
        if counts:
            good, mixed = (round(100 * part / max_n, 1) for part in counts)
            bar = (f'<i style="width:{good}%"></i>' if good else "") + (f'<i class="neg" style="width:{mixed}%"></i>' if mixed else "")
        else:
            bar = f'<i style="width:{max(14, round(100 * n / max_n))}%"></i>'
        face = f'<div class="mo-top"><span>{_esc(x["name"])}</span><b>{n}</b></div><div class="mo-bar">{bar}</div>'
        if not counts:
            return f'<div class="mo-item">{face}</div>'
        good, mixed = counts
        return (f'<details class="mo-item"><summary>{face}</summary><div class="mo-detail">{_esc(_t(args, "rated_good"))} {good} · '
                f'{_esc(_t(args, "rated_mixed"))} {mixed}</div></details>')

    cols = "".join(
        f'<div class="must-col"><div class="must-cat">{icon(mark)}{_esc(_t(args, title))}</div>{"".join(map(_item, items[:4]))}</div>'
        for title, mark, items in (("food", "utensils", foods), ("drink", "glass", drinks)) if items
    )
    legend = "".join(f'<span style="display:inline-flex;align-items:center;gap:4px;margin-left:8px"><i style="background:var(--c-{color})"></i>'
                     f'{_esc(_t(args, key))}</span>' for color, key in (("pos", "rated_good"), ("neg", "rated_mixed")))
    return (f'<div class="must-order"><div class="sec-title"><span>{_esc(_t(args, "must_order"))}</span>'
            + (f'<span class="must-legend">{legend}</span>' if has_sentiment else "")
            + f'</div><div class="must-grid">{cols}</div></div>')


def _guest_spend(r, info, args):
    """(what a guest spends, the platform that says so): this platform, Google's guests, then a matched platform."""
    provider = r.get("provider") or DEFAULT
    own = r.get("budget_range") or visit_budget(r, args) or visit_budget(info, args) or stated_price(r, {**info, "google": None})
    if info.get("price_provider") and own == stated_price({}, {"price_text": info.get("price_text")}):
        provider = info["price_provider"]  # the price in the header came from a matched page too
    for text, source in ((own, provider), ((info.get("google") or {}).get("price_range"), MAP_SOURCE),
                         (info.get("spend_text"), info.get("spend_provider"))):
        if source and states_spend(source, text) and (label := money_label(text, market_currency(args))):
            return label, source
    return None, None


def _stat_strip(r, info, args, rated, google, _unrated, provider_names):
    """Keep four cells and derive heat from the displayed source's unrounded figures."""
    if rated and rated[0].reviews is None and not any(v is not None for v in (r.get("reviews"), r.get("source_reviews"), info.get("reviews"))):
        # A score without a count, as Eatigo gives, says less than one that tells how many people rated.
        rated = sorted(rated, key=lambda source: not source.reviews)
    lead = rated[0] if rated else None
    count = lead.reviews if lead else None
    origin = r.get("rating_source") or r.get("provider") or DEFAULT
    if count is None and (not lead or lead.provider == origin):
        count = next((v for v in (r.get("reviews"), r.get("source_reviews"), info.get("reviews"))
                      if v is not None), None)
    heat = heat_score({"rating": lead.of_five, "reviews": count}) if lead and count is not None else None
    average = money_label(r.get("average_price_text") or info.get("average_price_text"), market_currency(args))
    average_provider = info.get("average_provider") if average and not r.get("average_price_text") else None
    if not average:
        average, average_provider = _guest_spend(r, info, args)
    # Published comparison records may carry a budget midpoint in avg_price_jpy.
    yen = r.get("avg_price_jpy") if "booking_plan_default" not in r else None
    if not average and yen:
        average, average_provider = f"¥{yen:,}", None
    items = [
        (rating_cell(args, rated), lead.text if lead else "—"),
        (_t(args, "stat_reviews"), _reviews_plus(count) if count else "0" if count == 0 else "—"),
        (_t(args, "stat_heat"), str(heat) if heat is not None else "—"),
        *([(_t(args, "avg_short"), average)] if average else []),  # no platform states one: no empty cell
    ]
    badge = platform_logo_html(rated[0].provider, rated[0].platform, size=16) if rated else ""
    average_badge = ""
    if average_provider and average_provider != (r.get("provider") or DEFAULT):
        average_badge = platform_logo_html(average_provider, size=13)
    badges = (badge, "", "", average_badge)
    cells = "".join(f'<div class="st"><span class="st-k">{_esc(k)}</span>'
                    f'<span class="st-v">{badges[index]}{_esc(v)}</span></div>'
                    for index, (k, v) in enumerate(items))
    missing = "" if rated else f'<div class="st-none">{_esc(missing_text(args, _unrated, home(r, provider_names)))}</div>'
    ledger = _rating_ledger(args, r, rated, google, _unrated, provider_names)
    return f'<div class="metrics-box"><div class="stat-strip{"" if average else " three"}">{cells}</div>{missing}{ledger}</div>'


def asked_first(kinds, genre, names=None):
    """The kinds with the asked one in front, because the header has room for one.

    `names` are the same kinds in the guest's language, in the order of the listing."""
    split = lambda text: [label.strip() for label in re.split(r"[,、，]", text or "")]
    labels, shown = split(kinds), split(names or kinds)
    asked = [i for i, label in enumerate(labels) if genre and (matches_label(genre, label) or cuisine_id(label) == cuisine_id(genre))]
    if not asked or len(shown) != len(labels):
        return names or kinds
    return ", ".join(shown[i] for i in [*asked, *(i for i in range(len(labels)) if i not in asked)])


def _sub_line(r, info, args):
    """Food type belongs with location, never on the sign line."""
    bits = []
    if r.get("regional_dish"):
        bits.append(_esc(food_alternative_label(args, r)))
    _, kind = venue_labels(r, info)
    lang = _lang(args)
    if kind:
        # An assistant that left a kind as it was must not hide the name the table has for it.
        genre = getattr(args, "genre", None)
        said, ordered = lookup(kind, lang,"venue_cuisine"), asked_first(kind, genre)
        known = known_kinds(ordered, lang)
        kind = known if known is not None else (asked_first(kind, genre, said) if said and said != kind else None) or kinds_text(
            ordered, lang, lambda word: _translate_text(word, lang))
    kind = in_language(kind, lang)
    kind = _translate_text(kind, lang)  # the names above are in Traditional Chinese
    if kind and not (lang.startswith("zh") and _KANA.search(kind)):
        bits.append(_esc(re.sub(r"[,，]\s*", "、", kind) if lang.startswith("zh") else kind))
    return " · ".join(bits)


def _price_range(r, info, args, course):
    text = r.get("budget_range") or visit_budget(r, args)
    stated = stated_price(r, info)
    code = market_currency(args)
    text = price_label(text, code) or price_label(stated, code) or foreign_price(stated, code)
    if not text:
        text = price_label(visit_budget(info, args), code)
    if not text and not course and not r.get("avg_price_jpy") and r.get("budget_lunch_low") and (
            not getattr(args, "budget", None) or _query_meal(args) == "lunch"):
        return _t(args, "budget_approx", n=f"{r['budget_lunch_low']:,}")
    if not text and not course and not r.get("avg_price_jpy") and (dishes := menu_price_range(info)):
        return _t(args, "menu_prices", n=money_label(dishes, market_currency(args)) or dishes)
    return text


def _meta_and_honours(r, info, args, _walk_min, price):
    """Station with walk and price range, then honours, then the shop's own introduction."""
    area, _ = venue_labels(r, info)
    place = _station_walk_html(args, r, locality=area, access=info.get("access"))
    # Keep the full taxonomy for matching. Only one category belongs in the header.
    kind = (_esc(food_alternative_label(args, r)) if r.get("regional_dish") else
            re.split(r"[,，、・]| +/ +| · ", _sub_line(r, info, args), maxsplit=1)[0].strip())
    if place and kind and not r.get("regional_dish"):
        title, _ = venue_title(args, r["name"], info.get("venue_alias"))
        if _esc(title).casefold().endswith(kind.casefold()):
            kind = ""
    bits = [f'<div class="meta">{place}</div>'] if place else []
    kind = kind or ("" if place else _esc(_t(args, "details_missing")))
    if price:
        if is_price_tier(price):
            label = _esc(_t(args, "price_tier", n=price))
        elif price.startswith((_t(args, "menu_prices", n="").strip(), _t(args, "budget_approx", n="").strip())):
            label = _esc(price)
        else:
            label = _t(args, "card_price", n=f"<span>{_esc(price)}</span>")
    else:
        label = _esc(_t(args, "price_missing"))
    bits.append(f'<div class="food-price"><span>{kind}</span><b>{label}</b></div>')
    meta_html = f'<div class="venue-facts">{"".join(bits)}</div>'
    honours = sorted(held(r, info) or [], key=_honour_rank)
    honour_html = f'<div class="honours-row">{"".join(_honour_pill(args, h, _compare_pill) for h in honours)}</div>' if honours else ""
    intro = translate_description_cached(
        str(info.get("description") or r.get("description") or "").strip(), _lang(args))
    intro_id=text_ref(info.get("description") or r.get("description"),"description",origin="venue").key(_lang(args))[:32]
    intro_html = f'<details class="intro"><summary><span data-translation-id="{intro_id}">{_esc(intro)}</span>{CHEVRON}</summary></details>' if intro else ""
    return meta_html, honour_html + intro_html


def _week_text(args, rows):
    """One line per group of days with the same hours, in the guest's language."""
    lines = []
    for days, spans in rows:
        names = _t(args, "every_day") if len(days) == 7 else (", " if _lang(args) in ("en", "ko", "es") else "、").join(
            "–".join(weekday_name(args, day) for day in dict.fromkeys(run)) for run in runs(days))
        lines.append(f'{names} {", ".join("–".join(x[:2]) + (f" ({x[2]})" if x[2:] else "") for x in spans) or _t(args, "day_off")}')
    if sum(len(days) for days, _ in rows) < 7:
        lines.append(_t(args, "other_days"))
    return "<br>".join(map(_esc, lines))


def _opening_hours(info, args, row=None):
    """The hours of the week in the guest's words, else as the page states them when they are short and readable."""
    sources, shown = (info, row or {}, info.get("google") or {}), None
    texts = [(source, source[key]) for key in ("hours", "some_hours") for source in sources if source.get(key)]
    for source, text in texts:
        rows, whole = week_hours(text, closed=source.get("closed"), market=destination_for(args)) or (None, True)
        if shown := _week_text(args, rows) if rows else _stated_hours(text, args):
            shown = f"{_closed_visit(info, args, row)}{shown}"
            off = {day for days, spans in rows or () if not spans for day in days}
            notes = [_closing_note(args, shop_closing_dates(info, row), off),
                     _esc(_t(args, "new_year_closing")) if closes_without_dates(info, row) else None,
                     _esc(_t(args, "irregular_closing")) if rows and _IRREGULAR.search(f"{text} {source.get('closed')}") else None,
                     _esc(_t(args, "hours_note")) if rows and not whole else None,
                     _special_note(args, info, row) if rows and sum(len(days) for days, _ in rows) < 7 else None]
            return "<br>".join(filter(None, (shown, *notes)))
    return (_closed_visit(info, args, row) + "<br>".join(filter(None, (
        _special_note(args, info, row), _closing_note(args, shop_closing_dates(info, row)))))) or None


def _special_note(args, info, row):
    """The hours of single dates, for a card that cannot show a whole ordinary week, as around a holiday."""
    dates = next((found for source in (info.get("google"), info, row) if (found := (source or {}).get("dated_hours"))), {})
    spans = []
    for day, change in sorted(dates.items()):
        day = date.fromisoformat(day)
        if change.get("status") != "special" or day < date.today():
            continue
        if spans and spans[-1][2] == change["intervals"] and (day - spans[-1][1]).days == 1:
            spans[-1][1] = day
        else:
            spans.append([day, day, change["intervals"]])
    clock = lambda minute: "24:00" if minute == 1440 else f"{minute // 60 % 24:02d}:{minute % 60:02d}"
    return "<br>".join(
        _esc(f'{_t(args, "special_hours")} {"–".join(dict.fromkeys(f"{day.month}/{day.day}" for day in (first, last)))} '
             + ", ".join(f"{clock(start)}–{clock(end)}" for start, end in intervals))
        for first, last, intervals in spans) or None


def _closed_visit(info, args, row):
    """A warning when the shop's own page closes it on the day that was asked for. Google's word has a row of its own."""
    if (((info.get("google") or {}).get("dated_hours") or {}).get(getattr(args, "date", None)) or {}).get("status") == "closed":
        return ""
    day = next((x for x in shop_closing_dates(info, row) if x.isoformat() == getattr(args, "date", None)), None)
    return (f'<b style="color:var(--c-bad)">{day.month}/{day.day} {_esc(_t(args, "seats_rest"))}</b><br>' if day else "")


_IRREGULAR = re.compile(r"不定(?:期)?休")


def _closing_note(args, days, off=()):
    """The dates in the next months that the shop is closed on. Days in a row are one range.

    One that only repeats the closed weekdays `off` is left out."""
    spans = []
    for day in days:
        if spans and (day - spans[-1][1]).days == 1:
            spans[-1][1] = day
        else:
            spans.append([day, day])
    text = (", " if _lang(args) in ("en", "ko", "es") else "、").join(
        "–".join(dict.fromkeys(f"{day.month}/{day.day}" for day in span)) for span in spans
        if any((span[0] + timedelta(days=n)).weekday() not in off for n in range((span[1] - span[0]).days + 1)))
    return _esc(f'{_t(args, "also_closed")} {text}') if text else None


def _stated_hours(text, args):
    text = " ".join(text.split()) if isinstance(text, str) else ""
    text = _translate_text(text, _lang(args)) if text else ""
    return _esc(text) if re.search(r"\d", text) and len(text) <= 120 and (_lang(args) == "ja" or not _KANA.search(text)) else None


def _booking_terms(info, args, row=None):
    """The cancellation fees the platform states. Without them the guest is told to check."""
    terms = cancel_terms(args, info.get("cancel_policy"))
    text = f'{_esc(_t(args, "cancel_terms"))} · {" · ".join(terms)}' if terms else _esc(_t(args, "booking_unknown"))
    url = info.get("booking_url")
    if (info.get("_detail_deferred") and not (row or {}).get("link_status") and not info.get("link_status")
            and isinstance(url, str) and url.startswith("https://")):
        return f'<a href="{_esc(url)}" target="_blank" rel="noopener">{_esc(_t(args, "booking_page"))} ↗</a> · {text}'
    return text


def _information(info, r, args, _online_booking_val, terms, course, *, show_booking=False):
    _svc_charge, _pay, _rules, _allergy_warns, _avoid_warns = terms
    alias = info.get("venue_alias")
    _addr = venue_address(r, info)
    query = " ".join(filter(None, (alias or r.get("name"), _addr)))
    _addr_html = address_html(args, _addr, "https://maps.google.com/?q=" + urllib.parse.quote_plus(query),
                              display=info.get("address_display"))
    discount = info.get("max_discount_percent") or r.get("max_discount_percent")
    offer = info.get("deal_badge") or r.get("deal_badge")
    if type(discount) is int and 0 < discount <= 100:
        offer = _t(args, "discount_limit", n=discount)
    info_rows = [(mark, _t(args, key), v) for mark, key, v in [
        ("info", "platform_offer", _esc(str(offer)) if offer else None),
        # No booking rows on a recommendation card, except the one warning that changes the
        # decision: this place cannot be booked online at all.
        ("check", "booking", f'<span style="color:var(--c-bad);font-weight:700">{_esc(_no_booking_text(args, info))}</span>' if _online_booking_val is False else _booking_terms(info, args, r) if show_booking else None),
        ("info", "service_charge", (f'<span style="color:var(--c-bad);font-weight:700">{_esc(_service_charge_text(args, _svc_charge))}</span>' if _svc_charge["has_service_charge"] else _esc(_t(args, "confirm_in_person")) if _online_booking_val is False and _svc_charge["has_service_charge"] is None else _esc(_service_charge_text(args, _svc_charge))) if show_booking else None),
        ("card", "payment", f'<span style="color:var(--c-bad);font-weight:700">{_esc(_t(args, _pay["cash_warning"]))}</span>' if _pay["cash_warning"]
         else _esc(_t(args, "pay_card")) if _pay["card_accepted"] else None),
        ("shield", "rules", _house_rules_html(args, _rules)),
        ("clock", "hours", _opening_hours(info, args, r)),
        ("alert", "warning", _esc("；".join(x for x in [] +
            [_t(args, "allergy_seafood" if _aw["level"] == "category" else "allergy_warn", food=_food_label(args, _aw["allergen"], _aw["label"]))
             + (f"（{_aw['evidence']}）" if _aw.get("evidence") else "") for _aw in _allergy_warns] +
            ([_t(args, "raw_warn") + (f"（{_raw_info(r, info, course)['evidence']}）" if _raw_info(r, info, course).get("evidence") else "")]
             if _no_raw(args) and _raw_info(r, info, course)["level"] == "primary" else
             [_t(args, "raw_present")] if _no_raw(args) and _raw_info(r, info, course)["level"] == "present" else []) +
            [_t(args, "avoid_warn" if _vw["level"] == "primary" else "avoid_present", food=_food_label(args, _vw["food"], _vw["label"]))
             + (f"（{_vw['evidence']}）" if _vw.get("evidence") else "")
             for _vw in _avoid_warns if _vw["level"] in ("primary", "present")] if x)) or None),
        ("train", "access", _esc(_access_walk(args, info.get("access"))) if info.get("access") else None),

        ("pin", "address", _addr_html),
        ("phone", "phone", _tel_html(info.get("telephone") or r.get("telephone") or (info.get("google") or {}).get("telephone"))),
    ] if v]

    fav_html = ('<button type="button" class="favbtn" aria-label="favorite">'
        + icon("heart", 16) + '</button>'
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
        visit = with_seat(restaurant_visit(r, info, day, getattr(args, "time", None), destination_for(args)), r, getattr(args, "time", None))
        def clock(minute):
            return f"{minute // 60 % 24:02d}:{minute % 60:02d}"

        text = " / ".join(f"{clock(a)}–{clock(b)}" for a, b in (visit or {}).get("intervals", []))
        if visit and visit.get("source") == MAP_SOURCE:
            if not text:
                text = _t(args, "special_day_closed" if visit["status"] == "closed" else "trip_hours_unknown")
            info_rows.insert(0, ("clock", "Google Maps", _esc(f"{day} · {text}")))
        elif visit and visit.get("reason") == "outside_listed_hours":
            info_rows.insert(0, ("clock", _esc(f"{day[5:].replace('-', '/')} {args.time}"),
                                 f'<span style="color:var(--c-bad);font-weight:700">{_esc(_t(args, "closed_at_time"))}</span>'))
        elif text:  # the shop's own page gives this day hours of its own
            info_rows.insert(0, ("clock", f"{int(day[5:7])}/{int(day[8:10])}", _esc(text)))
        elif visit and visit.get("reason") in ("holiday_hours_unconfirmed", "year_end_hours_unconfirmed"):
            info_rows.insert(0, ("clock", f"{int(day[5:7])}/{int(day[8:10])}", _esc(_t(args, "trip_hours_unknown"))))
    rows = "".join(f'<div class="irow"><span class="ilabel">{icon(mark)}<span>{k}</span></span><span class="ival">{v}</span></div>' for mark, k, v in info_rows)
    info_block = f'<div class="info">{rows}</div>' if rows else ""
    return info_block, fav_html


_DOTS_SCRIPT = (
    '<script>(function(){var h=document.currentScript.parentElement,t=h.querySelector(".hc-track"),'
    'd=h.querySelector(".hc-dots"),n=t.children.length;if(n<2){return;}'
    'for(var i=0;i<n;i++){d.appendChild(document.createElement("span"));}'
    'function p(){var k=Math.round(t.scrollLeft/(t.clientWidth||1));'
    'for(var i=0;i<n;i++){d.children[i].className=i===k?"on":"";}}'
    'd.style.display="flex";p();t.addEventListener("scroll",p,{passive:true});'
    # Turns the pages until the guest touches them.
    'if(window.matchMedia&&matchMedia("(prefers-reduced-motion:reduce)").matches){return;}'
    'var go=setInterval(function(){var w=t.clientWidth,k=Math.round(t.scrollLeft/(w||1));'
    't.scrollTo({left:(k+1)%n*w,behavior:"smooth"});},4000);'
    '["pointerdown","touchstart","wheel","focusin"].forEach(function(e){h.addEventListener(e,function(){clearInterval(go);},{passive:true});});'
    '})();</script>'
)


def _hero_section(photos, rank, rated, r, args):
    score = r.get("score")
    if isinstance(score, (int, float)):
        label = _esc(_t(args, "rec_score", n=round(score)))
        badge = f'<span class="h-badge rec" role="img" title="{label}" aria-label="{label}">{SPARKLES}{round(score)}</span>'
    else:  # the figures below say when there is no rating
        badge = f'<span class="h-badge rec">{_esc(rated[0])}</span>' if rated else ""
    overlays = f'<div class="h-shade"></div><span class="h-badge rank">#{rank}</span>{badge}'
    if not photos:  # the rank and the score are said with or without a picture
        return ('<div class="no-photo" style="position:relative;height:44px">'
                f'<span class="h-badge rank">#{rank}</span>{badge}</div>')
    if len(photos) == 1:
        hero = photos[0]
        return (
            f'<div class="hero" style="height:186px;background-image:url(\'{_esc(hero)}\');'
            f'background-size:cover;background-position:center">'
            f'<a href="{_esc(photo_link(hero))}" target="_blank" rel="noopener" style="display:block;height:186px" aria-label="photo"></a>'
            f'{overlays}</div>'
        )
    # Each slide paints a `div role="img"`, the form the media pass embeds or removes together with its link.
    # The dots count the slides that are left, so they are drawn in the browser.
    slides = "".join(
        f'<a href="{_esc(photo_link(u))}" target="_blank" rel="noopener" aria-label="photo {i}" '
        f'style="flex:0 0 100%;width:100%;height:186px;scroll-snap-align:start;display:block">'
        f'<div role="img" style="height:186px;background-image:url(\'{_esc(u)}\');'
        f'background-size:cover;background-position:center"></div></a>'
        for i, u in enumerate(photos, 1)
    )
    return (
        f'<div class="hero" style="position:relative;height:186px;overflow:hidden;background-color:var(--c-soft)">'
        f'<div class="hc-track" style="display:flex;overflow-x:auto;scroll-snap-type:x mandatory;'
        f'scrollbar-width:none;height:186px">{slides}</div>'
        f'{overlays}<div class="hc-dots" aria-hidden="true"></div>{_DOTS_SCRIPT}</div>'
    )


def _render_card(rank, r, info, course, args, reason, review_summary=None, availability_7d=None, *, provider_names=None, show_booking=False):
    with card_scope(r,info):
        return _render_card_scoped(rank,r,info,course,args,reason,review_summary,availability_7d,
                                   provider_names=provider_names,show_booking=show_booking)


def _render_card_scoped(rank, r, info, course, args, reason, review_summary=None, availability_7d=None, *, provider_names=None, show_booking=False):
    # A recommendation card shows the place, not the booking: no seat calendar, time chips or booking rows.
    # Those belong to the booking flow after a pick (the sellers card).
    provider_names = provider_names or {}
    # A card embeds five photos in page order: leave one for the recommended course.
    photos = card_photos(info, r.get("photo_url"))[:4 if course and course.get("photo_url") else 5]
    times = r.get("available_times") or []
    note_parts = []
    google = info.get("google") or {}
    rated = ratings(r, provider_names, google)
    _online_booking_val = _online_booking(info, r)
    time_note, terms = _plan_notes(course, r, args, note_parts, times, _online_booking_val, info, availability_7d)
    revsum_html = _review_section(info, course, args, r, review_summary, _online_booking_val,
                                  _has_ledger(rated, home(r, provider_names)) and any(x.platform == GOOGLE for x in rated))
    avail_html = _availability_section(_online_booking_val, availability_7d, args, r, info, provider_names) if show_booking else ""
    must_order_html = _must_order_section(review_summary, info, r, provider_names, args)
    plan_menu_block = _unified_plan_menu(course, info, args, note_parts, time_note, r, provider_names)
    _unrated = no_rating_yet(r, info)

    _walk_min = ((r.get("access_info") or {}).get("segments") or [{}])[0].get("walk_minutes")
    if not _walk_min:
        _m = re.search(r"(\d+)\s*(?:分鐘|分|minutes|min)", str(info.get("access") or r.get("access") or ""))
        _walk_min = int(_m.group(1)) if _m else None

    price = _price_range(r, info, args, course)
    facts_line, details = _meta_and_honours(r, info, args, _walk_min, price)
    meta_block = _stat_strip(r, info, args, rated, google, _unrated, provider_names) + details
    info_block, fav_html = _information(info, r, args, _online_booking_val, terms, course, show_booking=show_booking)
    hero_block = _hero_section(photos, rank, rated, r, args)
    score = r.get("score")
    shared = " · ".join(filter(None, (r["name"], _station_walk(args, r) if _walk_min else None, price,
                                      _t(args, "rec_score", n=round(score)) if isinstance(score, (int, float)) else None)))

    title, original = venue_title(args, r["name"], info.get("venue_alias"))
    branch = venue_branch(r, info)
    if branch:
        base = re.sub(r"\s+[-–—·]?\s*" + re.escape(branch) + "$", "", title, flags=re.I)
        if base == title and branch.casefold() in title.casefold():
            branch = ""
        title = base or title
    subtitle = f'<span data-source-label>{_esc(original)}</span>' if original else ""
    if branch and not (original and branch.casefold() in original.casefold()):
        subtitle += f'<span class="branch">{_esc(branch)}</span>'
    links = [{"provider": r.get("provider") or DEFAULT, "url": r["url"]}, *(r.get("also_on") or [])]
    if google.get("place_id") and google.get("url"):
        links.append({"provider": MAP_SOURCE, "url": google["url"], "rating": google.get("rating")})
    alert = confirmation_alert(args, info.get("dietary_confirmation") or r.get("dietary_confirmation"))
    if getattr(args, "strict_named_food", False) and (proof := info.get("_verified_named_food")):
        source = proof["source_provider"]
        label = facts(source).badge or facts(source).rating or source
        text = _t(args, "food_menu_verified", source=label, dish=proof["printed_title"])
        alert += f'<p class="meta">{_esc(text)}</p>'
    return render_template("recommendation.html",
        card_css=dietary_card_css() if alert else CARD_CSS,
        hero_block=hero_block,
        venue_name=_esc(title), original_name=subtitle,
        dietary_alert=alert,
        facts_line=facts_line,
        title_actions=share_button(args, r["name"], shared, r["url"]) + fav_html,
        meta_block=meta_block,
        must_order_block=must_order_html,
        review_summary=revsum_html,
        plan_menu_block=plan_menu_block,
        availability=avail_html,
        information_block=info_block,
        source_label=_platform_badges({"also_on": links}, provider_names),
        copy_script=COPY_SCRIPT,
    )
