"""Command entry. Host handoff commands skip loading the application."""
import json
import os
import sys


def _value(argv, name):
    for index, item in enumerate(argv):
        if item == name and index + 1 < len(argv):
            return argv[index + 1]
        if item.startswith(name + "="):
            return item[len(name) + 1:]
    return None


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
        require_one_place(_value(argv, "--area"))  # a background run could not report this
        return lambda: detach(Path(directory), detached_command())
    if argv[:1] == ["finish"] and _value(argv, "--dir"):
        from pathlib import Path
        from tabetai.application.host.host_exchange import finish
        return lambda: finish(Path(_value(argv, "--dir")), json.loads(sys.stdin.read(262144)))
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
        require_one_place(area)
        return lambda: prewarm(area, _value(argv, "--genre"), _value(argv, "--keyword"), _value(argv, "--locale") or "tw")
    return None


def prewarm(area, genre=None, keyword=None, locale="tw"):
    """Cache the lists `recommend` reads."""
    import time
    from tabetai.application.search.regional import prewarm_lists
    from tabetai.domain.cuisines import cuisine_id
    from tabetai.ports.catalog import SearchQuery
    from tabetai.providers.adapters import tabelog
    started = time.monotonic()
    lists = prewarm_lists(tabelog.create_catalog(), SearchQuery(
        area=area, genre=cuisine_id(genre), keyword=keyword, locale=locale, sort="rating"))
    return {"prewarmed": True, "lists": lists, "elapsed_s": round(time.monotonic() - started, 3)}


def main():
    try:
        handoff = _handoff(sys.argv[1:])
        if handoff:
            print(json.dumps(handoff(), ensure_ascii=False, separators=(",", ":")))
            return
    except Exception as error:
        from tabetai.providers.transport.cooldown import failure
        print(json.dumps(failure(error), ensure_ascii=False))
        sys.exit(1)
    if os.environ.get("TABETAI_WORKER") == "1":
        from tabetai.worker import try_run
        rc = try_run(sys.argv[1:])
        if rc is not None:
            sys.exit(rc)
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd in ("recommend", "search", "detail", "vacancy", "booking-check") and not {"-h", "--help"} & set(sys.argv):
        # Handshakes for the first request overlap loading the application.
        beside = _value(sys.argv, "--also") if cmd == "recommend" else None
        provider = _value(sys.argv, "--provider")
        url = _value(sys.argv, "--url") if not provider else None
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
            warm_sellers(provider)
    from tabetai.cli import main as full
    full()


if __name__ == "__main__":
    main()
