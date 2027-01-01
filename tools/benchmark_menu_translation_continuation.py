#!/usr/bin/env python3
"""Replay fictional native menu continuations with real local cache operations.

Compare two checkouts using --checkout and identical --sizes/--dense/--runs.
No provider, model, user menu, user cache or remote service is contacted.
Timings measure local replay, not user-visible Muse latency, and the reported
host-sized batches/fields/prompt bytes are synthetic protocol counts.
"""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def compact(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def block(*args, **kwargs):
    raise AssertionError("offline continuation benchmark attempted network")


def benchmark(checkout, sizes, dense_cases, runs):
    sys.path.insert(0, str(checkout / "src"))
    from tabetai.application import menu_muse_workflow as flow
    from tabetai.application.menu_muse_cache import MenuMuseCache

    class CountingCache(MenuMuseCache):
        def __init__(self, directory, enabled):
            super().__init__(directory, enabled=enabled)
            self.reads = self.writes = 0

        def get_translation(self, *args, **kwargs):
            self.reads += 1
            return super().get_translation(*args, **kwargs)

        def put_translation(self, *args, **kwargs):
            self.writes += 1
            return super().put_translation(*args, **kwargs)

    def replay(count, dense, enabled):
        with TemporaryDirectory(prefix="tabetai-menu-continuation-") as folder:
            root = Path(folder)
            cache = CountingCache(root / "cache", enabled)
            items = []
            for i in range(count):
                row = {"name": f"試験用限定料理 {i:04d}", "source_locale": "ja",
                       "source_url": "https://fixture.invalid/shop/menu",
                       "price_text": str(100+i), "section": "試験分類"}
                if dense:
                    row.update(description=f"試験用説明 {i:04d}", notes=[f"試験用注記 {i:04d}"],
                               options=[{"name": f"試験用選択 {i:04d}", "group": "試験用選択欄", "price_text": "20"}])
                items.append(row)
            source = {"restaurants": [{"rank": 1, "name": "Fictional Fixture", "provider": "fixture", "market": "JP",
                      "url": "https://fixture.invalid/shop", "menu_status": "complete", "menu_checked_at": time(),
                      "menu_source_locale": "ja", "menu_items": items}]}
            summary = root / "summary.json"
            summary.write_bytes(compact(source))
            counts = {"context": 0, "ids": 0}
            real_context, real_id = flow._translation_base_context, flow._text_id

            def count_context(*args, **kwargs):
                counts["context"] += 1
                return real_context(*args, **kwargs)

            def count_id(*args, **kwargs):
                counts["ids"] += 1
                return real_id(*args, **kwargs)

            # Direct counting wrappers avoid storing large Mock call histories.
            with patch("socket.socket", side_effect=block), patch("socket.getaddrinfo", side_effect=block), \
                    patch.object(flow, "_translation_base_context", new=count_context), \
                    patch.object(flow, "_text_id", new=count_id):
                started = perf_counter()
                result = flow.prepare(summary, 1, "en", fetch=block, cache=cache)
                prep_ms = (perf_counter()-started)*1000
                finishes = []
                batches = []
                prompt_bytes = fields = unresolved = 0
                while result["translation_pending"]:
                    pending = result["translation_pending"]
                    raw = compact(pending)
                    batches.append(sha256(raw).hexdigest())
                    prompt_bytes += len(raw)
                    answers = {}
                    for key, entry in pending.items():
                        # Independently authored fixture answer, including
                        # explicit unresolved slots. No hosted inference.
                        value = None if entry["text"].endswith("0001") else "Fixture target " + entry["text"]
                        answers[key] = value
                        fields += 1
                        unresolved += value is None
                    started = perf_counter()
                    result = flow.finish_translations(result["run"], answers, cache=cache)
                    finishes.append((perf_counter()-started)*1000)
                assert len(result["items"]) == count and len(result["translation_unresolved"]) == unresolved
            return {"prepare_ms": round(prep_ms, 3),
                    "finish_total_ms": round(sum(finishes), 3),
                    "finish_p50_ms": round(median(finishes), 3),
                    "host_sized_batches": len(finishes), "fixture_fields": fields,
                    "unresolved": unresolved, "total_prompt_utf8_bytes": prompt_bytes,
                    "output_sha256": sha256(compact(result["items"])).hexdigest(),
                    "batch_sha256": sha256(compact(batches)).hexdigest(),
                    "l1_reads": cache.reads, "l1_writes": cache.writes,
                    "context_calls": counts["context"], "id_calls": counts["ids"]}

    results = {}
    metrics = {"prepare_ms", "finish_total_ms", "finish_p50_ms"}
    for size in sizes:
        for dense in (False, True) if dense_cases else (False,):
            for enabled in (False, True):
                samples = [replay(size, dense, enabled) for _ in range(runs)]
                exact = {k: v for k, v in samples[0].items() if k not in metrics}
                if any({k: v for k, v in sample.items() if k not in metrics} != exact for sample in samples):
                    raise AssertionError("synthetic continuation result changed between runs")
                label = f"{size}-{'dense' if dense else 'names'}-{'l1' if enabled else 'no-cache'}"
                results[label] = {**exact, **{key: round(median(sample[key] for sample in samples), 3)
                                             for key in sorted(metrics)}}
    return {"kind": "synthetic_offline_continuation", "actual_network_requests": 0, "actual_model_calls": 0,
            "runs": runs, "cases": results}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=ROOT)
    parser.add_argument("--sizes", type=int, nargs="+", default=[125, 300])
    parser.add_argument("--dense", action="store_true", help="Include notes, descriptions and options")
    parser.add_argument("--runs", type=int, default=2)
    args = parser.parse_args()
    if not 1 <= args.runs <= 10 or not args.sizes or len(args.sizes) > 5 or any(
            not 1 <= size <= 1000 for size in args.sizes):
        parser.error("runs must be 1..10 and one to five sizes in 1..1000 are allowed")
    print(json.dumps(benchmark(args.checkout.resolve(), args.sizes, args.dense, args.runs), indent=2, sort_keys=True))
