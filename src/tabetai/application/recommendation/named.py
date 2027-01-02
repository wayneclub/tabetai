"""Separate proof of a named menu title from branch-specific public leads.

Only the original adapters supply proof. A lead never enters ranking, booking,
comparison, dietary reasoning, or a query for broader alternatives.
"""

import os
from collections import Counter
from dataclasses import dataclass
from functools import partial
from typing import Callable
from hashlib import sha256

from tabetai.application.dietary import needs
from tabetai.application.integration.combined import OtherSources, Routed
from tabetai.application.search.dish import BranchMenuProof, direct_named_title, item_exceeds_budget, matching_branch, named_food_evidence
from tabetai.domain.course_rules import exclusion
from tabetai.domain.named_listing import priority
from tabetai.domain.platforms import MAP_SOURCE, PLATFORMS, facts
from tabetai.domain.regional import meal_compatible
from tabetai.domain.venue import identity_conflict, same_place
from tabetai.domain.visit_policy import branch_reported_closure
from tabetai.knowledge.db_schema import normalize
from tabetai.domain.public_specialty_link import restaurant_id, restaurant_url
from tabetai.ports.read_errors import optional

from .branch_menus import _same_host
from .named_public_title import public_title_matcher

_MAX_LEADS = 3


@dataclass(frozen=True)
class _Probe:
    kind: str
    key: tuple
    source: str
    branch: str
    run: Callable


def public_specialty(row, info, names, args, *, trace=None):
    """Count only native dish rows, not fallback profile strings, as observed items."""
    source = row.get("provider")
    field = facts(source).public_specialty_field
    if (not field or info.get("provider") != source
            or info.get("menu_scope") != "recommended_items" or info.get("menu_hints_only")
            or info.get("_enrich_failed") or info.get("_menu_failed") or info.get("_native_specialty_unreadable")
            or info.get("menu_provider") not in (None, source)):
        if trace is not None:
            trace["outcome"] = ("unreadable_page" if info.get("_menu_failed") or info.get("_native_specialty_unreadable")
                                else "no_native_item_rows")
        return None
    ident = row.get("id")
    if (not ident or ident != info.get("id") or restaurant_id(row.get("url")) != ident
            or info.get("url") and restaurant_id(info["url"]) != ident):
        if trace is not None:
            trace["outcome"] = "identity_mismatch"
        return None
    raw = getattr(args, "requested_food", {}) or {}
    matcher = public_title_matcher(names, raw.get("dish") or raw.get("keyword"))
    first = None
    stats = {"native_item_rows": 0, "with_item_id": 0, "typed_titles": 0, "matching_typed_titles": 0}
    for item in (info.get("menu") or ())[:180]:
        if not isinstance(item, dict):
            continue
        stats["native_item_rows"] += 1
        if not item.get("source_item_id"):
            continue
        stats["with_item_id"] += 1
        title = item.get("name_original") or item.get("name")
        if not isinstance(title, str) or not title or item.get("source"):
            continue
        expected = {"branch": ident, "source": field, "item": item["source_item_id"],
                    "title_sha256": sha256(title.encode()).hexdigest()}
        if item.get("_native_public_specialty") != expected:
            continue
        stats["typed_titles"] += 1
        if not matcher.matches(title):
            continue
        stats["matching_typed_titles"] += 1
        if (item.get("_unresolved_service_terms") or item_exceeds_budget(item, args)
                or item.get("sold_out") or item.get("serving") is False
                or args.meal and item.get("meal") and args.meal != item["meal"]
                or exclusion(item, args.date, args.time, args.people, market=args.market)):
            continue
        if not first:
            first = {"name": row["name"], "url": restaurant_url(ident), "printed_title": title,
                     "source_provider": source, "basis": "same_branch_public_named_specialty",
                     "requires_restaurant_confirmation": True}
            if trace is None:
                return first
    if trace is not None:
        trace.update(stats, outcome=("public_named_specialty" if first else
                     "item_conditions" if stats["matching_typed_titles"] else
                     "no_matching_title" if stats["typed_titles"] else
                     "missing_native_receipt" if stats["with_item_id"] else
                     "missing_item_id" if stats["native_item_rows"] else "no_native_item_rows"))
    return first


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
    if (not row.get("id") or not facts(row.get("provider")).public_specialty_field
            or restaurant_id(row.get("url")) != row["id"]):
        return None
    catalog = run.catalog.of(row["provider"]) if isinstance(run.catalog, Routed) else run.catalog
    return getattr(catalog, "named_specialty_page", None)


def _native_probe(job, peer, names, resolver, read, *, anchor=None, course=None):
    def load(trace):
        page, ok = optional(lambda: read(peer, job.args.locale), {})
        if not ok or not page:
            trace["outcome"] = "unreadable_page"
            return None, None
        if (not isinstance(page, dict) or page.get("id") != peer.get("id")
                or page.get("provider") != peer.get("provider")
                or not matching_branch(peer, page, job.args, resolver)
                or anchor and not _exact_partner(*anchor, page, job.args, resolver)):
            trace["outcome"] = "identity_mismatch"
            return None, None
        if not _lead_eligible(job, (peer, page, course)):
            trace["outcome"] = "branch_conditions"
            return None, None
        return None, public_specialty(peer, page, names, job.args, trace=trace)
    return _Probe("native", priority(peer, names), peer["provider"], peer["id"], load)


def _supplement(job, row, info, names, resolver, *, allow_read, allow_native):
    """Inspect ready exact counterparts. Plan cold work but never perform it here."""
    args, run = job.args, job.run
    if row.get("provider") != MAP_SOURCE or not row.get("id") or not info.get("id") or not row.get("url"):
        return None, None, []
    ready = getattr(run.others, "ready_matches", None)
    peers = list(ready(row["url"]) or ()) if callable(ready) else []
    future = job.links.get(row["url"])
    if future and future.done() and not future.cancelled() and not future.exception():
        peers.extend(future.result() or [])
    if isinstance(run.others, OtherSources):
        peers = run.others.map_matches(row, info, peers)
    plans, warm_lead = [], None
    eligible = [p for p in peers if _exact_partner(row, info, p, args, resolver)]
    identities = {p["provider"]: {q["id"] for q in eligible if q["provider"] == p["provider"]} for p in eligible}

    def matched(peer, trace):
        page, _ = optional(lambda: run.catalog.matched_menu(peer, args.locale), {})
        if (isinstance(page, dict) and matching_branch(peer, page, args, resolver)
                and not branch_reported_closure(peer, page, args.date) and page.get("url") in (None, peer["url"])):
            own = {**{k: peer[k] for k in ("provider", "id", "provider_id", "url") if k in peer}, **page}
            return direct_named_title(peer, own, names, args=args, allow_native_scope=False), None
        return None, None

    for peer in eligible:
        if len(identities[peer["provider"]]) != 1 or branch_reported_closure(peer, peer, args.date):
            continue
        if hit := direct_named_title(peer, peer, names, args=args, allow_native_scope=False):
            return hit, None, []
        if lead := public_specialty(peer, peer, names, args):
            if _lead_eligible(job, (peer, peer, None)):
                warm_lead = warm_lead or lead
        if (allow_native and not peer.get("menu") and callable(read := _deferred_reader(run, peer))
                and _lead_eligible(job, (peer, peer, None))):
            plans.append(_native_probe(job, peer, names, resolver, read, anchor=(row, info)))
        if allow_read and isinstance(run.catalog, Routed) and facts(peer["provider"]).branch_menu_read:
            plans.append(_Probe("optional", (3, 1, "matched_menu"), peer["provider"], peer["id"], partial(matched, peer)))
    if warm_lead:
        return None, warm_lead, []
    if (allow_read and row.get("official_url") and row.get("address")
            and _same_host(row["official_url"], row["official_url"])):
        catalog = run.catalog.of(MAP_SOURCE) if isinstance(run.catalog, Routed) else run.catalog
        read = getattr(catalog, "branch_menu", None)
        if callable(read):
            def official(trace):
                page, _ = optional(lambda: read(row, args.market), {})
                return _official_title(row, info, page, names, args), None
            plans.append(_Probe("optional", (3, 0, "official_menu"), MAP_SOURCE, row["id"], official))
    return None, None, plans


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


def shortlist_native(job, batch):
    """Reserve one existing directory slot, never displace an independent menu source."""
    if (not batch or not getattr(job.args, "strict_named_food", False) or job.run.chosen or job.run.selector
            or len(batch) == len(job.pool)):
        return batch
    resolver = getattr(job.run.context_ranker, "resolver", None)
    def candidate(row):
        return (facts(row.get("provider")).public_specialty_field and not row.get("menu")
                and row.get("_named_listing") and matching_branch(row, row, job.args, resolver)
                and _lead_eligible(job, (row, row, None)))
    slots = [(n, r) for n, r in enumerate(batch) if candidate(r)]
    if not slots:
        return batch
    providers = {r["provider"] for _, r in slots}
    active = {r.get("url") for r in batch}
    rest = (r for r in job.pool if r.get("url") not in active and r.get("provider") in providers and candidate(r))
    key = lambda r: priority(r, job.args.dish)[:2]
    best = min(rest, key=key, default=None)
    if best is not None and key(best) < min(key(r) for _, r in slots):
        index, _ = max(((n, r) for n, r in slots if r["provider"] == best["provider"]), key=lambda pair: key(pair[1]))
        return [*batch[:index], best, *batch[index + 1:]]
    return batch


def _providers(rows):
    return dict(sorted(Counter(r.get("provider") if r.get("provider") in PLATFORMS else "unknown" for r in rows).items()))


def separate(job):
    args = job.args
    names, resolver = args.dish, getattr(job.run.context_ranker, "resolver", None)
    cold = os.environ.get("TABETAI_BRANCH_MENUS") == "1"
    verified, leads, plans = {}, {}, []
    counters = dict(verified_menu=0, public_named_specialty=0, rejected_identity=0,
                    rejected_hard_condition=0, rejected_no_title=0, optional_branch_reads=0, deferred_native_reads=0)
    def keep_hit(i, item, hit):
        item[1]["_same_branch_named_title"] = BranchMenuProof(BranchMenuProof.branch(item[0]),
                BranchMenuProof.criteria(args, names), hit["printed_title"], hit["source_provider"])
        verified[i] = item

    for i, item in enumerate(job.enriched):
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
            verified[i] = item
            continue
        native_ok = _lead_eligible(job, item)
        hit, lead, choices = _supplement(job, row, info, names, resolver, allow_read=cold, allow_native=native_ok)
        if hit:
            keep_hit(i, item, hit)
            continue
        if lead := lead or public_specialty(row, info, names, args):
            if native_ok:
                leads[i] = lead
            else:
                counters["rejected_hard_condition"] += 1
            continue
        if (native_ok and info.get("_detail_deferred") and not info.get("menu")
                and info.get("menu_scope") in (None, "unavailable", "courses_and_menu", "provider_menu")
                and callable(read := _deferred_reader(job.run, row))):
            choices.append(_native_probe(job, row, names, resolver, read, course=item[2]))
        plans.extend((i, p) for p in choices)

    native_planned = len({(p.source, p.branch) for _, p in plans if p.kind == "native"})
    trace = {"logical_branch_limit": 1, "distinct_native_branches": native_planned, "distinct_planned_branches": len({(p.source, p.branch) for _, p in plans}),
             "selection": None, "provider": None, "outcome": "no_eligible_branch",
             "native_item_rows": 0, "with_item_id": 0, "typed_titles": 0, "matching_typed_titles": 0}
    # Do not add cold work when warm evidence already fills this request. Stable ties
    # follow the existing shortlist, and neither the probe key nor its hints reach ranking.
    free_leads = min(_MAX_LEADS, args.limit - len(verified)) - len({lead["url"] for lead in leads.values()})
    useful = [(i, p) for i, p in plans if len(verified) < args.limit and (free_leads > 0 or p.kind == "optional")]
    if useful:
        index, plan = min(useful, key=lambda entry: (entry[1].key, entry[0]))
        trace.update(selection=plan.key[2], provider=plan.source, outcome="no_matching_title")
        counters["deferred_native_reads" if plan.kind == "native" else "optional_branch_reads"] += 1
        hit, lead = plan.run(trace)
        if hit:
            keep_hit(index, job.enriched[index], hit)
            trace["outcome"] = "verified_menu"
        elif lead:
            leads[index] = lead
        elif trace["outcome"] == "identity_mismatch":
            counters["rejected_identity"] += 1
        elif trace["outcome"] in ("item_conditions", "branch_conditions"):
            counters["rejected_hard_condition"] += 1
    elif plans:
        trace["outcome"] = "warm_results_sufficient"
    trace["uninspected_native_branches"] = native_planned - counters["deferred_native_reads"]
    pending_leads = {}
    for i in sorted(leads):
        pending_leads.setdefault(leads[i]["url"], leads[i])
    counters.update(verified_menu=len(verified), public_named_specialty=len(pending_leads), deferred_probe=trace,
                    providers_in_pool=_providers(getattr(job, "pool", [])),
                    providers_assessed=_providers(item[0] for item in job.enriched))
    counters["rejected_no_title"] = (len(job.enriched) - len(verified) - len(leads)
                                     - counters["rejected_identity"] - counters["rejected_hard_condition"])
    job.candidates.summary["named_food_advisories"] = list(pending_leads.values())[:min(_MAX_LEADS, max(0, args.limit - len(verified)))]
    job.candidates.summary["discovery"]["named_food_evidence_counts"] = counters
    return [verified[i] for i in sorted(verified)]
