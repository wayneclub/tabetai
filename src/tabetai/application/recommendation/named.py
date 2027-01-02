"""Separate proof of a named menu title from branch-specific public leads.

Only the original adapters supply proof. A lead never enters ranking, booking,
comparison, dietary reasoning, or a query for broader alternatives.
"""

import os
from hashlib import sha256

from tabetai.application.dietary import needs
from tabetai.application.integration.combined import OtherSources, Routed
from tabetai.application.search.dish import BranchMenuProof, direct_named_title, item_exceeds_budget, matching_branch, named_food_evidence
from tabetai.domain.context_evidence import menu_matches
from tabetai.domain.course_rules import exclusion
from tabetai.domain.platforms import MAP_SOURCE, facts
from tabetai.domain.regional import meal_compatible
from tabetai.domain.venue import identity_conflict, same_place
from tabetai.domain.visit_policy import branch_reported_closure
from tabetai.knowledge.db_schema import normalize
from tabetai.domain.public_specialty_link import restaurant_id, restaurant_url
from tabetai.ports.read_errors import optional

from .branch_menus import _same_host

_MAX_LEADS = 3


def public_specialty(row, info, names, args):
    """The native branch's own recommended-item endpoint; never a restaurant menu."""
    source = row.get("provider")
    field = facts(source).public_specialty_field
    if (not field or info.get("provider") != source
            or info.get("menu_scope") != "recommended_items" or info.get("menu_hints_only")
            or info.get("_enrich_failed") or info.get("_menu_failed") or info.get("menu_provider") not in (None, source)):
        return None
    ident = row.get("id")
    if (not ident or ident != info.get("id") or restaurant_id(row.get("url")) != ident
            or info.get("url") and restaurant_id(info["url"]) != ident):
        return None
    aliases = {normalize(term): "requested" for term in names[:64] if isinstance(term, str) and 1 < len(term) <= 180}
    for item in (info.get("menu") or ())[:180]:
        if (not isinstance(item, dict) or item.get("_unresolved_service_terms") or item_exceeds_budget(item,args)
                or item.get("sold_out") or item.get("serving") is False
                or args.meal and item.get("meal") and args.meal != item["meal"]
                or item.get("source") or exclusion(item, args.date, args.time, args.people, market=args.market)):
            continue
        title = item.get("name_original") or item.get("name")
        if not menu_matches(title, aliases):
            continue
        expected = {"branch": ident, "source": field, "item": item.get("source_item_id"),
                    "title_sha256": sha256(title.encode()).hexdigest()}
        if expected["item"] and item.get("_native_public_specialty") == expected:
            return {"name": row["name"], "url": restaurant_url(ident), "printed_title": title,
                    "source_provider": source, "basis": "same_branch_public_named_specialty",
                    "requires_restaurant_confirmation": True}
    return None


def _exact_partner(row, info, peer, args, resolver):
    # The matching service already established the relationship; independently
    # require branch identity here too. Names, a brand site or a nearby pin alone
    # cannot attest a menu for a street number differing on the source pages.
    if (not isinstance(peer, dict) or not peer.get("url") or not peer.get("id")
            or peer.get("provider") in (None, MAP_SOURCE) or peer.get("state", "ok") != "ok"
            or not matching_branch(peer, peer, args, resolver) or identity_conflict(row, peer)
            or identity_conflict(info, peer)):
        return False
    a, b = row.get("address") or info.get("address"), peer.get("address")
    # Cross-provider addresses frequently differ in formatting. When neither
    # street identity nor a branch ID can resolve that, abstain rather than
    # letting same-name/phone override an adjacent branch.
    if a and b and normalize(a) != normalize(b):
        from tabetai.domain.street_address import street_evidence
        if street_evidence(a, b) is not True:
            return False
    return same_place({**row, **{k: v for k, v in info.items() if k in ("geo", "telephone", "address") and v}}, peer) is True


def _official_title(row, info, page, names, args):
    """First-party branch reader verified the venue before parsing these rows."""
    site = row.get("official_url")
    if (not isinstance(page, dict) or page.get("menu_scope") != "official_items"
            or not _same_host(site, page.get("official_menu_url")) or page.get("menu_hints_only")
            or page.get("provider") not in (None, MAP_SOURCE, "official")
            or page.get("_menu_failed") or page.get("_enrich_failed") or branch_reported_closure(row, page, args.date) or identity_conflict(row, page)
            or page.get("id") not in (None, row["id"])):
        return None
    for item in (page.get("menu") or ())[:180]:
        if (not isinstance(item, dict) or item.get("source") not in (None, "official_menu")
                or not _same_host(site, item.get("source_url"))):
            continue
        # Do not project down to title text: retain sold-out, dates, time,
        # minimum party size and any other restrictions during adjudication.
        owned = {**info, "menu": [{**item, "source": "official_menu"}], "lunch_menu": [], "courses": [],
                 "menu_scope": "official_items", "menu_source": "official_menu", "menu_provider": "official",
                 "official_menu_url": item["source_url"], "menu_hints_only": False, "_menu_failed": False}
        if hit := direct_named_title(row, owned, names, args=args):
            return hit
    return None


def _deferred_reader(run, row):
    if not facts(row.get("provider")).public_specialty_field or restaurant_id(row.get("url")) != row.get("id"):
        return None
    catalog = run.catalog.of(row["provider"]) if isinstance(run.catalog, Routed) else run.catalog
    return getattr(catalog, "named_specialty_page", None)


def _supplement(job, row, info, names, resolver, *, allow_read, allow_native):
    """Already-ready counterparts are free. At most one opt-in cold branch per run."""
    args, run = job.args, job.run
    if row.get("provider") != MAP_SOURCE or not row.get("id") or not info.get("id") or not row.get("url"):
        return None, None, False
    ready = getattr(run.others, "ready_matches", None)
    peers = list(ready(row["url"]) or ()) if callable(ready) else []
    future = job.links.get(row["url"])
    if future and future.done() and not future.cancelled() and not future.exception():
        peers.extend(future.result() or [])
    if isinstance(run.others, OtherSources):
        peers = run.others.map_matches(row, info, peers)  # only completed native listings
    pending = []
    native = []
    eligible = [p for p in peers if _exact_partner(row, info, p, args, resolver)]
    # A group with conflicting branch IDs cannot choose one by iteration order.
    identities = {p["provider"]: {q["id"] for q in eligible if q["provider"] == p["provider"]} for p in eligible}
    for peer in eligible:
        if len(identities[peer["provider"]]) != 1 or branch_reported_closure(peer, peer, args.date):
            continue
        if hit := direct_named_title(peer, peer, names, args=args, allow_native_scope=False):
            return hit, None, False
        if lead := public_specialty(peer, peer, names, args):
            if _lead_eligible(job, (peer, peer, None)):
                return None, lead, False
        if not peer.get("menu") and callable(reader := _deferred_reader(run, peer)):
            native.append((peer, reader))
        if isinstance(run.catalog, Routed) and facts(peer["provider"]).branch_menu_read:
            pending.append(peer)
    if (allow_read and row.get("official_url") and row.get("address")
            and _same_host(row["official_url"], row["official_url"])):
        catalog = run.catalog.of(MAP_SOURCE) if isinstance(run.catalog, Routed) else run.catalog
        if callable(read := getattr(catalog, "branch_menu", None)):
            page, _ = optional(lambda: read(row, args.market), {})
            return _official_title(row, info, page, names, args), None, "optional"
    if allow_read and pending:
        peer = pending[0]
        page, _ = optional(lambda: run.catalog.matched_menu(peer, args.locale), {})
        if (isinstance(page, dict) and matching_branch(peer, page, args, resolver)
                and not branch_reported_closure(peer, page, args.date) and page.get("url") in (None, peer["url"])):
            # The router selected this exact partner; use only the typed fields
            # it returned, not existing hints from a combined display record.
            own = {**{k: peer[k] for k in ("provider", "id", "provider_id", "url") if k in peer}, **page}
            return direct_named_title(peer, own, names, args=args, allow_native_scope=False), None, "optional"
        return None, None, "optional"
    if allow_native and native:
        peer, read = native[0]
        page, _ = optional(lambda: read(peer, args.locale), {})
        if (isinstance(page, dict) and matching_branch(peer, page, args, resolver)
                and _exact_partner(row, info, page, args, resolver) and _lead_eligible(job, (peer, page, None))):
            return None, public_specialty(peer, page, names, args), "native"
        return None, None, "native"
    return None, None, False


def _within_budget(job, item):
    """A dish title or a single item's price cannot verify the guest's total spend."""
    from tabetai.domain.spend import budget_observation, with_detail_price
    args, (row, info, course) = job.args, item[:3]
    if course and course.get("source") != "menu_fallback" and (course.get("price_jpy") or 0) > args.budget:
        return False
    meal = job.candidates.requested_meal or (("lunch" if args.time < "15:00" else "dinner") if args.time else None)
    for period in ((meal,) if meal else ("lunch", "dinner")):
        priced = with_detail_price(row, info, args.market, period)
        _, amount = budget_observation(priced, period, args.market, args.budget)
        if amount is None or amount > args.budget:
            return False
    return True


def _lead_eligible(job, item):
    args, (row, info, course) = job.args, item[:3]
    # A lead cannot discharge a dietary or accessibility request. Even a
    # matching menu is not evidence that this date, price or table is available.
    if (needs(args) or getattr(args, "wish", None) or branch_reported_closure(row, info, args.date)
            or (getattr(args, "ayce", None) or "any") != "any"):
        return False
    if not meal_compatible(row, job.candidates.requested_meal, info):
        return False
    if args.budget and not _within_budget(job, item):
        return False
    if (getattr(args, "available_only", False) or args.time) and not job.candidates.matches_slot(row):
        return False
    window = job._window(info, row) or {}
    if (window.get("status") == "closed" or window.get("conflicting_hours")
            or (args.date or getattr(args, "now", False)) and window.get("status") != "open"):
        return False
    return True


def separate(job):
    args = job.args
    names, resolver = args.dish, getattr(job.run.context_ranker, "resolver", None)
    budget_left = True
    cold = os.environ.get("TABETAI_BRANCH_MENUS") == "1"
    verified, pending_leads = [], []
    counters = dict(verified_menu=0, public_named_specialty=0, rejected_identity=0,
                    rejected_hard_condition=0, rejected_no_title=0, optional_branch_reads=0, deferred_native_reads=0)
    for item in job.enriched:
        row, info = item[:2]
        if not matching_branch(row, info, args, resolver):
            counters["rejected_identity"] += 1
            continue
        if (branch_reported_closure(row, info, args.date)
                or args.budget and not _within_budget(job, item)
                or getattr(args, "available_only", False) and not job.candidates.matches_slot(row)):
            counters["rejected_hard_condition"] += 1
            continue
        if named_food_evidence(row, info, names, args=args, scope_resolver=resolver):
            verified.append(item)
            continue
        # Review directory shortlist intentionally defers its detail. Promote
        # one already selected branch read before filtering; no query widening.
        if (budget_left and facts(row.get("provider")).public_specialty_field and info.get("_detail_deferred")
                and info.get("menu_scope") in (None, "unavailable", "courses_and_menu", "provider_menu")
                and not info.get("menu") and _lead_eligible(job, item)):
            if callable(read := _deferred_reader(job.run, row)):
                budget_left = False
                counters["deferred_native_reads"] += 1
                native, _ = optional(lambda: read(row, args.locale), {})
                if not matching_branch(row, native, args, resolver):
                    counters["rejected_identity"] += 1
                    continue
                if native:
                    info = native
                    item = (row, native, *item[2:])
        hit, lead, used = _supplement(job, row, info, names, resolver,
                                      allow_read=cold and budget_left,
                                      allow_native=budget_left and _lead_eligible(job, item))
        if used:
            counters["deferred_native_reads" if used == "native" else "optional_branch_reads"] += 1
            budget_left = False
        if hit:
            info["_same_branch_named_title"] = BranchMenuProof(BranchMenuProof.branch(row),
                BranchMenuProof.criteria(args, names), hit["printed_title"], hit["source_provider"])
            verified.append(item)
            continue
        lead = lead or public_specialty(row, info, names, args)
        if not lead:
            counters["rejected_no_title"] += 1
        elif not _lead_eligible(job, item):
            counters["rejected_hard_condition"] += 1
        elif all(other["url"] != lead["url"] for other in pending_leads):
            pending_leads.append(lead)
    counters.update(verified_menu=len(verified), public_named_specialty=len(pending_leads))
    job.candidates.summary["named_food_advisories"] = pending_leads[:min(_MAX_LEADS, max(0, args.limit - len(verified)))]
    job.candidates.summary["discovery"]["named_food_evidence_counts"] = counters
    return verified
