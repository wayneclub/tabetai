"""Command entry. Host handoff commands skip loading the application."""
import json
import os
import sys


from tabetai.commands.warmup import _market, _value, prewarm, warm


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
                if not _value(argv, "--context-direction"):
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
        from tabetai.application.host.host_exchange import finish, read_reply
        return lambda: finish(Path(_value(argv, "--dir")), read_reply(sys.stdin), brief="--brief" in argv)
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
        genre, dish = settle(_value(argv, "--genre"), _value(argv, "--dish"), market=market)
        abroad = {} if market == HOME else {"market": market}
        return lambda: prewarm(area, genre, _value(argv, "--keyword"), _value(argv, "--locale") or "tw", dish, **abroad)
    return None


def _food_read(argv):
    """The same food CLI contract without importing the venue application."""
    from tabetai.commands.food_arguments import parse_read_args

    args = parse_read_args(argv)
    try:
        from tabetai.commands.food_read import read_food, uses_catalog

        if uses_catalog(args):
            answer = read_food(args)
        else:
            from tabetai.commands.food import execute

            answer = execute(args)
        print(json.dumps(answer, ensure_ascii=False, indent=2))
    except Exception as error:
        from tabetai.providers.transport.cooldown import failure

        print(json.dumps(failure(error), ensure_ascii=False))
        sys.exit(1)


def main():
    if sys.argv[1:3] in (["food", "guide"], ["food", "resolve"], ["food", "paths"]):
        _food_read(sys.argv[1:])
        return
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
        payload = failure(error)
        if sys.argv[1:2] == ["recommend"]:
            from pathlib import Path
            from types import SimpleNamespace
            from tabetai.application.dietary import request_confirmation_fields

            argv = sys.argv[1:]
            memory = _value(argv, "--dietary-memory")
            if not memory and _value(argv, "--muse-assist") == "auto":
                memory = Path.home() / "workspace" / "tabetai-preferences.json"
            typed = SimpleNamespace(allergy=_value(argv, "--allergy"), avoid=_value(argv, "--avoid"),
                                    prefer=_value(argv, "--prefer"), no_raw="--no-raw" in argv,
                                    prefer_vegetarian="--prefer-vegetarian" in argv,
                                    dietary_memory=Path(memory) if memory else None)
            payload.update(request_confirmation_fields(typed, payload.get("dietary_confirmation")))
        print(json.dumps(payload, ensure_ascii=False))
        sys.exit(1)
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd in ("recommend", "search", "detail", "vacancy", "booking-check") and not {"-h", "--help"} & set(sys.argv):
        # Context may narrow a named dish after the full CLI validates
        # custody and intent. Do not prewarm a generic cuisine in advance.
        context_pending = cmd == "recommend" and any(
            _value(sys.argv, flag) for flag in ("--context-direction","--occasion-id","--meal-context","--dish","--keyword"))
        if not context_pending and (
                cmd != "search" or not _value(sys.argv, "--name") or "--live" in sys.argv):
            warm(sys.argv[1:])
    elif sys.argv[1:3] == ["itinerary", "plan"]:
        warm(sys.argv[1:])
    from tabetai.cli import main as full
    full()


if __name__ == "__main__":
    main()
