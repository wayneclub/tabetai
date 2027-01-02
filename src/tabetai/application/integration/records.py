"""Build short-lived source records from existing reads and project safe card fields."""

from tabetai.application.dietary import evidence, needs
from tabetai.domain.local_calendar import destination_for
from tabetai.domain.awards import held, joined
from tabetai.domain.course_rules import eligible_plans
from tabetai.domain.signals import _raw_info, _veg_info
from tabetai.domain.ranking import visit_budget
from tabetai.domain.spend import states_spend
from tabetai.domain.values import restaurant_photos, stated_price, utc_now_iso
from tabetai.domain.venue import identity_conflict
from tabetai.domain.review_distribution import NATIVE_HISTOGRAM, native_histogram
from tabetai.domain.platforms import facts
from tabetai.domain.venue_data import MAINTAINED, combine, deadline_state, seats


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
    time = getattr(args, "time", None)
    observation = {"date": args.date, "people": args.people, "time": time, **checked}
    if observation.get("slots") is None:
        observation["slots"] = checked.get("available_times")
    if (checked.get("provider", row["provider"]) != row["provider"]
            or (time and checked.get("time") and time != checked["time"])
            or (row.get("id") and checked.get("id") and str(row["id"]) != str(checked["id"]))):
        observation = {}
    observed = seats(observation, date=args.date, people=args.people, time=time, as_of=now)
    if "checked_at" not in observed:
        return {**row, "booking_url": None, "courses": [], "rules": {}, "seat_observation": observed,
                "read_failed": ["offer"]}
    form = checked.get("form") or {}
    rules = {
        **form,
        "cancellation": form.get("cancel_policy"),
        "deadline_state": deadline_state(form.get("free_cancellation_deadline"), now),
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
    return {
        **row,
        "offer_checked_at": checked["checked_at"],
        "booking_url": checked.get("form_url") or row.get("booking_url") or row["url"],
        "courses": eligible_plans(
            plans or row.get("courses") or [], args.date, getattr(args, "time", None), args.people, market=destination_for(args)
        ),
        "rules": rules,
        "read_failed": checked.get("read_failed") or [],
        "seat_observation": observed,
    }


def card_data(row, info, matched, args, primary, availability):
    """Keep ranking and the selected plan intact. Only complete missing display facts."""
    matched = [m for m in matched if m.get("url")]  # a partner may know a place that it takes no bookings for
    source = record(row, info, row.get("provider") or primary, args)
    day = next((v for v in availability or [] if v.get("date") == args.date), {})
    extra = [record(other, {}, other["provider"], args) for other in matched]
    provider = day.get("provider") or source["provider"]
    seller = next((e for e in [source, *extra] if e["provider"] == provider), None)
    if (day.get("checked_at") and seller
            and (not day.get("id") or str(day["id"]) == str(seller.get("id")))):
        seller["seat_observation"] = seats(
            {"people": args.people, **day, "slots": day.get("times")},
            date=args.date,
            people=args.people,
            time=args.time,
            as_of=utc_now_iso(),
        )
    data = combine(source, extra)
    # Keep only the exact page accepted by combine. A rejected branch may
    # share the same provider, so indexing all candidates by provider is unsafe.
    accepted = {}
    for other in matched:
        name = other["provider"]
        page = data["sources"].get(name, {})
        if (name != source["provider"] and page.get("state") == "ok"
                and page.get("url") == other["url"] and other.get("state", "ok") == "ok"
                and not identity_conflict(source, other)):
            accepted.setdefault(name, other)
    links = []
    for name, page in data["sources"].items():
        if name not in accepted:
            continue
        other = accepted[name]
        prefix = "" if other.get("rating") is not None else "source_"
        link = {"provider": name, "url": page["url"]}
        for key in ("rating", "reviews"):
            if other.get(prefix + key) is not None:
                link[key] = other[prefix + key]
        if other.get("rating_source"):
            link["rating_source"] = other["rating_source"]
        links.append(link)
    display = dict(info)
    review_sources = []
    for name, other in accepted.items():
        # Only an accepted counterpart's own existing native vote population
        # is evidence. The public links retain their original rating fields.
        if other.get("rating_source") not in (None, name):
            continue
        capture = other.get(NATIVE_HISTOGRAM)
        if capture is None and facts(name).rating_max == 5 and other.get("review_counts_by_rating") is not None:
            total = other.get("rating_vote_count")
            if total is None and not facts(name).histogram_requires_native_total:
                total = other.get("reviews") or other.get("source_reviews")
            capture = native_histogram(other["review_counts_by_rating"], total)
        if capture is not None:
            review_sources.append({"provider": name, NATIVE_HISTOGRAM: capture})
    if review_sources:
        display["_review_histogram_sources"] = review_sources
    for key in ("address", "telephone", "access", "geo"):
        if key in data["facts"] and (key in MAINTAINED or not display.get(key)):
            display[key] = data["facts"][key]["value"]
    # Only project facts from the exact page that survived the branch and state checks.
    average = data["facts"].get("average_price_text")
    if average and not row.get("average_price_text") and not row.get("avg_price_jpy") and not display.get("average_price_text"):
        display.update(average_price_text=average["value"], average_provider=average["provider"])
    for key in ("hours", "official_menu_url", "budget_lunch", "budget_dinner"):
        if key in data["facts"] and not display.get(key) and not row.get(key):
            display[key] = data["facts"][key]["value"]
    for other in accepted.values():
        text = other.get("budget_range") or visit_budget(other, args) or stated_price(other, {})
        if states_spend(other["provider"], text):
            display.update(spend_text=text, spend_provider=other["provider"])
            break
    for other in accepted.values():
        if not display.get("hours") and not row.get("hours") and other.get("hours"):
            display["hours"] = other["hours"]
        # A match from a list has only its cover.
        if len(restaurant_photos(display, row.get("photo_url"))) < 5:
            photos = restaurant_photos(other)[:5]
            if photos:
                display["additional_photo_urls"] = [*(display.get("additional_photo_urls") or []), *photos]
    # The caller already verified these matches. Keep branch vetoes even for supplied links.
    display["honours"] = joined(held(row, info), *(held(m) for m in accepted.values()))
    return {**row, "also_on": links, "venue": data}, display


def alerts(data):
    """Only dietary and identity conflicts need the host's attention."""
    return [c for c in data["conflicts"] if c["fact"] in ("diet", "branch", "name")]
