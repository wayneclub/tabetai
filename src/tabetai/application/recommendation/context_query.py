"""Capture original guest constraints for opt-in context searches."""

from tabetai.ports.catalog import SearchQuery


def original_query(args):
    """Freeze normalized *guest* inputs before injecting the selected food.

    Query-only defaults (two people/meal derived from noon) are deliberately
    absent. An adapter's mandatory wire defaults are not guest slot evidence.
    """
    return SearchQuery(
        market=args.market, destination=dict(args.destination or {}), area=args.area,
        genre=args.genre, keyword=args.keyword, dish=tuple(args.dish or ()),
        vacancy_date=args.date, vacancy_time=args.time,
        people=None if args.people_assumed else args.people, locale=args.locale,
        budget_max=args.budget, meal=args.meal, going_now=bool(args.now),
        pages=1, start_page=1, limit=20,
    )
