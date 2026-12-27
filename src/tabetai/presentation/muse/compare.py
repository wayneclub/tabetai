"""Tabetai presentation compare."""

import os
import re

from tabetai.domain.signals import WARN_PILLS, pick_for_me
from tabetai.domain.values import small_photo
from tabetai.localization.i18n import food_alternative_label, _lang, _pill_text, _t, _translate_text
from tabetai.presentation.muse.assets import CARD_CSS, render_template
from tabetai.presentation.muse.common import _esc, _no_booking_text, _reviews_plus
from tabetai.presentation.muse.ratings import rating_note, ratings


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
    "door": '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M6 21V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v17M4 21h16"/><path d="M15 12h.01"/></svg>',
    "car": '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M5 16 6.5 9.5A2 2 0 0 1 8.5 8h7a2 2 0 0 1 2 1.5L19 16M5 16h14M5 16v3M19 16v3"/><path d="M7.5 13h.01M16.5 13h.01"/></svg>', 
    "paw": '<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><circle cx="6" cy="10" r="2"/><circle cx="10.5" cy="6.5" r="2"/><circle cx="15.5" cy="6.5" r="2"/><circle cx="19" cy="10.5" r="2"/><path d="M12.5 12c3 0 5.5 2.4 5.5 5 0 1.7-1.3 3-3 3-1 0-1.6-.4-2.5-.4S10.9 20 10 20c-1.7 0-3-1.3-3-3 0-2.6 2.5-5 5.5-5Z"/></svg>',
    "baby": '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="12" cy="13" r="7"/><path d="M12 6c0-1.5 1-2.5 2.5-2.5M9.5 12.5h.01M14.5 12.5h.01M10 16c.6.7 1.3 1 2 1s1.4-.3 2-1"/></svg>', 
    "wifi": '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0"/><path d="M12 19.5h.01"/></svg>',
    "michelin": '<svg width="15" height="15" style="flex:0 0 auto" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 1c1.2 2.8 1.2 5.2 0 8-1.2-2.8-1.2-5.2 0-8zm7.8 3.2c-.4 3-1.6 5.1-3.9 6.8.4-3 1.6-5.1 3.9-6.8zM23 12c-2.8 1.2-5.2 1.2-8 0 2.8-1.2 5.2-1.2 8 0zm-3.2 7.8c-3-.4-5.1-1.6-6.8-3.9 3 .4 5.1 1.6 6.8 3.9zM12 23c-1.2-2.8-1.2-5.2 0-8 1.2 2.8 1.2 5.2 0 8zm-7.8-3.2c.4-3 1.6-5.1 3.9-6.8-.4 3-1.6 5.1-3.9 6.8zM1 12c2.8-1.2 5.2-1.2 8 0-2.8 1.2-5.2 1.2-8 0zm3.2-7.8c3 .4 5.1 1.6 6.8 3.9-3-.4-5.1-1.6-6.8-3.9z"/></svg>',
    "trophy": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0zM7 6H4a3 3 0 0 0 3 4M17 6h3a3 3 0 0 1-3 4"/></svg>',
    "medal": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="14" r="5"/><path d="m9 10-2-7h4l1 4 1-4h4l-2 7"/></svg>',
    "crown": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m3 18 2-9 5 4 2-7 2 7 5-4 2 9z"/></svg>',
    "coin": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v10M15 9.5c-.6-1-1.7-1.5-3-1.5-1.7 0-3 .9-3 2.2 0 3 6 1.6 6 4.1 0 1.3-1.3 2.2-3 2.2-1.3 0-2.4-.5-3-1.5"/></svg>',
    "view": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 18l5-7 4 5 3-4 6 6z"/><circle cx="17.5" cy="6.5" r="2"/></svg>',
    "cigarette": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M3 17h13M3 20h13M19 17v3M17 13c1.5-1.5 1.5-3 0-4.5M20.5 13c1.5-1.5 1.5-3 0-4.5"/></svg>',
    "no_smoking": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M6 18 18 6M8 15h6"/></svg>',
    "chair": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 4v9h11M7 13h11v3H7zM8 16v4M17 16v4"/></svg>',
    "stairs_down": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 5h5v5h5v5h6M17 12l3 3-3 3"/></svg>',
    "utensils": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 3v7M5 3v4a2 2 0 0 0 4 0V3M7 10v11M17 3c-1.5 2-2 5-2 7h2v11"/></svg>',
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
            "Bib Gourmand" if name == "bib_gourmand" else _t(args, "michelin_selected"))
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

def _verdict_text(args, rests, pick, wish=None, try_item=None):
    if not try_item:
        from tabetai.domain.dishes import match_dishes
        matched = match_dishes(pick.get("dish_signals") or pick.get("recommended_dishes"),
                               wish=wish)
        if matched:
            try_item = matched[0]
    """A judgement, not a data dump: why this pick wins overall, what it
    trades off against the top scorer, and who should choose otherwise."""
    lang = _lang(args)
    def L(zh, cn, en, ja, ko):
        return {"zh-TW": zh, "zh-CN": cn, "en": en, "ja": ja, "ko": ko}.get(lang, en)
    top = max(rests, key=lambda r: _display_score(r.get("score")) or 0)
    strengths = []
    avgs = {r["rank"]: (r.get("avg_price_jpy") or r.get("price_jpy")) for r in rests}
    known = {k: v for k, v in avgs.items() if v}
    # Only claim cheaper when the gap is real (>=10% under the median);
    # ¥100 apart is not a CP advantage worth mentioning.
    _sorted_avgs = sorted(known.values())
    _median = _sorted_avgs[len(_sorted_avgs) // 2] if _sorted_avgs else None
    if (known and avgs.get(pick["rank"]) == min(known.values()) and len(known) >= 2
            and _median and avgs[pick["rank"]] <= 0.9 * _median):
        strengths.append(L("比較不傷荷包", "花费最省", "the easiest on the wallet",
                           "お財布に優しく", "지갑 부담이 가장 적고"))
    walks = {r["rank"]: r["distance_m"] for r in rests if r.get("distance_m")}
    if walks and walks.get(pick["rank"]) == min(walks.values()):
        strengths.append(L("離車站也近", "离车站也近", "close to the station",
                           "駅からも近く", "역에서도 가깝고"))
    honours = sorted(pick.get("honours") or [], key=_honour_rank)
    if honours:
        h = honours[0]
        name = ("Michelin" if h.get("kind") == "michelin" else
                _t(args, f"champion_{h.get('name') or 'competition'}") if h.get("kind") == "champion" else
                _t(args, "hyakumeiten", year=h.get("year") or "") if h.get("kind") == "hyakumeiten" else
                h.get("label") or "")
        if name:
            strengths.append(L(f"還有{name}坐鎮", f"还有{name}坐镇", f"with {name} behind it",
                               f"{name}の実績もあり", f"{name} 수상 경력도 있고"))
    if (pick.get("view") or {}).get("has_view"):
        strengths.append(L("景觀也好", "景观也好", "a lovely view",
                           "眺めも良く", "전망도 좋고"))
    if "Local favourite" in (pick.get("pills") or []):
        strengths.append(L("比較多在地人去", "比较多本地人去", "more of a local crowd",
                           "地元客が多く", "현지인이 많이 찾고"))
    if pick.get("online_booking"):
        strengths.append(L("訂位也不麻煩", "订位也方便", "easy to book",
                           "予約も楽", "예약도 편해"))
    sep = "、" if lang.startswith(("zh", "ja")) else ", "
    s = sep.join(strengths[:3])
    opening = (L(f"你想找{wish}，我先想到這間。", f"你想找{wish}的话，我会选这家。",
                 f"For {wish}, I'd pick this one. ", f"{wish}なら、私はここを選びます。",
                 f"{wish}이라면 저는 여기를 고를래요. ") if wish else
               L("這間我先想到。", "我会选这家。", "I'd pick this one. ",
                 "私はここを選びます。", "저는 여기를 고를래요. "))
    try_line = (L(f"點一份{try_item}慢慢享用，應該很對胃。", f"去了可以先试{try_item}。",
                  f"Try the {try_item} first.", f"まずは{try_item}をどうぞ。",
                  f"가면 {try_item}부터 드셔보세요.") if try_item else "")
    if pick.get("score") is None:
        # No score: do not claim a gap to the top or an all-round lead.
        return f"{opening}{try_line}".strip()
    if top["rank"] != pick["rank"]:
        gap = (_display_score(top.get("score")) or 0) - (_display_score(pick.get("score")) or 0)
        return L(f"{opening}分數跟第一名咬得很緊，但它{s}。"
                 f"{try_line}想衝最高分再去 {top['name']}，那間也不會錯。",
                 f"{opening}分數跟第一名咬得很緊，但它{s}。"
                 f"{try_line}真的想拼最高分，再去 {top['name']} 就好。",
                 f"{opening}Only {gap} points behind the top, but {s} — "
                 f"much less hassle. Go {top['name']} only if the top score is the point.",
                 f"{opening}1位とは{gap}点差ですが、{s}のでずっと楽です。"
                 f"最高点にこだわるなら{top['name']}へ。",
                 f"{opening}1위와 {gap}점 차이지만 {s} 훨씬 편해요. "
                 f"최고 점수가 중요하면 {top['name']}로 가세요.")
    return L(f"{opening}各方面都穩，又{s}，閉著眼睛選也不太會踩雷。{try_line}",
             f"{opening}各方面都站在前段，又{s}，是这几家里最不用担心的一家。",
             f"{opening}Strong across the board, and {s}. The worry-free choice here.",
             f"{opening}全体的に上位で、{s}ので一番安心です。",
             f"{opening}전반적으로 상위권이고 {s} 가장 걱정 없는 선택이에요.")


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
                    else "utensils" if pill == "Delicious"
                    else "sparkle" if pill in ("Fresh ingredients", "Lively vibe", "Repeat visitors")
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
    68 -> 90. Ranking itself still uses the internal score.
    A place without a score stays without one (None)."""
    if score is None:
        return None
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
    _avgs = sorted(r.get("avg_price_jpy") or r.get("price_jpy") for r in rests
                   if r.get("avg_price_jpy") or r.get("price_jpy"))
    _median_avg = _avgs[len(_avgs) // 2] if _avgs else None
    def cp(r):
        """CP = quality per average yen, against the shown set's median
        average spend. Unknown average -> no CP pill, never neutral."""
        avg = r.get("avg_price_jpy") or r.get("price_jpy")
        if not avg or not _median_avg:
            return None
        rating = r.get("rating") or 3.5
        return max(0.0, min(1.0, 0.5 + 0.8 * (_median_avg - avg) / _median_avg
                            + 0.5 * (rating - 3.5)))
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
        _avg = r.get("avg_price_jpy") or r.get("price_jpy")
        price_range = (f'<span style="white-space:nowrap;font-size:12px;font-weight:700;color:var(--c-muted)">'
                       f'{_esc(r["budget_range"])}</span>' if r.get("budget_range")
                       else f'<span style="white-space:nowrap;font-size:12px;font-weight:700;color:var(--c-muted)">'
                            f'¥{_avg:,}</span>' if _avg else "")
        rated = ratings(r, provider_names)
        count = rated[0].reviews if rated else r.get("reviews") or r.get("source_reviews")
        # All pills fully inline + flex-centered: class-only pills lose their
        # background/centering when widget CSS overrides them.
        def pill(text, variant="tag", icon=None, colors=None, tone=None):
            # Secondary pills: neutral solid surface, pro/con shown by a
            # small coloured dot (green/amber/red) + coloured icon, text
            # stays neutral so honours keep the visual weight.
            bg, fg, bd = colors or _PILL_VARIANTS.get(variant, _PILL_VARIANTS["tag"])
            dot = ""
            icon_html = _PILL_ICONS.get(icon, "")
            if tone:
                fg = "var(--c-pill-tag-fg)"
                # Each pill type keeps its own icon colour: view blue,
                # food amber, quiet indigo, money green, cautions orange.
                _ic = {"view": "#7fb3d5", "utensils": "#d99a6c", "moon": "#9aa7d4",
                       "coin": "#c9a86a", "no_smoking": "#6fbfae", "leaf": "#7fbf8f",
                       "sparkle": "#d4c26a", "camera": "#d48fb0", "cigarette": "#a89f91",
                       "stairs_down": "#a58fd4", "chair": "#8f9ad4", "cash": "#9fbf8f",
                       "clock": "#9aa5b1", "calendar_x": "#d47f7f", "wifi": "#7fb3d5", "paw": "#d4a373", "door": "#b08968", "car": "#8fa3bf", "baby": "#e8b4b8", "tag_price": "#8fbf6f",
                       "pin": "#7fb3d5", "crown": "#d4c26a"}.get(
                           icon, {"pro": "#22c55e", "con": "#f59e0b", "warn": "#ef4444"}[tone])
                icon_html = f'<span style="display:inline-flex;color:{_ic}">{icon_html}</span>' 
            return (f'<span style="display:inline-flex;align-items:center;gap:4px;justify-content:center;'
                    f'text-align:center;flex:0 1 auto;max-width:100%;white-space:normal;overflow-wrap:anywhere;min-height:20px;'
                    f'padding:0 8px;border-radius:999px;background:{bg};color:{fg};'
                    f'border:.5px solid {bd};font-size:12px;font-weight:700;line-height:1;letter-spacing:.02em;box-shadow:inset 0 1px 0 rgba(255,255,255,.14);'
                    f'box-sizing:border-box">{dot}{icon_html}<span style="display:inline-block;line-height:1;transform:translateY(.5px)">{_esc(text)}</span></span>')
        # Keep it scannable: at most one best marker + one tag (+ warn pill).
        # CP/value lives in this pill row (not the meta line) as a word tier,
        # never a numeric score: price_value (0-1) maps to five bands on a
        # 0-100 scale — 80+ very high, 60-79 high, 40-59 medium,
        # 20-39 low, below 20 very low.
        _mark_icons = {"cheapest": "tag_price", "nearest": "pin", "most_reviews": "chat"}
        marks = "".join(pill(_t(args, k), "tag", _mark_icons.get(k, "crown"), tone="pro")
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
            # Same neutral surface as every secondary pill; tier in text colour.
            _cp_fg = "var(--c-pill-veg-fg)" if not cp_is_caution else "var(--c-pill-caution-fg)"
            cp_colors = (("var(--c-pill-tag-bg)", _cp_fg, "var(--c-pill-tag-bd)") if not cp_is_caution
                         else ("var(--c-pill-caution-bg)", _cp_fg, "var(--c-pill-caution-bd)"))
            cp_pill = pill(f'{_t(args, "cp")}{" " if _lang(args) == "en" else ""}{_t(args, cp_tier)}', icon="coin", colors=cp_colors, tone="con" if cp_is_caution else "pro")
        warn = pill(_no_booking_text(args, r), "warn", "calendar_x", tone="warn") if r.get("online_booking") is False else ""
        cmp_tags = [x for x in _cmp_tags(args, r) if x[0] != _t(args, "no_online_booking")]
        feature = [pill(t, v, ic, tone="pro") for t, w, v, ic in cmp_tags if not w][:1]
        caution = [pill(t, v, ic, tone="con") for t, w, v, ic in cmp_tags if w][:1]
        honours = [_honour_pill(args, h, pill) for h in sorted(r.get("honours") or [], key=_honour_rank)[:2]]
        if not honours:  # summaries written before structured honours
            honours = [pill(re.sub(r"^Tabelog ", "", a), "gold", "medal")
                       for a in (r.get("awards") or [])[:2]]
        # Three rows: honours / positives / drawbacks (+warning last).
        pros = ([marks] if marks else [])
        if cp_pill and not cp_is_caution: pros.append(cp_pill)
        if r.get("smoking") == "non":
            pros.append(pill(_t(args, "smoking_non"), "veg", "no_smoking", tone="pro"))
        pros += feature
        _fac = r.get("facilities") or {}
        _wish = getattr(args, "wish", "") or ""
        def _asked(*words):
            return any(w in _wish for w in words)
        if _fac.get("wifi") is True and _asked("wifi", "Wi-Fi", "網路", "網絡", "上網"):
            pros.append(pill(_t(args, "wifi"), "tag", "wifi", tone="pro"))
        if _fac.get("pets_ok") is True and _asked("寵物", "宠物", "狗", "貓", "猫", "ペット", "pet"):
            pros.append(pill(_t(args, "pets_ok"), "tag", "paw", tone="pro"))
        if _fac.get("kids_ok") is True and _asked("親子", "亲子", "小孩", "孩子", "兒童", "儿童", "寶寶", "宝宝", "kid", "子供"):
            pros.append(pill(_t(args, "kids_ok"), "tag", "baby", tone="pro"))
        if _fac.get("private_room") is True and _asked("包廂", "包厢", "個室", "私密", "private"):
            pros.append(pill(_t(args, "private_room"), "tag", "door", tone="pro"))
        if _fac.get("parking") is True and _asked("停車", "停车", "開車", "开车", "自駕", "自驾", "parking", "駐車"):
            pros.append(pill(_t(args, "parking"), "tag", "car", tone="pro"))
        if r.get("regional_dish"):
            pros.insert(0, pill(food_alternative_label(args, r)))
        cons = []
        if r.get("smoking") in ("allowed", "separated"):
            cons.append(pill(_t(args, f"smoking_{r['smoking']}"), "caution", "cigarette", tone="con"))
        if r.get("basement"):
            cons.append(pill(_t(args, "basement"), "caution", "stairs_down", tone="con"))
        if r.get("seats") is not None and r["seats"] <= 20:
            cons.append(pill(_t(args, "few_seats"), "caution", "chair", tone="con"))
        if cp_pill and cp_is_caution: cons.append(cp_pill)
        cons += caution
        if _fac.get("wifi") is False and _asked("wifi", "Wi-Fi", "網路", "網絡", "上網"):
            cons.append(pill(_t(args, "no_wifi"), "caution", "wifi", tone="con"))
        if warn: cons.append(warn)
        while len(honours) + len(pros) + len(cons) > 9 and len(pros) > 1:
            pros.pop()
        _row = "display:flex;flex-wrap:wrap;gap:5px;align-items:center"
        def _face(colour, mouth):
            return (f'<svg width="15" height="15" style="flex:0 0 auto;color:{colour}" '
                    f'viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" '
                    f'stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/>'
                    f'<path d="M8.5 10h.01M15.5 10h.01{mouth}"/></svg>')
        _rows = [(None, honours),
                 (_face("var(--c-muted)", "M8 14.5c1 1.2 2.4 1.8 4 1.8s3-.6 4-1.8"), pros),
                 (_face("var(--c-muted)", "M8 16.5c1-1.2 2.4-1.8 4-1.8s3 .6 4 1.8"), cons)]
        tags = "".join(
            f'<div style="{_row}{";margin-top:6px" if i else ""}">'
            f'{lbl or ""}{"".join(row)}</div>'
            for i, (lbl, row) in enumerate([(l, r_) for l, r_ in _rows if r_]))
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
        # Selected row: same surface as others (pills stay readable),
        # marked by a 2px accent ring + corner ribbon, not a tinted fill.
        hl = ('border:2px solid var(--c-accent);background:var(--c-surface);position:relative'
              if r["rank"] == pick["rank"] else
              'border:1px solid var(--c-row-line);background:var(--c-surface)')
        def _stat(label, value):
            return (f'<div style="min-width:0;text-align:center"><div style="font-size:12px;color:var(--c-muted);'
                    f'line-height:1.3;white-space:nowrap">{label}</div>'
                    f'<div style="font-size:12px;font-weight:800;color:var(--c-ink);line-height:1.35;'
                    f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{value}</div></div>')
        _price_val = _esc(r["budget_range"]) if r.get("budget_range") else (f'¥{_avg:,}' if _avg else None)
        _cols = '1fr 1fr 1.1fr 1.3fr' if _price_val else '1fr 1fr 1.1fr'
        stats = (f'<div style="display:grid;grid-template-columns:{_cols};gap:4px;'
                 'margin-top:6px;padding:6px 4px;border-radius:8px;background:var(--c-soft);'
                 'font-variant-numeric:tabular-nums">'
                 + _stat(_esc(rated and rated[0].platform or _t(args, "stat_rating")), f'★{rated[0].value:.2f}' if rated else "—")
                 + _stat(_t(args, "stat_reviews"), f'{_reviews_plus(count)}' if count else '—')
                 + _stat(_t(args, "stat_walk"), _t(args, "walk_short", n=walk_min) if walk_min else '—')
                 + (_stat(_t(args, "stat_avg"), _price_val) if _price_val else '') + '</div>')
        rows.append(
            f'<div style="display:flex;gap:8px;width:100%;max-width:100%;box-sizing:border-box;padding:7px 8px {"26px" if r["rank"] == pick["rank"] else "7px"};border-radius:12px;overflow:hidden;{hl}">'
            + (f'<span style="position:absolute;bottom:0;right:0;padding:2px 10px;'
               f'border-radius:10px 0 0 0;background:var(--c-accent);color:var(--c-on-accent);'
               f'font-size:12px;font-weight:800;line-height:1.4">{_t(args, "recommended_pick")}</span>'
               if r["rank"] == pick["rank"] else "")
            + f'{thumb}'
            f'<div style="flex:1 1 auto;min-width:0;width:100%;box-sizing:border-box">'
            f'<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;width:100%">'
            f'<div style="flex:1;min-width:0;font-size:14px;font-weight:800;line-height:1.35;overflow-wrap:anywhere">{_esc(r.get("name"))}</div>'
            f'{_rec_degree(args, r)}</div>'
            f'{stats}{rating_note(args, rated)}'
            + (f'<div style="margin-top:6px">{tags}</div>' if tags else "")
            + f'<div style="margin-top:8px;padding-top:7px;border-top:.5px solid var(--c-row-line);font-size:12px;line-height:1.55;color:var(--c-muted);overflow-wrap:anywhere">{_esc(_cmp_reason(args, r))}</div>'
            f'</div></div>')
    # Title only: no area/date/time/party-size subtitle. Conditions may
    # change after the search; this card only compares the restaurants.
    verdict = (f'<div style="margin-top:12px;padding:10px 12px;border-radius:10px;background:var(--c-soft);'
               f'border-left:3px solid var(--c-accent)">'
               f'<div style="font-size:12px;font-weight:800;letter-spacing:.08em;color:var(--c-accent)">'
               f'{_t(args, "verdict")} · #{pick["rank"]} {_esc(pick.get("name"))}</div>'
               f'<div style="margin-top:3px;font-size:14px;line-height:1.7;color:var(--c-ink)">'
               f'{_esc(_verdict_text(args, rests, pick, getattr(args, "wish", None), getattr(args, "try_item", None)))}</div></div>')
    html = render_template("compare.html",
        card_css=CARD_CSS,
        title=_t(args, 'cmp_title'),
        rows=''.join(rows) + verdict,
    )
    cpath = os.path.join(out_dir, "compare-card.html")
    with open(cpath, "w", encoding="utf-8") as f: f.write(html)
    return cpath, {"rank": pick["rank"], "name": pick.get("name"), "rating": pick.get("rating"),
                   "price_jpy": pick.get("price_jpy"), "online_booking": pick.get("online_booking"),
                   **({"walk_in_only": True} if pick.get("walk_in_only") else {}),
                   "reason": _cmp_reason(args, pick)}
