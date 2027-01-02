"""Source-native aspect ratings from explicitly authorized, already-read samples."""
from dataclasses import dataclass
from math import isfinite

from tabetai.domain.platforms import facts
from tabetai.domain.review_observation import branch_key, token
from tabetai.domain.venue import identity_conflict

ASPECTS = ("food", "service", "ambience", "value", "drinks")


@dataclass(frozen=True)
class AspectRights:
    """Trusted operator attestation, never inferred from an adapter or public page.

    The reference identifies an actual permission covering this derived aggregate.
    It is not serialized or exposed in cards.
    """
    source: str
    reference: str
    allow_derived_aspects: bool = False


def native_aspects(source, branch, sample, *, rights=None):
    """No request, raw review retention, or extrapolation to all diners."""
    if (not isinstance(rights, AspectRights) or rights.source != source
            or rights.allow_derived_aspects is not True or not token(rights.reference)
            or not token(source) or not token(branch)
            or not branch.startswith(source + ":") or not isinstance(sample, list)):
        return []
    profile = facts(source)
    fields, maximum = profile.native_review_aspects, profile.native_review_aspect_max
    if not fields or not maximum:
        return []
    # One stable native ID per review. Conflicting duplicates for a field are
    # omitted rather than taking the first translation to arrive.
    unique = {}
    for review in sample:
        if not isinstance(review, dict):
            continue
        rid = review.get("id")
        if type(rid) not in (int, str) or not token(str(rid)) or str(rid) in ("0", "None"):
            continue
        vals = unique.setdefault(str(rid), {})
        for aspect in fields:
            v = review.get(aspect)
            if type(v) in (int, float) and 1 <= v <= maximum and isfinite(v):
                vals.setdefault(aspect, set()).add(v)
    out = []
    for aspect in fields:
        ratings = [next(iter(vals[aspect])) for vals in unique.values()
                   if len(vals.get(aspect, ())) == 1]
        if len(ratings) >= 5:
            out.append(dict(source=source, branch=branch, aspect=aspect,
                            basis="native_sample", n=len(ratings), sample_n=len(unique),
                            maximum=maximum, value=round(sum(ratings) / len(ratings), 2)))
    return out


def visible_aspects(row, info):
    """Restrict the derived aggregate to the serving branch, never copy raw scores."""
    source = row.get("provider")
    if not token(source):
        return []
    profile = facts(source)
    branch = branch_key(row) or branch_key(row.get("place") or {})
    found = {}
    if not branch or info.get('_enrich_failed') or identity_conflict(row, info):
        return []
    aspects = info.get("review_aspects")
    if not isinstance(aspects, list):
        return []
    for item in aspects:
        if not isinstance(item, dict):
            continue
        aspect, v, n, total = (item.get(k) for k in ("aspect", "value", "n", "sample_n"))
        if (item.get("source") != source or item.get("branch") != branch
                or item.get("basis") != "native_sample" or aspect not in profile.native_review_aspects
                or item.get("maximum") != profile.native_review_aspect_max or type(n) is not int
                or type(total) is not int or not 5 <= n <= total
                or type(v) not in (int, float) or not 1 <= v <= profile.native_review_aspect_max or not isfinite(v)):
            continue
        found[aspect] = {k: item[k] for k in ("source", "branch", "aspect", "basis",
                                             "n", "sample_n", "maximum", "value")}
    return [found[aspect] for aspect in ASPECTS if aspect in found]
