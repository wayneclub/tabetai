"""Shared price and media helpers for normalized restaurant records."""
import re


def budget_low(b):
    m = re.search(r"JPY\s*([\d,]+)", b or "")
    return int(m.group(1).replace(",", "")) if m else None


def _photo_key(u):
    """Photo dedup key: size variants of one image share the filename hash
    (e.g. 640x640_rect_<hash> and 150x150_square_<hash>)."""
    m = re.search(r"_([0-9a-f]{16,})\.jpg", u or "")
    return m.group(1) if m else (u or "").rsplit("/", 1)[-1]


def _dedup_photos(urls, exclude=()):
    seen = {_photo_key(u) for u in exclude if u}
    out = []
    for u in urls:
        if u and _photo_key(u) not in seen:
            seen.add(_photo_key(u)); out.append(u)
    return out

LARGE_PARTY_PEOPLE = 9


def large_party_feedback(people, slots):
    """9+ people: no fixed Tabelog platform cap -- feedback, not a ban.

    Verified 2026-12-22: Tabelog's owner support tells restaurants to
    raise their own online-booking party cap (multi-table bookings,
    earlier cutoffs for 10+), and course party ranges on the site run
    to 20/25/30 people. The cap is per restaurant / course / seat type,
    so 9+ is never hard-rejected here: if slots exist, book normally;
    if none do, the agent tells the user this restaurant does not take
    that party size online and suggests phoning / a banquet plan --
    never silently splitting into multiple bookings.
    """
    if not people or people < LARGE_PARTY_PEOPLE:
        return None
    return {
        "large_party": True, "people": people,
        "platform_cap": None,
        "cap_is_per_restaurant": True,
        "online_slots_found": bool(slots),
        "action": ("proceed_online" if slots else
                   "tell_user_no_online_slots_for_party_size_suggest_phone_or_banquet"),
        "note": ("Tabelog has no fixed 9-person platform limit; each "
                 "restaurant/course sets its own online party cap. "
                 "No slots for this size means this restaurant does not "
                 "take it online -- suggest phoning (give the number) "
                 "or a banquet/private-room plan, offer a bookable "
                 "alternative, and never split into multiple bookings "
                 "without explicit user approval."),
    }
