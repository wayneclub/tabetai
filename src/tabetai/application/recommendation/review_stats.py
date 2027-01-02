"""Short-lived, source-local diagnostics. No score or display decisions."""
import hashlib
import json
import os
from pathlib import Path
import time

from tabetai.domain.platforms import DEFAULT, MAP_SOURCE
from tabetai.domain.review_distribution import NATIVE_HISTOGRAM, distribution, histogram_eligible
from tabetai.storage.private_file import save

DAY = 86400
TTL = 7 * DAY
_FIELDS = ("records", "long_texts", "largest_group", "known_history", "limited_history", "dated",
           "week", "prior_28", "votes", "top_votes")
_FLAGS = ("burst", "repeated_text", "limited_history", "concentrated")


def _path(market, row):
    provider = row.get("provider") or DEFAULT
    if not isinstance(provider, str) or not isinstance(market, str) or not market:
        return None
    if row.get("rating_source") not in (None, provider) or row.get("market") not in (None, market):
        return None
    ident = row.get("provider_id") or row.get("id") or row.get("locationId")
    if type(ident) not in (int, str) or not ident:
        return None
    ident = str(ident).removeprefix(provider + ":").strip()
    if ident.casefold() in ("", "none", "null", "0"):
        return None
    digest = hashlib.sha256(json.dumps([market, provider, ident]).encode()).hexdigest()
    root = os.environ.get("TABETAI_CACHE_DIR") or os.path.expanduser("~/.cache/tabetai")
    return Path(root, "review-stats-v1", digest)


def _clean(data):
    if not isinstance(data, dict):
        return {}
    values = {k: data[k] for k in _FIELDS if type(data.get(k)) is int and 0 <= data[k] <= 10**10}
    if not (values.get("records") or values.get("votes")):
        return {}
    flags = data.get("signals")
    values["signals"] = [s for s in _FLAGS if isinstance(flags, list) and s in flags]
    return values


def _read(path, now, before=None, *, previous=False):
    try:
        with path.open("rb") as f:
            data = json.loads(f.read(4096))
        if not isinstance(data, dict) or type(data.get("at")) not in (int, float):
            return {}
        if before is not None and data["at"] > before:
            return {}
        age = now - data["at"]
        if not 0 <= age < TTL:
            return {}
        stats = _clean(data.get("stats"))
        if previous:
            return {"at": data["at"], "stats": stats}
        if stats and age >= DAY:
            stats.pop("week", None)
            stats.pop("prior_28", None)
            stats["signals"] = [s for s in stats["signals"] if s != "burst"]
        return stats
    except (OSError, ValueError, RecursionError, OverflowError):
        return {}


def attach(market, rows, *, before=None):
    """Read once after listings arrive. Missing evidence stays unknown."""
    disabled = os.environ.get("TABETAI_NO_CACHE") == "1"
    now = time.time()
    for row in rows:
        row.pop("_review_stats", None)
        if disabled:
            continue
        path = _path(market, row)
        if path and (stats := _read(path, now, before)):
            row["_review_stats"] = stats


def remember(market, row, info, *, collected=None):
    """Record one observation, never combine partial evidence from different visits."""
    if (os.environ.get("TABETAI_NO_CACHE") == "1" or not isinstance(info, dict)
            or info.get("_enrich_failed") or info.get("_detail_deferred")):
        return
    path = _path(market, row)
    if not path:
        return
    provider = row.get("provider") or DEFAULT
    if info.get("provider") not in (None, provider) or info.get("rating_source") not in (None, provider):
        return
    if info.get("market") not in (None, market):
        return
    if info.get("provider_id") and row.get("provider_id") and info["provider_id"] != row["provider_id"]:
        return
    if info.get("id") and row.get("id") and str(info["id"]) != str(row["id"]):
        return
    integrity = info.get("review_integrity")
    audit = integrity.get(provider) if isinstance(integrity, dict) else None
    stats = _clean(audit)
    bands = provider == DEFAULT and bool(info.get("rating_half_bands"))
    raw = info.get("rating_half_bands") if bands else info.get("review_counts_by_rating")
    if provider == MAP_SOURCE:
        raw = info.get("histogram") or raw
    count = info.get("rating_vote_count") or info.get("reviews") or row.get("reviews") or row.get("source_reviews")
    if NATIVE_HISTOGRAM in info:
        observation = info[NATIVE_HISTOGRAM]
        if histogram_eligible(observation):
            count = observation["native_vote_total"]
            summary = distribution(provider, observation["bins"], count,
                                   bands=observation["basis"] == "half_point_bands", strict_totals=True)
        else:
            summary = None
    else:
        summary = distribution(provider, raw, count, bands=bands) if raw else None
    if summary and type(count) is int and summary["n"] == count:
        stats.update(votes=count, top_votes=summary["counts"][-1])
        stats.setdefault("signals", [])
        if summary.get("signal") == "concentrated":
            stats["signals"].append("concentrated")
    if not stats:
        return
    now = time.time()
    if collected is None:
        collected = now
    if type(collected) not in (float, int) or not 0 <= now - collected < TTL:
        return
    previous = _read(path, now, previous=True)
    if previous.get("at", 0) > collected:
        return
    old = previous.get("stats", {})
    if old == stats or (old.get("records", 0) > stats.get("records", 0) and not stats.get("votes")):
        return
    try:
        # Disposable cache entries need atomic visibility but no synchronous disk flush.
        save(path, dict(at=collected, stats=stats), durable=False)
    except OSError:
        pass
