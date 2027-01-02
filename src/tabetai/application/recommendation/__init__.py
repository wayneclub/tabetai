"""Compose discovery, enrichment, card preparation and publication."""

import time
from concurrent.futures import ThreadPoolExecutor

from tabetai.ports.catalog import Catalog

from .candidates import _availability_7d, discover
from .enrichment import enrich
from .plan import Run
from .preparation import prepare
from .publication import publish
from .retry import MAX_RECOMMEND_ATTEMPTS as MAX_RECOMMEND_ATTEMPTS
from .retry import RecommendFailed as RecommendFailed
from .retry import recommend_with_retry as recommend_with_retry


def recommend(
    args,
    *,
    catalog: Catalog,
    render_card,
    write_compare,
    prepare_photos=None,
    selector=None,
    assist=None,
    chosen=None,
    first_rank=1,
    others=None,
    google=None,
    context_ranker=None,
    write_leads=None,
    source_owner=None,
):
    """Fixed pipeline: search -> rating and review filters (auto-relax
    stepwise with a note when short) -> overall ranking -> fetch top cards ->
    fixed-template card HTML + compact summary. The agent only reads the
    summary and presents it; it does not process restaurants one by one.

    `chosen` continues an earlier run: those rows, in that order, become the
    cards from `first_rank` on. The searches then come from the cache.

    `others` is a combined search: more places for a short list, and their booking pages.
    `google` adds what Google Maps says about the cards."""
    _t0 = time.monotonic()
    if (args.area or "").strip().casefold() in {"富士山", "富士山口", "mt fuji", "mt. fuji", "mount fuji"}:
        raise ValueError(
            "Specify a Fuji area or station: 河口湖, 河口湖站, 富士吉田, 富士山站 or another exact area"
        )

    background, seat_pool = ThreadPoolExecutor(max_workers=8), ThreadPoolExecutor(max_workers=8)
    try:
        run = Run(
            args=args,
            catalog=catalog,
            background=background,
            seat_pool=seat_pool,
            started=_t0,
            availability=_availability_7d,
            first_rank=first_rank,
            chosen=chosen,
            selector=selector,
            assist=assist,
            others=others,
            google=google,
            context_ranker=context_ranker,
            write_leads=write_leads,
            source_owner=source_owner,
            prepare_photos=prepare_photos,
        )
        candidates = discover(run)
        selection = enrich(run, candidates)
        cards = prepare(run, candidates, selection)
        return publish(run, candidates, selection, cards, render_card, write_compare)
    finally:
        background.shutdown(wait=False, cancel_futures=True)
        seat_pool.shutdown(wait=False, cancel_futures=True)
        if google:
            google.stop()
