"""Hand chosen meal offers to the existing card renderer."""

import re

from tabetai.domain.ranking import _dist
from tabetai.domain.values import restaurant_photos


def write_cards(result, picked, args, out_dir, render_card):
    """Adapter to the existing card renderer; no second template or ranking."""
    from tabetai.localization.translate import collect_pending, glossary

    records, strings = [], []
    for rank, (offer, row, info, course) in enumerate(picked, 1):
        slots = (
            [
                {
                    "date": args.date,
                    "times": offer["slot"]["times"],
                    "status": "available" if offer["slot"]["times"] else "unknown",
                    "reason": offer["slot"]["reason"],
                }
            ]
            if args.date
            else []
        )
        path = out_dir / f"food-card-{rank}.html"
        shown = course or (
            {"name": offer["item"]["name"], "price_jpy": offer["item"]["price_jpy"]}
            if offer["item"]["name"] and offer["item"]["price_jpy"]
            else None
        )
        path.write_text(render_card(rank, {**row, "score": max(0, min(100, offer["score"]))}, info, shown, args, "", None, slots), encoding="utf-8")
        strings += [(offer["item"]["name"], "menu_item")] + [
            (x.get("title"), "review_title") for x in (info.get("reviews_recent") or [])[:3]
        ]
        records.append(
            {
                "rank": rank,
                "offer_id": offer["offer_id"],
                "eligibility": offer["status"],
                "name": row.get("name"),
                "url": row["url"],
                "rating": row.get("rating"),
                "reviews": row.get("reviews"),
                "price_jpy": offer["item"]["price_jpy"],
                "plan": offer["item"]["name"],
                "recommended_plan": offer["item"]["name"],
                "booking_plan_default": "seat_only",
                "available_times": offer["slot"]["times"],
                "availability_7d": slots,
                "score": max(0, min(100, offer["score"])),
                "online_booking": offer["venue"]["online_booking"],
                "booking_url": info.get("booking_url"),
                "address": info.get("address"),
                "phone": info.get("telephone"),
                "distance_m": _dist(row),
                "station": re.split(r"[/ ]", row.get("area_genre") or "")[0],
                "hero_photo_url": next(iter(restaurant_photos(info, row.get("photo_url"))), None),
                "card_html": str(path),
            }
        )
    pending, stats = collect_pending([s for s in strings if s[0]], args.lang)
    return (
        {
            "stage": "full",
            "query": {
                "lang": args.lang,
                "date": args.date,
                "time": args.time,
                "people": args.people,
                "budget": args.budget,
            },
            "restaurants": records,
            "more_restaurants": [],
            "translation": stats,
        },
        {"lang": args.lang, "glossary": glossary(args.lang), "stats": stats, "strings": pending},
    )
