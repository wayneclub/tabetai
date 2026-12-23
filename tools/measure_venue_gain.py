"""Aggregate local combined summaries and booking comparisons without network access."""

import argparse
import json
from pathlib import Path


def measure(samples):
    """A sample is (city, ISO observation day, venue). Count each main ID once."""
    venues = {}
    for city, day, venue in samples:
        key = venue["main"]
        if not key.startswith("tabelog:"):
            continue
        entry = venues.setdefault(
            key,
            {
                "city": city,
                "days": set(),
                "matched": False,
                "primary_courses": set(),
                "secondary_courses": set(),
                "seats": False,
                "other_exact": False,
            },
        )
        entry["days"].add(day)
        offers = {o["provider"]: o for o in venue["offers"]}
        main = offers.pop("tabelog", None)
        if not main:
            continue
        entry["matched"] |= any(
            p != "tabelog" and source["state"] == "ok" for p, source in venue["sources"].items()
        )

        def course(offer):
            return any(c.get("name") and not c.get("seat_only") for c in offer.get("courses", []))

        # Join the card and booking read for the same day before counting a gap.
        if course(main) or "courses" in main.get("read_failed", []):
            entry["primary_courses"].add(day)
        if any(course(o) for o in offers.values()):
            entry["secondary_courses"].add(day)

        def exact(offer):
            return offer["seats"]["state"] == "exact_available"

        if any(exact(o) for o in offers.values()):
            if main["seats"]["state"] in ("nearby_available", "unavailable"):
                entry["seats"] = True
            elif not exact(main):
                entry["other_exact"] = True
    n = len(venues)
    cities = len({v["city"] for v in venues.values()})
    days = len({day for v in venues.values() for day in v["days"]})
    for entry in venues.values():
        entry["courses"] = bool(entry["secondary_courses"] - entry["primary_courses"])
    gains = sum(v["courses"] or v["seats"] for v in venues.values())
    ready = n >= 50 and cities >= 5 and days >= 2
    return {
        "chosen": n,
        "cities": cities,
        "days": days,
        "matched": sum(v["matched"] for v in venues.values()),
        "gained_courses": sum(v["courses"] for v in venues.values()),
        "gained_seats": sum(v["seats"] for v in venues.values()),
        "other_exact_main_unknown": sum(v["other_exact"] and not v["seats"] for v in venues.values()),
        "gained_either": gains,
        "fraction": gains / n if n else None,
        "decision": "insufficient" if not ready else "stop" if gains * 10 < n else "review",
    }


def observations(files):
    for city, path in files:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        rows = [data] if "venue" in data else data["restaurants"] + data.get("more_restaurants", [])
        for row in rows:
            venue = row["venue"]
            source = venue["sources"].get("tabelog")
            if source and source.get("checked_at"):
                yield city, source["checked_at"][:10], venue


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", nargs=2, metavar=("CITY", "FILE"), action="append", required=True)
    print(json.dumps(measure(observations(parser.parse_args().sample)), indent=2))
