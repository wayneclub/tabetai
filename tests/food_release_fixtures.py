"""Deterministic preview metadata relative to the selected authored release.

Keep preview fixtures valid as real source admission timestamps advance,
without using the wall clock or bypassing rollback/future-evidence checks.
"""
from datetime import datetime, timedelta
import json


def preview_release_args(checkout, *, sequence_offset=1):
    release = json.loads((checkout / "editorial/food-authoring/manifest.json").read_bytes())["release"]
    built_at = datetime.fromisoformat(release["built_at"].replace("Z", "+00:00")) + timedelta(hours=1)
    return {"channel": "local_preview", "sequence": release["sequence"] + sequence_offset,
            "built_at": built_at.isoformat().replace("+00:00", "Z")}
