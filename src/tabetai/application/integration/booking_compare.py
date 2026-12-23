"""Cross-provider single-venue booking availability and plan comparison."""

from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor

from tabetai.application.integration.records import (
    booking_record,
    plans_from_check,
    record,
)
from tabetai.application.integration.venue_lookup import confirmed_match
from tabetai.domain.values import utc_now_iso
from tabetai.domain.venue import similar_name
from tabetai.domain.venue_data import combine
from tabetai.ports.catalog import SearchQuery


def _summarize_check(pname: str, url: str | None, checked: dict) -> dict:
    slots = checked.get("slots")
    if slots is None:
        slots = checked.get("available_times") or []
    return {
        "status": "ok",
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


def _find_match(target: dict, cat, area: str | None, locale: str) -> dict | None:
    rows = cat.search(SearchQuery(area=area, keyword=target["name"], locale=locale, limit=5))
    return confirmed_match(target, rows, cat, locale, identity_limit=5)


def compare_booking(args, *, providers: dict, primary: str = "tabelog") -> dict:
    """Compare availability slots and exclusive plans for one restaurant across providers."""
    if primary not in providers:
        raise ValueError(f"Unknown provider: {primary}")
    primary_cat, _ = providers[primary]
    args = Namespace(**{**vars(args), "people": getattr(args, "people", None) or 2})
    locale = getattr(args, "locale", "tw")
    area = getattr(args, "area", None)
    url = getattr(args, "url", None)
    name = getattr(args, "name", None)

    if not url and not name:
        raise ValueError("booking-check --also all needs --url or --name")

    if url:
        info = primary_cat.detail(url, locale)
        target = {
            "name": info.get("name") or name,
            "address": info.get("address"),
            "telephone": info.get("telephone"),
            "geo": info.get("geo"),
        }
        primary_url = info.get("url") or url
    else:
        rows = primary_cat.search(SearchQuery(area=area, keyword=name, locale=locale, limit=5))
        if not rows:
            raise ValueError(f"Restaurant {name!r} was not found on {primary}")
        plausible = [row for row in rows if similar_name(row.get("name"), name)]
        if len(plausible) != 1:
            raise ValueError("Use a specific restaurant URL to confirm the branch")
        picked = plausible[0]
        info = primary_cat.detail(picked["url"], locale)
        target = {
            "name": info.get("name") or picked.get("name") or name,
            "address": info.get("address"),
            "telephone": info.get("telephone"),
            "geo": info.get("geo") or picked.get("geo"),
        }
        primary_url = info.get("url") or picked["url"]

    target.update({key: info[key] for key in ("branch", "ward", "floor") if info.get(key)})

    def _run_one(pname):
        cat, check_fn = providers[pname]
        matched = None
        try:
            if pname == primary:
                matched = {**info, **target, "url": primary_url}
                sub = Namespace(
                    url=primary_url,
                    provider=pname,
                    date=args.date,
                    time=getattr(args, "time", None),
                    people=args.people,
                    locale=locale,
                    plan_id=getattr(args, "plan_id", None),
                    cookie_file=getattr(args, "cookie_file", None),
                    cookie_stdin=getattr(args, "cookie_stdin", False),
                )
            else:
                matched = _find_match(target, cat, area, locale)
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
                    date=args.date,
                    time=getattr(args, "time", None),
                    people=args.people,
                    locale=locale,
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

    ordered = [primary, *(p for p in providers if p != primary)]
    with ThreadPoolExecutor(max_workers=min(len(ordered), 4)) as ex:
        reads = list(ex.map(_run_one, ordered))
    results, records = {}, {}
    now = utc_now_iso()
    for name, result, matched, checked in reads:
        results[name] = result
        if not matched:
            continue
        source = record(matched, {}, name, args)
        if checked is None:
            source["state"] = result["state"]
        else:
            source["id"] = source.get("id") or checked.get("id") or checked.get("rst_id")
            source = booking_record(source, checked, args, now)
            observed = source["seat_observation"]
            result["seats"] = observed
            if observed["state"] in ("not_checked", "failed", "unsupported"):
                result.update(
                    slots=[], slot_available=None, date_available=None, availability_status=observed["state"]
                )
        records[name] = source
    main = records.pop(primary)
    data = combine(main, records.values())
    for name in records.keys() - data["sources"].keys():
        results[name] = {"status": "not_found", "provider": name, "slots": [], "plans": []}
    eligible = {"exact_available"} if getattr(args, "time", None) else {"day_available", "exact_available"}
    available = {offer["provider"] for offer in data["offers"] if offer["seats"]["state"] in eligible}
    return {
        "venue": {**target, **data},
        "date": args.date,
        "time": getattr(args, "time", None),
        "people": args.people,
        "available_providers": [name for name in ordered if name in available],
        "providers": results,
    }
