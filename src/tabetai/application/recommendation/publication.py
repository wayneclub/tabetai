"""Render cards and publish the recommendation summary."""

from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
import os
import time

from tabetai.application.recommendation import review_stats
from tabetai.domain.review_food import sushi_review_hint
from tabetai.domain.review_topics import for_venue as venue_topics
from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.domain.review_distribution import evidence as review_evidence, rating_gap
from tabetai.domain.spend import budget_fields, budget_observation, listing_spend, comparable_spend
from tabetai.domain.review_aspects import visible_aspects
from tabetai.domain.review_diagnostics import group_coverage
from tabetai.domain.signals.diet import confirmation_fields
from tabetai.domain.local_calendar import destination_for, market_of
from tabetai.domain.platforms import MAP_SOURCE, facts, five_point
from tabetai.application.dietary import evidence, needs
from tabetai.application.search.dish import found_in
from tabetai.application.integration.combined import identity
from tabetai.application.search.discovery import classify_slot
from tabetai.domain.food_hours import restaurant_visit, with_seat
from tabetai.domain.visit_policy import assess_visit
from tabetai.application.recommendation.alternatives import alternatives, confirmed_assessment, delivery_fields
from tabetai.domain.market_food import listing_matcher, menu_evidence
from tabetai.domain.awards import held, labels, with_text_honours
from tabetai.domain.labels import guest_name
from tabetai.domain.dishes import extract_dishes, fruit_signals, recommended_dishes
from tabetai.domain.facilities import facility_signals
from tabetai.domain.course_rules import shown_courses
from tabetai.domain.ranking import (
    SCORE_WEIGHTS,
    _bayes_rating,
    _dist,
    _genre_class,
    _assessment_price,
    _meal_budget_low,
    _meal_service,
    _query_meal,
    _score_parts,
    visit_budget,
)
from tabetai.domain.signals import (
    _allergy_booking_note_ja,
    _allergy_list,
    _allergy_warnings,
    _avoid_booking_note_ja,
    _avoid_list,
    _ayce_info,
    _ayce_offer,
    _child_warning,
    _house_rules,
    _is_ayce,
    _no_raw,
    _no_raw_booking_note_ja,
    _online_booking,
    _payment_info,
    _quality_tags,
    _review_pills,
    _service_charge,
    _veg_info,
    _view_info,
    pick_for_me,
    walk_in_only,
)
from tabetai.domain.values import card_menu_items, full_menu_items, budget_midpoint, is_basement, menu_price_range, no_rating_yet, restaurant_photos, venue_address, seat_count, smoking_status, stated_price
from tabetai.localization.i18n import _lang, _t, _translate_text
from tabetai.localization.translate import (
    parse_access,
    place_label,
    preserve_labels,
    render_access,
)

from .candidates import Candidates
from .enrichment import Selection
from .plan import Run
from .preparation import Cards

# Single restaurant-record schema (recommend / favorite / booking flow share
# one JSON record; after picking, booking reads the record directly instead of
# re-fetching or rewriting it):
# {rank,name,rating,reviews,price_jpy,plan(=recommended reference only),recommended_plan,
#  booking_plan_default='seat_only' (book seat-only unless user explicitly pre-books a course),
#  available_times,availability_7d:[{date,times}],
#  score,reason,url,booking_url,card_html,address,phone,access,station,distance_m,
#  hero_photo_url,photo_urls,pills,review_summary,review_excerpts,courses,lunch_menu,
#  card_binding,needs_jp_confirm,query}


def _known_places(emitted):
    """The cards with what their pages told. A list row has no position or original name to prove its other listing."""
    return [{**row, **{key: value for key, value in identity(row, info).items() if value}} for row, info, *_ in emitted]


@dataclass
class _Card:
    """One place as it is shown. A judgement that several fields need is made once."""

    rank: int
    row: dict
    info: dict
    course: dict | None
    price: int | None
    score: float
    pref_matches: list
    pref_bonus: float
    raw_penalty: float
    raw: dict
    avoided: list
    gallery_status: str
    days: list
    food_match: dict
    reason: str
    review: str | None
    texts: str  # everything guests wrote about it
    path: str
    online: bool | None = None
    honours: list | None = None


def _food_match(match, row, info):
    if not match:
        return {}
    evidence = menu_evidence(match, info, sections=True)
    previous = row.get("food_match")
    if previous and (not evidence or evidence["basis"] == "section"):
        evidence = previous
    if not evidence:
        def listed(place):
            return match(dict(place, _card_listing=True)) or any(
                match({"cuisine": label, "_card_listing": True}) for field in ("categories", "_detail_categories")
                if isinstance(place.get(field), (list, tuple)) for label in place[field] if isinstance(label, str))
        evidence = {"basis": "listing" if listed(row) or listed(info) else "unverified"}
    return {"food_match": evidence}


def _reason(args, row, course, price):
    if course and course.get("source") == "menu_fallback":  # one dish is not what an evening there costs
        price = max(price or 0, _meal_budget_low(row, _query_meal(args)) or 0)
    if args.budget and (not course or course.get("source") == "menu_fallback"):
        spend = listing_spend(row, _query_meal(args), getattr(args, "market", None))
        if spend is not None:
            price = spend.budget_price(args.budget)
    reasons = []
    if args.budget and price and price <= args.budget:
        reasons.append(_t(args, "within"))
    if args.time and args.time in (row.get("available_times") or []):
        reasons.append(_t(args, "bookable", t=args.time))
    source = facts(row.get("provider"))
    if source.primary or not row.get("provider"):
        if (row.get("rating") or 0) >= 3.6:
            reasons.append(_t(args, "rating35"))
    else:  # 3.6 is high on the main platform only: elsewhere the score is named, once enough guests gave one
        score, count = (row.get(f"source_{key}") or row.get(key) or 0 for key in ("rating", "reviews"))
        if five_point(row.get("provider"), score) >= 4 and count >= 10 and (name := source.rating or source.badge):
            reasons.append(_t(args, "rated_on", name=name, n=round(score, 2)))
    return ("、" if args.lang in ("zh-TW", "zh-CN", "ja") else ", ").join(reasons) or _t(args, "closest")


def _shown(args, match, summaries, rank, item, prefetched):
    """Join the ranked place with what was read for its card."""
    row, _, course, price, score, pref_matches, pref_bonus, raw_penalty, raw, avoided = item
    info, gallery_status, days = prefetched
    food_match, reason = _food_match(match, row, info), _reason(args, row, course, price)
    if not match and getattr(args, "market", None) == "JP":
        dish = getattr(args, "keyword", None) or getattr(args, "genre", None)
        if hit := menu_evidence(listing_matcher(dish, "JP", for_menu=True), info, sections=True):
            food_match = {"food_match": hit}
    if info.get("_branch_match") and row.get("provider") == MAP_SOURCE:
        food_match = {"food_match": info["_branch_match"]}
    if (food_match.get("food_match", {}).get("basis") == "unverified" and not row.get("link_status")):
        dish = getattr(args, "keyword", None) or getattr(args, "genre", None)
        food_match.update(sushi_review_hint(dish, market_of(args), info, date.today()))
    online = _online_booking(info, row)
    review = summaries.get(str(rank)) or summaries.get(row["name"])
    if (name := guest_name(row["name"], info.get("venue_alias"), getattr(args, "lang", None))) != row["name"]:
        row = {**row, "name": name}
    # Deeper review samples arrive after scoring; a competition title
    # found only there still earns its bonus and honour here, once.
    texts = " ".join(str(x) for x in [
        review,
        *((rev.get("title"), rev.get("excerpt")) for rev in info.get("reviews_recent") or ()),
    ] if x)
    info["honours"] = with_text_honours(held(row, info), texts)
    if (not info.get("champion_counted")
            and any(h["kind"] in ("champion", "best_bars") for h in info["honours"] or ())):
        score = round(score + 3.0, 1)  # flat bonus + awards component
        info["champion_counted"] = True
    return _Card(rank, row, info, course, price, max(0.0, min(100.0, score)), pref_matches, pref_bonus, raw_penalty, raw,
                 avoided, gallery_status, days, food_match, reason, review, texts,
                 os.path.join(args.out_dir, f"recommend-card-{rank}.html"), online)


def _place_fields(args, candidates, card):
    r, info, course = card.row, card.info, card.course
    integrity = dict(info.get("review_integrity") or {})
    google = info.get("google") or {}
    if audit := audit_reviews(google.get("items") or [], newest=google.get("sort") == "newest",
                              today=datetime.now(timezone.utc).date()):
        integrity[MAP_SOURCE] = audit
    if union_audit := (google.get("review_union") or {}).get("review_integrity"):
        integrity[MAP_SOURCE] = union_audit
    review_stats.remember(market_of(args), r, info)
    if google.get("place_id"):
        collected = google["review_union"].get("observed_at") if union_audit else None
        if not union_audit or collected is not None:
            review_stats.remember(market_of(args), dict(provider=MAP_SOURCE, id=google["place_id"]),
                                  dict(google, review_integrity=integrity), collected=collected)
    mined = facts(candidates.primary_name).mine_reviews
    spend, budget_price = (budget_observation(r, candidates.plan.meal, market_of(args),
                                              args.budget, course) if args.budget else (None, None))
    return {
        "rank": card.rank,
        "name": r["name"],
        "venue_alias": info.get("venue_alias"),
        "place": {k: v for k, v in identity(r, info).items() if v},
        "rating": r.get("rating"),
        "reviews": r.get("reviews"),
        **({"no_rating_yet": True} if no_rating_yet(r, info) else {}),
        **({k: r.get(k) for k in ("source_rating", "source_reviews")} if r.get("source_rating") else {}),
        **({"google": {k:v for k,v in info["google"].items() if k != "_native_histogram"}} if info.get("google") else {}),
        **({"review_integrity": integrity} if integrity else {}),
        **({"rating_gap": gap} if (gap := rating_gap(r, info)) else {}),
        **({"rating_distributions": dist} if (dist := review_evidence(r, info)) else {}),
        **({"review_signals": info["review_signals"]} if "review_signals" in info else {}),
        **({"review_analysis_coverage": info["review_analysis_coverage"]} if "review_analysis_coverage" in info else {}),
        **({"review_analysis_diagnostics": info["review_analysis_diagnostics"]} if "review_analysis_diagnostics" in info else {}),
        **({"provisional_context": info["provisional_context"]} if info.get("provisional_context") else {}),
        **({"review_aspects": aspects} if (aspects := visible_aspects(r, info)) else {}),
        **({"comparable_spend": comparable} if (comparable := comparable_spend(
            r, candidates.plan.meal, market_of(args))) else {}),
        "price_jpy": card.price,
        **(budget_fields(budget_price, args.budget) if args.budget else {}),
        **({"budget_evidence": {"currency": spend.currency, "kind": spend.kind,
                                "low": spend.low, "high": spend.high}} if spend else {}),
        "budget_range": visit_budget(r, args),
        **({"price_text": stated} if (stated := stated_price(r, info)) else {}),
        **({"menu_price_range": dishes} if not stated and (dishes := menu_price_range(info)) else {}),
        "smoking": smoking_status(info, r),
        "basement": is_basement(venue_address(r, info)),
        "seats": seat_count(info, r),
        # Its rules read Japanese. In a translated review they take any words for a dish.
        "recommended_dishes": recommended_dishes([card.texts]) if mined else [],
        "dish_signals": (extract_dishes([card.texts]) + fruit_signals([card.texts]))[:5] if mined else [],
        "facilities": facility_signals(info),
        "avg_price_jpy": budget_midpoint(visit_budget(r, args)) or (
            card.price if course and course.get("source") != "menu_fallback" else None),
        "plan": course["name"] if course else None,
        "recommended_plan": course["name"] if course else None,
        "booking_plan_default": "seat_only",
        "plan_source": (course.get("source") if course else None)
        or ("online_course" if course else None),
        "quality_band": "unrated" if r.get("unrated") else candidates.quality_band(r),
        "provider": r.get("provider") or candidates.primary_name,
        "market": getattr(args, "market", None) or "JP",
        **({"rating_source": r["rating_source"]} if r.get("rating_source") else {}),
        **{key: r[key] for key in ("naver_badges", "naver_booking_url") if r.get(key)},
        **({"remote_waitlist_url": info["remote_waitlist_url"]} if info.get("remote_waitlist_url") else {}),
        "also_on": r.get("also_on") or [],
        **({"venue": r["venue"]} if "venue" in r else {}),
        "food_evidence": r.get("food_evidence"),
        **card.food_match,
        "regional_dish": r.get("regional_dish"),
        "category_evidence": r.get("category_evidence"),
        "requested_slot": (
            "unsupported" if card.online is False else classify_slot([r], args.time)[0]
        )
        if args.date
        else "not_checked",
        **({"open_then": {k: v for k, v in visit.items() if v is not None}}
           if (visit := (info.get("_visit_assessment") or {}).get("open_then") or with_seat(restaurant_visit(r, info, args.date, args.time, destination_for(args)), r, args.time)) else {}),
        **({"visit_assessment": confirmed_assessment(info["_visit_assessment"], args)} if info.get("_visit_assessment") else {}),
        "available_times": []
        if card.online is False
        else (r.get("available_times") or []),
        "availability_7d": card.days,
        **({"booking_limits": r["booking_limits"]} if r.get("booking_limits") else {}),
        **({"seat_offers": {**offers, "days": {day: offers["days"][day] for day in sorted(offers["days"])[:7]}}}
           if (offers := r.get("seat_offers")) else {}),  # the card has the later ones
    }


def _score_fields(args, candidates, card):
    r, info, course = card.row, card.info, card.course
    return {
        "score": card.score,
        **({"context_fit": info["context_fit"]} if info.get("context_fit") else {}),
        "enrich_failed": bool(info.get("_enrich_failed")),
        "online_booking": card.online,
        **({"walk_in_only": True} if walk_in_only(info) else {}),
        "quality_tags": _quality_tags(r),
        "weighted_rating": None if r.get("reputation") else round(_bayes_rating(r, candidates.ctx["mean_rating"]), 3),
        **({"reputation": r["reputation"]} if r.get("reputation") else {}),
        "score_breakdown": {
            k: round(v, 3)
            for k, v in _score_parts(
                r,
                args,
                _assessment_price(r, candidates.plan.meal, course, card.price, budget=args.budget),
                candidates.ctx,
                info,
            ).items()
        },
        "score_weights": SCORE_WEIGHTS,
        "awards": labels(card.honours),
        "honours": card.honours or [],
        "reason": card.reason,
    }


def _page_fields(args, card):
    r, info = card.row, card.info
    return {
        "url": r["url"],
        **({"link_status": r["link_status"]} if r.get("link_status") else {}),
        "booking_url": None if r.get("link_status") else info.get("booking_url"),
        "card_html": card.path,
        "gallery_status": card.gallery_status,
        "menu_url": info.get("menu_url"),
        **{k: info.get(k) or r.get(k) for k in ("hours", "deal_badge", "max_discount_percent")
           if info.get(k) or r.get(k)},
        "official_url": info.get("official_url"),
        "official_menu_url": info.get("official_menu_url"),
        "phone": info.get("telephone") or r.get("telephone") or (info.get("google") or {}).get("telephone"),
        "access": render_access(info.get("access"), _lang(args)),
        "access_info": parse_access(info.get("access")),
        "photo_urls": restaurant_photos(info, r.get("photo_url"))[:5],
        **({k: list(info[k]) for k in ("menu_photos", "menu_files", "menu_links", "menu_board_urls") if info.get(k)}),
        **({"menu_provider": info["menu_provider"]} if info.get("menu_provider") else {}),
        **{key: info[key] for key in ("menu_asset_sources", "menu_asset_schedule", "menu_checked_at",
                                       "menu_current_assets", "menu_current_checked_at", "menu_assets_partial",
                                       "menu_book_metadata")
           if key in info},
        "menu_status": "unavailable" if info.get("_menu_failed") else info.get("menu_status") or (
            "partial" if info.get("menu_hints_only") else "loaded" if card_menu_items(info,limit=None) else
            "image_only" if info.get("menu_board_urls") or info.get("menu_photos") else
            "link_only" if info.get("menu_url") or info.get("menu_links") or info.get("menu_files") or info.get("official_menu_url") else "unavailable"),
        "menu_scope": info.get("menu_scope") or ("popular_dishes" if info.get("menu_hints_only") else "source_items" if card_menu_items(info,limit=None) else "menu_link" if info.get("menu_url") or info.get("menu_links") or info.get("menu_files") or info.get("official_menu_url") else "menu_photos" if info.get("menu_board_urls") or info.get("menu_photos") else "unavailable"),
        **({"menu_source":info["menu_source"]} if info.get("menu_source") else {}),
        **({"menu_hints_only":True} if info.get("menu_hints_only") else {}),
        "menu_item_count": len(card_menu_items(info, limit=None)),
        "menu_preview_count": len(card_menu_items(info)),
        "drink_menu_count": len(info.get("drink_menu") or []),
        **({"menu_items": items, "menu_items_scope": "source_rows"}
           if (items := full_menu_items({**info, "provider": info.get("provider") or r.get("provider"),
                                        "url": info.get("url") or r.get("url")})) else {}),
        "data_sources": info.get("data_sources", {}),
    }


def _food_fields(args, candidates, card):
    r, info, course = card.row, card.info, card.course
    ayce, genre = _ayce_offer(info, course, r.get("name")), _genre_class(r, args.genre, info)
    return {
        "all_you_can_eat": ayce["food"],
        "ayce": ayce,
        "ayce_food": ayce["food"],
        "ayce_drink": ayce["drink"],
        "genre_primary": genre["primary"],
        "genre_tokens": genre["tokens"],
        "genre_sibling": None
        if r.get("regional_dish") or candidates.cuisine_match(r)
        else genre["sibling"],
        "child_warning": _child_warning(info, course),
        "courses": [
            {
                "name": c.get("name"),
                "price_jpy": c.get("price_jpy"),
                "all_you_can_eat": _is_ayce(c.get("name"), c.get("summary")),
                "ayce": _ayce_info(c.get("name"), c.get("summary")),
            }
            for c in shown_courses(
                info.get("courses") or [], args.date, getattr(args, "time", None), args.people, market=destination_for(args))[:10]
        ],
        "lunch_menu": [
            {"name": m.get("name"), "price_jpy": m.get("price_jpy")}
            for m in (info.get("lunch_menu") or [])[:10]
        ],
        **({"review_basis": info["review_basis"]} if info.get("review_basis") else {}),
        "review_excerpts": [
            {
                "title": x.get("title"),
                "rating": x.get("rating"),
                "visit": x.get("visit"),
                "excerpt": x.get("excerpt") or "",
            }
            for x in (info.get("reviews_recent") or [])[:5]
        ],
        **({"diet": evidence(r, info, course, args)} if needs(args) else {}),
        **({"dish_found": "menu" if "verified_named_food" in card.food_match else found_in(r, info, args.dish)}
           if getattr(args, "dish", None) else {}),
    }


def _visit_fields(args, candidates, card, assist):
    r, info, course = card.row, card.info, card.course
    allergies, service = _allergy_list(args), _meal_service(r, info)
    charge, rules = _service_charge(info, course), _house_rules(info, course)
    payment = _payment_info(info, args.genre, r.get("name"), market_of(args))
    confirmation = confirmation_fields(args)
    to_confirm = [] if card.online is False else [
        "card_binding_or_prepay", "cancellation_policy", "final_course_and_total", "meal_service"]
    to_confirm += [name for name, needed in (
        ("allergy_confirmation", confirmation.get("allergy_confirmation")),
        ("raw_food_confirmation", _no_raw(args)),
        ("avoided_ingredient_confirmation", _avoid_list(args)),
        ("service_charge_confirmation", charge["has_service_charge"] is None),
        ("house_rules_confirmation", rules),
        ("payment_confirmation", payment["cash_warning"]),
    ) if needed]
    return {
        "address": venue_address(r, info),
        **({"address_display": info["address_display"]} if info.get("address_display") else {}),
        "station": place_label(r, _lang(args)),
        "distance_m": _dist(r),
        "hero_photo_url": next(iter(restaurant_photos(info, r.get("photo_url"))), None),
        "pills": _review_pills(info, course, candidates.summary["query"]["preferences"], r.get("name")),
        **({"review_topics": info["review_topics"]} if info.get("review_topics") else {}),
        "view": _view_info(info, course),
        "vegetarian": _veg_info(info, course),
        "preferences_matched": card.pref_matches,
        "preference_bonus": card.pref_bonus,
        "allergy_warnings": _allergy_warnings(info, course, allergies),
        **confirmation,
        "allergy_booking_note_ja": _allergy_booking_note_ja(allergies),
        "raw_food": {**card.raw, "penalty": card.raw_penalty},
        "no_raw_booking_note_ja": _no_raw_booking_note_ja(args),
        "avoid_foods": card.avoided,
        "avoid_booking_note_ja": _avoid_booking_note_ja(args),
        "service_charge": charge,
        "house_rules": rules,
        "payment": payment,
        "review_summary": card.review if assist else _translate_text(card.review, _lang(args)),
        **({"localized_summary": True} if assist else {}),
        "meal_service": service,
        "meal_match": service not in ("only_lunch", "only_dinner")
        or service == "only_" + candidates.plan.meal,
        "card_binding": "confirm_at_booking",
        "needs_jp_confirm": to_confirm,
    }


def _record(args, candidates, card, assist):
    """The one restaurant record that recommend, favorite and booking share."""
    return {
        **_place_fields(args, candidates, card),
        **_score_fields(args, candidates, card),
        **_page_fields(args, card),
        **_food_fields(args, candidates, card),
        **_visit_fields(args, candidates, card, assist),
    }


def _file_size(path):
    return os.path.getsize(path) if path and os.path.isfile(path) else 0


def publish(run: Run, candidates: Candidates, selection: Selection, cards: Cards, render_card, write_compare):
    args, assist, first_rank, summary = run.args, run.assist, run.first_rank, candidates.summary
    published, late_leads, late_rejected = [], [], []
    with preserve_labels(cards.preserved if assist else (), cards.translations if assist else {}):
        match = listing_matcher(getattr(args, "keyword", None) or getattr(args, "genre", None),
                                getattr(args, "market", "JP"))
        rank = first_rank - 1
        for source_rank, (item, prefetched) in enumerate(zip(cards.emitted, cards.prefetched), first_rank):
            row, info = item[0], prefetched[0]
            if getattr(args, "now", False):
                assessment = assess_visit(row, info, args)
                if assessment["tier"] != "confirmed":
                    visit = assessment["open_then"] or {}
                    key = "closed_at_visit" if visit.get("status") == "closed" else "unconfirmed_at_visit"
                    summary["discovery"][key] = summary["discovery"].get(key, 0) + 1
                    if key == "unconfirmed_at_visit":
                        summary["discovery"]["hours_unconfirmed"] = True
                    if assessment["tier"] in {"likely", "check_first"} and not needs(args):
                        late_leads.append((row, info))
                    elif assessment["tier"] == "excluded":
                        late_rejected.append((row, info))
                    continue
                info["_visit_assessment"] = assessment
            proposed_rank = rank + 1
            texts = cards.summaries if proposed_rank == source_rank else {str(proposed_rank): cards.summaries.get(str(source_rank)) or cards.summaries.get(row["name"])}
            card = _shown(args, match, texts, proposed_rank, item, prefetched)
            if getattr(run.context_ranker,"selected",False) and not run.context_ranker.selected_match(card.row,card.info,card.course):
                continue
            if getattr(args,"strict_named_food",False) and not getattr(run.context_ranker,"selected",False):
                from tabetai.application.search.dish import named_food_evidence
                proof = named_food_evidence(card.row, card.info, args.dish, args=args,
                                            scope_resolver=getattr(run.context_ranker, "resolver", None))
                if not proof or not proof.get("printed_title") or not proof.get("source_provider"):
                    continue
                # Never display a weaker listing/review hint in place of
                # the precise title that admitted this ranked row.
                verified = {key: proof[key] for key in ("basis", "printed_title", "source_provider",
                                                        "requires_restaurant_confirmation")}
                card.food_match = {"food_match": {"basis": "menu", "item": verified["printed_title"]},
                                   "verified_named_food": verified}
                card.info = {**card.info, "_verified_named_food": verified}
            rank = proposed_rank
            if callable(record_match := getattr(run.context_ranker,"record_candidate_match",None)):
                record_match(card.row,card.info,card.course)
            # Non-assisted paths can bring a whole list in the detail page.
            # Do not derive a denominator from the five display excerpts.
            source = card.row.get("provider") or candidates.primary_name
            if "review_topics" not in card.info and card.info.get("reviews_read"):
                topics = venue_topics(source, card.row, card.info, card.info["reviews_read"])
                card.info["review_topics"] = [topics] if topics else []
            card.info.pop("review_signals", None)
            card.info.pop("review_analysis_coverage", None)
            card.info.pop("review_analysis_diagnostics", None)
            card.info.pop("provisional_context", None)
            if run.context_ranker:
                if provisional := run.context_ranker.provisional_for(card.row, card.info, card.course):
                    card.info["provisional_context"] = provisional
            if getattr(args, "review_mode", "observations") == "off":
                # Empty is intentional: prevent the renderer's fallback from
                # re-evaluating an opted-out comparative signal.
                card.info["review_signals"] = []
            else:
                from tabetai.domain.review_comparison import review_analysis
                analysis = review_analysis(args, card.row, card.info)
                card.info["review_signals"] = analysis["signals"]
                card.info["review_analysis_coverage"] = analysis["coverage"]
                card.info["review_analysis_diagnostics"] = analysis["diagnostics"]
            with open(card.path, "w", encoding="utf-8") as f:
                f.write(render_card(rank, {**card.row, "score": card.score}, card.info, card.course, args, card.reason,
                                    card.review, card.days))
            card.honours = held(card.row, card.info)
            shown = "restaurants" if rank < first_rank + args.limit else "more_restaurants"
            summary[shown].append(_record(args, candidates, card, assist))
            published.append((row, info))
        if getattr(args, "now", False):
            selected = bool(getattr(run.context_ranker,"selected",False) or getattr(args,"strict_named_food",False))
            leads = [] if selected else [*selection.visit_leads,*late_leads]
            rejected = [] if selected else [*selection.rejected_visits,*late_rejected]
            summary["alternatives"], summary["visit_metrics"] = alternatives(
                args,published,leads,rejected,count=len(summary["restaurants"]))
            summary.update(delivery_fields(args, summary["alternatives"], count=len(summary["restaurants"])))
        _finish(run, candidates, selection, cards, write_compare)
        return summary


def _finish(run, candidates, selection, cards, write_compare):
    """What the whole answer says beside its places, and the summary file."""
    args, catalog, summary = run.args, run.catalog, candidates.summary
    summary.update(confirmation_fields(args))
    if run.context_ranker:
        summary["context_recommendation"] = run.context_ranker.summary()
    # Existing ranking and eligibility run exactly once. No independently
    # approved blind holdout for a live review policy is shipped.
    enabled = getattr(args, "review_mode", "observations") != "off"
    # Preserve the combined historical counter while separating delivered and
    # backup denominators. A missing comparator is not an adverse score.
    groups = {name: group_coverage(summary[key] if enabled else []) for name,key in
              (("emitted","restaurants"),("backup","more_restaurants"))}
    if not enabled:
        groups["emitted"]["cards"], groups["backup"]["cards"] = len(summary["restaurants"]),len(summary["more_restaurants"])
        for group in groups.values():
            group["analysis_enabled"] = False
    coverage = group_coverage((*summary["restaurants"],*summary["more_restaurants"]) if enabled else [])["coverage"]
    summary["review_recommendation"] = {
        "mode": "observations" if enabled else "off",
        "enabled": list(coverage) if enabled else [],
        "rank_mode": "neutral", "points_changed_candidates": 0,
        "reason": "independent_blind_holdout_missing" if enabled else "review_comparison_disabled",
        "coverage": coverage, "groups": groups,
        "note": "Observed differences describe evidence only; insufficiency is not a penalty or proof of fraud.",
    }
    selected_context = bool(getattr(run.context_ranker,"selected",False))
    if selected_context:
        summary["expected"] = len(summary["restaurants"])
        confirmed = len(summary["restaurants"])
        if run.context_ranker.flexible:
            from .flexible import complete_leads
            complete_leads(run, candidates, selection, confirmed)
        room = min(3,max(0,args.limit-confirmed))
        general = getattr(selection,"context_alternatives",[])[:room] if run.context_ranker.flexible else []
        # These are not venue cards for the chosen food, not comparison or
        # pick candidates, and never imply the requested dish or availability.
        summary["context_alternatives"] = general
        cmeta = summary["context_recommendation"]
        cmeta["context_general_alternatives"] = len(general)
        cmeta["context_stage_counts"].update(
            listed_pool=summary["discovery"].get("pool_size",0),
            enriched=summary["discovery"].get("enriched_candidates",0),
            emitted=confirmed)
        if confirmed < args.limit:
            summary["context_next_action"] = "offer_verify_or_broader_food_search"
    if getattr(args,"strict_named_food",False):
        summary["named_food_recommendation"]={"status":"matched" if summary["restaurants"] else "no_verified_menu_matches",
                                              "matched":len(summary["restaurants"]),
                                              "requires_restaurant_confirmation":True}
        summary["expected"]=len(summary["restaurants"])
        if not summary["restaurants"]:
            summary["context_next_action"]="offer_verify_or_broader_food_search"
    context = summary.get("context_recommendation",{})
    if selected_context or getattr(args, "strict_named_food", False):
        from tabetai.application.recommendation.lead_groups import separate_delivered
        separate_delivered(summary)
        if selected_context:
            context["context_general_alternatives"] = len(summary["context_alternatives"])
        if "named_food_recommendation" in summary:
            summary["named_food_recommendation"]["advisories_shown"] = len(summary.get("named_food_advisories", []))
        if write_leads := getattr(run, "write_leads", None):
            summary.update(write_leads(args, summary))
    if run.context_ranker and context.get("mode") != "shadow" and (directions := context.get("context_directions")):
        summary["context_directions"] = directions
    if args.budget:
        from tabetai.domain.market_directory import MARKET_DIRECTORY
        summary["budget_currency"] = MARKET_DIRECTORY[market_of(args) or "JP"][1]
    if getattr(args, "menu_release", None):
        from tabetai.domain.menu_release import apply
        apply(summary["restaurants"], args.market, args.keyword or args.genre, args.menu_release)
    from tabetai.domain.result_knowledge import annotate
    annotate(summary, args)
    listed = candidates.pool_all + candidates.regional_rows
    # Preserve the actual display order privately, independent of later pool changes.
    summary["delivered_ids"] = [
        {"rank": item["rank"], "provider": item["provider"], "market": getattr(args, "market", None) or "JP",
         "listing": str(item["place"].get("id") or item["url"])}
        for item in summary["restaurants"]
    ]
    summary["translation"] = {
        **cards.stats,
        "pending_file": cards.pending_path,
        "lint_warnings": cards.lint,
        "note": "pending strings must be batch-translated by the agent and injected "
        "with render-translations before full cards are presented; cache "
        "(seed+local) only saves tokens, correctness comes from that step",
    }
    if run.assist:
        summary["translation"]["note"] = "Host text applied before rendering."
    if run.others and not candidates.ranks_ten and run.first_rank == 1 and not (selected_context or getattr(args,"strict_named_food",False)):
        summary.update(run.others.preview(listed + _known_places(cards.emitted), getattr(args, "skip_urls", ())))
    summary["elapsed_s"] = round(time.monotonic() - run.started, 3)
    artifacts = [item.get("card_html") for item in summary["restaurants"]]
    summary["delivery_metrics"] = {
        "card_bytes": sum(map(_file_size, artifacts)),
        "missing_cards": sum(not path or not os.path.isfile(path) for path in artifacts),
        "unfilled": max(0, args.limit - len(artifacts)),
    }
    spath = os.path.join(args.out_dir, "recommend-summary.json")
    summary["summary_json"] = spath
    # The comparison is generated when the user asks for it. The pick is needed at once.
    summary["pick"] = pick_for_me(summary["restaurants"])
    summary["compare_html"] = None
    if (selected_context or getattr(args,"strict_named_food",False)) and len(summary["restaurants"]) < args.limit:
        summary["next_step"] = ("Only show places whose actual evidence matches the chosen food. "
                                "If none match, say so; ask whether to widen or choose another direction.")
    elif getattr(args, "now", False) and len(summary["restaurants"]) < args.limit:
        summary["next_step"] = ("Show the independent checkable alternatives, if any. Offer to verify one, change the time, "
                                "or widen the area only if the user wants. Do not treat leads as open.")
    elif not summary["restaurants"]:
        summary["next_step"] = ("The program found nothing for this request. Judge from the chat what helps most: the web "
                                "for the same wish (references/errors.md), or another area or cuisine.")
    summary["compare_deferred"] = not getattr(args, "with_compare", False)
    if summary["restaurants"] and not summary["compare_deferred"]:
        summary["compare_html"], summary["pick"] = write_compare(summary, args.out_dir, args)
    summary["delivery_metrics"]["comparison_bytes"] = _file_size(summary["compare_html"])
    summary["deferred"] = {
        "gallery": True,
        "compare": summary["compare_deferred"],
        "note": "On demand: `gallery --url <url>`, `compare --summary <summary>`, "
        "`vacancy --days 7` for the selected restaurant",
    }
    if callable(getattr(catalog, "http_stats", None)):
        summary["http_stats"] = catalog.http_stats()
    with open(spath, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    if candidates.ranks_ten:
        summary["next_rows"] = later = getattr(selection.combined_reply, "later", [])
        unrated = [row for row in later if row.get("unrated")]
        summary["listed"] = listed + _known_places(cards.emitted) + unrated
