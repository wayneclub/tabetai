"""Optional local directory previews. Never read or cache restaurant inventory."""
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import time
from urllib.parse import urlsplit

MAX_AGE_SECONDS = 24 * 3600
MAX_BYTES = 128 * 1024
MAX_RESULTS = 25
FILTERS = ("area", "keyword", "genre", "locale", "min_rating", "max_lunch_budget", "pages", "limit")
FIELDS = ("id", "name", "url", "rating", "reviews", "area_genre",
          "budget_lunch", "budget_dinner", "budget_lunch_low")


def _fingerprint(args):
    if args.vacancy_date or args.vacancy_time or args.people is not None:
        raise ValueError("Directory snapshots do not support dates, times or party sizes.")
    if not 1 <= args.limit <= MAX_RESULTS:
        raise ValueError(f"Directory snapshots support 1 to {MAX_RESULTS} results.")
    filters = {key: getattr(args, key) for key in FILTERS}
    return hashlib.sha256(json.dumps(filters, sort_keys=True).encode()).hexdigest()


def _rows(source):
    if not isinstance(source, list) or len(source) > MAX_RESULTS:
        raise ValueError("Invalid snapshot result list.")
    result = []
    for row in source:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not isinstance(row.get("url"), str):
            raise ValueError("Invalid snapshot result.")
        url = urlsplit(row["url"])
        if url.scheme != "https" or url.hostname not in {"tabelog.com", "s.tabelog.com"} or url.username or url.password:
            raise ValueError("Snapshot result is not an official Tabelog URL.")
        result.append({key: row[key] for key in FIELDS
                       if key in row and (row[key] is None or isinstance(row[key], (int, float, str)))})
    return result


def run_search(args, live_search):
    if not args.snapshot and not args.save_snapshot:
        return live_search(args)
    key = _fingerprint(args)
    if args.snapshot:
        # No network or fallback on a missing, stale, or incompatible file.
        path = Path(args.snapshot).expanduser()
        miss = {"source": "local_snapshot", "status": "cache_miss", "results": [],
                "availability_status": "not_checked"}
        try:
            info = path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                return {**miss, "reason": "invalid_snapshot"}
            with path.open("rb") as stream:
                data = json.loads(stream.read(MAX_BYTES + 1))
            if not isinstance(data, dict) or data.get("schema") != 1:
                return {**miss, "reason": "invalid_snapshot"}
            if data.get("filter_hash") != key:
                return {**miss, "reason": "different_query"}
            age = time.time() - data["saved_at"]
            if not 0 <= age <= MAX_AGE_SECONDS:
                return {**miss, "reason": "expired_snapshot"}
            return {"source": "local_snapshot", "status": "ok", "availability_status": "not_checked",
                    "age_seconds": round(age), "results": _rows(data["results"])}
        except FileNotFoundError:
            return {**miss, "reason": "missing_snapshot"}
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            return {**miss, "reason": "invalid_snapshot"}

    result = live_search(args)
    rows = _rows(result["results"])
    if not rows:
        return {**result, "snapshot_saved": False, "snapshot_reason": "empty_results"}
    payload = json.dumps({"schema": 1, "filter_hash": key, "saved_at": time.time(),
                          "results": rows}, ensure_ascii=False).encode()
    if len(payload) > MAX_BYTES:
        raise ValueError("Directory snapshot exceeds the file-size limit.")
    path = Path(args.save_snapshot).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(payload)
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return {**result, "snapshot_saved": True}
