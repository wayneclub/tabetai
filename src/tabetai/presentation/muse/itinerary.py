"""One card per day of a trip, the sentences beside them and the option labels."""
import json
from pathlib import Path
import os
import urllib.parse
import xml.sax.saxutils as sx

from tabetai.localization.i18n import _food_label, _lang, _t, _translate_text, _weekday
from tabetai.localization.kinds import kinds_text
from tabetai.localization.translate import place_label
from tabetai.presentation.muse.assets import CARD_CSS, render_template
from tabetai.presentation.muse.common import _esc, address_html, market_currency, price_label, venue_title

_SLOTS = {"breakfast": "trip_breakfast", "lunch": "picker_lunch", "snack": "trip_snack", "dinner": "picker_dinner", "late": "trip_late"}
_SEATS = {"open": "trip_seat_open", "none_listed": "trip_seat_none", "not_checked": "time_tbc", "no_online_booking": "no_online_booking",
          "sold_out": "trip_seat_sold_out", "not_open_yet": "trip_seat_not_open", "no_booking_day": "trip_seat_no_day",
          "shop_not_listed": "trip_seat_not_listed", "online_booking_closed": "no_online_booking", "party_size_not_sold": "trip_seat_party",
          "no_seats_around": "trip_seat_around"}
_NO_SEATS = {"sold_out": "trip_no_seat_sold_out", "not_open_yet": "trip_no_seat_not_open", "no_booking_day": "trip_no_seat_no_day",
             "shop_not_listed": "trip_no_seat_not_listed", "online_booking_closed": "trip_no_seat_closed", "party_size_not_sold": "trip_no_seat_party",
             "no_seats_around": "trip_no_seat_around"}
_NO_WAIT = ("no_booking_day", "shop_not_listed", "online_booking_closed", "party_size_not_sold")  # no seat will open up here
_NOT_CHECKED = ("search_late", "search_failed")
MEAL_OPTIONS = 7


def _day_label(args, iso):
    return f"{int(iso[5:7])}/{int(iso[8:])} ({_weekday(args, iso)})"


def _meal_label(args, meal):
    """`meal` is an id such as 2030-03-04/dinner."""
    day, slot = meal.split("/")
    return f"{_day_label(args, day)} {_t(args, _SLOTS[slot])}"


def _leg(args, leg):
    if not leg:
        return ""
    return f'<div class="tleg">{_esc(_t(args, "trip_leg_" + leg["mode"], n=leg["minutes"]))}</div>'


def _link(shop, args=None):
    main, other = venue_title(args, shop["name"], shop.get("venue_alias")) if args else (shop["name"], None)
    name = _esc(main) + (f'<span data-source-label style="display:block;font-size:12px;font-weight:500;color:var(--c-muted)">{_esc(other)}</span>' if other else "")
    return f'<a href="{_esc(shop["url"])}" target="_blank">{name}</a>' if shop.get("url") else name


def _meta(args, shop):
    parts = [f"★ {shop['rating']}" if shop.get("rating") else "", place_label(shop, args.lang) if shop.get("area_genre") else "",
             price_label(shop.get("budget_range"), market_currency(args)) or price_label(shop.get("price_text"), market_currency(args)) or (f"¥{shop['price_jpy']:,}" if shop.get("price_jpy") else "")]
    return _esc(" · ".join(part for part in parts if part))


def _pill(text, warn=False):
    return f'<span class="pill{" warn" if warn else ""}">{_esc(text)}</span>'


def _meal(args, stop):
    pills = [_t(args, {"fixed": "trip_fixed", "wish": "trip_wish"}.get(stop["source"], "recommended"))]
    if stop["seat"] in _SEATS:
        pills.append(_t(args, _SEATS[stop["seat"]]))
    marks = "".join(_pill(text) for text in pills)
    if stop["hours"] == "unknown":
        marks += _pill(_t(args, "trip_hours_unknown"), warn=True)
    if stop.get("over_budget_jpy"):
        marks += _pill(_t(args, "over_budget", n=f"{stop['over_budget_jpy']:,}"), warn=True)
    if stop.get("diet_found"):
        marks += _pill(_found(args, stop["diet_found"]), warn=True)
    meta = _meta(args, stop)
    address = address_html(args, stop.get("address"), maps_link(stop), copy=False)
    backups = "".join(f'<li>{_link(b)} <span>{_esc(" · ".join(filter(None, (f"★ {b["rating"]}" if b.get("rating") else "", b["time"]))))}</span></li>'
                      for b in stop["backups"])
    return (f'<div class="tstop tmeal"><div class="ttime">{_esc(stop["time"])}</div><div class="twhat">'
            f'<div class="tslot">{_esc(_t(args, _SLOTS[stop["slot"]]))}</div><div class="tname">{_link(stop, args)}</div>'
            + (f'<div class="meta">{meta}</div>' if meta else "") + f'<div class="pills">{marks}</div>'
            + (f'<details class="tback"><summary>{_esc(_t(args, "address"))}</summary>{address}</details>' if address else "")
            + (f'<details class="tback"><summary>{_esc(_t(args, "trip_backup"))} {len(stop["backups"])}</summary><ul>{backups}</ul></details>'
               if backups else "") + "</div></div>")


def render_day(args, number, day):
    rows, first = [], True
    for stop in day["stops"]:
        rows.append(_leg(args, stop.get("travel")))
        if stop["kind"] == "meal":
            rows.append(_meal(args, stop))
        else:
            name = stop["name"]
            if stop["kind"] == "base":
                name = _t(args, "trip_from" if first else "trip_back", name=name)
            rows.append(f'<div class="tstop"><div class="ttime">{_esc(stop.get("time"))}</div><div class="twhat tplace">{_esc(name)}</div></div>')
        first = False
    for meal in day["empty_meals"]:
        rows.append(f'<div class="tstop"><div class="ttime"></div><div class="twhat"><div class="tslot">{_esc(_t(args, _SLOTS[meal["slot"]]))}'
                    f'</div><div class="tnone">{_esc(_t(args, "trip_empty"))}</div></div></div>')
    total = _t(args, "trip_total", n=day["travel_minutes"]) if day["travel_minutes"] else ""
    return render_template("itinerary.html", card_css=CARD_CSS, day=_esc(_day_label(args, day["date"])),
                           meta=_esc(" · ".join(filter(None, (_t(args, "trip_day", n=number), total)))), rows="".join(rows))


def _found(args, words):
    return "・".join(_t(args, "trip_raw") if word == "raw" else _food_label(args, word) for word in words)


def _wait_option(args, shop, meal):
    """A wait tap carries the fields `waitlist add` needs, taken from the meal already planned."""
    booking = (meal or {}).get("booking")
    if not booking:
        return None
    wait = {"name": meal.get("name") or shop, "url": booking.get("url") or meal.get("url"),
            "date": booking["date"], "time": booking["time"], "people": booking["people"]}
    provider = booking.get("provider") or meal.get("provider")
    allowed = getattr(args, "wait_providers", None)
    if provider and (allowed is None or provider in allowed):
        wait["provider"] = provider
    return {"label": _t(args, "trip_wait", shop=shop), "wait": {key: value for key, value in wait.items() if value is not None}}


def _unique(options):
    seen, found = set(), []
    for option in options:
        key = option if isinstance(option, str) else json.dumps(option, sort_keys=True, ensure_ascii=False)
        if key not in seen:
            seen.add(key)
            found.append(option)
    return found


def _problem(args, conflict):
    """(sentence, option labels) of one conflict."""
    code, shop = conflict["code"], conflict.get("shop")
    meal = _meal_label(args, conflict["meal"]) if conflict.get("meal") else ""
    other = [_meal_label(args, f"{t['date']}/{t['slot']}") for t in conflict.get("other_times", ())][:4]
    if code == "fixed_closed":
        return _t(args, "trip_fixed_closed", shop=shop, meal=meal), other
    if code == "fixed_clash":
        return _t(args, "trip_fixed_clash", shop=shop, meal=meal, other=conflict["with"]), []
    if code == "meal_empty":
        reason = "failed" if conflict["reason"] in _NOT_CHECKED else conflict["reason"]
        return _t(args, "trip_empty_" + reason, meal=meal), []
    if code == "no_seat_listed":
        times = conflict["times"][:5]
        why = conflict.get("seat")
        text = _t(args, "trip_no_seat_times" if times else _NO_SEATS.get(why, "trip_no_seat"), shop=shop, meal=meal, times="・".join(times))
        wait = [] if why in _NO_WAIT else [option for option in (_wait_option(args, shop, conflict.get("meal_stop")),) if option]
        return text, [*times, *wait, *conflict.get("backups", ())]
    if code == "wish_not_placed":
        key = {"no_meal_free": "trip_wish_no_meal", "closed": "trip_wish_closed"}.get(conflict["reason"], "trip_wish_others")
        return _t(args, key, shop=shop), other
    if code == "shop_not_found":
        return _t(args, "trip_not_found", shop=shop), [place["name"] for place in conflict["possible"]]
    if code == "several_branches":
        return _t(args, "trip_branches", shop=shop, used=conflict["used"]), [place["name"] for place in conflict["choices"]]
    if code == "diet_risk":
        return _t(args, "trip_diet", shop=shop, found=_found(args, conflict["found"])), []
    return _t(args, "trip_not_checked", shop=shop), []


def _brief(args, found, meals):
    seats = sum(meal["seat"] == "open" for meal in meals)
    lines = [_t(args, "trip_sum", days=len(found["days"]), filled=len(meals), seats=seats)]
    lines += [_t(args, "trip_moved_" + c["reason"], shop=c["shop"], before=_meal_label(args, c["from"]), after=_meal_label(args, c["to"]))
              for c in found["changes"]]
    if "party" in found["assumed"]:
        lines.append(_t(args, "trip_assumed_party"))
    if any(path.endswith(".time") for path in found["assumed"]):
        lines.append(_t(args, "trip_assumed_time"))
    if found["no_position"]:
        lines.append(_t(args, "trip_no_position", names="、".join(found["no_position"])))
    return [*lines, _t(args, "trip_estimate")]


def render_itinerary(args, found):
    """Write the cards and return what the host needs to show and to act on a tap."""
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cards = []
    for number, day in enumerate(found["days"], 1):
        path = out / f"itinerary-day-{number}.html"
        path.write_text(render_day(args, number, day), encoding="utf-8")
        cards.append(str(path))
    meals = [stop for day in found["days"] for stop in day["stops"] if stop["kind"] == "meal"]
    names = {meal["id"]: [b["name"] for b in meal["backups"]] for meal in meals}
    by_id = {meal["id"]: meal for meal in meals}
    problems = []
    for conflict in found["conflicts"]:
        text, options = _problem(args, {**conflict, "backups": names.get(conflict.get("meal"), []),
                                        "meal_stop": by_id.get(conflict.get("meal"))})
        problems.append({"code": conflict["code"], **{k: conflict[k] for k in ("meal", "shop") if conflict.get(k)}, "text": text,
                         **({"options": _unique(options)} if options else {})})
    bookable = [meal for meal in meals if meal.get("booking") and meal["source"] != "fixed" and meal["seat"] in ("open", "not_checked")]
    bookable = sorted(sorted(bookable, key=lambda meal: meal["seat"] != "open")[:MEAL_OPTIONS], key=lambda meal: meal["id"][:10] + meal["time"])
    options = [{"label": _t(args, "trip_book", meal=_meal_label(args, meal["id"]), shop=meal["name"]), "booking": meal["booking"]}
               for meal in bookable]
    return {"status": found["status"], "cards": cards, "brief": _brief(args, found, meals), "conflicts": problems,
            "options": [*options, {"label": _t(args, "trip_change")}] if meals else options,
            **({"saved_needs": found["saved_needs"]} if found.get("saved_needs") else {}), "timings_s": found["timings_s"]}


def maps_link(place):
    """A Google Maps search that needs no request: coordinates when known, else name and address."""
    geo = place.get("geo") or {}
    if geo.get("lat") is not None and geo.get("lng") is not None:
        query = f"{geo['lat']},{geo['lng']}"
    else:
        query = " ".join(str(value) for value in (place.get("name"), place.get("address")) if value)
    return "https://maps.google.com/?q=" + urllib.parse.quote_plus(query)


def _seat_text(args, seat):
    return _t(args, _SEATS[seat]) if seat in _SEATS else seat


def _markdown(args, found):
    lines = [f"# {found.get('title') or _t(args, 'trip_day', n=1)}", ""]
    meals, travel = 0, False
    reasons = {conflict["meal"]: conflict.get("reason") for conflict in found.get("conflicts", ())
               if conflict.get("code") == "meal_empty" and conflict.get("meal")}
    for day in found["days"]:
        lines += [f"## {_day_label(args, day['date'])}", ""]
        first = True
        for stop in day["stops"]:
            if stop.get("travel"):
                travel = True
                lines.append(_t(args, "trip_leg_" + stop["travel"]["mode"], n=stop["travel"]["minutes"]))
            if stop["kind"] == "meal":
                meals += 1
                name = f"[{stop['name']}]({stop['url']})" if stop.get("url") else stop["name"]
                lines.append(f"- {stop['time']} {_t(args, _SLOTS[stop['slot']])} {name}")
                if stop.get("address"):
                    lines.append(f"  {stop['address']}")
                lines.append(f"  {_t(args, 'trip_maps')}: {maps_link(stop)}")
                lines.append(f"  {_seat_text(args, stop['seat'])}")
            else:
                name = stop["name"]
                if stop["kind"] == "base":
                    name = _t(args, "trip_from" if first else "trip_back", name=name)
                clock = f"{stop['time']} " if stop.get("time") else ""
                lines.append(f"- {clock}{name}")
            first = False
        if day["empty_meals"]:
            lines += ["", _t(args, "trip_export_unplaced")]
            for meal in day["empty_meals"]:
                reason = reasons.get(meal["id"])
                reason = "failed" if reason in _NOT_CHECKED else reason
                slot = _t(args, _SLOTS[meal["slot"]])
                text = _t(args, "trip_empty_" + reason, meal=slot) if reason else f"{slot}: {_t(args, 'trip_empty')}"
                lines.append(f"- {text}")
        lines.append("")
    if travel:
        lines.append(_t(args, "trip_estimate"))
    lines.append(_t(args, "trip_export_seat_note"))
    return "\n".join(lines).rstrip() + "\n", meals


def _kml(found):
    folders, missing, meals = [], [], 0
    title = sx.escape(str(found.get("title") or "tabetai itinerary"))
    for day in found["days"]:
        pins = []
        for stop in day["stops"]:
            if stop["kind"] != "meal":
                continue
            geo = stop.get("geo") or {}
            if geo.get("lat") is None or geo.get("lng") is None:
                missing.append(stop["name"])
                continue
            meals += 1
            name = sx.escape(f"{day['date']} {stop['time']} {stop['name']}")
            url = sx.escape(str(stop.get("url") or ""))
            pins.append(f"<Placemark><name>{name}</name><description>{url}</description>"
                        f"<Point><coordinates>{geo['lng']},{geo['lat']},0</coordinates></Point></Placemark>")
        folders.append(f"<Folder><name>{sx.escape(day['date'])}</name>{''.join(pins)}</Folder>")
    body = ('<?xml version="1.0" encoding="UTF-8"?>'
            '<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>'
            + title + "</name>" + "".join(folders) + "</Document></kml>")
    return body, meals, missing


def export_itinerary(args, found):
    """Write the saved trip for the user to keep. Markdown lists every stop; KML pins meals that have a position."""
    path = os.path.abspath(os.path.expanduser(args.out))
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    if args.format == "md":
        text, meals = _markdown(args, found)
        missing = None
    else:
        text, meals, missing = _kml(found)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return {"file": path, "format": args.format, "meals": meals, **({"missing_geo": missing} if missing is not None else {})}


def _place_and_kind(args, stop):
    """The station and the kinds of food in the reader's language, for people who read Chinese as the listing has them."""
    if _lang(args) == "zh-TW":
        return stop["area_genre"]
    _, found, kind = stop["area_genre"].rpartition("/")
    kind = kinds_text(kind, _lang(args), lambda word: _translate_text(word, _lang(args))) if found else ""
    return " · ".join(part for part in (place_label(stop, _lang(args)), kind) if part)


def share_itinerary(args, found):
    """Paste-ready trip text. Only the allowlisted fields, and only sights among the stops that are not meals."""
    lines, maps = [], []
    if found.get("title"):
        lines += [found["title"], ""]
    for day in found["days"]:
        lines.append(_day_label(args, day["date"]))
        for stop in day["stops"]:
            if stop["kind"] == "base" or (stop["kind"] == "anchor" and stop.get("type") != "sight"):
                continue
            if stop["kind"] == "meal":
                lines.append(f"{stop['time']} {_t(args, _SLOTS[stop['slot']])} {stop['name']}")
                if stop.get("area_genre"):
                    lines.append(_place_and_kind(args, stop))
                if stop.get("address"):
                    lines.append(stop["address"])
                if stop.get("url"):
                    lines.append(stop["url"])
                link = maps_link(stop)
                lines.append(link)
                maps.append(link)
            else:
                clock = f"{stop['time']} " if stop.get("time") else ""
                lines.append(f"{clock}{stop['name']}")
                link = maps_link(stop)
                lines.append(link)
                maps.append(link)
        lines.append("")
    return {"text": "\n".join(lines).strip() + "\n", "maps": maps}
