"""Render cards and publish the recommendation summary."""

import json
import os
import time

from tabetai.domain.local_calendar import destination_for
from tabetai.domain.platforms import facts
from tabetai.application.dietary import evidence, needs
from tabetai.application.search.dish import found_in
from tabetai.application.integration.combined import identity
from tabetai.application.search.discovery import classify_slot
from tabetai.domain.food_hours import restaurant_visit
from tabetai.domain.market_food import listing_matcher, menu_evidence
from tabetai.domain.awards import held, labels, with_text_honours
from tabetai.domain.dishes import extract_dishes, fruit_signals, recommended_dishes
from tabetai.domain.facilities import facility_signals
from tabetai.domain.course_rules import shown_courses
from tabetai.domain.ranking import (
    SCORE_WEIGHTS,
    _bayes_rating,
    _dist,
    _genre_class,
    _meal_budget_low,
    _meal_service,
    _score_parts,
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
from tabetai.domain.values import budget_midpoint, is_basement, no_rating_yet, restaurant_photos, seat_count, smoking_status, stated_price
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


def publish(run: Run, candidates: Candidates, selection: Selection, cards: Cards, render_card, write_compare):
    args = run.args
    catalog = run.catalog
    assist = run.assist
    first_rank = run.first_rank
    _t0 = run.started
    summary, ctx = candidates.summary, candidates.ctx
    emitted, prefetched = cards.emitted, cards.prefetched
    summaries, preserved = cards.summaries, cards.preserved
    _tstats, _pending_path, _lint = cards.stats, cards.pending_path, cards.lint
    quality_band, cuisine_match = candidates.quality_band, candidates.cuisine_match
    primary_name, meal = candidates.primary_name, candidates.plan.meal
    mine_reviews = facts(primary_name).mine_reviews
    prefs = summary["query"]["preferences"]
    ranks_ten, combined_reply = candidates.ranks_ten, selection.combined_reply
    pool_all, regional_rows = candidates.pool_all, candidates.regional_rows
    match = listing_matcher(getattr(args, "keyword", None) or getattr(args, "genre", None),
                            getattr(args, "market", "JP"))
    for i, (
        (r, info, course, price, score, pref_matches, pref_bonus, raw_pen, raw_ri, avoid_infos),
        (info, gallery_status, avail7),
    ) in enumerate(zip(emitted, prefetched), first_rank):
        reasons = []
        food_match = {}
        if match:
            food_details = menu_evidence(match, info) or r.get("food_match")
            if not food_details:
                food_details = {"basis": "listing" if match(r) or match(info) else "unverified"}
            food_match = {"food_match": food_details}
        if args.budget and price and price <= args.budget:
            reasons.append(_t(args, "within"))
        if args.time and args.time in (r.get("available_times") or []):
            reasons.append(_t(args, "bookable", t=args.time))
        if (r.get("rating") or 0) >= 3.6:
            reasons.append(_t(args, "rating35"))
        reason = "、".join(reasons) or _t(args, "closest")
        path = os.path.join(args.out_dir, f"recommend-card-{i}.html")
        online_booking = _online_booking(info, r)
        review = summaries.get(str(i)) or summaries.get(r["name"])
        # Deeper review samples arrive after scoring; a competition title
        # found only there still earns its bonus and honour here, once.
        _texts = " ".join(str(x) for x in [
            review,
            *((rev.get("title"), rev.get("excerpt")) for rev in info.get("reviews_recent") or ()),
        ] if x)
        info["honours"] = with_text_honours(held(r, info), _texts)
        if (not info.get("champion_counted")
                and any(h["kind"] in ("champion", "best_bars") for h in info["honours"] or ())):
            score = round(score + 3.0, 1)  # flat bonus + awards component
            info["champion_counted"] = True
        with preserve_labels(preserved if assist else ()), open(path, "w", encoding="utf-8") as f:
            f.write(render_card(i, {**r, "score": max(0.0, min(100.0, score))}, info, course, args, reason, review, avail7))
        (summary["restaurants"] if i < first_rank + args.limit else summary["more_restaurants"]).append(
            {
                "rank": i,
                "name": r["name"],
                "venue_alias": info.get("venue_alias"),
                "place": {k: v for k, v in identity(r, info).items() if v},
                "rating": r.get("rating"),
                "reviews": r.get("reviews"),
                **({"no_rating_yet": True} if no_rating_yet(r, info) else {}),
                **({k: r.get(k) for k in ("source_rating", "source_reviews")} if r.get("source_rating") else {}),
                **({"google": info["google"]} if info.get("google") else {}),
                "price_jpy": price,
                "budget_range": r.get("budget_dinner") or r.get("budget_lunch"),
                **({"price_text": stated} if (stated := stated_price(r, info)) else {}),
                "smoking": smoking_status(info, r),
                "basement": is_basement(info.get("address") or r.get("address")),
                "seats": seat_count(info, r),
                # Its rules read Japanese. In a translated review they take any words for a dish.
                "recommended_dishes": [] if not mine_reviews else recommended_dishes([_texts]),
                "dish_signals": [] if not mine_reviews else (extract_dishes([_texts]) + fruit_signals([_texts]))[:5],
                "facilities": facility_signals(info),
                "avg_price_jpy": (budget_midpoint(r.get("budget_dinner"))
                                  or budget_midpoint(r.get("budget_lunch")) or price),
                "plan": course["name"] if course else None,
                "recommended_plan": course["name"] if course else None,
                "booking_plan_default": "seat_only",
                "plan_source": (course.get("source") if course else None)
                or ("online_course" if course else None),
                "quality_band": "unrated" if r.get("unrated") else quality_band(r),
                "provider": r.get("provider") or primary_name,
                "market": getattr(args, "market", None) or "JP",
                **({"rating_source": r["rating_source"]} if r.get("rating_source") else {}),
                **{key: r[key] for key in ("naver_badges", "naver_booking_url") if r.get(key)},
                **({"remote_waitlist_url": info["remote_waitlist_url"]} if info.get("remote_waitlist_url") else {}),
                "also_on": r.get("also_on") or [],
                **({"venue": r["venue"]} if "venue" in r else {}),
                "food_evidence": r.get("food_evidence"),
                **food_match,
                "regional_dish": r.get("regional_dish"),
                "category_evidence": r.get("category_evidence"),
                "requested_slot": (
                    "unsupported" if online_booking is False else classify_slot([r], args.time)[0]
                )
                if args.date
                else "not_checked",
                **({"open_then": {k: v for k, v in visit.items() if v is not None}}
                   if (visit := restaurant_visit(r, info, args.date, args.time, destination_for(args))) else {}),
                "available_times": []
                if _online_booking(info, r) is False
                else (r.get("available_times") or []),
                "availability_7d": avail7,
                "score": max(0.0, min(100.0, score)),
                "enrich_failed": bool(info.get("_enrich_failed")),
                "online_booking": _online_booking(info, r),
                **({"walk_in_only": True} if walk_in_only(info) else {}),
                "quality_tags": _quality_tags(r),
                "weighted_rating": None if r.get("reputation") else round(_bayes_rating(r, ctx["mean_rating"]), 3),
                **({"reputation": r["reputation"]} if r.get("reputation") else {}),
                "score_breakdown": {
                    k: round(v, 3)
                    for k, v in _score_parts(
                        r,
                        args,
                        (_meal_budget_low(r, meal) or price)
                        if (course and course.get("source") == "menu_fallback")
                        else price,
                        ctx,
                        info,
                    ).items()
                },
                "score_weights": SCORE_WEIGHTS,
                "awards": labels(held(r, info)),
                "honours": held(r, info) or [],
                "reason": reason,
                "url": r["url"],
                **({"link_status": r["link_status"]} if r.get("link_status") else {}),
                "booking_url": None if r.get("link_status") else info.get("booking_url"),
                "card_html": path,
                "gallery_status": gallery_status,
                "menu_url": info.get("menu_url"),
                "official_url": info.get("official_url"),
                "official_menu_url": info.get("official_menu_url"),
                "phone": info.get("telephone") or r.get("telephone") or (info.get("google") or {}).get("telephone"),
                "access": render_access(info.get("access"), _lang(args)),
                "access_info": parse_access(info.get("access")),
                "photo_urls": restaurant_photos(info, r.get("photo_url"))[:5],
                **({"menu_photos": list(info["menu_photos"])} if info.get("menu_photos") else {}),
                **({"menu_provider": info["menu_provider"]} if info.get("menu_provider") else {}),
                "menu_status": "unavailable"
                if info.get("_menu_failed")
                else info.get("menu_status", "loaded"),
                "menu_scope": info.get("menu_scope", "courses_and_menu"),
                "data_sources": info.get("data_sources", {}),
                "all_you_can_eat": _ayce_offer(info, course, r.get("name"))["food"],
                "ayce": _ayce_offer(info, course, r.get("name")),
                "ayce_food": _ayce_offer(info, course, r.get("name"))["food"],
                "ayce_drink": _ayce_offer(info, course, r.get("name"))["drink"],
                "genre_primary": _genre_class(r, args.genre, info)["primary"],
                "genre_tokens": _genre_class(r, args.genre, info)["tokens"],
                "genre_sibling": None
                if r.get("regional_dish") or cuisine_match(r)
                else _genre_class(r, args.genre, info)["sibling"],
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
                **({"dish_found": found_in(r, info, args.dish)} if getattr(args, "dish", None) else {}),
                "address": info.get("address") or r.get("address"),
                "station": place_label(r, _lang(args)),
                "distance_m": _dist(r),
                "hero_photo_url": info.get("hero_photo_url") or r.get("photo_url"),
                "pills": _review_pills(info, course, prefs, r.get("name")),
                "view": _view_info(info, course),
                "vegetarian": _veg_info(info, course),
                "preferences_matched": pref_matches,
                "preference_bonus": pref_bonus,
                "allergy_warnings": _allergy_warnings(info, course, _allergy_list(args)),
                "allergy_booking_note_ja": _allergy_booking_note_ja(_allergy_list(args)),
                "raw_food": {**raw_ri, "penalty": raw_pen},
                "no_raw_booking_note_ja": _no_raw_booking_note_ja(args),
                "avoid_foods": avoid_infos,
                "avoid_booking_note_ja": _avoid_booking_note_ja(args),
                "service_charge": _service_charge(info, course),
                "house_rules": _house_rules(info, course),
                "payment": _payment_info(info, args.genre, r.get("name")),
                "review_summary": review if assist else _translate_text(review, _lang(args)),
                **({"localized_summary": True} if assist else {}),
                "meal_service": _meal_service(r, info),
                "meal_match": _meal_service(r, info) not in ("only_lunch", "only_dinner")
                or _meal_service(r, info) == "only_" + meal,
                "card_binding": "confirm_at_booking",
                "needs_jp_confirm": (
                    []
                    if _online_booking(info, r) is False
                    else [
                        "card_binding_or_prepay",
                        "cancellation_policy",
                        "final_course_and_total",
                        "meal_service",
                    ]
                )
                + (["allergy_confirmation"] if _allergy_list(args) else [])
                + (["raw_food_confirmation"] if _no_raw(args) else [])
                + (["avoided_ingredient_confirmation"] if _avoid_list(args) else [])
                + (
                    ["service_charge_confirmation"]
                    if _service_charge(info, course)["has_service_charge"] is None
                    else []
                )
                + (["house_rules_confirmation"] if _house_rules(info, course) else [])
                + (
                    ["payment_confirmation"]
                    if _payment_info(info, args.genre, r.get("name"))["cash_warning"]
                    else []
                ),
            }
        )
    # Preserve the actual display order privately, independent of later pool changes.
    summary["delivered_ids"] = [
        {"rank": item["rank"], "provider": item["provider"], "market": getattr(args, "market", None) or "JP",
         "listing": str(item["place"].get("id") or item["url"])}
        for item in summary["restaurants"]
    ]
    summary["translation"] = {
        **_tstats,
        "pending_file": _pending_path,
        "lint_warnings": _lint,
        "note": "pending strings must be batch-translated by the agent and injected "
        "with render-translations before full cards are presented; cache "
        "(seed+local) only saves tokens, correctness comes from that step",
    }
    if assist:
        summary["translation"]["note"] = "Host text applied before rendering."
    if run.others and not ranks_ten and first_rank == 1:
        listed = pool_all + regional_rows + _known_places(emitted)
        summary.update(run.others.preview(listed, getattr(args, "skip_urls", ())))
    summary["elapsed_s"] = round(time.monotonic() - _t0, 3)
    artifacts = [item.get("card_html") for item in summary["restaurants"]]
    summary["delivery_metrics"] = {
        "card_bytes": sum(os.path.getsize(path) for path in artifacts if path and os.path.isfile(path)),
        "missing_cards": sum(not path or not os.path.isfile(path) for path in artifacts),
        "unfilled": max(0, args.limit - len(artifacts)),
    }
    spath = os.path.join(args.out_dir, "recommend-summary.json")
    summary["summary_json"] = spath
    # The comparison is generated when the user asks for it. The pick is needed at once.
    summary["pick"] = pick_for_me(summary["restaurants"])
    summary["compare_html"] = None
    if not summary["restaurants"]:
        summary["next_step"] = ("The program found nothing for this request. Judge from the chat what helps most: the web "
                                "for the same wish (references/errors.md), or another area or cuisine.")
    summary["compare_deferred"] = not getattr(args, "with_compare", False)
    if summary["restaurants"] and not summary["compare_deferred"]:
        summary["compare_html"], summary["pick"] = write_compare(summary, args.out_dir, args)
    comparison = summary.get("compare_html")
    summary["delivery_metrics"]["comparison_bytes"] = (
        os.path.getsize(comparison) if comparison and os.path.isfile(comparison) else 0)
    summary["deferred"] = {
        "gallery": not getattr(args, "with_gallery", False),
        "compare": summary["compare_deferred"],
        "note": "On demand: `gallery --url <url>`, `compare --summary <summary>`, "
        "`vacancy --days 7` for the selected restaurant",
    }
    if callable(getattr(catalog, "http_stats", None)):
        summary["http_stats"] = catalog.http_stats()
    with open(spath, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    if ranks_ten:
        summary["next_rows"] = combined_reply.later
        later = [row for row in combined_reply.later if row.get("unrated")]
        summary["listed"] = pool_all + regional_rows + _known_places(emitted) + later
    return summary
