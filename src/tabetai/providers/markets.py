"""Select automatic sources by destination and task, independently of display language."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Route:
    direct: tuple[str, ...] = ()
    host: tuple[str, ...] = ()


_JAPAN = ("tabelog", "tablecheck", "ikyu", "hotpepper", "omakase")
_ROUTES = {
    "JP": {
        "discover": Route(_JAPAN),
        "name": Route(_JAPAN),
        "compare": Route(_JAPAN),
        "after_pick": Route(host=("opentable",)),
    },
}
# Preview only. Host support and destination-specific checks must pass before activation.
_PILOTS = {
    "US": {task: Route(host=("opentable",)) for task in ("discover", "name", "compare", "after_pick")},
}


def route(market, task, *, preview=False):
    policy = _ROUTES.get(market)
    if policy is None and preview:
        policy = _PILOTS.get(market)
    if not policy or task not in policy:
        raise ValueError(f"Unsupported market or task: {market}/{task}")
    return policy[task]
