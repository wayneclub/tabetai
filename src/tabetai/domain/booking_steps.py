"""How the user can settle a visit that a platform cannot confirm by itself."""


_PHONE_ONLY = ("reservation_policy_excludes_booking", "online_booking_closed")


def to_confirm(check: dict) -> list[str]:
    """What is left to do, easiest first: choose_course, send_request, open_page, phone, walk_in.

    Empty when nothing is left.

    An open day without a confirmed time is no refusal, so the user gets a way forward instead of "unknown"."""
    if check.get("course_required"):
        return ["choose_course"]
    if check.get("slot_available"):
        return []
    if check.get("reason") == "walk_in_only":
        return ["walk_in"]  # no phone: the place takes no bookings
    status, mark = check.get("availability_status"), check.get("calendar_mark_code")
    if mark == "phone_only" or check.get("reason") in _PHONE_ONLY:
        return ["phone"]
    if "request_only" in (status, mark):
        return ["send_request", "phone"]
    if check.get("times_status") == "times_not_shown":
        return ["open_page", "phone"]
    if status == "date_only" and check.get("time"):
        courses = [p for p in (check.get("form") or {}).get("plans") or [] if p.get("plan_id") and not p.get("seat_only")]
        return ["choose_course", "phone"] if courses and not check.get("plan_id") else ["open_page", "phone"]
    return []
