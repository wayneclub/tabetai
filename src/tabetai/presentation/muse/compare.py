"""Tabetai presentation compare."""

import os
import re

from tabetai.domain.signals import WARN_PILLS, pick_for_me
from tabetai.domain.values import small_photo
from tabetai.localization.i18n import food_alternative_label, _lang, _pill_text, _t, _translate_text
from tabetai.presentation.muse.assets import CARD_CSS, render_template
from tabetai.presentation.muse.common import _esc, _no_booking_text, _reviews_plus
from tabetai.presentation.muse.options import rating_label


# ---------- compare (one polished card for all five) ----------
def _cmp_reason(args, r):
    """One-line recommendation reason: first sentence of the review summary if
    present, else composed from badges/awards/preference matches; never invented."""
    txt = re.sub(r"\*\*|!!", "", r.get("review_summary") or "").strip()
    if not r.get("localized_summary"):
        txt = _translate_text(txt, _lang(args))
    if txt:
        first = re.split(r"[。；;]", txt)[0].strip()
        if r.get("online_booking") is False:
            # Shown once as the warn pill; never repeat it in the reason.
            for phrase in {_t(args, "no_online_booking"), "不可網路訂位", "不可網絡訂位",
                           "オンライン予約不可", "No online booking", "온라인 예약 불가"}:
                first = first.replace(phrase, "")
            first = re.sub(r"[，、,・]\s*$", "", re.sub(r"\s*[，、,・]\s*(?=[，、,・]|$)", "", first)).strip(" ，、,・")
        return first
    bits = list(r.get("awards") or [])
    if "excellent" in (r.get("quality_tags") or []): bits.append(_t(args, "excellent"))
    if "strong" in (r.get("quality_tags") or []): bits.append(_t(args, "strong"))
    bits += [_pill_text(args, m.get("pill") or m.get("label") or m.get("key"))
             for m in (r.get("preferences_matched") or []) if m.get("pill") or m.get("label") or m.get("key")]
    bits += [_pill_text(args, p) for p in (r.get("pills") or [])[:2]]
    sep = "、" if _lang(args) in ("zh-TW", "ja") else ", "
    return sep.join(dict.fromkeys(b for b in bits if b)) or (r.get("reason") or _t(args, "closest"))

# Pill system: one shape (24px, full radius, 12px/800, 1px border), identity
# colour + a 13px line icon per kind. Order: honours, best, CP, feature,
# caution, warning; at most four pills, warning always kept.
_PILL_ICONS = {
    "michelin": '<svg width="15" height="15" style="flex:0 0 auto" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 1c1.2 2.8 1.2 5.2 0 8-1.2-2.8-1.2-5.2 0-8zm7.8 3.2c-.4 3-1.6 5.1-3.9 6.8.4-3 1.6-5.1 3.9-6.8zM23 12c-2.8 1.2-5.2 1.2-8 0 2.8-1.2 5.2-1.2 8 0zm-3.2 7.8c-3-.4-5.1-1.6-6.8-3.9 3 .4 5.1 1.6 6.8 3.9zM12 23c-1.2-2.8-1.2-5.2 0-8 1.2 2.8 1.2 5.2 0 8zm-7.8-3.2c.4-3 1.6-5.1 3.9-6.8-.4 3-1.6 5.1-3.9 6.8zM1 12c2.8-1.2 5.2-1.2 8 0-2.8 1.2-5.2 1.2-8 0zm3.2-7.8c3 .4 5.1 1.6 6.8 3.9-3-.4-5.1-1.6-6.8-3.9z"/></svg>',
    "trophy": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0zM7 6H4a3 3 0 0 0 3 4M17 6h3a3 3 0 0 1-3 4"/></svg>',
    "medal": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="14" r="5"/><path d="m9 10-2-7h4l1 4 1-4h4l-2 7"/></svg>',
    "crown": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m3 18 2-9 5 4 2-7 2 7 5-4 2 9z"/></svg>',
    "coin": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v10M15 9.5c-.6-1-1.7-1.5-3-1.5-1.7 0-3 .9-3 2.2 0 3 6 1.6 6 4.1 0 1.3-1.3 2.2-3 2.2-1.3 0-2.4-.5-3-1.5"/></svg>',
    "view": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 18l5-7 4 5 3-4 6 6z"/><circle cx="17.5" cy="6.5" r="2"/></svg>',
    "leaf": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 19C5 10 12 4 20 4c0 8-6 15-15 15zm0 0c3-6 7-10 12-12"/></svg>',
    "calendar_x": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4M10 14l4 4M14 14l-4 4"/></svg>',
    "cash": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="3"/></svg>',
    "tag_price": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2H2v10l9.3 9.3a1 1 0 0 0 1.4 0l8.6-8.6a1 1 0 0 0 0-1.4z"/><circle cx="7" cy="7" r="1.6" fill="currentColor" stroke="none"/></svg>',
    "pin": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 21s-7-5.5-7-11a7 7 0 0 1 14 0c0 5.5-7 11-7 11z"/><circle cx="12" cy="10" r="2.6"/></svg>',
    "chat": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a8 8 0 0 1-8 8H4l2-3a8 8 0 1 1 15-5z"/></svg>',
    "moon": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 13.5A8.5 8.5 0 1 1 10.5 4a7 7 0 0 0 9.5 9.5z"/></svg>',
    "sparkle": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/></svg>',
    "camera": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 8h3l2-3h6l2 3h3a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z"/><circle cx="12" cy="14" r="3.5"/></svg>',
    "clock": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
    "hundred": '<svg width="14" height="14" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="10" r="6"/><path d="m8.5 15-2 7 5.5-3 5.5 3-2-7"/></svg>', 
}
_PILL_VARIANTS = {
    v: (f"var(--c-pill-{v}-bg)", f"var(--c-pill-{v}-fg)", f"var(--c-pill-{v}-bd, var(--c-pill-{v}-bg))")
    for v in ("michelin", "michelin-soft", "bestbars", "champion", "gold", "silver",
              "bronze", "hyakumeiten", "best", "view", "veg", "warn", "caution")
}
_PILL_VARIANTS["tag"] = ("var(--c-pill-tag-bg)", "var(--c-pill-tag-fg)", "var(--c-pill-tag-bd)")


def _honour_pill(args, h, pill):
    """One honour as a localized pill in its source's identity colour."""
    kind, name = h.get("kind"), h.get("name")
    if kind == "michelin":
        stars = {"three_stars": " ★★★", "two_stars": " ★★", "one_star": " ★"}.get(name)
        text = f"Michelin{stars}" if stars else (
            "Bib Gourmand" if name == "bib_gourmand" else "Michelin Selected")
        return pill(text, "michelin", "michelin")  # one Michelin style, stars in the text
    if kind == "best_bars":
        text = (_t(args, f"best_bars_{name}", rank=h["rank"]) if h.get("rank")
                else h.get("label"))
        return pill(text, "bestbars", "trophy")
    if kind == "champion":
        return pill(_t(args, f"champion_{name or 'competition'}"), "champion", "medal")
    if kind == "tabelog_award":
        return pill(f"Tabelog {str(name).title()}", name or "gold", "medal")
    if kind == "hyakumeiten":
        return pill(_t(args, "hyakumeiten", year=h.get("year") or ""), "hyakumeiten", "hundred")
    return pill(h.get("label") or "", "gold", "medal")

def _honour_rank(h):
    """Canonical honour order: Michelin, 50 Best Bars, champion,
    Tabelog Award, Hyakumeiten; higher level first within each kind."""
    kind, name = h.get("kind"), h.get("name")
    if kind == "michelin":
        return (0, {"three_stars": 0, "two_stars": 1, "one_star": 2,
                    "bib_gourmand": 3}.get(name, 4))
    if kind == "best_bars":
        return (1, 0 if name == "world" else 1, h.get("rank") or 999)
    if kind == "champion":
        return (2, {"world": 0, "national": 1}.get(name, 2))
    if kind == "tabelog_award":
        return (3, {"gold": 0, "silver": 1, "bronze": 2}.get(name, 3))
    if kind == "hyakumeiten":
        return (4, -(h.get("year") or 0))
    return (5, 0)


def _cmp_tags(args, r):
    """(localized text, is_caution) pairs, positive pills first and
    cautions/weaknesses last."""
    # (localized text, is_caution, variant, icon)
    tags = []
    if (r.get("view") or {}).get("has_view"): tags.append((_t(args, "view"), False, "view", "view"))
    if (r.get("vegetarian") or {}).get("has_vegetarian"): tags.append((_t(args, "vegetarian"), False, "veg", "leaf"))
    _ay = r.get("ayce") or {}
    if _ay.get("food") and _ay.get("drink"): tags.append((_t(args, "ayce_both"), False, "tag", None))
    elif _ay.get("food") or r.get("all_you_can_eat"): tags.append((_t(args, "ayce_food"), False, "tag", None))
    elif _ay.get("drink"): tags.append((_t(args, "ayce_drink"), False, "tag", None))
    for pill in (r.get("pills") or []):
        t = _pill_text(args, pill)
        if t not in [x[0] for x in tags]:
            icon = ("moon" if pill in ("Quiet vibe", "Quiet") or "寧靜" in pill
                    else "sparkle" if pill in ("Delicious", "Fresh ingredients", "Lively vibe", "Repeat visitors")
                    else "camera" if "觀光客" in pill or "tourist" in pill.lower()
                    else "cash" if "現金" in pill or "cash" in pill.lower()
                    else "clock" if "限時" in pill or "時間" in pill else None)
            tags.append((t, pill in WARN_PILLS, "caution" if pill in WARN_PILLS else "tag", icon))
    return [x for x in tags if not x[1]] + [x for x in tags if x[1]]



def _rec_tier(score):
    """Recommendation-degree color tier (number color only).

    No progress bar and no pill: the row is too narrow for a bar, and a
    pill would be indistinguishable from the tag pills below it. The
    score band colors the number itself instead — deep green at the top,
    stepping down through green and warm amber to neutral gray."""
    if score is None: return "var(--c-muted)"
    if score >= 90: return "var(--c-score-1)"
    if score >= 80: return "var(--c-score-2)"
    if score >= 70: return "var(--c-score-3)"
    if score >= 60: return "var(--c-score-4)"
    return "var(--c-score-5)"


def _display_score(score):
    """Calibrate the internal composite for display (0-100).

    The internal score centers several components on a neutral 0.5
    (unknown recent reviews / distance / availability, percentile-based
    rating quality), so shown places land around 35-80 and a good pick
    reads like a failing grade. This monotonic mapping keeps the order
    and relative gaps while putting typical shown places in a range
    readers understand: internal 62 -> 86, 53 -> 78, 37 -> 66,
    68 -> 90. Ranking itself still uses the internal score."""
    return max(0, min(98, round(36 + 0.8 * float(score))))


def _rec_degree(args, r):
    """Recommendation degree: calibrated composite score (out of 100) as
    a right-aligned metric (small muted sparkle icon beside a large
    tier-colored number on one row, no background/border/radius), shown where the
    price used to be. The icon replaces the word label; the localized
    label stays as its accessible name. Deliberately not a pill, so it
    cannot be confused with the tag pills below. Missing score shows a
    muted dash."""
    score = r.get("score")
    label = _t(args, "rec_degree")
    if score is None:
        num, tier_score = "-", None
    else:
        tier_score = _display_score(score)
        num = str(tier_score)
    fg = _rec_tier(tier_score)
    icon = (f'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" '
            f'stroke="currentColor" stroke-width="2" stroke-linejoin="round" '
            f'role="img" aria-label="{_esc(label)}"><title>{_esc(label)}</title>'
            f'<path d="M11 3l1.7 4.8L17.5 9.5l-4.8 1.7L11 16l-1.7-4.8L4.5 9.5l4.8-1.7z"/>'
            f'<path d="M18.5 14.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/></svg>')
    return (f'<div style="display:flex;flex-direction:row;align-items:center;gap:4px;'
            f'flex:0 0 auto;text-align:right;line-height:1.15;box-sizing:border-box">'
            f'<span style="color:var(--c-muted);line-height:0">{icon}</span>'
            f'<span style="font-size:20px;font-weight:800;color:{fg};'
            f'white-space:nowrap">{num}</span></div>')


def _write_compare(summary, out_dir, args, *, provider_names=None):
    """Build compare-card.html from a recommend summary; returns (path, pick dict).
    Five rows: rank/thumbnail/name/recommendation degree (composite score,
    not price — price lives on the recommendation cards)/rating/reviews/walk/tags/
    one-line reason/best markers. Key sizes fully inline (widget CSS may be
    overridden); zero JS."""
    rests = summary.get("restaurants") or []
    if not rests: raise ValueError("no restaurants in summary")
    os.makedirs(out_dir, exist_ok=True)
    def cp(r): return (r.get("score_breakdown") or {}).get("price_value")
    best = {}
    def mark(key, fn, reverse=True):
        vals = [(fn(r), r) for r in rests if fn(r) is not None]
        if vals:
            top = max(v for v, _ in vals) if reverse else min(v for v, _ in vals)
            for v, r in vals:  # ties all get marked (e.g. two cheapest)
                if v == top: best.setdefault(r["rank"], []).append(key)
    # No best-rating mark: rank, rating and score already say it.
    # Cheapest by average spend (budget midpoint), and only when at
    # least three of the shown places have a known average.
    if sum(1 for r in rests if r.get("avg_price_jpy") or r.get("price_jpy")) >= 3:
        mark("cheapest", lambda r: r.get("avg_price_jpy") or r.get("price_jpy"), reverse=False)
    # distance_m is metres from the nearest station, not from the user:
    # only a real shared place (from_place_m) may earn a "nearest" mark.
    mark("nearest", lambda r: r.get("from_place_m"), reverse=False)
    # No most-reviews mark either: the review count is already shown.
    mark("best_cp", cp)
    pick = pick_for_me(rests)
    rows = []
    for r in rests:
        walk_min = max(1, round(r["distance_m"] / 80)) if r.get("distance_m") else None
        far = walk_min and walk_min > 20
        walk = (f'<span style="white-space:nowrap;{"color:var(--c-bad);font-weight:700" if far else ""}">'
                f'{_t(args, "walk_short", n=walk_min)}</span>') if walk_min else ""
        count = r.get("reviews") or r.get("source_reviews")
        reviews = (f'<span style="white-space:nowrap">{_t(args, "reviews", n=_reviews_plus(count))}</span>'
                   if count else "")
        # All pills fully inline + flex-centered: class-only pills lose their
        # background/centering when widget CSS overrides them.
        def pill(text, variant="tag", icon=None, colors=None):
            bg, fg, bd = colors or _PILL_VARIANTS.get(variant, _PILL_VARIANTS["tag"])
            return (f'<span style="display:inline-flex;align-items:center;gap:5px;justify-content:center;'
                    f'text-align:center;flex:0 1 auto;max-width:100%;white-space:normal;overflow-wrap:anywhere;height:20px;'
                    f'padding:0 8px;border-radius:999px;background:{bg};color:{fg};'
                    f'border:1px solid {bd};font-size:11px;font-weight:700;line-height:1.2;'
                    f'box-sizing:border-box">{_PILL_ICONS.get(icon, "")}{_esc(text)}</span>')
        # Keep it scannable: at most one best marker + one tag (+ warn pill).
        # CP/value lives in this pill row (not the meta line) as a word tier,
        # never a numeric score: price_value (0-1) maps to five bands on a
        # 0-100 scale — 80+ very high, 60-79 high, 40-59 medium,
        # 20-39 low, below 20 very low.
        _mark_icons = {"cheapest": "tag_price", "nearest": "pin", "most_reviews": "chat"}
        marks = "".join(pill(_t(args, k), "best", _mark_icons.get(k, "crown"))
                        for k in [k for k in best.get(r["rank"], []) if k != "best_cp"][:1])
        cp_val = cp(r)
        cp_pill, cp_is_caution = "", False
        if cp_val is not None:
            cp_score = max(0, min(100, float(cp_val) * 100))
            cp_tier = ("cp_very_high" if cp_score >= 80 else
                       "cp_high" if cp_score >= 60 else
                       "cp_medium" if cp_score >= 40 else
                       "cp_low" if cp_score >= 20 else "cp_very_low")
            cp_is_caution = cp_score < 40  # low / very low value is a drawback
            # Five bands, five colors (bg, fg, border), stepping from deep
            # green (best value) through pale green and neutral to amber
            # and soft red (worst), mirroring the recommendation tiers.
            cp_colors = {
                "cp_very_high": ("var(--c-cp-vh-bg)", "var(--c-cp-vh-fg)", "var(--c-cp-vh-bg)"),
                "cp_high": ("var(--c-cp-h-bg)", "var(--c-cp-h-fg)", "var(--c-cp-h-bd)"),
                "cp_medium": ("var(--c-cp-m-bg)", "var(--c-cp-m-fg)", "var(--c-cp-m-bd)"),
                "cp_low": ("var(--c-cp-l-bg)", "var(--c-cp-l-fg)", "var(--c-cp-l-bd)"),
                "cp_very_low": ("var(--c-cp-vl-bg)", "var(--c-cp-vl-fg)", "var(--c-cp-vl-bd)"),
            }[cp_tier]
            cp_pill = pill(f'{_t(args, "cp")} {_t(args, cp_tier)}', icon="coin", colors=cp_colors)
        warn = pill(_no_booking_text(args, r), "warn", "calendar_x") if r.get("online_booking") is False else ""
        cmp_tags = [x for x in _cmp_tags(args, r) if x[0] != _t(args, "no_online_booking")]
        feature = [pill(t, v, ic) for t, w, v, ic in cmp_tags if not w][:1]
        caution = [pill(t, v, ic) for t, w, v, ic in cmp_tags if w][:1]
        honours = [_honour_pill(args, h, pill) for h in sorted(r.get("honours") or [], key=_honour_rank)[:2]]
        if not honours:  # summaries written before structured honours
            honours = [pill(re.sub(r"^Tabelog ", "", a), "gold", "medal")
                       for a in (r.get("awards") or [])[:2]]
        ordered = honours + ([marks] if marks else [])
        if cp_pill and not cp_is_caution: ordered.append(cp_pill)
        ordered += feature
        if cp_pill and cp_is_caution: ordered.append(cp_pill)
        ordered += caution
        if warn: ordered.append(warn)
        if len(ordered) > 4:  # warning always kept, middle trimmed
            ordered = ordered[:3] + ordered[-1:]
        if r.get("regional_dish"):
            ordered.insert(len(honours), pill(food_alternative_label(args, r)))
            if len(ordered) > 4:
                ordered = ordered[:3] + ordered[-1:]
        tags = "".join(ordered)
        # left image fills the row height (align-self:stretch), no blank space below;
        # rank tag sits flush in the thumbnail's top-left corner (corner tab,
        # not a pill floating inset on the narrow 64px image)
        rank_tag = (f'<span style="position:absolute;top:0;left:0;display:inline-flex;align-items:center;'
                    f'justify-content:center;min-width:30px;padding:2px 7px;border-radius:0 0 8px 0;'
                    f'background:rgba(17,17,17,.78);color:#fff;font-size:12px;font-weight:800;'
                    f'line-height:1.35;box-sizing:border-box">#{r["rank"]}</span>')
        thumb_box = ('flex:0 0 auto;align-self:stretch;width:60px;min-height:72px;'
                     'position:relative;border-radius:8px;overflow:hidden')
        thumb = (f'<div style="{thumb_box}">'
                 f'<div role="img" style="position:absolute;inset:0;background-image:url(\'{_esc(small_photo(r["hero_photo_url"]))}\');background-size:cover;background-position:center"></div>'
                 f'{rank_tag}</div>'
                 if r.get("hero_photo_url") else
                 f'<div style="{thumb_box};background:var(--c-soft)">{rank_tag}</div>')
        hl = 'border:1.5px solid var(--c-accent);background:var(--c-accent-bg)' if r["rank"] == pick["rank"] else 'border:1px solid var(--c-row-line);background:var(--c-surface)'
        rows.append(
            f'<div style="display:flex;gap:8px;width:100%;max-width:100%;box-sizing:border-box;padding:7px 8px;border-radius:12px;overflow:hidden;{hl}">'
            f'{thumb}'
            f'<div style="flex:1 1 auto;min-width:0;width:100%;box-sizing:border-box">'
            f'<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;width:100%">'
            f'<div style="flex:1;min-width:0;font-size:14px;font-weight:800;line-height:1.35;overflow-wrap:anywhere">{_esc(r.get("name"))}</div>'
            f'{_rec_degree(args, r)}</div>'
            f'<div style="display:flex;flex-wrap:wrap;gap:4px 8px;margin-top:3px;font-size:12px;color:var(--c-muted);line-height:1.5">'
            f'<span style="white-space:nowrap;font-weight:800;color:var(--c-ink)">{_esc(rating_label(r, provider_names) or _t(args, "no_rating"))}</span>'
            f'{reviews}{walk}</div>'
            + (f'<div style="display:flex;flex-wrap:wrap;gap:5px;margin-top:6px;align-items:center">{tags}</div>' if tags else "")
            + f'<div style="margin-top:5px;font-size:12px;line-height:1.5;color:var(--c-muted);overflow-wrap:anywhere">{_esc(_cmp_reason(args, r))}</div>'
            f'</div></div>')
    # Title only: no area/date/time/party-size subtitle. Conditions may
    # change after the search; this card only compares the restaurants.
    html = render_template("compare.html",
        card_css=CARD_CSS,
        title=_t(args, 'cmp_title'),
        rows=''.join(rows),
    )
    cpath = os.path.join(out_dir, "compare-card.html")
    with open(cpath, "w", encoding="utf-8") as f: f.write(html)
    return cpath, {"rank": pick["rank"], "name": pick.get("name"), "rating": pick.get("rating"),
                   "price_jpy": pick.get("price_jpy"), "online_booking": pick.get("online_booking"),
                   **({"walk_in_only": True} if pick.get("walk_in_only") else {}),
                   "reason": _cmp_reason(args, pick)}
