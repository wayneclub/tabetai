"""Cross-provider single-venue booking availability and plan comparison."""

import re
from argparse import Namespace
from threading import Condition, Thread
from time import monotonic

from tabetai.domain.local_calendar import destination_for
from tabetai.domain.platforms import DEFAULT
from tabetai.application.integration.records import (
    booking_record,
    plans_from_check,
    record,
)
from tabetai.application.integration.venue_lookup import confirmed_match, linked_match
from tabetai.domain.booking_points import points
from tabetai.domain.course_rules import eligible_plans
from tabetai.domain.values import utc_now_iso
from tabetai.domain.venue import names, similar_name
from tabetai.domain.venue_data import combine
from tabetai.ports.catalog import SearchQuery


# Seconds from the start: with a seat found the others get the first, without one the second.
PATIENCE_S = (6, 15)


def _gather(names, check, patience, required=()):
    """Answers in the order of `names`. A platform out of time is `late`, which says nothing about its seats.

    `required` platforms are always waited for: the user asked about them, or they say which place this is."""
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
                left = started + patience[0 if seat else 1] - monotonic()
                if left <= 0:
                    break
            changed.wait(left)
        return [answers.get(name) or (name, {"status": "error", "provider": name, "state": "late",
                                             "error": "No answer in time", "slots": [], "plans": []}, None, None)
                for name in names]


def _summarize_check(pname: str, url: str | None, checked: dict) -> dict:
    slots = checked.get("slots")
    if slots is None:
        slots = checked.get("available_times") or []
    return {
        "status": "ok",
        **{k: checked[k] for k in ("reason", "read_failed", "course_required", "to_confirm", "open_until", "day_states") if checked.get(k)},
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


def _stand_in(name, area, providers, primary, locale):
    """The one place of this name on another platform, when the asked page cannot be read.

    The name is all there is, so nothing proves the branch. More than one match proves nothing at all."""
    if not name:
        return None
    for other, (catalog, _) in providers.items():
        if other == primary:
            continue
        try:
            rows = catalog.search(SearchQuery(area=area, keyword=name, locale=locale, limit=5))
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
        "login_required": False if form.get("guest_booking_supported") else form.get("login_required"),
        "points": points(name, args.people, time),
        **({"course_required": True} if result.get("course_required") else {}),
        **({"cancellation": form["cancel_policy"]} if form.get("cancel_policy") else {}),
        **({"free_until": form["free_cancellation_deadline"]} if result.get("deadline_state") == "open" else {}),
    }


def compare_booking(args, *, providers: dict, primary: str = DEFAULT, link_lookup=None, links=None,
                    patience=PATIENCE_S) -> dict:
    """Compare availability slots and exclusive plans for one restaurant across providers.

    `links` are pages that an earlier search matched, by provider. They are proven again, without a new search."""
    return _BookingComparison(args, providers, primary, link_lookup, links, patience).execute()


class _BookingComparison:
    """State for one compare_booking call. Only values used across stages survive a stage."""

    def __init__(self, args, providers, primary, link_lookup, links, patience):
        self.args = args
        self.providers = providers
        self.primary = primary
        self.link_lookup = link_lookup
        self.links = links
        self.patience = patience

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
        self.locale = getattr(self.args, "locale", "tw")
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
                found = (None, known) if known else _stand_in(name, self.area, self.providers, self.primary, self.locale)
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

    def _run_one(self, pname, link=None):
        cat, check_fn = self.providers[pname]
        matched = None
        try:
            if self.failure and pname == self.primary:
                raise self.failure
            if pname == self.lead:
                own = pname == self.primary  # a plan id and cookies belong to the page the user asked about
                matched = {**self.info, **self.target, "url": self.primary_url}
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
                known = (self.links or {}).get(pname)
                matched = linked_match(self.target, cat, link or known, self.locale) if link or known else None
                if not matched and not link:
                    matched = _find_match(self.target, cat, self.area, self.locale)
                if not matched:
                    return (
                        pname,
                        {"status": "not_found", "provider": pname, "slots": [], "plans": []},
                        None,
                        None,
                    )
                # Never forward the selected seller's plan id, cookies or credentials.
                sub = Namespace(
                    provider=pname,
                    url=matched["url"],
                    id=matched.get("id"),
                    venue=_read_page(matched),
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

    def gather(self):
        self.ordered = [self.primary, *(p for p in self.providers if p != self.primary)]
        self.reads = _gather(self.ordered, self._run_one, self.patience, required={self.primary, self.lead})
        self.reads, self.fallback = _retry_missing(self.reads, self.link_lookup, self.target, self.area, self.providers, self.primary_url, self._run_one, self.patience)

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
                source["state"] = result["state"]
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
        for name in self.records.keys() - self.data["sources"].keys():
            self.results[name] = {"status": "not_found", "provider": name, "slots": [], "plans": []}
        # A seat for sure comes before a request, one without a course before one that needs it, an unconfirmed time last.
        self.choices = sorted((c for c in self.choices if c and self.results[c["provider"]]["status"] == "ok"),
                         key=lambda c: (c.get("day_only", False), c["request"], c.get("course_required", False)))
        eligible = {"exact_available"} if getattr(self.args, "time", None) else {"day_available", "exact_available"}
        self.available = {offer["provider"] for offer in self.data["offers"] if offer["seats"]["state"] in eligible}

    def result(self):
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
                    "note": f"The {self.primary} page could not be read. This place was found on {self.lead} by name alone. "
                    "Show the user its address and ask whether it is the right one before any booking.",
                }
                if self.failure and not getattr(self.args, "place", None)
                else {"confirmed": True, "source": "earlier_read" if self.failure else self.primary}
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
        }
