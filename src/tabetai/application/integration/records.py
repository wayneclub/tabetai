"""Build short-lived source records from existing reads and project safe card fields."""

from tabetai.application.dietary import evidence, needs
from tabetai.domain.awards import held, joined
from tabetai.domain.course_rules import eligible_plans
from tabetai.domain.signals import _raw_info, _veg_info
from tabetai.domain.values import utc_now_iso
from tabetai.domain.venue_data import MAINTAINED, combine, seats


def record(row, info, provider, args):
    # Never let a provider's detail response redirect another source's identity.
    source = {
        **row,
        **{k: v for k, v in info.items() if v not in (None, "", [], {})},
        "provider": provider,
        "url": row["url"],
        "name": row.get("name") or info.get("name"),
        "checked_at": info.get("checked_at") or row.get("checked_at") or utc_now_iso(),
    }
    if row.get("source_rating") and not source.get("rating"):
        source.update(rating=row["source_rating"], reviews=row.get("source_reviews"))
    if info.get("_enrich_failed"):
        source["read_failed"] = ["detail"]
    diet = evidence(row, source, None, args) if needs(args) else {}
    raw = _raw_info(row, source)
    if raw["evidence"]:
        diet["raw"] = raw
    veg = _veg_info(source)
    if veg.get("evidence"):
        diet["vegetarian"] = veg["evidence"]
    if diet:
        source["diet_evidence"] = diet
    return source


def plans_from_check(checked):
    form = checked.get("form") or {}
    plans = list(form.get("plans") or [])
    plans.extend(
        {**item, "seat_only": True} for item in form.get("seat_only_plans") or [] if isinstance(item, dict)
    )
    return plans


def booking_record(row, checked, args, now):
    """Keep availability, plan terms and form links on the seller's record."""
    form = checked.get("form") or {}
    rules = {
        **form,
        "cancellation": form.get("cancel_policy"),
        "guest_booking": form.get("guest_booking_supported"),
    }
    plans = plans_from_check(checked)
    # Keep descriptive courses from the detail page when a form exposes only plan IDs.
    if not any(p.get("name") for p in plans):
        plans = [*(row.get("courses") or []), *plans]
    if plans:
        # Scan both pages for warnings, but only offer the plans from this check.
        evidence_courses = [*(row.get("courses") or []), *plans]
        row = record(row, {"courses": evidence_courses}, row["provider"], args)
    observation = {"date": args.date, "people": args.people, "time": getattr(args, "time", None), **checked}
    if observation.get("slots") is None:
        observation["slots"] = checked.get("available_times")
    return {
        **row,
        "offer_checked_at": checked["checked_at"],
        "booking_url": checked.get("form_url") or row.get("booking_url") or row["url"],
        "courses": eligible_plans(
            plans or row.get("courses") or [], args.date, getattr(args, "time", None), args.people
        ),
        "rules": rules,
        "read_failed": checked.get("read_failed") or [],
        "seat_observation": seats(
            observation, date=args.date, people=args.people, time=getattr(args, "time", None), as_of=now
        ),
    }


def card_data(row, info, matched, args, primary, availability):
    """Keep ranking and the selected plan intact. Only complete missing display facts."""
    matched = [m for m in matched if m.get("url")]  # a partner may know a place that it takes no bookings for
    source = record(row, info, row.get("provider") or primary, args)
    day = next((v for v in availability or [] if v.get("date") == args.date), {})
    extra = [record(other, {}, other["provider"], args) for other in matched]
    if day.get("checked_at"):
        seller = next((e for e in extra if e["provider"] == day.get("provider")), source)
        seller["seat_observation"] = seats(
            {**day, "slots": day.get("times"), "people": args.people},
            date=args.date,
            people=args.people,
            time=args.time,
            as_of=utc_now_iso(),
        )
    data = combine(source, extra)
    # Another platform's rating of the same restaurant is a second opinion, shown under its own name.
    opinions = {
        m["provider"]: {k: v for k in ("rating", "reviews") if (v := m.get(k) or m.get("source_" + k))}
        for m in matched
    }
    links = [
        {"provider": name, "url": v["url"], **opinions.get(name, {})}
        for name, v in data["sources"].items()
        if name != source["provider"] and v["state"] == "ok"
    ]
    display = dict(info)
    for key in ("address", "telephone", "access", "geo"):
        if key in data["facts"] and (key in MAINTAINED or not display.get(key)):
            display[key] = data["facts"][key]["value"]
    display["honours"] = joined(held(row, info), *(held(m) for m in matched))
    return {**row, "also_on": links, "venue": data}, display


def alerts(data):
    """Only dietary and identity conflicts need the host's attention."""
    return [c for c in data["conflicts"] if c["fact"] in ("diet", "branch", "name")]
