"""Cheap argument inspection and optional provider warmup for both launchers."""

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
    from tabetai.domain.platforms import DEFAULT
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
    provider = provider or DEFAULT
    if provider == DEFAULT:
        from tabetai.providers.transport.http import client
        client.warm("tabelog.com", 5)
    else:
        from tabetai.providers.transport.keepalive import warm_provider
        warm_provider(provider)
    if beside:
        from tabetai.providers.transport.keepalive import warm_sellers
        warm_sellers(provider, market=market)
    return market
