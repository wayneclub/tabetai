"""Cross-provider single-venue booking availability and plan comparison."""
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor

from tabetai.domain.venue import same_place, similar_name
from tabetai.ports.catalog import SearchQuery


def _plans_from_check(checked: dict) -> list[dict]:
    form = checked.get("form") or {}
    plans = list(form.get("plans") or [])
    for p in form.get("seat_only_plans") or []:
        if isinstance(p, dict):
            plans.append({"seat_only": True, **p})
    return plans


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
        **({"calendar_mark": checked["calendar_mark"],
            "calendar_mark_meaning": checked.get("calendar_mark_meaning")}
           if checked.get("calendar_mark") else {}),
        "plans": _plans_from_check(checked),
        "reserve_limits": (checked.get("form") or {}).get("reserve_limits") or [],
        "note": checked.get("note"),
    }


def _find_match(target: dict, cat, area: str | None, locale: str) -> dict | None:
    try:
        rows = cat.search(SearchQuery(area=area, keyword=target["name"], locale=locale, limit=5))
    except ValueError:
        return None
    for row in rows:
        match = same_place(target, row)
        if match is True:
            return row
        if match is None and similar_name(row.get("name"), target["name"]):
            ident_fn = getattr(cat, "identity", None)
            if callable(ident_fn):
                try:
                    ident = ident_fn(row, locale)
                    if same_place(target, {"name": row.get("name"), **ident}) is True:
                        return {**row, **ident}
                except Exception:
                    pass
    return None


def compare_booking(args, *, providers: dict, primary: str = "tabelog") -> dict:
    """Compare availability slots and exclusive plans for one restaurant across providers."""
    if primary not in providers:
        raise ValueError(f"Unknown provider: {primary}")
    primary_cat, primary_check = providers[primary]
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
        picked = next((r for r in rows if similar_name(r.get("name"), name)), rows[0])
        info = primary_cat.detail(picked["url"], locale)
        target = {
            "name": info.get("name") or picked.get("name") or name,
            "address": info.get("address"),
            "telephone": info.get("telephone"),
            "geo": info.get("geo") or picked.get("geo"),
        }
        primary_url = info.get("url") or picked["url"]

    def _run_one(pname: str):
        cat, check_fn = providers[pname]
        try:
            if pname == primary:
                sub = Namespace(**{**vars(args), "url": primary_url, "provider": pname})
                return pname, _summarize_check(pname, primary_url, check_fn(sub))
            matched = _find_match(target, cat, area, locale)
            if not matched:
                return pname, {"status": "not_found", "provider": pname, "slots": [], "plans": []}
            sub = Namespace(**{**vars(args), "url": matched["url"], "id": matched.get("id"), "provider": pname})
            return pname, _summarize_check(pname, matched["url"], check_fn(sub))
        except Exception as err:
            return pname, {"status": "error", "provider": pname, "error": str(err), "slots": [], "plans": []}

    ordered = [primary, *(p for p in providers if p != primary)]
    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=min(len(ordered), 4)) as ex:
        for pname, res in ex.map(_run_one, ordered):
            results[pname] = res

    return {
        "venue": target,
        "date": args.date,
        "time": getattr(args, "time", None),
        "people": getattr(args, "people", 2),
        "available_providers": [
            p for p, r in results.items()
            if r.get("status") == "ok" and (r.get("slot_available") or r.get("date_available"))
        ],
        "providers": results,
    }
