"""Deliver checkable leads separately; never turn them into ranked cards."""

from collections import Counter
from urllib.parse import urlsplit

from tabetai.application.integration.combined import identity
from tabetai.domain.venue import can_prove_same_place, same_place
from tabetai.domain.visit_policy import assess_visit
from tabetai.localization.i18n import _t

MAX_ALTERNATIVES = 3


def _same(row, info, other, facts):
    return (row["url"] == other["url"]
            or (row.get("provider"), row.get("id")) == (other.get("provider"), other.get("id")) and bool(row.get("provider") and row.get("id"))
            or same_place(identity(row, info), identity(other, facts)) is True)


def _public(assessment, args):
    result = {key: value for key, value in assessment.items() if key != "open_then"}
    label = {"likely": "visit_likely", "check_first": "visit_check_first",
             "confirmed": "visit_confirmed"}[result["tier"]]
    if result["tier"] == "check_first" and "holiday" in result["risk_context"]:
        label = "visit_holiday_check"
    result["label"] = _t(args, label)
    if "closing_soon" in result["risk_context"]:
        result["notice"] = _t(args, "visit_closing_soon")
    return result


def confirmed_assessment(assessment, args):
    return _public(assessment, args)


def alternatives(args, confirmed, leads, rejected, *, count):
    """All inputs are in the original search scope and have been read already."""
    found, seen, known, denied = [], [], [], []
    room = 0 if getattr(args, "confirmed_only", False) else min(MAX_ALTERNATIVES, max(0, min(5, args.limit) - count))
    def exclude(row, info, reason):
        if not any(_same(row, info, a, b) for a, b, _ in denied):
            denied.append((row, info, reason))

    for row, info in rejected:
        if not any(_same(row, info, a, b) for a, b in confirmed):
            reason = assess_visit(row, info, args)["reason_codes"]
            exclude(row, info, reason[-1] if reason else "conflicting_branch_evidence")
    for row, info in leads:
        if any(_same(row, info, a, b) for a, b in confirmed):
            continue
        if any(_same(row, info, a, b) for a, b, _ in found):
            continue
        if not any(_same(row, info, a, b) for a, b in known):
            known.append((row, info))
        assessment = assess_visit(row, info, args)
        tier = assessment["tier"]
        if tier not in {"likely", "check_first"}:
            if tier == "excluded":
                exclude(row, info, assessment["reason_codes"][-1])
            continue
        if any(_same(row, info, a, b) for a, b in rejected):
            exclude(row, info, "conflicting_branch_evidence")
            continue
        address = urlsplit(row.get("url") or "")
        if (address.scheme not in {"http", "https"} or not address.hostname or address.username is not None
                or not row.get("name") or not can_prove_same_place(identity(row, info))):
            exclude(row, info, "identity_unverified")
            continue
        found.append((row, info, assessment))
    # Stable quality order within an evidence tier, independent of the official rank.
    found.sort(key=lambda item: item[2]["tier"] != "likely")
    entries = []
    for row, info, assessment in found:
        if len(entries) >= room:
            break
        if any(_same(row, info, a, b) for a, b in seen):
            continue
        seen.append((row, info))
        entries.append({"name": row["name"], "url": row["url"], "provider": row.get("provider"),
                        "visit_assessment": _public(assessment, args)})
    exclusions = Counter(reason for row, info, reason in denied
                         if not any(_same(row, info, a, b) for a, b, _ in found))
    return entries, {"confirmed_count": count, "unfilled_confirmed": max(0, args.limit-count),
                     "checked_leads": len(known), "viable_alternatives_count": len(found),
                     "alternatives_shown": len(entries), "excluded_by_reason": dict(exclusions)}


def delivery_fields(args, entries, *, count):
    """Shared labels and actions for CLI results and Muse delivery."""
    return {
        "alternative_heading": _t(args, "visit_alternatives"),
        "visit_actions": [
            *[_t(args, "visit_verify", name=row["name"]) for row in entries],
            _t(args, "visit_time"), _t(args, "visit_widen"),
        ] if count < args.limit else [],
    }
