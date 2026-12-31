"""Cross-provider single-venue booking availability and plan comparison."""

import re
from argparse import Namespace
from statistics import median
from threading import Condition, Thread
from time import monotonic

from tabetai.domain.local_calendar import destination_for, market_of
from tabetai.domain.platforms import DEFAULT, MAP_SOURCE
from tabetai.application.integration.records import (
    booking_record,
    plans_from_check,
    record,
)
from tabetai.application.integration.seat_grid import SeatGrid
from tabetai.application.integration.venue_lookup import confirmed_match, linked_match
from tabetai.domain.booking_points import points
from tabetai.domain.course_rules import eligible_plans
from tabetai.domain.name_match import BRANCH, CLOSE, OTHER, SAME, common, judge, telling, words_of
from tabetai.domain.street_address import same_vietnamese_door
from tabetai.domain.values import utc_now_iso
from tabetai.domain.venue import SAME_SPOT_M, distance_m, identity_conflict, names, related_names, same_listing, same_phone, similar_name, without_accents
from tabetai.domain.venue_data import combine
from tabetai.ports.catalog import SearchQuery


# Seconds from the start: with a seat found the others get the first, without one the second.
# The last two are the same for a platform that already has the restaurant: its answer is about this place for sure.
PATIENCE_S = (8, 15, 15, 20)
OWN_SITE = "official_site"


def _gather(names, check, patience, required=(), found=None):
    """Answers in the order of `names`. A platform out of time is `late`, which says nothing about its seats.

    `required` platforms are always waited for: the user asked about them, or they say which place this is.
    `found` holds the page of each platform that has the restaurant, as soon as it is known."""
    found = {} if found is None else found
    answers, changed, started = {}, Condition(), monotonic()

    def run(name):
        answer = check(name)
        with changed:
            answers[name] = answer
            changed.notify_all()

    for name in names:
        # A daemon thread cannot hold the finished answer back.
        Thread(target=run, args=(name,), daemon=True).start()
    with changed:
        while len(answers) < len(names):
            left = None
            if all(name in answers for name in required):
                seat = any(result.get("slot_available") for _, result, _, _ in answers.values())
                near = any(name in found for name in names if name not in answers)
                left = started + (patience[-2:] if near else patience)[0 if seat else 1] - monotonic()
                if left <= 0:
                    break
            changed.wait(left)
        return [answers.get(name) or (name, {"status": "error", "provider": name, "state": "late",
                                             "error": "No answer in time. This does not mean full. The same comparison again may reach it.",
                                             **({"url": found[name]} if name in found else {}), "slots": [], "plans": []}, None, None)
                for name in names]


def _summarize_check(pname: str, url: str | None, checked: dict) -> dict:
    slots = checked.get("slots")
    if slots is None:
        slots = checked.get("available_times") or []
    return {
        "status": "ok",
        **{k: checked[k] for k in ("reason", "availability_reason", "read_failed", "course_required", "to_confirm", "open_until", "day_states", "day_offers", "booking_limits", "public_seats") if checked.get(k)},
        "provider": pname,
        "url": url or checked.get("form_url"),
        "form_url": checked.get("form_url"),
        "availability_status": checked.get("availability_status"),
        "slot_available": checked.get("slot_available"),
        "date_available": checked.get("date_available"),
        "slots": slots,
        **(
            {
                "calendar_mark": checked["calendar_mark"],
                "calendar_mark_meaning": checked.get("calendar_mark_meaning"),
            }
            if checked.get("calendar_mark")
            else {}
        ),
        "plans": plans_from_check(checked),
        "reserve_limits": (checked.get("form") or {}).get("reserve_limits") or [],
        "note": checked.get("note"),
    }


def _keywords(target, area=None):
    """The name, then its Japanese part when a page joins two spellings: no list has both together.

    Last the brand without its district and branch: a list may know 博多かんべえ 祇園邸 only as かんべえ."""
    name = next(iter(names(target)), target["name"])
    if "／" in name:  # Ikyu adds the hotel, and often the kind before the name: 鉄板焼 五山望／ホテル
        own = name.split("／")[0].strip()
        quoted = re.findall(r"「([^」]+)」", own)
        own = quoted[0] if len(quoted) == 1 else own
        return list(dict.fromkeys(word for word in (own, own.split()[-1] if own else "") if len(word) >= 2)) or [name]
    words = name.split()
    japanese = " ".join(w for w in words if re.search(r"[぀-ヿ㐀-鿿]", w))
    joined = japanese and re.search(r"[A-Za-z]{2}", name) and japanese != name
    brand = (japanese if joined else name).split()[0]
    brand = brand.removeprefix(area or "") or brand
    found = [name, japanese] if joined else [name]
    return found + [brand] if len(brand) >= 3 and brand not in found else found


def _find_match(target: dict, cat, area: str | None, locale: str) -> dict | None:
    lookup = getattr(cat, "venue_candidates", None)
    for keyword in _keywords(target, area):
        query = SearchQuery(area=area, keyword=keyword, locale=locale, limit=5)
        rows = lookup(target, query) if callable(lookup) else cat.search(query)
        match = confirmed_match(target, rows, cat, locale, identity_limit=5)
        if match or rows or callable(lookup):  # a second search is only for a name nobody lists
            return match
    return None


def _own_bar(place, row):
    """Whether one name is the other with only "Bar" or "Lounge" after it: a restaurant and its bar sell their own tables."""
    a, b = sorted((_words(one.get("name") or "") for one in (place, row)), key=len)
    return bool(a) and len(b) == len(a) + 1 and b[:-1] == a and b[-1] in ("bar", "lounge")


_ONE_DOOR_M = 15
_ONE_PLOT_M = 300
_ONE_DISTRICT_M = 2000
_OTHER_CITY_M = 100_000


def _same_abroad(place, row):
    """The same restaurant outside Japan. Two pages that name one Google place need no other proof."""
    pid = place.get("google_place_id")
    if pid and pid == row.get("google_place_id"):
        return True
    if _own_bar(place, row) and not same_phone(place.get("telephone"), row.get("telephone")):
        return False
    if same_listing(place, row):
        return True
    # "Morton's The Steakhouse" and "Morton's The Steakhouse - Hong Kong" on one spot, each with its own spelling of the address.
    phones = place.get("telephone"), row.get("telephone")
    apart = distance_m(place.get("geo"), row.get("geo"))
    if _doors(place) & _doors(row) and any(_main_part(a, b, f"{place.get('address')} {row.get('address')}", whole=True)
                                           for a in names(place) for b in names(row)):
        return True  # "Four Seasons Hong Kong - Lung King Heen" at 8 Finance St
    if (place.get("market") or row.get("market")) == "VN" and same_vietnamese_door(place.get("address"), row.get("address")) and any(
            _begins(a, b) or _main_part(a, b, f"{place.get('address')} {row.get('address')}") for a in names(place) for b in names(row)):
        return True
    spots = [{k: v for k, v in one.items() if k not in ("address", "address_ko")} for one in (place, row)]
    plots = [set(re.findall(r"(?<![\d/])\d+/\d+(?![\d/])", one.get("address") or "")) for one in (place, row)]
    if (plots[0] & plots[1] and apart is not None and apart <= _ONE_PLOT_M and (not all(phones) or same_phone(*phones))
            and not identity_conflict(*spots) and any(_begins(a, b) for a in names(place) for b in names(row))):
        return True  # "21/100 South Sathon Road": a hotel is large, and each site puts its pin elsewhere on it
    alike = any(_core(a) == _core(b) for a in names(place) for b in names(row))
    if apart is None or apart > SAME_SPOT_M or identity_conflict(*spots):
        # Some lists give the middle of the district. One phone and one name are the better proof.
        return alike and all(phones) and same_phone(*phones) and apart is not None and apart <= _ONE_DISTRICT_M
    if apart <= _ONE_DOOR_M and alike:
        return True  # a platform may print the phone of its own call centre
    return ((not all(phones) or same_phone(*phones)) and any(_begins(a, b) for a in names(place) for b in names(row)))


def _begins(a, b):
    """Whether one name is the other with more words after it. A single word is too little for that."""
    pairs = (sorted((read(label) for label in (a, b)), key=len) for read in (_core, _words))  # with and without "@ Sample Hotel"
    return any(a == b or len(a) > 1 and b[:len(a)] == a for a, b in pairs)


def _core(name):
    """The words of a name without the place after "@" or "at" and, for "Sample Bar & Restaurant", without the words for its kind."""
    words = _words(re.split(r"\s(?:@|at)\s", name, flags=re.I)[0])
    kept = words
    while kept and _KIND & set(words) and kept[-1] in _KIND_WORDS:
        kept = kept[:-1]
    while kept and kept[0] in _KIND:
        kept = kept[1:]
    return kept or words


_KIND = {"restaurant", "restaurante", "ristorante"}
_KIND_WORDS = _KIND | {"and", "bar", "bistro", "cafe", "grill", "kitchen", "lounge", "tapas"}


def _doors(row):
    """House numbers with the word after them: "8 Finance St" gives "8 finance"."""
    words = _words(row.get("address") or "")
    return {(a, b) for a, b in zip(words, words[1:]) if a.isdigit() and len(b) >= 4 and b.isalpha() and b not in ("floor", "level")}


def _main_part(a, b, addresses, whole=False):
    """Whether the names share a part between dashes and every part after it only tells where the place is.

    "Bếp Đài Loan - Yeshi Fusion - Thảo Điền" is "Yeshi Fusion", but "Hotel - Benkay" is not "Hotel - Hiroba".
    `whole`: the parts before it have to tell where the place is too."""
    here = set(_words(addresses))
    a, b = ([_words(part) for part in re.split(r"\s+[-–—|]\s+", label)] for label in (a, b))
    return any(len(part) > 1 and part in b and all(
        set(rest) <= here for rest in (*a[i + 1:], *b[b.index(part) + 1:], *((*a[:i], *b[:b.index(part)]) if whole else ())))
               for i, part in enumerate(a))


def _words(text):
    return re.findall(r"\w+", without_accents(text))


_BRANCH = "Use a specific restaurant URL to confirm the branch"


def _near_name(a, b):
    """Whether every word of one name is in the other, or both begin and end alike: 薄多義 手工披薩 微風南山店, 薄多義 Bite2Eat 微風南山店."""
    a, b = sorted((_core(label) for label in (a, b)), key=len)
    if len(a) == 1:
        return a == b
    return set(a) <= set(b) or a[0] == b[0] and a[-1] == b[-1] and len(a[0]) >= 3 and not (a[0] + a[-1]).isascii()


def _in_another_city(cat, row, area, market, locale):
    """Whether a map answered with a namesake far away: a name in Rome that it only knows in Cesena."""
    if not area or not row.get("geo") or " ".join(_words(area)) in " ".join(_words(row.get("address") or "")):
        return False
    try:
        spots = [one["geo"] for one in cat.search(SearchQuery(area=area, market=market, locale=locale, limit=10)) if one.get("geo")]
    except (OSError, RuntimeError, ValueError):
        return False
    center = {key: median(spot[key] for spot in spots) for key in ("lat", "lng")} if spots else None
    return (distance_m(row["geo"], center) or 0) > _OTHER_CITY_M


def _named_abroad(cat, name, area, market, locale):
    """The one place of this name. Several are named in the error, for the caller to choose from."""
    rows = cat.search(SearchQuery(area=area, keyword=name, market=market, locale=locale, limit=5))
    plausible = [row for row in rows if similar_name(row.get("name"), name)]
    if not plausible:
        near = [row for row in rows if _near_name(row.get("name") or "", name)]
        plausible = near if len(near) == 1 else []
    if not plausible and name.isascii() and locale not in (None, "en"):  # "Woohana" is 우하나 in the other lists
        plausible = [row for row in cat.search(SearchQuery(area=area, keyword=name, market=market, locale="en", limit=5))
                     if similar_name(row.get("name"), name)]
    if not plausible:  # a list may print the name in the local script. The page has the other one
        pages = [{**cat.detail(row["url"], locale), "url": row["url"], "venue_alias": row["name"]} for row in rows[:2]]
        plausible = [page for page in pages if similar_name(page.get("name"), name)]
    exact = [row for row in plausible if row["name"].casefold() == name.casefold()] or [
        row for row in plausible if _core(row["name"]) == _core(name)]  # "Restaurant Sample" for "Sample", not "Sample East"
    if len(found := exact if len(exact) == 1 else plausible) == 1 and not exact:
        fit = judge(name, found[0]["name"], found[0].get("address"), area, market)
        if fit == OTHER:
            raise _which(f"Restaurant {name!r} was not found", rows)
        if fit == CLOSE and len(rows) > 1 and common(name, area, [found[0]["name"]]):
            raise _which(_BRANCH, found)  # "Pasta & Espresso Corner" for "Espresso". A map with one answer is sure of it
    if len(found) == 1:
        if not _in_another_city(cat, found[0], area, market, locale):
            return found[0]
        found = plausible = []
    raise _which(_BRANCH if found else f"Restaurant {name!r} was not found", plausible or rows)


def _which(message, rows):
    """The error that names the places to choose from."""
    error = ValueError(message)
    error.payload = {"error": message, "places": [{key: row.get(key) for key in ("name", "address", "url")} for row in rows],
                     "next_step": "Run it again with --url of the right one and the same --area. Ask the user only when the "
                                  "address does not settle it. No match here is not proof of no seats."}
    return error


_ASK_S = 8
_ENOUGH = 3  # sources that answered about a name and know no second place of it


def _agreed(name, area, providers, primary, locale, market, on_map=()):
    """({platform: its page}, how its name fits, platforms that answered, whether all did) for a name that the map does
    not know, or None. `on_map` are the names that the map gave instead. The fullest page comes first.

    Every platform is asked for the name. Pages that are proven to be one place speak for each other. Two places of
    this name are for the user to choose from."""
    seen = list(on_map)

    def ask(pname):
        catalog = providers[pname][0]
        try:
            look = getattr(catalog, "by_name", None) or catalog.search
            rows = look(SearchQuery(area=area, keyword=name, locale=locale, limit=5, market=market))
            seen.extend(row.get("name") or "" for row in rows)
            rows = [row for row in rows if similar_name(row.get("name"), name)]
            rows = [row for row in rows if _words(row["name"]) == _words(name)] or rows
            pages = [{**row, **{k: v for k, v in catalog.detail(row["url"], locale).items() if v not in (None, "", [], {})},
                      "url": row["url"], "listed": row["name"]} for row in rows[:3]]
        except (OSError, RuntimeError, ValueError):
            pages = None  # it may know another place of this name
        return pname, {}, pages, None

    asked = [p for p, (catalog, _) in providers.items() if p != primary and callable(getattr(catalog, "search", None))]
    answers = _gather(asked, ask, (_ASK_S, _ASK_S))
    found = [(pname, page) for pname, _, pages, _ in answers for page in pages or ()
             if judge(name, page["listed"], page.get("address"), area, market) != OTHER]
    facts = [sum(bool(page.get(key)) for key in ("address", "telephone", "geo")) for _, page in found]
    if any(facts):  # a page without any of them can neither prove nor deny
        found = [one for one, count in zip(found, facts) if count]
    places = []
    for pname, page in found:
        place = next((place for place in places if any(_same_abroad(known, page) for _, known in place)), None)
        if place is None:
            places.append(place := [])
        place.append((pname, page))
    named = [place for place in places if any(_words(page["listed"]) == _words(name) for _, page in place)]
    places = named if len(named) == 1 else places
    if len(places) > 1:
        raise _which(_BRANCH, [place[0][1] for place in places])
    if not places:
        return None
    lead = max(places[0], key=lambda one: sum(bool(one[1].get(key)) for key in ("address", "telephone", "geo")))
    fit = judge(name, lead[1]["listed"], lead[1].get("address"), area, market)
    if common(name, area, [one for one in seen if one not in {page["listed"] for _, page in places[0]}]):
        fit = None  # "Espresso": many places have this word
    told = [pname for pname, _, pages, _ in answers if pages is not None]
    return dict([lead, *(one for one in places[0] if one[0] != lead[0])]), fit, told, len(told) == len(answers)


def _on_the_map(page, cat, area, market, locale):
    """The map's row for a place that a platform describes, under whatever name the map has for it."""
    try:
        rows = cat.search(SearchQuery(area=area, keyword=" ".join(filter(None, (page["name"], page.get("address")))),
                                      market=market, locale=locale, limit=5))
    except (OSError, RuntimeError, ValueError):
        return None
    return next((row for row in rows if _same_abroad(page, row)), None) or next(
        (row for at, row in enumerate(rows[:3]) if _described(page, row, first=at == 0)), None)


def _described(page, row, first=True):
    """Whether the map's answer to a name and address is that place, although the names are too different to compare.

    With one phone, one word of the name is enough: "樣本飯店 GUSTO 義大利餐廳" is "Gusto Italian Restaurant". Without a
    phone, or below the first answer, all the words of one name have to be in the other. Words of the address, of a hotel and for a kind do not count."""
    apart = distance_m(page.get("geo"), row.get("geo"))
    phones = page.get("telephone"), row.get("telephone")
    if apart is None or apart > SAME_SPOT_M or all(phones) and not same_phone(*phones) or _own_bar(page, row):
        return False
    here = set(_words(f"{page.get('address')} {row.get('address')}")) | _KIND_WORDS
    a, b = ([word for word in _core(one["name"]) if word not in here and not _HOTEL.search(word)] for one in (page, row))
    in_b, in_a = ([word in "".join(other) for word in own if len(word) > 3 or not word.isascii()] for own, other in ((a, b), (b, a)))
    enough = any if first and all(phones) else all
    return bool(in_b and enough(in_b) or in_a and enough(in_a))


_HOTEL = re.compile(r"hotel|飯店|酒店|호텔|โรงแรม")


def _witness(target, name, cat, area, market, locale):
    """What a catalog without tables knows of a place: (its page of this very place, its page of another place of this name)."""
    look = getattr(cat, "by_name", None) or cat.search
    rows = look(SearchQuery(area=area, keyword=name, market=market, locale=locale, limit=5))
    alike = [row for row in rows if similar_name(row.get("name"), name) or related_names(target, row)][:3]
    same = other = None
    for row in alike or rows[:1]:
        known = getattr(cat, "identity", None)
        facts = known(row, locale) if callable(known) else cat.detail(row["url"], locale)
        page = {**row, **{key: value for key, value in facts.items() if value not in (None, "", [], {})}, "url": row["url"]}
        if _same_abroad(target, page) or _described(target, page) or row is rows[0] and _in_other_letters(target, page):
            same = same or page
        elif _words(page["name"]) == _words(name) and _ONE_PLOT_M < (distance_m(target.get("geo"), page.get("geo")) or 0) < _OTHER_CITY_M:
            other = other or page
    return same, other


def _in_other_letters(place, row):
    """Whether the first answer to a name is on the same spot under a name that cannot be compared: Sample Bistro, 샘플 비스트로."""
    latin = [bool(re.search("[a-z]", " ".join(_words(one["name"])))) for one in (place, row)]
    apart = distance_m(place.get("geo"), row.get("geo"))
    return latin[0] != latin[1] and apart is not None and apart <= SAME_SPOT_M


def _find_abroad(target, cat, area, market, locale):
    """The platform's page of this restaurant, by its own way to find a known place, else by name."""
    if callable(own := getattr(cat, "counterpart", None)):
        found = own(target, market, locale)
        if found and found.get("url"):
            return found
    if not callable(getattr(cat, "search", None)):
        return None  # only a known link leads there
    known = list(dict.fromkeys(filter(None, (target["name"], *names(target)))))
    core = " ".join(_core(target["name"]))
    for name in (known if len(known) > 1 or core == " ".join(_words(target["name"])) else [*known, core])[:2]:
        look = getattr(cat, "by_name", None) or cat.search  # its own search by name, without the lists of the area
        rows = look(SearchQuery(area=area, keyword=name, market=market, locale=locale, limit=10))
        if found := [row for row in rows if _same_abroad(target, row)]:
            return next((row for row in found if _core(row["name"]) == _core(target["name"])), found[0])  # not "Caprice" for "Caprice Bar"
        # A list may leave out the address. The page of a place with this name has it.
        for row in [row for row in rows if related_names(target, row) or _core(row["name"]) == _core(target["name"])][:2]:
            page = {**row, **{k: v for k, v in cat.detail(row["url"], locale).items() if v not in (None, "", [], {})}, "url": row["url"]}
            if _same_abroad(target, page):
                return page
    return None


def _stand_in(name, area, providers, primary, locale, market="JP"):
    """The one place of this name on another platform, when the asked page cannot be read.

    The name is all there is, so nothing proves the branch. More than one match proves nothing at all."""
    if not name:
        return None
    for other, (catalog, _) in providers.items():
        if other == primary or not callable(getattr(catalog, "search", None)):
            continue
        try:
            rows = catalog.search(SearchQuery(area=area, keyword=name, locale=locale, limit=5, market=market))
            plausible = [row for row in rows if similar_name(row.get("name"), name)]
            if len(plausible) > 1:
                return None
            if plausible:
                return other, {**plausible[0], **catalog.detail(plausible[0]["url"], locale)}
        except (OSError, RuntimeError, ValueError):
            continue
    return None


def _read_page(venue):
    """The place's page when its booking policy is known, so the check need not read it again."""
    return venue if "reservation_policy" in venue else None


def _ask_phone(catalog, venue, locale):
    """The number from a platform that keeps it on a page of its own."""
    ask = getattr(catalog, "telephone", None)
    try:
        return ask(venue, locale) if callable(ask) else None
    except (OSError, RuntimeError, ValueError):
        return None  # the user still gets the link to that page


def _retry_missing(reads, lookup, target, area, providers, primary_url, check, patience):
    """Retry a clean miss only. Retain refusals, partial failures and all direct matches."""
    main, *others = reads
    if not lookup or not others or main[1]["status"] != "ok":
        return reads, None
    if any(result["status"] != "not_found" for _, result, _, _ in others):
        return reads, None
    started = monotonic()
    try:
        status, links = lookup(target, area, providers, main[0], primary_url)
    except Exception:
        status, links = "failed", {}
    candidates = [p for p, *_ in others if p in links]
    if candidates:
        retries = {row[0]: row for row in _gather(candidates, lambda name: check(name, links[name]), patience)}
        reads = [retries.get(row[0], row) for row in reads]
    return reads, {"status": status, "candidates": candidates, "elapsed_s": round(monotonic() - started, 3)}


def _choice(name, result, checked, args):
    """What differs between platforms for the same seat, or None when this one cannot take it."""
    time, state = getattr(args, "time", None), result["seats"]["state"]
    request = "send_request" in (result.get("to_confirm") or ())
    if not result["seats"].get("checked_at"):
        return None
    # Free that day while nobody could say whether the asked time is. A time known to be full is no choice.
    day_only = bool(time) and not request and state == "day_available" and result.get("slot_available") is not False
    if not (request or day_only) and state not in (("exact_available",) if time else ("day_available", "exact_available")):
        return None
    form = checked.get("form") or {}
    return {
        "provider": name,
        "request": request,
        **({"day_only": True} if day_only else {}),
        "form_url": result["form_url"],
        "login_required": (
            False
            if (form.get("guest_booking_supported") or checked.get("guest_booking")
                or checked.get("account_required") is False)
            else form.get("login_required")
        ),
        "points": points(name, args.people, time),
        **({"course_required": True} if result.get("course_required") else {}),
        **({"cancellation": form["cancel_policy"]} if form.get("cancel_policy") else {}),
        **({"free_until": form["free_cancellation_deadline"]} if result.get("deadline_state") == "open" else {}),
    }


def compare_booking(args, *, providers: dict, primary: str = DEFAULT, link_lookup=None, links=None,
                    patience=PATIENCE_S, witnesses=None, own_site=None) -> dict:
    """Compare availability slots and exclusive plans for one restaurant across providers.

    `links` are pages that an earlier search matched, by provider. They are proven again, without a new search.
    A provider without a check sells no seats: as `primary` it only tells which restaurant this is.
    `witnesses` gives catalogs by name. They are asked only about a place that a single platform knows.
    `own_site` reads the booking pages that the restaurant's own site links to, see `official_check.beside_platforms`."""
    return _BookingComparison(args, providers, primary, link_lookup, links, patience, witnesses, own_site).execute()


class _BookingComparison:
    """State for one compare_booking call. Only values used across stages survive a stage."""

    def __init__(self, args, providers, primary, link_lookup, links, patience, witnesses=None, own_site=None):
        self.args = args
        self.providers = providers
        self.primary = primary
        self.link_lookup = link_lookup
        self.links = links
        self.patience = patience
        self.witnesses = witnesses
        self.own_site = own_site
        self.grid = SeatGrid() if getattr(args, "card", None) else None  # only the card shows them
        self.own = None  # what the booking pages on the restaurant's own site answered
        self.namesakes = []  # other places of the asked name, seen by a witness
        self.pages = {}
        self.agreed = []  # platforms that found the same place by its name alone
        self.found = {}  # their pages, proven to be one place
        self.fit = None  # how the one place found fits the asked name, see `name_match.judge`
        self.told = []  # who answered about this name
        self.all_told = False
        self.described = None  # the platform's page that led to the place on the map
        self.on_map = None  # the map's page of a place that it writes in quite another way

    def execute(self):
        self.identify()
        self.gather()
        self.collect_records()
        self.rank()
        return self.result()

    def identify(self):
        if self.primary not in self.providers:
            raise ValueError(f"Unknown provider: {self.primary}")
        primary_cat, _ = self.providers[self.primary]
        self.args = Namespace(**{**vars(self.args), "people": getattr(self.args, "people", None) or 2})
        self.market = market_of(self.args) or "JP"
        # Abroad the names and addresses are compared, so every page is read in one language.
        self.locale = getattr(self.args, "locale", "tw") if self.market == "JP" else "kr" if self.market == "KR" else "en"
        self.area = getattr(self.args, "area", None)
        url = getattr(self.args, "url", None)
        name = getattr(self.args, "name", None)

        if not url and not name:
            raise ValueError("booking-check --also all needs --url or --name")

        self.lead, self.failure = self.primary, None  # the platform whose page says which restaurant this is
        if url:
            try:
                self.info = primary_cat.detail(url, self.locale)
            except (OSError, RuntimeError) as error:
                self.failure, known = error, getattr(self.args, "place", None)
                # Facts read earlier still prove the same restaurant. A name alone does not.
                found = (None, known) if known else _stand_in(name, self.area, self.providers, self.primary, self.locale, self.market)
                if not found:
                    raise
                self.lead, self.info = found
            self.target = {
                "name": self.info.get("name") or name,
                "address": self.info.get("address"),
                "telephone": self.info.get("telephone"),
                "geo": self.info.get("geo"),
            }
            self.primary_url = self.info.get("url") or url
        elif self.market != "JP":
            try:
                picked, page = _named_abroad(primary_cat, name, self.area, self.market, self.locale), None
            except (OSError, RuntimeError, ValueError) as error:
                # The map may write the name in another way than the platform where the user read it.
                found = None if error.args[:1] == (_BRANCH,) else _agreed(
                    name, self.area, self.providers, self.primary, self.locale, self.market,
                    [place["name"] or "" for place in (getattr(error, "payload", None) or {}).get("places") or ()])
                if not found:
                    raise
                found, self.fit, self.told, self.all_told = found
                if isinstance(error, ValueError):
                    self.told.append(self.primary)  # the map answered too
                else:
                    self.all_told = False
                self.agreed = list(found)
                self.found = found
                page = found[self.agreed[0]]
                picked = _on_the_map(page, primary_cat, self.area, self.market, self.locale)
                if picked and _same_abroad(page, picked):
                    self.described, page = page, None
                else:
                    self.on_map = picked if self.providers[self.primary][1] is None else None
                    self.failure, self.lead, picked = error, self.agreed[0], page
            page = page or primary_cat.detail(picked["url"], self.locale)
            alias = picked["name"] if picked["name"] != page.get("name") else picked.get("venue_alias")
            self.info = {**picked, **{k: v for k, v in page.items() if v not in (None, "", [], {})}, **({"venue_alias": alias} if alias else {})}
            self.target = {key: self.info.get(key) for key in ("name", "address", "telephone", "geo")}
            self.primary_url = picked["url"]
        else:
            rows = primary_cat.search(SearchQuery(area=self.area, keyword=name, locale=self.locale, limit=5))
            if not rows:
                raise ValueError(f"Restaurant {name!r} was not found on {self.primary}")
            plausible = [row for row in rows if similar_name(row.get("name"), name)]
            if len(plausible) != 1:
                raise ValueError("Use a specific restaurant URL to confirm the branch")
            picked = plausible[0]
            self.info = primary_cat.detail(picked["url"], self.locale)
            self.target = {
                "name": self.info.get("name") or picked.get("name") or name,
                "address": self.info.get("address"),
                "telephone": self.info.get("telephone"),
                "geo": self.info.get("geo") or picked.get("geo"),
            }
            self.primary_url = self.info.get("url") or picked["url"]

        self.target.update(
            {key: self.info[key] for key in ("branch", "ward", "floor", "venue_alias", "name_ja") if self.info.get(key)}
        )
        if self.market != "JP":
            self.target.update({key: self.info[key] for key in ("google_place_id", "name_ko", "name_zh", "name_en", "name_th", "address_ko")
                                if self.info.get(key)})
            if self.lead == MAP_SOURCE:
                self.target["google_place_id"] = self.info.get("id")

    def _known_link(self, pname, cat):
        """A page of this platform that an earlier search, or the restaurant's own page, already named."""
        if link := (self.links or {}).get(pname):
            return link
        named = (self.info.get(f"{pname}_url"), self.info.get("official_url"), self.info.get("website")) if self.market != "JP" else ()
        return next((url for url in named if isinstance(url, str) and url.startswith("https://") and cat.restaurant_id(url)), None)

    def _match(self, pname, cat, link):
        known = link or self._known_link(pname, cat)
        if self.market == "JP":
            found = linked_match(self.target, cat, known, self.locale) if known else None
            return found if found or link else _find_match(self.target, cat, self.area, self.locale)
        found = self.found.get(pname) or (linked_match(self.target, cat, known, self.locale, proven=_same_abroad) if known else None)
        found = found or (None if link else _find_abroad(self.target, cat, self.area, self.market, self.locale))
        if not found and not link and self.described:  # the map proved this page, which may say more about the place than the map does
            found = _find_abroad(self.described, cat, self.area, self.market, self.locale)
        return {**found, **self._own_id(cat, found["url"]), "provider": pname, "proven": "page"} if found else None

    def _own_id(self, cat, url):
        """The id that the seat check answers with. Some lists number a place in another way than its link does."""
        return {} if self.market == "JP" else {"id": cat.restaurant_id(url)}

    def _run_one(self, pname, link=None):
        cat, check_fn = self.providers[pname]
        matched = None
        try:
            if self.on_map and pname == self.primary:
                return pname, {"status": "identity_only", "provider": pname, "url": self.on_map["url"], "slots": [], "plans": []}, None, None
            if self.failure and pname == self.primary:
                raise self.failure
            if check_fn is None:
                return pname, {"status": "identity_only", "provider": pname, "url": self.primary_url, "slots": [], "plans": []}, {
                    **self.info, **self.target, "url": self.primary_url}, None
            if pname == self.lead:
                own = pname == self.primary  # a plan id and cookies belong to the page the user asked about
                matched = {**self.info, **self.target, "url": self.primary_url, **self._own_id(cat, self.primary_url)}
                sub = Namespace(
                    url=self.primary_url,
                    venue=_read_page(self.info),
                    provider=pname,
                    date=self.args.date,
                    time=getattr(self.args, "time", None),
                    people=self.args.people,
                    locale=self.locale,
                    calendar=bool(getattr(self.args, "card", None)),
                    plan_id=getattr(self.args, "plan_id", None) if own else None,
                    cookie_file=getattr(self.args, "cookie_file", None) if own else None,
                    cookie_stdin=getattr(self.args, "cookie_stdin", False) if own else False,
                )
            else:
                matched = self._match(pname, cat, link)
                if not matched:
                    return (
                        pname,
                        {"status": "not_found", "provider": pname, "slots": [], "plans": []},
                        None,
                        None,
                    )
                self.pages[pname] = matched["url"]
                # Never forward the selected seller's plan id, cookies or credentials.
                sub = Namespace(
                    provider=pname,
                    url=matched["url"],
                    id=matched.get("id"),
                    venue=_read_page(matched),
                    matched=matched,  # a search may already know what the check would read again
                    date=self.args.date,
                    time=getattr(self.args, "time", None),
                    people=self.args.people,
                    locale=self.locale,
                    calendar=bool(getattr(self.args, "card", None)),
                    plan_id=None,
                )
            started = utc_now_iso()
            checked = dict(check_fn(sub))
            checked.setdefault("checked_at", started)
            if self.grid:
                self.grid.follow(pname, cat, sub, matched, checked)
            return pname, _summarize_check(pname, matched["url"], checked), matched, checked
        except Exception as error:
            status = getattr(error, "code", None) or getattr(error, "status", None)
            state = {401: "refused", 403: "refused", 429: "paused"}.get(status, "failed")
            return (
                pname,
                {
                    "status": "error",
                    "provider": pname,
                    "state": state,
                    "error": str(error),
                    "slots": [],
                    "plans": [],
                },
                matched,
                None,
            )

    def ask_witnesses(self):
        """Ask the other catalogs about a place that one platform has, while the seats are read."""
        alone = len(self.agreed) == 1 and not self.on_map and self.lead != self.primary
        name = getattr(self.args, "name", None)
        # A map gives one "Saffron" where a city has three. Open map data costs one request, so only it is asked then.
        short = (not self.agreed and self.lead == self.primary and self.market != "JP" and name and not getattr(self.args, "url", None)
                 and not getattr(self.args, "place", None) and len(telling(words_of(name), self.area)) == 1)
        if not self.witnesses or not (alone or short):
            return lambda: None
        catalogs = {name: cat for name, cat in self.witnesses().items() if name not in self.providers and (alone or name == "openstreetmap")}
        said = []

        def ask(name):
            try:
                return name, {}, _witness(self.target, self.args.name, catalogs[name], self.area, self.market, self.locale), None
            except (OSError, RuntimeError, ValueError):
                return name, {}, None, None

        def listen():
            for name, _, pages, _ in _gather(list(catalogs), ask, (_ASK_S, _ASK_S)):
                if pages is not None:
                    said.append((name, *pages))

        def done():
            thread.join()
            self.told += [name for name, _, _ in said]
            self.agreed += [name for name, same, _ in said if same and alone]
            self.namesakes = [page for _, _, page in said if page]
        (thread := Thread(target=listen, daemon=True)).start()
        return done

    def _ask_own_site(self, asked):
        """The seats that the restaurant's own site sells, and the pages of `asked` platforms that it links to."""
        place = {**self.info, **self.target, "official_url": self._own_url()}
        args = Namespace(date=self.args.date, time=getattr(self.args, "time", None), people=self.args.people, locale=self.locale)
        try:
            answer, links = self.own_site(args, place, asked)
        except (OSError, RuntimeError, ValueError) as error:
            state = {401: "refused", 403: "refused", 429: "paused"}.get(getattr(error, "code", None), "failed")
            answer, links = {"state": state, "slots": []}, {}
        return OWN_SITE, {"status": "ok", "slot_available": answer.get("slot_available")}, links, answer

    def _own_url(self):
        url = self.info.get("official_url") or self.info.get("website")
        return url if isinstance(url, str) and url.startswith(("https://", "http://")) else None

    def _hear_own_site(self):
        """Take the answer of the own site out of the reads, and use its links where a search missed the platform."""
        _, result, links, answer = self.reads.pop()
        self.own = answer or {"state": result["state"], "slots": []}
        missed = [name for name, found, _, _ in self.reads if found["status"] == "not_found" and name in (links or {})]
        if missed:
            again = {row[0]: row for row in _gather(missed, lambda name: self._run_one(name, links[name]), self.patience)}
            self.reads = [again.get(row[0], row) for row in self.reads]

    def gather(self):
        hear_witnesses = self.ask_witnesses()
        # A platform without a search is asked only when a page of it is known.
        self.ordered = [self.primary, *(p for p, (cat, _) in self.providers.items() if p != self.primary
                                        and (callable(getattr(cat, "search", None)) or self._known_link(p, cat)))]
        own = [OWN_SITE] if self.own_site and self._own_url() else []
        self.reads = _gather([*self.ordered, *own], lambda name: self._ask_own_site(self.ordered) if name == OWN_SITE else self._run_one(name),
                             self.patience, required={self.primary, self.lead}, found=self.pages)
        if own:
            self._hear_own_site()
        self.reads, self.fallback = _retry_missing(self.reads, self.link_lookup, self.target, self.area, self.providers, self.primary_url, self._run_one, self.patience)
        hear_witnesses()

    def collect_records(self):
        self.results, self.records, self.choices = {}, {}, []
        now = utc_now_iso()
        # One restaurant, so any platform's number will do. Only without one is another page read.
        phone = next((m["telephone"] for _, _, m, _ in self.reads if m and m.get("telephone")), self.target.get("telephone"))
        for name, result, matched, checked in self.reads:
            self.results[name] = result
            if not matched:
                continue
            source = record(matched, {}, name, self.args)
            if checked is None:
                source["state"] = result.get("state", "ok")
            else:
                source["id"] = source.get("id") or checked.get("id") or checked.get("rst_id")
                source = booking_record(source, checked, self.args, now)
                result["raw_plan_count"] = (checked.get("form") or {}).get("raw_plan_count", len(result["plans"]))
                result["plans"] = eligible_plans(
                    result["plans"], self.args.date, getattr(self.args, "time", None), self.args.people, market=destination_for(self.args)
                )
                if "phone" in result.get("to_confirm", ()):
                    phone = phone or _ask_phone(self.providers[name][0], matched, self.locale)
                    page = checked.get("telephone_url")
                    result.update({"telephone": phone} if phone else {"telephone_url": page} if page else {})
                observed = source["seat_observation"]
                result["seats"] = observed
                result["deadline_state"] = source["rules"].get("deadline_state", "unknown")
                if "checked_at" not in observed:
                    result.update(plans=[], form_url=None, reserve_limits=[], to_confirm=[], raw_plan_count=0)
                    for key in ("calendar_mark", "calendar_mark_meaning", "open_until", "course_required"):
                        result.pop(key, None)
                if observed["state"] in ("not_checked", "failed", "unsupported"):
                    result.update(
                        slots=[], slot_available=None, date_available=None, availability_status=observed["state"]
                    )
                self.choices.append(_choice(name, result, checked, self.args))
            self.records[name] = source

    def rank(self):
        if self.lead is None:
            self.lead = next(iter(self.records), None)
            if self.lead is None:
                raise self.failure
        main = self.records.pop(self.lead)
        self.data = combine(main, self.records.values())
        self.data["offers"] = [offer for offer in self.data["offers"] if self.providers[offer["provider"]][1]]
        for name in self.records.keys() - self.data["sources"].keys():
            self.results[name] = {"status": "not_found", "provider": name, "slots": [], "plans": []}
        self.add_own_site()
        # A seat for sure comes before a request, one without a course before one that needs it, an unconfirmed time last.
        self.choices = sorted((c for c in self.choices if c and self.results[c["provider"]]["status"] == "ok"),
                         key=lambda c: (c.get("day_only", False), c["request"], c.get("course_required", False)))
        eligible = {"exact_available"} if getattr(self.args, "time", None) else {"day_available", "exact_available"}
        self.available = {offer["provider"] for offer in self.data["offers"] if offer["seats"]["state"] in eligible}
        self.available |= {name for name, result in self.results.items() if result.get("own_site") and result["seats"]["state"] in eligible}

    def add_own_site(self):
        """Put the booking system of the own site beside the platforms, under its own name."""
        name = (self.own or {}).get("system")
        if not name or name in self.ordered or not self.own.get("form_url"):
            return
        state = "not_checked" if self.own["state"] == "seats_not_read" else self.own["state"]
        self.ordered.append(name)
        self.results[name] = result = {
            "status": "ok", "provider": name, "own_site": True, "plans": [],
            **{key: self.own[key] for key in ("url", "form_url", "slots", "slot_available", "match", "to_confirm", "course_required", "house_rules") if self.own.get(key) is not None},
            "seats": {"state": state, **({"checked_at": self.own["checked_at"]} if self.own.get("checked_at") else {})},
        }
        self.choices.append(_choice(name, result, self.own, self.args))

    def only_one(self):
        """Whether a place that a single source has is the asked one: its name fits, and enough others know no other place.

        A name that adds a part of its own address may be one branch of several, so more sources have to have answered."""
        return self.fit == SAME and (self.all_told or len(self.told) >= _ENOUGH) or self.fit == BRANCH and len(self.told) >= _ENOUGH

    def _worth_a_card(self):
        """Whether two platforms may have something to show: a seat for the visit, or an answer with one near it."""
        told = [name for name, result in self.results.items() if result.get("public_seats") or result.get("day_states")]
        return len({*(choice["provider"] for choice in self.choices), *self.grid.answered(), *told}) > 1

    def result(self):
        # Every platform that has this very place speaks for it. Two of them prove what one name alone does not.
        if self.agreed:
            self.agreed += [name for name, result in self.results.items() if result["status"] in ("ok", "identity_only") and name not in self.agreed]
        proven = not self.namesakes and (len(self.agreed) > 1 or self.only_one() or not self.failure) or getattr(self.args, "place", None)
        return {
            **(
                {
                    "link_fallback": {
                        **self.fallback,
                        "matched": [p for p in self.fallback["candidates"] if self.results[p]["status"] == "ok"],
                    }
                }
                if self.fallback
                else {}
            ),
            "identity": (
                {
                    "confirmed": False,
                    "source": self.lead,
                    "note": "There are several places of this name. Show the user their addresses and ask which one is meant before any booking."
                    if self.namesakes else f"The {self.primary} page could not be read. This place was found on {self.lead} by name alone. "
                    "Show the user its address and ask whether it is the right one before any booking.",
                    **({"places": [{key: page[key] for key in ("name", "address", "url", "credit") if page.get(key)} for page in (self.target | {"url": self.primary_url}, *self.namesakes)]}
                       if self.namesakes else {}),
                }
                if not proven
                else {"confirmed": True, "source": self.lead if self.agreed else "earlier_read" if self.failure else self.primary,
                      **({"agreed": self.agreed} if self.agreed else {})}
            ),
            "venue": {**self.target, **self.data},
            "date": self.args.date,
            "time": getattr(self.args, "time", None),
            "people": self.args.people,
            "available_providers": [name for name in self.ordered if name in self.available],
            "choices": self.choices,
            "not_open_yet": {n: r.get("open_until") for n, r in self.results.items()
                             if r.get("open_until") or r.get("availability_status") == "not_open_yet"},
            "providers": self.results,
            **({"seat_grid": self.grid.collect() if self._worth_a_card() else {}} if self.grid else {}),
            **({OWN_SITE: {"state": self.own["state"], "url": self._own_url()}} if self.own else {}),
        }
