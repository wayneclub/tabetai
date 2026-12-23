"""Command entry. Host handoff commands skip loading the application."""
import json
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
        from tabetai.application.host_exchange import detach, detached_command
        return lambda: detach(Path(directory), detached_command())
    if argv[:1] == ["finish"] and _value(argv, "--dir"):
        from pathlib import Path
        from tabetai.application.host_exchange import finish
        return lambda: finish(Path(_value(argv, "--dir")), json.loads(sys.stdin.read(262144)))
    if argv == ["wait"]:
        from tabetai.providers.cooldown import Cooldown, wait
        return lambda: wait(Cooldown())
    if argv[:1] == ["next"] and _value(argv, "--dir"):
        from pathlib import Path
        from tabetai.application.host_exchange import next_cards
        return lambda: next_cards(Path(_value(argv, "--dir")))
    if argv[:1] == ["prewarm"]:
        return lambda: _prewarm(argv[1:])
    return None


def _prewarm(argv):
    """Fetch one canonical list page into disk cache without loading the full CLI."""
    import time
    from types import SimpleNamespace
    from urllib.parse import urlencode
    from tabetai.providers import tabelog
    area = _value(argv, "--area")
    genre = _value(argv, "--genre")
    locale = _value(argv, "--locale") or "tw"
    if not area:
        raise ValueError("prewarm requires --area")
    started = time.monotonic()
    args = SimpleNamespace(
        area=area, genre=genre, keyword=_value(argv, "--keyword"),
        sort="rating", vacancy_date=None, vacancy_time=None, people=None,
    )
    apath, params = tabelog._search_filters(args)
    base = f"{tabelog.BASE}/{locale}/{apath}/" if apath else f"{tabelog.BASE}/{locale}/rstLst/"
    url = base + ("?" + urlencode(params) if params else "")
    before = tabelog.client.stats["disk_hits"] + tabelog.client.stats["mem_hits"]
    tabelog.fetch(url, locale)
    after = tabelog.client.stats["disk_hits"] + tabelog.client.stats["mem_hits"]
    return {
        "prewarmed": True,
        "url": url,
        "cache_hit": after > before,
        "elapsed_s": round(time.monotonic() - started, 3),
    }


def main():
    try:
        handoff = _handoff(sys.argv[1:])
        if handoff:
            print(json.dumps(handoff(), ensure_ascii=False, separators=(",", ":")))
            return
    except Exception as error:
        from tabetai.providers.cooldown import failure
        print(json.dumps(failure(error), ensure_ascii=False))
        sys.exit(1)
    if sys.argv[1:2] == ["recommend"] and _value(sys.argv, "--muse-assist"):
        # Handshakes for the first lists overlap loading the application.
        from tabetai.providers.http import client
        client.warm("tabelog.com", 5)
    from tabetai.cli import main as full
    full()


if __name__ == "__main__":
    main()
