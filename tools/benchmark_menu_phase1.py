#!/usr/bin/env python3
"""Offline selected-menu request, payload and Muse task counts across checkouts.

Run against identical fixtures, e.g. ``python3 tools/benchmark_menu_phase1.py
--checkout /path/to/baseline --runs 15`` and again against the candidate.
Times measure local execution only. Fake HTTP responses exclude real network,
provider pacing and the Muse model. No restaurant or model is contacted.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import inspect
import io
import json
import math
import os
from pathlib import Path
import random
import socket
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit


def summary(values):
    return {"p50": round(median(values), 3),
            "p95": round(sorted(values)[math.ceil(.95 * len(values)) - 1], 3)}


def measured(destination, label, action):
    started = perf_counter()
    counts = action()
    destination.setdefault(label, []).append({**counts, "local_ms": (perf_counter() - started) * 1000})


def paging(rows, root, checkout):
    from tabetai.providers.clients import ifoodie
    from tabetai.providers.transport import reading

    fixtures = checkout / "tests/fixtures/ifoodie"
    responses = {name: (fixtures / f"{name}.json").read_bytes() for name in ("dish", "menu")}
    empty = b'{"success":true,"response":[],"info":{}}'
    calls = []

    def http(request, timeout, provider):
        parsed = urlsplit(request.full_url)
        name = parsed.path.rstrip('/').split('/')[-1]
        assert provider == "ifoodie" and name in responses
        body = empty if int(parse_qs(parsed.query)["offset"][0]) else responses[name]
        calls.append(len(body))
        return io.BytesIO(body)

    def read():
        calls.clear()
        dishes = ifoodie.dishes("a" * 24)
        menus = ifoodie.menu_photos("a" * 24)
        assert list(dishes) == json.loads(responses['dish'])["response"]
        assert list(menus) == json.loads(responses['menu'])["response"]
        assert not dishes.partial and not menus.partial
        return {"requests": len(calls), "response_body_bytes": sum(calls)}

    with patch.dict(os.environ, {"TABETAI_CACHE_DIR": str(root / "http"), "TABETAI_NO_CACHE": "0"}), \
            patch.object(reading.web, "urlopen", http):
        measured(rows, "ifoodie_cold", read)
        measured(rows, "ifoodie_warm", read)


def synthetic_image(seed):
    from PIL import Image

    pixels = random.Random(seed).randbytes(320 * 240 * 3)
    out = io.BytesIO()
    Image.frombytes("RGB", (320, 240), pixels).save(out, format="PNG")
    return out.getvalue()


def menu_workflow(rows, root, images):
    from tabetai.application.menu_muse_cache import MenuMuseCache
    from tabetai.application.menu_muse_workflow import prepare, finish, finish_translations

    cache = MenuMuseCache(root / "menu")
    branch = {"rank": 1, "name": "Synthetic Menu", "provider": "tabelog", "market": "JP",
              "place": {"id": "synthetic"}, "url": "https://tabelog.com/synthetic/menu",
              "menu_source_locale": "ja", "menu_status": "complete", "menu_checked_at": time()}
    record = root / "summary.json"
    urls = ["https://menu.example.com/first.png", "https://menu.example.com/second.png"]
    data = dict(zip(urls, images[:2]))
    calls = []
    prices = {urls[0]: "100", urls[1]: "150"}

    def bytes_fetch(url, row):
        result = data[url]
        calls.append(len(result))
        return result

    def response_fetch(url, row, validators):
        body = data[url]
        tag = '"' + sha256(body).hexdigest() + '"'
        unchanged = validators.get("etag") == tag
        calls.append(0 if unchanged else len(body))
        return {"status": 304 if unchanged else 200, "data": None if unchanged else body,
                "etag": tag, "last_modified": None, "exact_url": True}

    callback = {"fetch": bytes_fetch}
    if "fetch_response" in inspect.signature(prepare).parameters:
        callback["fetch_response"] = response_fetch

    def write(**fields):
        record.write_text(json.dumps({"restaurants": [{**branch, **fields}]}, ensure_ascii=False), encoding="utf-8")

    def read(lang, expected_prices=None):
        calls.clear()
        run = prepare(record, 1, lang, cache=cache, **callback)
        tiles = len(run.get("assets", []))
        if tiles:
            request = run["request"]
            known = {(page["asset_id"], page["page"]) for page in run["known_pages"]}
            items = []
            for asset in request["assets"]:
                if (asset["asset_id"], 1) in known:
                    continue
                ref = {"asset_id": asset["asset_id"], "page": 1}
                price = prices[asset["source_url"]]
                # One unchanged ambiguous name tests exact text translation reuse.
                items.append({"name_original": "特製あかつき", "name_translation": None,
                              "category_original": None, "price_status": "amount",
                              "amount_display": price, "currency_display": None,
                              "price_display": price, "variant_original": None,
                              "notes_original": [], "dietary": [], "sources": [ref]})
            run = finish(run["run"], {"schema_version": 1, "request": request,
                         "status": "complete", "inspected_pages": [i["sources"][0] for i in items],
                         "unresolved": [], "items": items}, cache=cache)
        pending = run.get("translation_pending", {})
        if pending:
            run = finish_translations(run["run"], {k: f"Fixture {v['text']}" for k, v in pending.items()}, cache=cache)
        assert run.get("complete") is True, run
        if expected_prices is not None:
            assert [item["amount_display"] for item in run["result"]["items"]] == expected_prices
        return {"requests": len(calls), "response_body_bytes": sum(calls),
                "host_review_tiles": tiles, "translation_fields": len(pending)}

    # Native complete should not download listed historical menu boards.
    write(menu_photos=urls, menu_items=[{"name": "ラーメン", "source_locale": "ja"},
                                     {"name": "寿司", "source_locale": "ja"},
                                     {"name": "特製あかつきセット", "source_locale": "ja"}])
    measured(rows, "native_cold", lambda: read("en"))
    measured(rows, "native_warm", lambda: read("en"))
    write(menu_photos=urls)
    measured(rows, "image_cold", lambda: read("en", ["100", "150"]))
    measured(rows, "image_warm", lambda: read("en", ["100", "150"]))
    data[urls[1]] = images[2]
    prices[urls[1]] = "180"
    measured(rows, "image_one_page_price_change", lambda: read("en", ["100", "180"]))
    measured(rows, "image_locale_switch", lambda: read("ko", ["100", "180"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--runs", type=int, default=15)
    args = parser.parse_args()
    if not 1 <= args.runs <= 100:
        parser.error("runs must be in 1..100")
    checkout = args.checkout.resolve()
    sys.path.insert(0, str(checkout / "src"))
    images = [synthetic_image(seed) for seed in (1, 2, 3)]
    rows = {}
    def block(*args, **kwargs):
        raise AssertionError("unexpected network access in the offline menu benchmark")

    with patch.object(socket, "getaddrinfo", block), patch.object(socket.socket, "connect", block), \
            patch.object(socket.socket, "connect_ex", block):
        for _ in range(args.runs):
            with TemporaryDirectory(prefix="tabetai-menu-bench-") as scratch:
                root = Path(scratch)
                with patch.dict(os.environ, {"TABETAI_CACHE_DIR": str(root / "cache"), "TABETAI_NO_CACHE": "0"}):
                    paging(rows, root, checkout)
                    menu_workflow(rows, root, images)
    print(json.dumps({label: {key: summary([sample[key] for sample in values])
                              for key in values[0]} for label, values in rows.items()}, indent=2))


if __name__ == "__main__":
    main()
