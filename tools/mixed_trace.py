#!/usr/bin/env python3
"""Run one `tabetai` command with tracing, and optionally record or replay its network answers.

Nothing in the package knows about this file: it wraps functions from outside, so an ordinary
run has no tracing code to pay for. Started by `benchmark_mixed.py`, which sets:

  MIXED_TRACE   JSONL file for the events
  MIXED_START   time.monotonic() of the parent just before it started this process
  MIXED_MODE    live (default), record, fill or replay
  MIXED_DEADLINE  seconds to wait for the lists, for a replay
  MIXED_TAPE    directory of recorded answers. Keep it outside Git

`replay` sends nothing: an answer that was not recorded fails and is logged as `replay_miss`.
`fill` replays what it has and asks the provider only for the rest.
Events hold public listing fields, never headers, cookies or page text.
"""
import atexit
import functools
import hashlib
import io
import json
import os
import sys
import threading
import time
import urllib.request
from email.message import Message
from importlib.machinery import SourceFileLoader
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit

START = float(os.environ.get("MIXED_START") or time.monotonic())
MODE = os.environ.get("MIXED_MODE") or "live"
TAPE = Path(os.environ["MIXED_TAPE"]) if os.environ.get("MIXED_TAPE") else None
KEEP = ("Content-Encoding", "Location", "Retry-After", "Content-Type")
_events, _lock, _local = [], threading.Lock(), threading.local()


def now():
    return round(time.monotonic() - START, 4)


def log(kind, **fields):
    with _lock:
        _events.append({"t": now(), "event": kind, **fields})


def public(row):
    keep = ("provider", "id", "name", "url", "area_genre", "rating", "reviews", "source_rating", "source_reviews",
            "budget_lunch", "budget_dinner", "budget_lunch_low", "geo", "address")
    return {"provider": "tabelog", **{k: row[k] for k in keep if row.get(k) is not None},
            "photo": bool(row.get("hero_photo_url") or row.get("photo_url"))}


class Tape:
    def __init__(self, directory):
        self.dir, self.known, self.lock = directory, {}, threading.Lock()
        directory.mkdir(parents=True, exist_ok=True)
        index = directory / "index.jsonl"
        for line in index.read_text().splitlines() if index.exists() else ():
            entry = json.loads(line)
            self.known.setdefault(entry["key"], entry)

    @staticmethod
    def key(method, url, body):
        body = body.encode() if isinstance(body, str) else body or b""
        return hashlib.sha256(f"{method}\n{url}\n".encode() + body).hexdigest()

    def add(self, key, url, status, headers, body, took):
        entry = {"key": key, "url": url, "status": status, "headers": headers, "took": round(took, 4)}
        with self.lock:
            if key in self.known:
                return
            (self.dir / key).write_bytes(body)
            with open(self.dir / "index.jsonl", "a") as out:
                out.write(json.dumps(entry) + "\n")
            self.known[key] = entry


tape = Tape(TAPE) if TAPE and MODE != "live" else None


def exchange(method, url, body, send):
    """(status, headers, body) from the tape or from `send()`, timed without the pacing wait."""
    host, begun, key = urlsplit(url).hostname, now(), Tape.key(method, url, body)
    entry = tape.known.get(key) if tape and MODE in ("fill", "replay") else None
    if entry:
        time.sleep(entry["took"])
        status, headers, data, source = entry["status"], entry["headers"], (tape.dir / key).read_bytes(), "tape"
    elif MODE == "replay":
        log("replay_miss", host=host, url=url)
        raise OSError("not on the tape")
    else:
        waited = getattr(_local, "paced", 0)
        sent = time.monotonic()
        try:
            status, headers, data = send()
        except Exception as error:
            log("net", host=host, url=url, begun=begun, status=None, error=type(error).__name__)
            raise
        took, source = time.monotonic() - sent - (getattr(_local, "paced", 0) - waited), "network"
        if tape:
            tape.add(key, url, status, headers, data, took)
    log("net", host=host, url=url, begun=begun, status=status, bytes=len(data), source=source)
    return status, headers, data


def kept(headers):
    return {k: headers.get(k) for k in KEEP if headers and headers.get(k)}


def patch_tabelog(module):
    PublicHTTP = module.PublicHTTP

    def paced(original):
        @functools.wraps(original)
        def wait(*args, **kwargs):
            begun = time.monotonic()
            try:
                return original(*args, **kwargs)
            finally:
                _local.paced = getattr(_local, "paced", 0) + time.monotonic() - begun
        return wait

    PublicHTTP._pace = paced(PublicHTTP._pace)
    real_get = PublicHTTP._get

    def get(self, url, parts, headers):
        rest = []

        def send():
            status, found, body, *others = real_get(self, url, parts, headers)
            rest.extend(others)
            return status, kept(found), body
        if tape and MODE in ("fill", "replay") and Tape.key("GET", url, None) in tape.known:
            self._pace(url)
        return (*exchange("GET", url, None, send), *rest)

    PublicHTTP._get = get


def patch_urlopen():
    real_open = urllib.request.urlopen

    class Reply(io.BytesIO):
        def __init__(self, status, headers, data):
            super().__init__(data)
            self.status, self.headers = status, headers

    def message(headers):
        found = Message()
        for k, v in headers.items():
            found[k] = v
        return found

    def urlopen(request, *args, **kwargs):
        url = getattr(request, "full_url", request)

        def send():
            try:
                with real_open(request, *args, **kwargs) as reply:
                    return reply.status, kept(reply.headers), reply.read()
            except HTTPError as error:
                error.close()
                return error.code, kept(error.headers), b""
        method = request.get_method() if hasattr(request, "get_method") else "GET"
        status, headers, data = exchange(method, url, getattr(request, "data", None), send)
        if status >= 400:
            raise HTTPError(url, status, "", message(headers), io.BytesIO(b""))
        return Reply(status, message(headers), data)

    urllib.request.urlopen = urlopen


def patch_curl(browser_http):
    real_session = browser_http._get_curl_session

    class CurlReply:
        def __init__(self, status, headers, data):
            self.status_code, self.headers, self.text = status, headers, data.decode("utf-8", "replace")

    class Curl:
        def request(self, method, url, data=None, **kwargs):
            def send():
                reply = real_session().request(method, url, data=data, **kwargs)
                return int(reply.status_code), kept(reply.headers), reply.text.encode()
            return CurlReply(*exchange(method, url, data, send))

        def get(self, url, **kwargs):
            return self.request("GET", url, **kwargs)

    browser_http._get_curl_session = lambda: Curl() if browser_http._curl_requests is not None else None


def spans(module, name):
    original = getattr(module, name, None)
    if original is None:
        return

    @functools.wraps(original)
    def timed(*args, **kwargs):
        begun, cpu = now(), time.process_time()
        try:
            return original(*args, **kwargs)
        finally:
            log("span", name=name, begun=begun, cpu=round(time.process_time() - cpu, 4))
    setattr(module, name, timed)


def patch_sources(combined):
    Sources = combined.OtherSources
    init, publish, arrived, new_places, preview = (
        Sources.__init__, Sources._publish, Sources.arrived, Sources.new_places, Sources.preview)

    def started(self, catalogs, query, **kwargs):
        log("lists_requested", providers=list(catalogs), states=dict(kwargs.get("states") or {}))
        init(self, catalogs, query, **kwargs)
        atexit.register(lambda: log("final_states", states=self.report()))

    def published(self, name, rows, state):
        log("published", provider=name, state=state, count=len(rows), rows=[public(r) for r in rows])
        publish(self, name, rows, state)

    def waited(self, *args, **kwargs):
        begun = now()
        found = arrived(self, *args, **kwargs)
        log("waited", begun=begun, states=self.report())
        return found

    def places(self, listed, skip=(), **kwargs):
        # What the lists held when the choice was made. A page may arrive between the two reads,
        # so the comparison below is by what came back.
        begun = now()
        found = new_places(self, listed, skip, **kwargs)
        if kwargs.get("limit") is None:
            rows, back = list(self._listed()), {r["url"] for r in found}
            known = set(skip) | {r.get("url") for r in listed}
            exits = {}
            for row in rows:
                reason = (None if row["url"] in back else "no_label" if not row.get("area_genre")
                          else "seen" if row["url"] in known else "duplicate")
                exits.setdefault(row["provider"], {})[row["url"]] = reason
            log("snapshot", begun=begun, exits=exits, states=self.report())
        return found

    def previewed(self, *args, **kwargs):
        found = preview(self, *args, **kwargs)
        log("preview", providers=[r["provider"] for r in found["elsewhere"]])
        return found

    Sources.__init__, Sources._publish, Sources.arrived = started, published, waited
    Sources.new_places, Sources.preview = places, previewed


def patch_ranking(whole):
    from tabetai.application.recommendation import candidates, enrichment
    from tabetai.domain import ranking

    for name in ("discover", "enrich", "prepare", "publish"):
        spans(whole, name)
    spans(candidates, "discover_with_region")
    if os.environ.get("MIXED_DEADLINE"):  # replay only: what an earlier deadline would have chosen
        candidates.SHORT_LIST_S = sys.modules["tabetai.application.integration.combined"].SHORT_LIST_S = float(
            os.environ["MIXED_DEADLINE"])
    parts = {}
    for module in (candidates, enrichment):
        def scored(r, args, price=None, ctx=None, info=None, _score=module._score):
            found = ranking._score_parts(r, args, price, ctx, info)
            parts[r["url"]] = {k: round(v, 4) for k, v in found.items()}
            return _score(r, args, price, ctx, info)
        module._score = scored

        # Newer enrichment passes request options to the final ordering policy.
        policy = getattr(module, "order_candidates", None) if module is enrichment else None
        def ordered(items, row, score, priority, limit, *rest, _original=None,
                    _stage=module.__name__.rsplit(".", 1)[-1], **more):
            items = list(items)
            if any(row(i).get("rival") for i in items):  # a guess while lists are missing, not the choice
                result = _original(items, row, score, priority, limit, *rest, **more)
                log("guess", sure=[row(i)["url"] for i in result[:limit] if not row(i).get("rival")])
                return result
            before = [{"url": row(i)["url"], "tier": priority(i), "score": score(i),
                       "reputation": row(i).get("reputation"), "parts": parts.get(row(i)["url"]),
                       "at": n, **public(row(i))} for n, i in enumerate(items)]
            begun = now()
            result = _original(items, row, score, priority, limit, *rest, **more)
            places = {row(i)["url"]: n for n, i in enumerate(result, 1)}
            for entry in before:
                entry["place"] = places[entry["url"]]
            log("ordered", stage=_stage, begun=begun, limit=limit,
                rows=sorted(before, key=lambda e: e["place"]))
            return result
        if policy:
            def final(options, *args, _order=ordered, _policy=policy, **kwargs):
                return _order(*args, _original=functools.partial(_policy, options), **kwargs)
            module.order_candidates = final
        else:
            module.diversify = functools.partial(ordered, _original=module.diversify)
    real_distinct = enrichment.distinct

    def distinct(items, **kwargs):
        found = real_distinct(items, **kwargs)
        left = {i[0]["url"] for i in found}
        log("details", rows=[{"url": i[0]["url"], "provider": i[0].get("provider") or "tabelog",
                              "failed": bool(i[1].get("_enrich_failed")), "kept": i[0]["url"] in left,
                              "rating": i[1].get("rating"), "reviews": i[1].get("reviews"),
                              "cuisine": i[1].get("cuisine"), "courses": len(i[1].get("courses") or []),
                              "budget_dinner": i[1].get("budget_dinner"), "geo": i[1].get("geo"),
                              "address": i[1].get("address")} for i in items])
        return found
    enrichment.distinct = distinct


def write():
    log("exit")
    Path(os.environ["MIXED_TRACE"]).write_text(
        "".join(json.dumps(e, ensure_ascii=False, default=str) + "\n" for e in _events), encoding="utf-8")


def main():
    log("python_ready")
    if os.environ.get("MIXED_TRACE"):
        atexit.register(write)
    # Each module is wrapped as the command loads it, so the order and cost of loading stay real.
    hooks = {"tabetai.providers.transport.http": patch_tabelog,
             "tabetai.providers.transport.browser_http": patch_curl,
             "tabetai.application.integration.combined": patch_sources,
             "tabetai.application.recommendation": patch_ranking}
    load = SourceFileLoader.exec_module

    def loaded(self, module):
        load(self, module)
        if module.__name__ in hooks:
            hooks.pop(module.__name__)(module)

    SourceFileLoader.exec_module = loaded
    patch_urlopen()
    from tabetai import entry
    try:
        entry.main()
    finally:
        log("main_done")


if __name__ == "__main__":
    main()
