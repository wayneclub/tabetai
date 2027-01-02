"""Tabetai presentation compare."""

import os
import re

from tabetai.presentation.muse.common import is_price_tier, over_budget_text
from tabetai.domain.signals import WARN_PILLS, pick_for_me
from tabetai.domain.platforms import facts
from tabetai.domain.review_topics import strong_topics
from tabetai.domain.values import small_photo
from tabetai.localization.i18n import food_alternative_label, _lang, _pill_text, _t, _translate_text
from tabetai.presentation.muse.assets import CARD_CSS, platform_logo_html, render_template
from tabetai.presentation.muse.common import (
    CHEVRON,
    COPY_SCRIPT,
    SPARKLES,
    _esc,
    _no_booking_text,
    face_row,
    info_note,
    foreign_price,
    icon,
    market_currency,
    money_label,
    price_label,
    venue_title,
    share_button,
)
from tabetai.presentation.muse.ratings import MAIN, distribution_notes, home, missing_text, ratings


# ---------- compare (unified Obsidian × Champagne Gold flush-hairline card) ----------
def _cmp_reason(args, r):
    """One-line recommendation reason: first sentence of the review summary if
    present, else composed from badges/awards/preference matches; never invented."""
    txt = re.sub(r"\*\*|!!", "", r.get("review_summary") or "").strip()
    if not r.get("localized_summary"):
        txt = _translate_text(txt, _lang(args))
    if txt:
        first = re.split(r"[。；;]", txt)[0].strip()
        if r.get("online_booking") is False:
            for phrase in {_t(args, "no_online_booking"), "不可網路訂位", "不可網絡訂位",
                           "オンライン予約不可", "No online booking", "온라인 예약 불가", "Sin reserva en línea"}:
                first = first.replace(phrase, "")
            first = re.sub(r"[，、,・]\s*$", "", re.sub(r"\s*[，、,・]\s*(?=[，、,・]|$)", "", first)).strip(" ，、,・")
        return first
    bits = [_honour_pill(args, h, lambda text, *_: text) for h in sorted(r.get("honours") or [], key=_honour_rank)]
    bits = bits or list(r.get("awards") or [])
    if "excellent" in (r.get("quality_tags") or []): bits.append(_t(args, "excellent"))
    if "strong" in (r.get("quality_tags") or []): bits.append(_t(args, "strong"))
    bits += [_pill_text(args, m.get("pill") or m.get("label") or m.get("key"))
             for m in (r.get("preferences_matched") or []) if m.get("pill") or m.get("label") or m.get("key")]
    bits += [_pill_text(args, p) for p in (r.get("pills") or [])[:2]]
    sep = "、" if _lang(args) in ("zh-TW", "ja") else ", "
    return sep.join(dict.fromkeys(b for b in bits if b)) or (r.get("reason") or _t(args, "closest"))

# Pill system: one shape (20px+, full radius, 12px/700, 0.5px border), identity
# colour + line icon per kind. Order: honours, pros, cons (+warn always kept).
_PILL_ICONS = {
    "door": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M6 21V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v17M4 21h16"/><path d="M15 12h.01"/></svg>',
    "car": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M5 16 6.5 9.5A2 2 0 0 1 8.5 8h7a2 2 0 0 1 2 1.5L19 16M5 16h14M5 16v3M19 16v3"/><path d="M7.5 13h.01M16.5 13h.01"/></svg>',
    "paw": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="currentColor"><circle cx="6" cy="10" r="2"/><circle cx="10.5" cy="6.5" r="2"/><circle cx="15.5" cy="6.5" r="2"/><circle cx="19" cy="10.5" r="2"/><path d="M12.5 12c3 0 5.5 2.4 5.5 5 0 1.7-1.3 3-3 3-1 0-1.6-.4-2.5-.4S10.9 20 10 20c-1.7 0-3-1.3-3-3 0-2.6 2.5-5 5.5-5Z"/></svg>',
    "baby": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="12" cy="13" r="7"/><path d="M12 6c0-1.5 1-2.5 2.5-2.5M9.5 12.5h.01M14.5 12.5h.01M10 16c.6.7 1.3 1 2 1s1.4-.3 2-1"/></svg>',
    "wifi": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0"/><path d="M12 19.5h.01"/></svg>',
    "michelin": '<svg width="15" height="15" style="flex:0 0 auto" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 1c1.2 2.8 1.2 5.2 0 8-1.2-2.8-1.2-5.2 0-8zm7.8 3.2c-.4 3-1.6 5.1-3.9 6.8.4-3 1.6-5.1 3.9-6.8zM23 12c-2.8 1.2-5.2 1.2-8 0 2.8-1.2 5.2-1.2 8 0zm-3.2 7.8c-3-.4-5.1-1.6-6.8-3.9 3 .4 5.1 1.6 6.8 3.9zM12 23c-1.2-2.8-1.2-5.2 0-8 1.2 2.8 1.2 5.2 0 8zm-7.8-3.2c.4-3 1.6-5.1 3.9-6.8-.4 3-1.6 5.1-3.9 6.8zM1 12c2.8-1.2 5.2-1.2 8 0-2.8 1.2-5.2 1.2-8 0zm3.2-7.8c3 .4 5.1 1.6 6.8 3.9-3-.4-5.1-1.6-6.8-3.9z"/></svg>',
    "trophy": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0zM7 6H4a3 3 0 0 0 3 4M17 6h3a3 3 0 0 1-3 4"/></svg>',
    "medal": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="14" r="5"/><path d="m9 10-2-7h4l1 4 1-4h4l-2 7"/></svg>',
    "crown": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m3 18 2-9 5 4 2-7 2 7 5-4 2 9z"/></svg>',
    "coin": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v10M15 9.5c-.6-1-1.7-1.5-3-1.5-1.7 0-3 .9-3 2.2 0 3 6 1.6 6 4.1 0 1.3-1.3 2.2-3 2.2-1.3 0-2.4-.5-3-1.5"/></svg>',
    "view": '<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 19l6-10.5 4 6 3-4 6 8.5z"/><circle cx="17.5" cy="5.5" r="2"/></svg>',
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
_PILL_ICONS |= {
    name: ('<svg width="13" height="13" style="flex:0 0 auto" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
           f'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{path}</svg>')
    for name, path in {
        "users": '<circle cx="9" cy="8" r="3.2"/><path d="M3 19.5c0-3 2.7-5 6-5s6 2 6 5M16 11a2.6 2.6 0 1 0 0-5.2M17.5 14.8c2.1.6 3.5 2.3 3.5 4.7"/>',
        "heart": '<path d="M20 5.6a4.9 4.9 0 0 0-7 0l-1 1-1-1a4.9 4.9 0 1 0-7 7L12 20.5l8-7.9a4.9 4.9 0 0 0 0-7z"/>',
        "cake": '<path d="M3 20h18M4.5 20v-8.5h15V20M4.5 15.5c2.5 1.7 5-1.7 7.5 0s5-1.7 7.5 0M12 11.5V7.5M12 4v.2"/>',
        "bolt": '<path d="M13 3 5 13.5h6L10 21l8-10.5h-6z"/>',
        "smile": '<circle cx="12" cy="12" r="9"/><path d="M8.5 14c.9 1.3 2.1 2 3.5 2s2.6-.7 3.5-2M9 9.5h.01M15 9.5h.01"/>',
        "frown": '<circle cx="12" cy="12" r="9"/><path d="M8.5 16c.9-1.3 2.1-2 3.5-2s2.6.7 3.5 2M9 9.5h.01M15 9.5h.01"/>',
        "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
        "drop": '<path d="M12 3s6.5 6.7 6.5 11.2a6.5 6.5 0 0 1-13 0C5.5 9.7 12 3 12 3z"/>',
        "bowl": '<path d="M3 11h18a9 9 0 0 1-6 8.5V21H9v-1.5A9 9 0 0 1 3 11zM8 7.5c0-1.5 1.5-1.5 1.5-3M13 7.5c0-1.5 1.5-1.5 1.5-3"/>',
        "glass": '<path d="M8 3h8l-1 8a3 3 0 0 1-6 0zM12 14v7M9 21h6"/>',
        "note": '<circle cx="7" cy="17.5" r="2.8"/><circle cx="17" cy="15.5" r="2.8"/><path d="M9.8 17.5V6l10-2v11.5"/>',
        "repeat": '<path d="M4 11a7 7 0 0 1 12-4.5L19 9M19 4v5h-5M20 13a7 7 0 0 1-12 4.5L5 15M5 20v-5h5"/>',
        "check": '<circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.3 2.3 4.8-5.1"/>',
    }.items()
}
# Every tag that a shop can get has a sign of its own kind.
_TAG_ICONS = {
    "All-you-can-eat": "utensils", "All-you-can-drink": "glass", "All-you-can-eat & drink": "utensils",
    "Bright interior": "sun", "Clean": "drop", "Counter": "chair", "Crowded at peak": "users", "Delicious": "utensils",
    "Fast service": "bolt", "Fresh ingredients": "sparkle", "Friendly service": "smile", "Generous portions": "bowl",
    "Good for celebrations": "cake", "Good for dates": "heart", "Good for groups": "users", "Good value": "tag_price",
    "Great vibe": "note", "Halal": "check", "Kid-friendly": "baby", "Lively vibe": "note", "Local favourite": "pin",
    "Many tourists": "camera", "Non-smoking": "no_smoking", "Pricey": "coin", "Private room": "door",
    "Quality ingredients": "medal", "Quiet": "moon", "Quiet vibe": "moon", "Repeat visitors": "repeat",
    "Service could improve": "frown", "Spacious private rooms": "door", "Vegetarian": "leaf", "View": "view",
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
        return pill(text, "michelin", "michelin")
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
    """Canonical honour order."""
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
    """Why this pick wins, in facts the cards show, and why a place ranked above it was passed over."""
    if not try_item:
        from tabetai.domain.dishes import match_dishes
        matched = match_dishes(pick.get("dish_signals") or pick.get("recommended_dishes"),
                               wish=wish)
        if matched:
            try_item = matched[0]
    lang = _lang(args)
    def L(zh, cn, en, ja, ko, es):
        return {"zh-TW": zh, "zh-CN": cn, "en": en, "ja": ja, "ko": ko, "es": es}.get(lang, en)
    strengths = []
    avgs = {r["rank"]: (r.get("avg_price_jpy") or r.get("price_jpy")) for r in rests}
    known = {k: v for k, v in avgs.items() if v}
    _sorted_avgs = sorted(known.values())
    _median = _sorted_avgs[len(_sorted_avgs) // 2] if _sorted_avgs else None
    if (known and avgs.get(pick["rank"]) == min(known.values()) and len(known) >= 2
            and _median and avgs[pick["rank"]] <= 0.9 * _median):
        strengths.append(L("比較不傷荷包", "花费最省", "the easiest on the wallet",
                           "お財布に優しい", "지갑 부담이 가장 적음",
                           "el más amable con el bolsillo"))
    walks = {r["rank"]: r["distance_m"] for r in rests if r.get("distance_m")}
    if walks and walks.get(pick["rank"]) == min(walks.values()):
        strengths.append(L("離車站近", "离车站近", "close to the station",
                           "駅から近い", "역에서 가까움",
                           "cerca de la estación"))
    honours = sorted(pick.get("honours") or [], key=_honour_rank)
    if honours:
        h = honours[0]
        name = ("Michelin" if h.get("kind") == "michelin" else
                _t(args, f"champion_{h.get('name') or 'competition'}") if h.get("kind") == "champion" else
                _t(args, "hyakumeiten", year=h.get("year") or "") if h.get("kind") == "hyakumeiten" else
                h.get("label") or "")
        if name:
            strengths.append(L(f"有{name}坐鎮", f"有{name}坐镇", f"with {name} behind it",
                               f"{name}の実績あり", f"{name} 수상 경력",
                               f"con {name} de respaldo"))
    if (pick.get("view") or {}).get("has_view"):
        strengths.append(L("景觀好", "景观好", "a lovely view",
                           "眺めが良い", "좋은 전망",
                           "buena vista"))
    if "Local favourite" in (pick.get("pills") or []):
        strengths.append(L("比較多在地人去", "比较多本地人去", "more of a local crowd",
                           "地元客が多い", "현지인이 많이 찾음",
                           "más clientela local"))
    if pick.get("online_booking"):
        strengths.append(L("訂位不麻煩", "订位方便", "easy to book",
                           "予約が楽", "간편한 예약",
                           "fácil de reservar"))
    sep = "、" if lang.startswith(("zh", "ja")) else ", "
    s = sep.join(strengths[:3])
    opening = (L(f"你想找{wish}，我先想到這間。", f"你想找{wish}的话，我会选这家。",
                 f"For {wish}, I'd pick this one. ", f"{wish}なら、私はここを選びます。",
                 f"{wish}이라면 저는 여기를 고를래요. ",
                 f"Para {wish}, yo elegiría este lugar. ") if wish else
               L("這間我先想到。", "我会选这家。", "I'd pick this one. ",
                 "私はここを選びます。", "저는 여기를 고를래요. ",
                 "Yo elegiría este lugar. "))
    try_line = (L(f"點一份{try_item}慢慢享用，應該很對胃。", f"去了可以先试{try_item}。",
                  f"Try the {try_item} first.", f"まずは{try_item}をどうぞ。",
                  f"가면 {try_item}부터 드셔보세요.",
                  f"Empieza probando {try_item}.") if try_item else "")
    why = L(f"{s}。", f"{s}。", f"Why: {s}.", f"理由：{s}。", f"이유: {s}.", f"Motivo: {s}.") if s else ""
    first = rests[0]
    passed, name = "", first.get("name")
    if first["rank"] != pick["rank"] and _shut_then(first):
        passed = L(f"{name}排名更前面，但這個時間沒有營業。", f"{name}排名更靠前，但这个时间没有营业。",
                   f"{name} ranks higher but is not open at this time.",
                   f"{name}のほうが上位ですが、この時間は営業時間外です。",
                   f"{name} 순위가 더 높지만 이 시간에는 영업하지 않아요.",
                   f"{name} está mejor valorado, pero no abre a esta hora.")
    elif first["rank"] != pick["rank"] and first.get("online_booking") is False:
        passed = L(f"{name}排名更前面，但不能網路訂位。", f"{name}排名更靠前，但不能网上订位。",
                   f"{name} ranks higher but takes no online booking.",
                   f"{name}のほうが上位ですが、ネット予約ができません。",
                   f"{name} 순위가 더 높지만 온라인 예약이 안 돼요.",
                   f"{name} está mejor valorado, pero no acepta reservas en línea.")
    gap = "" if lang.startswith(("zh", "ja")) else " "
    return gap.join(part.strip() for part in (opening, why, passed, try_line) if part)


def _tag_icon(pill):
    """The icon of a tag, by its key or its words, or None."""
    if pill in _TAG_ICONS:
        return _TAG_ICONS[pill]
    low = str(pill).lower()
    return ("moon" if low in ("quiet vibe", "quiet") or "寧靜" in pill
            else "camera" if "觀光客" in pill or "tourist" in low
            else "cash" if "現金" in pill or "cash" in low
            else "clock" if "限時" in pill or "時間" in pill else None)


def _shut_then(r):
    return (r.get("open_then") or {}).get("status") == "closed"


def _cmp_tags(args, r):
    """(localized text, is_caution, variant, icon) pairs."""
    tags = [(_t(args, "closed_at_time"), True, "caution", "moon")] if _shut_then(r) else []
    if (r.get("view") or {}).get("has_view"): tags.append((_t(args, "view"), False, "view", "view"))
    if (r.get("vegetarian") or {}).get("has_vegetarian"): tags.append((_t(args, "vegetarian"), False, "veg", "leaf"))
    _ay = r.get("ayce") or {}
    if _ay.get("food") and _ay.get("drink"): tags.append((_t(args, "ayce_both"), False, "tag", "utensils"))
    elif _ay.get("food") or r.get("all_you_can_eat"): tags.append((_t(args, "ayce_food"), False, "tag", "utensils"))
    elif _ay.get("drink"): tags.append((_t(args, "ayce_drink"), False, "tag", "glass"))
    for pill in (r.get("pills") or []):
        t = _pill_text(args, pill)
        if t not in [x[0] for x in tags]:
            tags.append((t, pill in WARN_PILLS, "caution" if pill in WARN_PILLS else "tag", _tag_icon(pill)))
    return [x for x in tags if not x[1]] + [x for x in tags if x[1]]


def _compare_marks(rests):
    _avgs = sorted(r.get("avg_price_jpy") or r.get("price_jpy") for r in rests
                   if r.get("avg_price_jpy") or r.get("price_jpy"))
    _median_avg = _avgs[len(_avgs) // 2] if _avgs else None
    def cp(r):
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
            first = [r for v, r in vals if v == top]
            if len(first) == 1:  # places that share the lowest price are not "the cheapest"
                best.setdefault(first[0]["rank"], []).append(key)
    if sum(1 for r in rests if r.get("avg_price_jpy") or r.get("price_jpy")) >= 3:
        mark("cheapest", lambda r: r.get("avg_price_jpy") or r.get("price_jpy"), reverse=False)
    mark("nearest", lambda r: r.get("from_place_m"), reverse=False)
    mark("best_cp", cp)
    return best, cp


def _compare_pill(text, variant="tag", icon=None):
    bg, fg, bd = _PILL_VARIANTS.get(variant, _PILL_VARIANTS["tag"])
    return (f'<span style="display:inline-flex;align-items:center;gap:4px;justify-content:center;'
            f'text-align:center;flex:0 1 auto;max-width:100%;white-space:normal;overflow-wrap:anywhere;min-height:22px;'
            f'padding:2px 8px;border-radius:999px;background:{bg};color:{fg};'
            f'border:.5px solid {bd};font-size:12px;font-weight:700;line-height:1.2;'
            f'box-sizing:border-box">{_PILL_ICONS.get(icon, "")}<span>{_esc(text)}</span></span>')


def review_topic_rows(args, evidence):
    """One shared renderer for the card and comparison, with independent +/- caps."""
    rows = {"positive": [], "negative": []}
    for item in strong_topics(evidence):
        label = _t(args, "review_topic_" + item["topic"] + "_" + item["polarity"])
        source = facts(item["source"]).rating or facts(item["source"]).badge or item["source"]
        text = _t(args, "review_topic_count", label=label, source=source,
                  k=item["count"], n=item["sample_size"])
        good = item["polarity"] == "positive"
        rows[item["polarity"]].append(_compare_pill(text, "tag" if good else "caution", "smile" if good else "frown"))
    return face_row("smile", "".join(rows["positive"])) + face_row("frown", "".join(rows["negative"]))


def _comparison_features(best, r, cp, pill, args):
    _mark_icons = {"cheapest": "tag_price", "nearest": "pin", "most_reviews": "chat"}
    marks = "".join(pill(_t(args, k), "tag", _mark_icons.get(k, "crown"))
                    for k in [k for k in best.get(r["rank"], []) if k != "best_cp"][:1])
    cp_val = cp(r)
    cp_pill, cp_is_caution = "", False
    if cp_val is not None:
        cp_score = max(0, min(100, float(cp_val) * 100))
        cp_tier = ("cp_very_high" if cp_score >= 80 else
                   "cp_high" if cp_score >= 60 else
                   "cp_medium" if cp_score >= 40 else
                   "cp_low" if cp_score >= 20 else "cp_very_low")
        cp_is_caution = cp_score < 40
        cp_pill = pill(f'{_t(args, "cp")}{" " if _lang(args) in ("en", "ko", "es") else ""}{_t(args, cp_tier)}', "caution" if cp_is_caution else "best" if cp_score >= 60 else "tag", "coin")
    warn = pill(_no_booking_text(args, r), "warn", "calendar_x") if r.get("online_booking") is False else ""
    cmp_tags = [x for x in _cmp_tags(args, r) if x[0] != _t(args, "no_online_booking")]
    feature = [pill(t, v, ic) for t, w, v, ic in cmp_tags if not w][:1]
    caution = [pill(t, v, ic) for t, w, v, ic in cmp_tags if w][:1]
    honours = [_honour_pill(args, h, pill) for h in sorted(r.get("honours") or [], key=_honour_rank)[:2]]
    if not honours:
        honours = [pill(re.sub(r"^Tabelog ", "", a), "gold", "medal")
                   for a in (r.get("awards") or [])[:2]]
    return marks, cp_pill, cp_is_caution, warn, feature, caution, honours


def _comparison_tags(r, args, best, cp, pill):
    marks, cp_pill, cp_is_caution, warn, feature, caution, honours = _comparison_features(best, r, cp, pill, args)
    pros = ([marks] if marks else [])
    if cp_pill and not cp_is_caution: honours.append(cp_pill)
    if r.get("smoking") == "non":
        pros.append(pill(_t(args, "smoking_non"), "veg", "no_smoking"))
    pros += feature
    _fac = r.get("facilities") or {}
    _wish = getattr(args, "wish", "") or ""
    def _asked(*words):
        return any(w in _wish for w in words)
    if _fac.get("wifi") is True and _asked("wifi", "Wi-Fi", "網路", "網絡", "上網"):
        pros.append(pill(_t(args, "wifi"), "tag", "wifi"))
    if _fac.get("pets_ok") is True and _asked("寵物", "宠物", "狗", "貓", "猫", "ペット", "pet"):
        pros.append(pill(_t(args, "pets_ok"), "tag", "paw"))
    if _fac.get("kids_ok") is True and _asked("親子", "亲子", "小孩", "孩子", "兒童", "儿童", "寶寶", "宝宝", "kid", "子供"):
        pros.append(pill(_t(args, "kids_ok"), "tag", "baby"))
    if _fac.get("private_room") is True and _asked("包廂", "包厢", "個室", "私密", "private"):
        pros.append(pill(_t(args, "private_room"), "tag", "door"))
    if _fac.get("parking") is True and _asked("停車", "停车", "開車", "开车", "自駕", "自驾", "parking", "駐車"):
        pros.append(pill(_t(args, "parking"), "tag", "car"))
    if r.get("regional_dish"):
        pros.insert(0, pill(food_alternative_label(args, r)))
    cons = []
    if r.get("smoking") in ("allowed", "separated"):
        cons.append(pill(_t(args, f"smoking_{r['smoking']}"), "caution", "cigarette"))
    if r.get("basement"):
        cons.append(pill(_t(args, "basement"), "caution", "stairs_down"))
    if r.get("seats") is not None and r["seats"] <= 20:
        cons.append(pill(_t(args, "few_seats", n=r["seats"]), "caution", "chair"))
    if cp_pill and cp_is_caution: cons.append(cp_pill)
    cons += caution
    if _fac.get("wifi") is False and _asked("wifi", "Wi-Fi", "網路", "網絡", "上網"):
        cons.append(pill(_t(args, "no_wifi"), "caution", "wifi"))
    if warn: cons.append(warn)
    while len(honours) + len(pros) + len(cons) > 9 and len(pros) > 1:
        pros.pop()
    over = _over_budget(args, r)
    if over:
        cons.insert(0, _compare_pill(over_budget_text(args, over, r.get("budget_evidence", {}).get("currency")), "warn", "tag_price"))
    return "".join(face_row(face, "".join(row)) for face, row in (("", honours), ("smile", pros), ("frown", cons))
                   ) + review_topic_rows(args, r.get("review_topics")) + "".join(info_note(note) for note in distribution_notes(args, r.get("rating_distributions") or []))


def _over_budget(args, r):
    """By how much the usual spend passes the guest's budget, or 0."""
    budget, usual = getattr(args, "budget", None), r.get("avg_price_jpy") or r.get("price_jpy")
    if budget and r.get("plan") and r.get("plan_source") == "online_course" and 0 < (r.get("price_jpy") or 0) <= budget:
        return 0  # the course on its card fits, and the card says so
    if budget and r.get("budget_evidence"):
        usual = r["budget_evidence"].get("low")
        if r.get("plan_source") == "online_course":
            usual = max(usual or 0, r.get("price_jpy") or 0)
    return max(0, usual - budget) if budget and usual else 0


def _thumbnail(r):
    # The painted div is empty, so the media pass can embed or remove it and the rank stays.
    photo = (f'<div role="img" style="position:absolute;inset:0;background-image:url(\'{_esc(small_photo(r["hero_photo_url"]))}\');'
             'background-size:cover;background-position:center"></div>') if r.get("hero_photo_url") else ""
    return (f'<div style="position:relative;flex:0 0 78px;width:78px;min-height:108px;align-self:stretch;overflow:hidden;'
            f'background:var(--c-soft)">{photo}<span class="cmp-rank">#{r["rank"]}</span></div>')


def _comparison_stats(r, args, rated):
    """Rating, walk and price. Scales differ, so any rating but the main one says whose it is."""
    walk = max(1, round(r["distance_m"] / 80)) if r.get("distance_m") else None
    usual = r.get("avg_price_jpy") or r.get("price_jpy")
    code = market_currency(args)
    price = price_label(r.get("budget_range"), code) or price_label(r.get("price_text"), code) or foreign_price(r.get("price_text"), code) or (f"¥{usual:,}" if usual else None)
    if not price and r.get("menu_price_range"):
        price = _t(args, "menu_prices", n=money_label(r["menu_price_range"], code) or r["menu_price_range"])
    if is_price_tier(price):
        price = _t(args, "price_tier", n=price)
    star = f'<span style="color:var(--c-accent)">{icon("star", filled=True)}</span>'
    parts = []
    if rated:
        star = platform_logo_html(rated[0].provider, rated[0].platform, size=16) + star
        source = "" if rated[0].platform == MAIN else f"{_esc(rated[0].platform)} "
        parts.append(f'<span class="cmp-st">{star}{source}{rated[0].text}</span>')
    if walk:
        parts.append(f'<span class="cmp-st{" warn" if walk > 20 else ""}">{icon("walk")}{_t(args, "walk_short", n=walk)}</span>')
    if price:
        parts.append(f'<span class="cmp-st{" warn" if _over_budget(args, r) else ""}">{icon("yen") + _esc(price[1:]) if price.startswith("¥") else _esc(price)}</span>')
    return (f'<div style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 0;margin-top:5px;font-size:12.5px;'
            f'font-weight:700;font-variant-numeric:tabular-nums">{"".join(parts)}</div>') if parts else ""


def _compare_row(r, args, provider_names, best, cp, pick):
    from tabetai.localization.card_text import card_scope
    with card_scope(r,r):
        return _compare_row_scoped(r,args,provider_names,best,cp,pick)


def _compare_row_scoped(r, args, provider_names, best, cp, pick):
    rated = ratings(r, provider_names)
    is_pick = r["rank"] == pick["rank"]
    tags = _comparison_tags(r, args, best, cp, _compare_pill)
    score = r.get("score")
    mark = ""
    if isinstance(score, (int, float)):
        words = _esc(_t(args, "rec_score", n=round(score)))
        tier = " top" if score >= 90 else " good" if score >= 80 else ""
        mark = f'<span class="cmp-score{tier}" role="img" title="{words}" aria-label="{words}">{SPARKLES}{round(score)}</span>'
    line = "display:flex;align-items:flex-start;justify-content:space-between;gap:8px"
    main, other = venue_title(args, r.get("name"), r.get("venue_alias"))
    name = (f'<span class="cmp-name" style="min-width:0">{_esc(main)}'
            + (f'<span data-source-label style="display:block;font-size:12px;font-weight:500;color:var(--c-muted)">{_esc(other)}</span>' if other else "")
            + "</span>")
    if r.get("url"):
        top = (f'<a class="cmp-top" href="{_esc(r["url"])}" target="_blank" rel="noopener" style="{line};color:inherit;text-decoration:none">{name}'
               f'<span style="display:inline-flex;align-items:center;gap:4px;flex:0 0 auto">{mark}'
               f'{CHEVRON.replace("chev", "cmp-go", 1)}</span></a>')
    else:
        top = f'<div class="cmp-top" style="{line}">{name}{mark}</div>'
    missing = "" if rated else (f'<div style="margin-top:4px;font-size:12px;line-height:1.45;color:var(--c-muted)">'
                                f'{_esc(missing_text(args, r.get("no_rating_yet"), home(r, provider_names)))}</div>')
    return (
        f'<div class="cmp-row{" pick" if is_pick else ""}" style="display:flex;width:100%;box-sizing:border-box">'
        f'{_thumbnail(r)}<div style="flex:1 1 auto;min-width:0;padding:14px 16px 14px 12px">{top}{_comparison_stats(r, args, rated)}{missing}'
        + (f'<div class="cmp-tags">{tags}</div>' if tags else "")
        + f'<div class="cmp-reason">{_esc(_cmp_reason(args, r))}</div></div></div>'
    )


def _compare_verdict(args, pick, text):
    """The verdict under the title. The pick and the dish to try stand out."""
    marks = {name: mark for name, mark in ((getattr(args, "try_item", None), '<span class="hl">{}</span>'), (pick.get("name"), "<b>{}</b>")) if name}
    # Cut before escaping: a short name could match inside an escaped character.
    parts, seen = re.split("(" + "|".join(map(re.escape, sorted(marks, key=len, reverse=True))) + ")", text) if marks else [text], set()
    shown = ""
    for part in parts:
        mark = marks.get(part) if part not in seen else None
        seen.add(part)
        shown += mark.format(_esc(part)) if mark else _esc(part)
    lead = "" if pick.get("name") and pick["name"] in text else f'<b>#{pick["rank"]} {_esc(pick.get("name"))}</b> · '
    return f'<div class="cmp-verdict">{lead}{shown}</div>'


def _write_compare(summary, out_dir, args, *, provider_names=None):
    """Build compare-card.html from a recommend summary; returns (path, pick dict)."""
    rests = summary.get("restaurants") or []
    if not rests: raise ValueError("no restaurants in summary")
    os.makedirs(out_dir, exist_ok=True)
    best, cp = _compare_marks(rests)
    pick = pick_for_me(rests)
    area = (summary.get("query") or {}).get("area")
    title = _t(args, "cmp_title_area", area=area) if area else _t(args, "cmp_title")
    verdict = _verdict_text(args, rests, pick, getattr(args, "wish", None), getattr(args, "try_item", None))
    shared = " / ".join(f'#{r["rank"]} {r.get("name")}' for r in rests)
    html = render_template("compare.html",
        card_css=CARD_CSS,
        title=_esc(title),
        share=share_button(args, title, f'{title}: {shared}\n#{pick["rank"]} {pick.get("name")} · {verdict}'),
        verdict=_compare_verdict(args, pick, verdict),
        rows="".join(_compare_row(r, args, provider_names, best, cp, pick) for r in rests),
        copy_script=COPY_SCRIPT,
    )
    cpath = os.path.join(out_dir, "compare-card.html")
    with open(cpath, "w", encoding="utf-8") as f: f.write(html)
    return cpath, {"rank": pick["rank"], "name": pick.get("name"), "rating": pick.get("rating"),
                   "price_jpy": pick.get("price_jpy"), "online_booking": pick.get("online_booking"),
                   **({"walk_in_only": True} if pick.get("walk_in_only") else {}),
                   "reason": _cmp_reason(args, pick)}
