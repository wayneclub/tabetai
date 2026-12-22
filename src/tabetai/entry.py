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
    return None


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
        client.warm("tabelog.com", 3)
    from tabetai.cli import main as full
    full()


if __name__ == "__main__":
    main()
