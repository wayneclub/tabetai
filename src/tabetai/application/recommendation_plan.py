"""Resolve recommendation cost and evidence requirements once per query."""
from dataclasses import dataclass

from tabetai.domain.ranking import _meal_budget_low, _meal_service, _pick_course
from tabetai.domain.signals import _allergy_list, _avoid_list, _no_raw, _pref_list


@dataclass(frozen=True)
class RecommendationPlan:
    shortlist: bool
    meal: str
    budget: int | None
    menu_required: bool
    page_limit: int
    output_count: int
    target_count: int
    candidate_count: int

    def near_budget(self, row):
        price = _meal_budget_low(row, self.meal)
        return not self.budget or (price is not None and price <= self.budget * 2)

    def can_defer_menu(self, row, info):
        return (not self.menu_required and _meal_service(row, info) in ("only_lunch", "both")
                and bool(_pick_course(info.get("courses") or [], self.meal, self.budget)))


def plan_recommendation(args, catalog):
    menu_required = bool(_pref_list(args) or _no_raw(args) or _avoid_list(args)
                         or _allergy_list(args) or (getattr(args, "ayce", None) or "any") != "any")
    supported = all(callable(getattr(catalog, name, None)) for name in ("enrich_shortlist", "menus"))
    shortlist = supported and not menu_required
    backups = getattr(args, "backup_limit", None) or 0
    # A stricter evidence requirement widens ranking, never the requested output.
    output = args.limit + backups
    return RecommendationPlan(
        shortlist=shortlist,
        meal=args.meal or ("lunch" if (args.time or "12:00") < "15:00" else "dinner"),
        budget=args.budget, menu_required=menu_required,
        page_limit=getattr(args, "search_pages", None) or 3, output_count=output,
        target_count=output if shortlist else args.limit + 5,
        # Most well-rated rows may be full, so slot-only requests read more lists.
        candidate_count=30 if getattr(args, "available_only", False)
        else output if shortlist else args.limit + 5)
