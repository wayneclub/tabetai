"""Stable provenance for selected menu assets, independent of content revisions."""

import hashlib
import json
from urllib.parse import urlsplit


_SCOPE_FIELDS = ("provider", "branch_url", "channel", "menu_scope", "menu_group", "label")
_SCHEDULE_FIELDS = ("type", "kind", "name", "start", "end", "day")


def schedule_groups(raw):
    if not isinstance(raw, list):
        return []
    groups = []
    for entry in raw[:30]:
        if not isinstance(entry, dict):
            continue
        stable = {key: entry[key] for key in _SCHEDULE_FIELDS
                  if isinstance(entry.get(key), str) and 0 < len(entry[key]) <= 1000}
        if stable and stable not in groups:
            groups.append(stable)
    return groups


def source_scope(url, attribution):
    """Equal bytes can reuse readings only within equal verified provenance."""
    source = attribution if isinstance(attribution, dict) else {}
    stable = {key: source[key] for key in _SCOPE_FIELDS
              if isinstance(source.get(key), str) and 0 < len(source[key]) <= 2048}
    groups = schedule_groups(source.get("schedule_groups"))
    if groups:
        stable["schedule_groups"] = sorted(groups, key=lambda value: json.dumps(value, sort_keys=True))
    # Without a proven provider / branch, do not infer the same menu scope
    # from the shared host or identical bytes.
    try:
        branch=urlsplit(stable.get("branch_url",""))
        verified=branch.scheme=="https" and branch.hostname and branch.username is None and branch.port in (None,443)
    except ValueError:
        verified=False
    if not stable.get("provider") or not verified:
        stable["exact_url"] = url
    return hashlib.sha256(json.dumps(stable, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode()).hexdigest()
