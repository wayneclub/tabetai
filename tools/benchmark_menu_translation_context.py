#!/usr/bin/env python3
"""Measure menu localization context on identical fictional rows, offline.

Run against baseline and candidate checkout using --checkout. Results
measure local CPU only, not provider traffic, Muse model time, or real menus.
"""
from argparse import ArgumentParser
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def compact(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def measure(action, runs):
    values = []
    digest = None
    for _ in range(runs):
        started = perf_counter()
        result = action()
        values.append((perf_counter() - started) * 1000)
        found = sha256(compact(result)).hexdigest()
        if digest is not None and digest != found:
            raise AssertionError("fixture result changed between repetitions")
        digest = found
    return {"p50_ms": round(median(values), 3),
            "p95_ms": round(sorted(values)[min(len(values)-1, int(.95*len(values)))], 3),
            "result_sha256": digest}


def benchmark(checkout, runs):
    sys.path.insert(0, str(checkout / "src"))
    from tabetai.application import menu_muse_workflow as flow
    from tabetai.application.menu_muse_cache import MenuAsset, MenuMuseCache, MenuMuseRequest

    assets = tuple(MenuAsset(f"a{i}", f"https://fixture.invalid/menu-{i}.png",
                            sha256(f"fictional-image-{i}".encode()).hexdigest(), 1,
                            scope_sha256=sha256(f"fictional-scope-{i}".encode()).hexdigest())
                   for i in range(30))
    attribution = {a.source_url: {"provider": "fixture", "branch_url": "https://fixture.invalid/restaurant",
                                   "channel": "dine-in", "menu_scope": "fictional", "label": "A",
                                   "schedule_groups": [{"day": day, "type": "weekly", "name": "Dinner",
                                                        "start": "18:00", "end": "22:00"}
                                                       for day in ("Mon", "Tue", "Wed", "Thu")]}
                   for a in assets}
    request = MenuMuseRequest("synthetic-restaurant", "fixture", "en", "v1", assets)

    def rows(count, dense):
        result = []
        for i in range(count):
            row = {"name_original": f"試験限定品 {i:04d}", "source_locale": "ja",
                   "sources": [{"asset_id": assets[i % len(assets)].asset_id, "page": 1}],
                   "price_display": str(i)}
            if dense:
                row.update(description_original=f"試験用説明 {i:04d}", category_original="試験用分類",
                           variant_original="一人前", notes_original=["試験用注記"], section_note="分類注記",
                           options=[{"name": "試験用選択", "group": "試験用選択欄", "price_text": "100"}])
            result.append(row)
        return result

    def no_network(*args, **kwargs):
        raise AssertionError("offline benchmark attempted network")

    output = {}
    with TemporaryDirectory(prefix="tabetai-menu-context-") as folder, \
            patch("socket.socket", side_effect=no_network), patch("socket.getaddrinfo", side_effect=no_network):
        cache = MenuMuseCache(folder, enabled=False)
        for count in (25, 100, 1000):
            for dense in (False, True):
                fixture = rows(count, dense)
                def slots():
                    items = deepcopy(fixture)
                    return [(field, index, entry) for _, field, index, entry
                            in flow._translation_slots(items, request, "ja", attribution)]
                def pending():
                    items = deepcopy(fixture)
                    batch = flow._translate_items(items, request, "ja", cache, attribution=attribution)
                    return {"pending": list(batch.values()), "items": items}
                with patch.object(flow, "schedule_groups", wraps=flow.schedule_groups) as calls:
                    actual_slots = slots()
                    groups = calls.call_count
                baseline = measure(slots, runs)
                baseline.update(present_slots=len(actual_slots), schedule_group_reads=groups)
                pending_stats = measure(pending, runs)
                batch = pending()["pending"]
                pending_stats.update(pending_fields=len(batch),
                                     pending_utf8_bytes=sum(len(row["text"].encode()) for row in batch))
                output[f"{count}-{'dense' if dense else 'names'}"] = {"slots": baseline, "translation_pass": pending_stats}
    return output


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=ROOT)
    parser.add_argument("--runs", type=int, default=9)
    args = parser.parse_args()
    if not 1 <= args.runs <= 100:
        parser.error("runs must be in 1..100")
    print(json.dumps(benchmark(args.checkout.resolve(), args.runs), indent=2, sort_keys=True))
