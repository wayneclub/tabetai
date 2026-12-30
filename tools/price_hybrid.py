"""Paired detail reference experiments. The tail sample never competes for a slot."""
from collections import Counter
from dataclasses import replace
from random import Random

from tabetai.domain.ranking import _assessment_price, _usual_price
if __package__:
    from .market_price import normalize_price
    from .price_trials import component
else:
    from market_price import normalize_price
    from price_trials import component


LIMITS = {"limit1": 1, "limit2": 2, "limit3": 3, "limit5": 5}


def sample(slate, state):
    head, tail = slate.pool[:10], slate.pool[10:]
    draw = Random(1763).sample(tail, min(5, len(tail)))
    state.update(head=[r["url"] for r in head], draw=[r["url"] for r in draw])
    selected = set(state["draw"])
    slate.pool = head + draw + [r for r in tail if r["url"] not in selected]
    slate.plan = replace(slate.plan, candidate_count=max(len(head)+len(draw), slate.plan.candidate_count))


def references(old, additions, mode):
    """Listing amounts retain unit mass. Limit only new reference contributions."""
    if mode == "rebuild":
        return list({**old, **additions}.values())
    refs = list(old.values())
    if mode == "fixed" or len(old) >= 3:
        return refs
    extra = [v for k, v in additions.items() if k not in old]
    if mode in ("no_ref", "no_google"):
        extra = [v for v in extra if v[1] != "google_maps"]
    if mode == "cap" or mode in LIMITS:
        g = [v for v in extra if v[1] == "google_maps"]
        extra = [v for v in extra if v[1] != "google_maps"]
        room = max(0, len(refs)+len(extra)-2*sum(s=="google_maps" for _, s in refs))
        if mode in LIMITS:
            room = LIMITS[mode]
        # Use fractional weights for Google donors rather than selecting by rank.
        return [(p,s,1) for p,s in refs+extra] + [(p,s,min(1,room/len(g))) for p,s in g]
    return refs + extra


def deviation(r, p, refs):
    amount = p.estimate or (p.high if p.kind == "upper" else p.low if p.kind == "lower" else None)
    if not amount:
        return 0
    mass = sum(w for _,_,w in refs)
    result = 14*sum(w*(1/(1+(amount/v)**5)-.5) for v,_,w in refs)/(4+mass)
    if p.kind == "upper":
        result = max(result, 0)
    if p.kind == "lower":
        result = min(result, 0)
    return result/2 if result > 0 and not r["reputation"]["rating"] else result


def replay(state, available, args, row, score, priority, order):
    prices = state["prices"]
    old = {k:(p.estimate,p.provider) for k,p in prices.items() if p.estimate}
    head = [k for k in state["head"] if k in available]
    draw = [k for k in state["draw"] if k in available]
    detail = {}
    for k in head+draw:
        p = normalize_price(available[k][1], args.market, state["meal"], prices[k].provider)
        if p.estimate:
            detail[k] = p

    def donors(keys):
        return {k:(detail[k].estimate,detail[k].provider) for k in keys if k in detail}

    size = min(len(head),len(draw))
    samples = dict(head=head, first=head[:size], tail=draw[:size])
    report = dict(groups={}, arms={}, requested=len(state["draw"]))
    for label, keys in samples.items():
        values = [v for k,v in donors(keys).items() if k not in old]
        report["groups"][label] = dict(n=len(keys), sources=Counter(prices[k].provider for k in keys),
                                        extra=values)
    if len(head) < 5:
        return report
    fixed = {}
    for k in head:
        x = available[k]
        r = row(x)
        p = _assessment_price(r, state["meal"], x[2], x[3])
        if p is None:
            p = _usual_price(r, state["meal"])
        fixed[k] = score(x)+7-component(r,p,state["old"],"strict")
    results = {}
    for mode in ("fixed","rebuild","hybrid","cap","no_ref","no_google","first","tail","balanced", *LIMITS):
        if not size and mode in ("first", "tail", "balanced"):
            continue
        group = samples.get(mode, head)
        if mode == "balanced":
            group = samples["first"]+samples["tail"]
        refs = references(old, donors(group), mode)
        weighted = [(v[0],v[1],v[2] if len(v)==3 else 1) for v in refs]
        scores = {}
        for k in head:
            p = prices[k] if mode=="no_google" and prices[k].provider=="google_maps" else detail.get(k,prices[k])
            scores[k] = round(fixed[k]+deviation(row(available[k]),p,weighted),1)
        ranked = order(args,[available[k] for k in head],row,lambda x:scores[row(x)["url"]],priority,5)
        ids = [row(x)["url"] for x in ranked]
        tiers = sorted(map(priority,ranked))
        menu = sum(t[-1]==0 for t in tiers) if all(type(t[-1]) is int for t in tiers) else None
        results[mode] = ids, tiers, menu, scores
        comparisons = {}
        for target in ("fixed","hybrid","first","no_ref","cap"):
            if target not in results:
                continue
            base, bt, bm, bs = results[target]
            comparisons[target] = dict(moved=ids!=base, leader=ids[0]!=base[0], slots=len(set(ids)-set(base)),
                tier=(tiers<bt)-(tiers>bt),menu=menu-bm if bm is not None and menu is not None else None,
                peak=round(max(abs(scores[k]-bs[k]) for k in head),1),
                changed=sum(scores[k]!=bs[k] for k in head))
        # An empty draw cannot support a comparison of the two samples.
        report["arms"][mode] = dict(mass=sum(w for _,_,w in weighted),
            google=sum(w for _,s,w in weighted if s=="google_maps"), comparisons=comparisons)
    return report
