"""Tabetai summaries."""

import json


def _load_summaries(path):
    """Summaries JSON: {"1": "rank-1 summary", "<name>": "summary"} or
    [{"rank": 1, "summary": "..."}]. Written by the agent in the user's language."""
    if not path: return {}
    with open(path, encoding="utf-8") as f: data = json.load(f)
    if isinstance(data, list):
        return {str(x.get("rank") or x.get("name")): x.get("summary") for x in data if x.get("summary")}
    return {str(k): v for k, v in data.items() if v}
