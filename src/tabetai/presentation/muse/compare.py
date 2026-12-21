"""Tabetai presentation compare."""

import json
import os
import re

from tabetai.domain.signals import WARN_PILLS
from tabetai.localization.i18n import _lang, _pill_text, _t, _translate_text
from tabetai.presentation.muse.assets import CARD_CSS, render_template
from tabetai.presentation.muse.common import _esc, _reviews_plus
from tabetai.storage.summaries import _load_summaries


# ---------- compare (one polished card for all five) ----------
def _cmp_reason(args, r):
    """One-line recommendation reason: first sentence of the review summary if
    present, else composed from badges/awards/preference matches; never invented."""
    txt = _translate_text(re.sub(r"\*\*|!!", "", r.get("review_summary") or "").strip(), _lang(args))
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



def _cmp_tags(args, r):
    """(localized text, is_caution) pairs, positive pills first and
    cautions/weaknesses last."""
    tags = []
    if (r.get("view") or {}).get("has_view"): tags.append((_t(args, "view"), False))
    if (r.get("vegetarian") or {}).get("has_vegetarian"): tags.append((_t(args, "vegetarian"), False))
    _ay = r.get("ayce") or {}
    if _ay.get("food") and _ay.get("drink"): tags.append((_t(args, "ayce_both"), False))
    elif _ay.get("food") or r.get("all_you_can_eat"): tags.append((_t(args, "ayce_food"), False))
    elif _ay.get("drink"): tags.append((_t(args, "ayce_drink"), False))
    for pill in (r.get("pills") or []):
        t = _pill_text(args, pill)
        if t not in [x for x, _ in tags]: tags.append((t, pill in WARN_PILLS))
    return [x for x in tags if not x[1]] + [x for x in tags if x[1]]



def _rec_tier(score):
    """Recommendation-degree color tier (number color only).

    No progress bar and no pill: the row is too narrow for a bar, and a
    pill would be indistinguishable from the tag pills below it. The
    score band colors the number itself instead — deep green at the top,
    stepping down through green and warm amber to neutral gray."""
    if score is None: return "var(--c-muted)"
    if score >= 85: return "#235c43"
    if score >= 75: return "#3d7a5c"
    if score >= 65: return "#9a5a12"
    if score >= 55: return "#b45309"
    return "#6b7280"


def _rec_degree(args, r):
    """Recommendation degree: composite score (0-100) as a right-aligned
    stacked metric (small muted label over a large tier-colored number,
    no background/border/radius), shown where the price used to be.
    Deliberately not a pill, so it cannot be confused with the tag pills
    below. Missing score shows a muted dash."""
    score = r.get("score")
    label = _t(args, "rec_degree")
    if score is None:
        num, tier_score = "-", None
    else:
        tier_score = max(0, min(100, round(float(score))))
        num = str(tier_score)
    fg = _rec_tier(tier_score)
    return (f'<div style="display:flex;flex-direction:column;align-items:flex-end;'
            f'flex:0 0 auto;text-align:right;line-height:1.15;box-sizing:border-box">'
            f'<span style="font-size:10px;font-weight:700;color:var(--c-muted);'
            f'white-space:nowrap">{_esc(label)}</span>'
            f'<span style="font-size:20px;font-weight:800;color:{fg};'
            f'white-space:nowrap">{num}</span></div>')


def _write_compare(summary, out_dir, args):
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
    mark("best_rating", lambda r: r.get("rating"))
    mark("cheapest", lambda r: r.get("price_jpy"), reverse=False)
    mark("nearest", lambda r: r.get("distance_m"), reverse=False)
    mark("most_reviews", lambda r: r.get("reviews"))
    mark("best_cp", cp)
    # Pick-for-me must be bookable: highest-ranked online-bookable first,
    # then unknown (confirm on Japanese site); never a no-online-booking place
    # while a bookable alternative exists.
    pick = (next((r for r in rests if r.get('online_booking') is True), None)
            or next((r for r in rests if r.get('online_booking') is not False), None)
            or rests[0])
    rows = []
    for r in rests:
        walk_min = max(1, round(r["distance_m"] / 80)) if r.get("distance_m") else None
        far = walk_min and walk_min > 20
        walk = (f'<span style="white-space:nowrap;{"color:#c0392b;font-weight:700" if far else ""}">'
                f'{_t(args, "walk_short", n=walk_min)}</span>') if walk_min else ""
        # All pills fully inline + flex-centered: class-only pills lose their
        # background/centering when widget CSS overrides them.
        def pill(text, warn=False, outline=False, colors=None):
            bg, fg, bd = colors or (
                "var(--c-warn-bg)" if warn else ("transparent" if outline else "var(--c-soft)"),
                "var(--c-warn)" if warn else "var(--c-ink)",
                "var(--c-ink)" if outline else "var(--c-line)")
            return (f'<span style="display:inline-flex;align-items:center;justify-content:center;'
                    f'text-align:center;flex:0 1 auto;max-width:100%;white-space:normal;overflow-wrap:anywhere;min-height:22px;'
                    f'padding:3px 9px;border-radius:999px;background:{bg};color:{fg};'
                    f'border:1px solid {bd};font-size:11px;font-weight:800;line-height:1.2;'
                    f'box-sizing:border-box">{_esc(text)}</span>')
        # Keep it scannable: at most one best marker + one tag (+ warn pill).
        # CP/value lives in this pill row (not the meta line) as a word tier,
        # never a numeric score: price_value (0-1) maps to five bands on a
        # 0-100 scale — 80+ very high, 60-79 high, 40-59 medium,
        # 20-39 low, below 20 very low.
        marks = "".join(pill(_t(args, k), outline=True)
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
                "cp_very_high": ("#235c43", "#ffffff", "#235c43"),
                "cp_high": ("#e3efe7", "#235c43", "#b9d2c2"),
                "cp_medium": ("#f3f4f6", "#374151", "#d1d5db"),
                "cp_low": ("#fef3c7", "#92400e", "#fcd34d"),
                "cp_very_low": ("#fee2e2", "#991b1b", "#fca5a5"),
            }[cp_tier]
            cp_pill = pill(f'{_t(args, "cp")} {_t(args, cp_tier)}', colors=cp_colors)
        warn = pill(_t(args, "no_online_booking"), warn=True) if r.get("online_booking") is False else ""
        cmp_tags = [(t, w) for t, w in _cmp_tags(args, r) if t != _t(args, "no_online_booking")][:1]
        # Pill order: positives first (best marker, good CP, positive tag),
        # then drawbacks/cautions (low CP, caution tag, no-online-booking).
        pros = marks + ("" if cp_is_caution else cp_pill) + "".join(pill(t) for t, w in cmp_tags if not w)
        cons = (cp_pill if cp_is_caution else "") + "".join(pill(t, warn=True) for t, w in cmp_tags if w) + warn
        tags = pros + cons
        # left image fills the row height (align-self:stretch), no blank space below;
        # rank tag sits flush in the thumbnail's top-left corner (corner tab,
        # not a pill floating inset on the narrow 64px image)
        rank_tag = (f'<span style="position:absolute;top:0;left:0;display:inline-flex;align-items:center;'
                    f'justify-content:center;min-width:30px;padding:2px 7px;border-radius:0 0 8px 0;'
                    f'background:rgba(17,17,17,.78);color:#fff;font-size:11px;font-weight:800;'
                    f'line-height:1.35;box-sizing:border-box">#{r["rank"]}</span>')
        thumb_box = ('flex:0 0 auto;align-self:stretch;width:64px;min-height:72px;'
                     'position:relative;border-radius:8px;overflow:hidden')
        thumb = (f'<div style="{thumb_box}">'
                 f'<img src="{_esc(r["hero_photo_url"])}" alt="" onerror="this.style.display=\'none\'" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover;display:block">'
                 f'{rank_tag}</div>'
                 if r.get("hero_photo_url") else
                 f'<div style="{thumb_box};background:var(--c-soft)">{rank_tag}</div>')
        hl = 'border:1.5px solid var(--c-accent);background:var(--c-accent-bg)' if r["rank"] == pick["rank"] else 'border:1px solid var(--c-line);background:var(--c-surface)'
        rows.append(
            f'<div style="display:flex;gap:10px;width:100%;max-width:100%;box-sizing:border-box;padding:9px;border-radius:12px;overflow:hidden;{hl}">'
            f'{thumb}'
            f'<div style="flex:1 1 auto;min-width:0;width:100%;box-sizing:border-box">'
            f'<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;width:100%">'
            f'<div style="flex:1;min-width:0;font-size:14px;font-weight:800;line-height:1.35;overflow-wrap:anywhere">{_esc(r.get("name"))}</div>'
            f'{_rec_degree(args, r)}</div>'
            f'<div style="display:flex;flex-wrap:wrap;gap:4px 8px;margin-top:3px;font-size:12px;color:var(--c-muted);line-height:1.5">'
            f'<span style="white-space:nowrap;font-weight:800;color:var(--c-ink)">★ {r.get("rating") or "-"}</span>'
            f'<span style="white-space:nowrap">{_t(args, "reviews", n=_reviews_plus(r.get("reviews") or 0))}</span>'
            f'{walk}</div>'
            + (f'<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px;align-items:center">{tags}</div>' if tags else "")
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
                   "reason": _cmp_reason(args, pick)}


def compare(args):
    """Compare for the user: read recommend-summary.json and build one polished
    compare card (five rows + best markers; no top pick banner — it only
    repeated the pick row's rank/name/rating, so the pick is marked solely
    by its row's green outline + pale background). Returns
    pick = highest-ranked online-bookable place (never a no-online-booking
    place while a bookable alternative exists; when the user taps pick-for-me,
    recommend it with a reason and move into booking)."""
    with open(args.summary, encoding="utf-8") as f: summary = json.load(f)
    summaries = _load_summaries(getattr(args, "summaries", None))
    if not summaries:  # auto-find review-summaries.json beside it for reasons
        auto = os.path.join(os.path.dirname(os.path.abspath(args.summary)), "review-summaries.json")
        if os.path.exists(auto): summaries = _load_summaries(auto)
    for r in summary.get("restaurants") or []:
        text = summaries.get(str(r.get("rank"))) or summaries.get(r.get("name"))
        if text and not r.get("review_summary"): r["review_summary"] = text
    out_dir = args.out_dir or os.path.dirname(os.path.abspath(args.summary))
    cpath, pick = _write_compare(summary, out_dir, args)
    return {"compare_html": cpath, "pick": pick,
            "restaurants": [{"rank": r["rank"], "name": r.get("name"), "rating": r.get("rating"),
                             "reviews": r.get("reviews"), "price_jpy": r.get("price_jpy"),
                             "score": r.get("score")} for r in summary.get("restaurants") or []]}
