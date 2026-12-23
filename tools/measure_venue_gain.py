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
            key, {"city": city, "days": set(), "matched": False, "courses": False, "seats": False}
        )
        entry["days"].add(day)
        offers = {o["provider"]: o for o in venue["offers"]}
        main = offers.pop("tabelog", None)
        if not main:
            continue
        entry["matched"] |= len(venue["sources"]) > 1

        def course(offer):
            return any(c.get("name") and not c.get("seat_only") for c in offer.get("courses", []))

        if not course(main) and "courses" not in main.get("read_failed", []):
            entry["courses"] |= any(course(o) for o in offers.values())

        def exact(offer):
            return offer["seats"]["state"] == "exact_available"

        if not exact(main):
            entry["seats"] |= any(exact(o) for o in offers.values())
    n = len(venues)
    cities = len({v["city"] for v in venues.values()})
    days = len({day for v in venues.values() for day in v["days"]})
    gains = sum(v["courses"] or v["seats"] for v in venues.values())
    ready = n >= 50 and cities >= 5 and days >= 2
    return {
        "chosen": n,
        "cities": cities,
        "days": days,
        "matched": sum(v["matched"] for v in venues.values()),
        "gained_courses": sum(v["courses"] for v in venues.values()),
        "gained_seats": sum(v["seats"] for v in venues.values()),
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
