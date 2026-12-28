"""Command entry. Host handoff commands skip loading the application."""
import json
import os
import sys


def _value(argv, name):
    # Match argparse when a later option overrides an earlier one.
    for index in reversed(range(len(argv))):
        item = argv[index]
        if item == name and index + 1 < len(argv):
            return argv[index + 1]
        if item.startswith(name + "="):
            return item[len(name) + 1:]
    return None


def _market(argv):
    return (_value(argv, "--market") or "").upper() or None


def _handoff(argv):
    """Return a handoff call, or None when the full parser should answer."""
    if "-h" in argv or "--help" in argv:
        return None
    if argv[:1] == ["recommend"] and "--detach" in argv:
        directory = _value(argv, "--muse-assist")
        if not directory:
            raise ValueError("--detach requires --muse-assist")
        from pathlib import Path
        from tabetai.application.host.host_exchange import detach, detached_command
        from tabetai.providers.geography.tabelog_areas import require_one_place
        from tabetai.providers.markets import HOME, choose
        from tabetai.application.search.dish import require_cuisine, settle
        # A background run could not report these.
        market, _ = choose(_value(argv, "--area"), _market(argv), provider=_value(argv, "--provider"), command=argv[0])
        if _value(argv, "--provider") and _value(argv, "--also"):
            raise ValueError("Choose one --provider or use --also all without --provider")
        if _value(argv, "--date") or "--now" in argv:
            from tabetai.commands.arguments import parse_args
            parse_args(argv)
        if market == HOME:
            require_one_place(_value(argv, "--area"))
            require_cuisine(*settle(_value(argv, "--genre"), _value(argv, "--dish")))
        if directory == "auto":
            def start():
                from tempfile import mkdtemp
                workspace = Path.home() / "workspace"
                parent = workspace / "tabetai"
                parent.mkdir(parents=True, exist_ok=True)
                run = Path(mkdtemp(prefix="run-", dir=parent))
                command = detached_command()
                key = "--muse-assist"
                if key in command:
                    command[command.index(key) + 1] = str(run / "host")
                else:
                    command[command.index(key + "=auto")] = key + "=" + str(run / "host")
                command.append("--regional-alternatives")
                if not _value(argv, "--out-dir"):
                    command.extend(["--out-dir", str(run / "cards")])
                if not _value(argv, "--dietary-memory"):
                    command.extend(["--dietary-memory", str(workspace / "tabetai-preferences.json")])
                return {"run": str(run), **detach(run / "host", command)}
            return start
        return lambda: detach(Path(directory), detached_command())
    if argv[:1] == ["finish"] and _value(argv, "--dir"):
        from pathlib import Path
        from tabetai.application.host.host_exchange import finish
        return lambda: finish(Path(_value(argv, "--dir")), json.loads(sys.stdin.read(262144)), brief="--brief" in argv)
    if argv == ["wait"]:
        from tabetai.providers.transport.cooldown import Cooldown, wait
        return lambda: wait(Cooldown())
    if argv[:1] == ["next"] and _value(argv, "--dir"):
        from pathlib import Path
        from tabetai.application.host.host_exchange import next_cards
        return lambda: next_cards(Path(_value(argv, "--dir")))
    if argv[:1] == ["prewarm"]:
        area = _value(argv, "--area")
        if not area:
            raise ValueError("prewarm requires --area")
        from tabetai.providers.geography.tabelog_areas import require_one_place
        from tabetai.providers.markets import HOME, choose
        market, _ = choose(area, _market(argv), command="prewarm")
        if market == HOME:
            require_one_place(area)
        from tabetai.application.search.dish import settle
        genre, dish = settle(_value(argv, "--genre"), _value(argv, "--dish"))
        abroad = {} if market == HOME else {"market": market}
        return lambda: prewarm(area, genre, _value(argv, "--keyword"), _value(argv, "--locale") or "tw", dish, **abroad)
    return None


def prewarm(area, genre=None, keyword=None, locale="tw", dish=(), market=None):
    """Cache the lists `recommend` reads."""
    from tabetai.providers.markets import resolve_destination
    context = resolve_destination(area, market)
    if context["market"] != "JP":
        return {"destination": context, "prewarmed": False, "reason": "one fast list there; run `recommend` directly"}
    import time
    from tabetai.application.search.regional import prewarm_lists
    from tabetai.ports.catalog import SearchQuery
    from tabetai.providers.adapters import tabelog
    started = time.monotonic()
    lists = prewarm_lists(tabelog.create_catalog(), SearchQuery(
        area=area, genre=genre, dish=dish, keyword=keyword, locale=locale, sort="rating", destination=context))
    return {"destination": context, "prewarmed": True, "lists": lists, "elapsed_s": round(time.monotonic() - started, 3)}


def warm(argv):
    """Open the connections this command will need. Handshakes overlap loading the application.

    Returns the country of the request, or None when it will be answered without one."""
    from tabetai.providers.markets import HOME, choose
    market, main = HOME, None
    if argv[0] in ("search", "recommend", "prewarm", "vacancy"):
        try:
            market, main = choose(_value(argv, "--area"), _market(argv), provider=_value(argv, "--provider"), command=argv[0])
        except ValueError:
            return None
        if argv[0] == "vacancy" and _value(argv, "--url"):
            main = None
        if argv[0] == "prewarm" and market != HOME:
            return market
    # A dated request must pass clock validation before any handshake.
    if any(_value(argv, flag) for flag in ("--date", "--vacancy-date", "--utc-offset")) or "--now" in argv:
        return None
    beside = _value(argv, "--also") if argv[0] == "recommend" else None
    if beside and _value(argv, "--provider"):
        return None
    provider = _value(argv, "--provider") or main
    url = _value(argv, "--url") if not provider else None
    if url and not provider:
        from urllib.parse import urlsplit
        from tabetai.providers.profiles import PROFILES
        host = (urlsplit(url).hostname or "").lower()
        provider = next((p.name for p in PROFILES if host in p.hosts), None)
    provider = provider or "tabelog"
    if provider == "tabelog":
        from tabetai.providers.transport.http import client
        client.warm("tabelog.com", 5)
    else:
        from tabetai.providers.transport.keepalive import warm_provider
        warm_provider(provider)
    if beside:
        from tabetai.providers.transport.keepalive import warm_sellers
        warm_sellers(provider, market=market)
    return market


def main():
    if os.environ.get("TABETAI_WORKER") == "1":
        from tabetai.worker import try_run
        rc = try_run(sys.argv[1:])
        if rc is not None:
            sys.exit(rc)
    try:
        handoff = _handoff(sys.argv[1:])
        if handoff:
            print(json.dumps(handoff(), ensure_ascii=False, separators=(",", ":")))
            return
    except Exception as error:
        from tabetai.providers.transport.cooldown import failure
        print(json.dumps(failure(error), ensure_ascii=False))
        sys.exit(1)
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd in ("recommend", "search", "detail", "vacancy", "booking-check") and not {"-h", "--help"} & set(sys.argv):
        if cmd != "search" or not _value(sys.argv, "--name") or "--live" in sys.argv:
            warm(sys.argv[1:])
    elif sys.argv[1:3] == ["itinerary", "plan"]:
        warm(sys.argv[1:])
    from tabetai.cli import main as full
    full()


if __name__ == "__main__":
    main()
