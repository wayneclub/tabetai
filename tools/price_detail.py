"""Compare only numeric prices actually exposed by restaurant detail pages."""
from collections import Counter
from tabetai.domain.ranking import _assessment_price, _usual_price

if __package__:
    from .market_price import normalize_price
    from .price_trials import component
else:
    from market_price import normalize_price
    from price_trials import component


def policies(old, current, key):
    refs = [p.estimate for p in old.values() if p.estimate]
    peers = refs.copy()
    if old[key].estimate:
        peers.remove(old[key].estimate)
    return {"fixed": refs, "exclude": peers,
            "rebuild": [p.estimate for p in current.values() if p.estimate]}


def replay(state, available, args, row, score, priority, order, effect):
    old = state["prices"]
    current = old.copy()
    items = {k: x for k, x in available.items() if k in old}
    transitions = []
    counts = Counter()
    legacy = {}
    for k, x in items.items():
        r = row(x)
        src = r["reputation"]["source"]
        new = normalize_price(x[1], args.market, state["meal"], src)
        previous = old[k]
        transition = "unresolved"
        if new.estimate:
            if previous.estimate == new.estimate:
                transition = "same"
            elif previous.estimate:
                transition = "corrected"
            elif previous.kind in ("upper", "lower"):
                transition = "bounded"
            elif previous.kind == "missing":
                transition = "revealed"
            else:
                transition = "other"
            current[k] = new
        counts[src] += 1
        p = _assessment_price(r, state["meal"], x[2], x[3])
        fallback = bool(x[2] and x[2].get("source") == "menu_fallback" and x[3] and p is None)
        if p is None:
            p = _usual_price(r, state["meal"])
        legacy[k] = component(r, p, state["old"], "strict")
        transitions.append(dict(provider=src, before=previous.kind, detail=new.kind,
                                transition=transition, fallback=fallback,
                                old_bias=round(component(r, x[3], state["old"], "strict")-legacy[k], 2)
                                if fallback else 0))
    report = dict(read=counts, transitions=transitions, arms={})
    if len(items) < 5:
        return report
    for mode in ("listing", "fixed", "exclude", "rebuild", "legacy"):
        scores = {}
        for k, x in items.items():
            r = row(x)
            p = old[k] if mode == "listing" else current[k]
            refs = policies(old, current, k)["fixed" if mode in ("listing", "legacy") else mode]
            delta = effect(r, p, refs, "direction", 1)
            scores[k] = score(x) if mode == "legacy" else round(score(x)-legacy[k]+7+delta, 1)
        ranked = order(args, list(items.values()), row, lambda x: scores[row(x)["url"]], priority, 5)
        keys = [row(x)["url"] for x in ranked]
        tiers = sorted(map(priority, ranked))
        menu = sum(t[-1] == 0 for t in tiers) if all(type(t[-1]) is int for t in tiers) else None
        if mode == "listing":
            base, base_scores, base_tiers, base_menu = keys, scores, tiers, menu
        diffs = [abs(scores[k]-base_scores[k]) for k in items if current[k] == old[k] or
                 current[k].estimate == old[k].estimate]
        report["arms"][mode] = dict(moved=keys!=base, slots=len(set(keys)-set(base)),
                                    first=keys[0]!=base[0], tier=(tiers<base_tiers)-(tiers>base_tiers),
                                    menu=menu-base_menu if menu is not None and base_menu is not None else None,
                                    peer_peak=round(max(diffs, default=0), 1),
                                    changed=sum(scores[k]!=base_scores[k] for k in items))
    return report
