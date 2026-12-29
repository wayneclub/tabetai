"""Explicit read-only city trials. Print aggregates, never restaurant payloads."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.domain.cuisines import cuisine_id
from tabetai.providers.markets import route
from tabetai.providers.transport.cooldown import Cooldown, pause_dir

CASES = {"Tokyo": ("JP", "銀座"), "Osaka": ("JP", "梅田"), "New York": ("US", "New York"),
         "Los Angeles": ("US", "Los Angeles"), "Taipei": ("TW", "Taipei"), "Seoul": ("KR", "Seoul"),
         "London": ("GB", "London"), "Sydney": ("AU", "Sydney"), "Paris": ("FR", "Paris"),
         "Hong Kong": ("HK", "Hong Kong"), "Singapore": ("SG", "Singapore"), "Bangkok": ("TH", "Bangkok")}


def instrument():
    """Compare ordering on the same admitted rows. Do not issue additional provider reads."""
    from tabetai.application.recommendation import enrichment
    from tabetai.domain.ranking import _genre_tokens
    from tabetai.cli import main
    shipped = enrichment.order_candidates
    def trace(args, items, row, score, priority, limit, **kwargs):
        items = list(items)
        selected = shipped(args,items,row,score,priority,limit,**kwargs)
        audit = {}
        first = [row(x)["url"] for x in selected[:5]]
        try:
            for mode in ("shipped","off","bounded"):
                os.environ["TABETAI_VARIATION"] = mode
                order = selected if mode=="shipped" else shipped(args,items,row,score,priority,limit)
                top = order[:5]
                labels = [(_genre_tokens(row(x)) or [None])[0] for x in top]
                ids = [row(x)["url"] for x in top]
                audit[mode] = dict(styles=len({cuisine_id(k) for k in labels if k}), known=sum(map(bool,labels)),
                                   overlap=len(set(first)&set(ids)), same_first=first[:1]==ids[:1],
                                   points=round(sum(map(score,top))/len(top),3) if top else None)
        finally:
            os.environ.pop("TABETAI_VARIATION",None)
        print(json.dumps(audit),file=sys.stderr)
        return selected
    enrichment.order_candidates = trace
    main()


def summarize(data):
    discovery = data.get("discovery", {})
    coverage = discovery.get("coverage", {})
    rows = data.get("restaurants", [])
    labels = [(r.get("genre_tokens") or [None])[0] for r in rows]
    return dict(directory=coverage.get("directory_only", {}) | {k:v["directory"] for k,v in coverage.get("slots",{}).items() if "directory" in v},
                seconds=data.get("elapsed_s"), stages=data.get("timings_s"), cards=len(rows),
                labels=len({cuisine_id(label) or label.casefold() for label in labels if label}),
                unknown=labels.count(None), sources=dict(Counter(r.get("provider") for r in rows)),
                slots={k: v["state"] for k,v in coverage.get("slots",{}).items()},
                coverage=[coverage.get(k) for k in ("current","usable","nonempty","eligible")],
                added=discovery.get("additional_listings"), media=data.get("delivery_metrics"),
                operations=data.get("operations",{}), limits=data.get("limited",{}).get("status"),
                distinct=len({(r.get("provider"),r.get("url")) for r in rows}))


def failure_summary(result, exit_code, providers):
    """Keep only known categories. Error messages may contain private URLs."""
    status = result.get("status")
    if type(status) is not int or not 400 <= status <= 599:
        status = None
    message = (str(result.get("reason", "")) + " " + str(result.get("error", ""))).casefold()
    category = "failed"
    if status in (401, 403, 429):
        category = "refused"
    elif status:
        category = "http"
    else:
        for label, tokens in (
            ("timeout", ("timed out", "timeout")),
            ("transport", ("connection", "ssl", "dns", "urlopen", "network")),
            ("empty", ("no results", "no restaurants", "no matches", "no candidates")),
            ("decode", ("invalid json", "expecting value", "decode")),
            ("validation", ("invalid", "required", "unsupported")),
        ):
            if any(token in message for token in tokens):
                category = label
                break
    provider = result.get("provider")
    return dict(error=category, status=status, exit=exit_code,
                provider=provider if provider in providers else None)


def measure(city, genre=None, photos=None, paired=False, pool=False):
    market, area = CASES[city]
    providers = route(market, "discover").direct
    base = dict(city=city, market=market, genre=genre, planned=list(providers))
    primary = Cooldown(providers[0])
    if primary.remaining() or primary.refused():
        return dict(base, error="cooldown")
    env = {k:v for k,v in os.environ.items() if not k.startswith("TABETAI_") and "COOKIE" not in k.upper()}
    env.update(PYTHONPATH=str(ROOT / "src"), TABETAI_NO_CACHE="1", TABETAI_GOOGLE="0")
    if pool:
        env["TABETAI_NO_CACHE"] = "0"
        env["TABETAI_PAUSE_DIR"] = pause_dir()  # the empty cache must not hide a real request limit
    with tempfile.TemporaryDirectory() as folder:
        if pool:
            env["TABETAI_CACHE_DIR"] = folder + "/empty-cache"
        cmd = [sys.executable,"-B","-c","from tabetai.cli import main; main()","recommend",
               "--market",market,"--area",area,"--also","all","--limit","5","--backup-limit","0",
               "--prefetch-limit","0","--search-pages","1","--availability-days","1","--out-dir",folder]
        if paired:
            env["PYTHONPATH"] += os.pathsep + str(ROOT / "tools")
            cmd[3] = "from market_pilot import instrument; instrument()"
        if genre:
            cmd.extend(["--genre", genre])
        if photos is not None:
            cmd.extend(["--embed-images","--photos",str(photos),"--with-compare"])
        start = time.monotonic()
        try:
            proc = subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=75)
        except subprocess.TimeoutExpired:
            return dict(base,error="timeout")
        base["wall"] = round(time.monotonic()-start,3)
        try:
            result = json.loads(proc.stdout)
        except ValueError:
            return dict(base,error="invalid_output",exit=proc.returncode)
        if proc.returncode or "error" in result:
            return dict(base, **failure_summary(result, proc.returncode, providers))
        if paired:
            for line in proc.stderr.splitlines():
                if line.startswith('{"shipped":'):
                    base["pair"] = json.loads(line)
        media = result.get("media") or {}
        base.update(photos=photos, images=[c["embedded"] for c in media.get("cards",[])],
                    image_errors=media.get("failed_images"), origin_bytes=media.get("source_bytes"))
        return dict(base,**summarize(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cities",nargs="+",choices=CASES)
    parser.add_argument("--genre")
    parser.add_argument("--photos",type=int,choices=(0,1))
    parser.add_argument("--paired",action="store_true")
    parser.add_argument("--pool",action="store_true")
    args = parser.parse_args()
    paused = set()
    for city in args.cities:
        market = CASES[city][0]
        channels = set(route(market,"discover").direct + route(market,"partners").direct)
        if paused & channels:
            print(json.dumps(dict(city=city,error="previous_refusal")),flush=True)
            continue
        result = measure(city,args.genre,args.photos,args.paired,args.pool)
        print(json.dumps(result),flush=True)
        if result.get("status") in (401,403,429) or result.get("limits") in (401,403,429):
            paused.update(channels)
        for name, state in result.get("slots",{}).items():
            if state in ("refused","paused","limited"):
                paused.add(name)
        time.sleep(1)
