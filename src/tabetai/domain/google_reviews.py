"""Validate and aggregate signed-in Google Maps review envelopes. Pure domain code.

Matches the Tabelog browser-envelope pattern: the browser keeps the session and sends
one untrusted JSON envelope on stdin. This module validates hosts/sizes/schema, drops
unknown keys (including anything cookie/token-shaped) and reviewer PII, deduplicates
in memory without persisting hashes or raw review text, and computes derived aggregates.
"""
import hashlib
import json
import re
from datetime import date, datetime
from urllib.parse import urlparse

from tabetai.domain.dishes import count_disambiguated_ordinary, extract_dishes, fruit_signals
from tabetai.domain.reviews import SPECIFIC, _pairs, _plain, specific

ALLOWED_HOSTS = ("www.google.com", "google.com", "maps.google.com")
DEFAULT_TARGET = 20
MAX_REVIEWS = 30
MAX_SCROLL_ROUNDS = 4
MAX_ENVELOPE_BYTES = 2 * 1024 * 1024
MAX_TEXT_CHARS = 10_000
MIN_DEEP_READ_COUNT = 6  # <= 5 is treated as signed-out signal, never claimed as deep read

STOP_REASONS = (
    "target_reached",
    "max_reached",
    "reached_end",
    "login_required",
    "login_declined",
    "blocked",
    "layout_changed",
    "partial",
    "ok",
)
FAILURE_STATUSES = ("login_required", "login_declined", "blocked", "layout_changed")
RECENCY_BUCKETS = ("1m", "3m", "1y", "older", "unknown")
SUBRATING_KEYS = ("food", "service", "atmosphere")
_PLACE_KEYS = ("name", "cid", "feature_id", "rating", "review_count")
_EDITED_RE = re.compile(r"(上次編輯|最后编辑|最後編輯|edited|編集済み|수정됨)\s*[:：]?\s*", re.I)


class ReviewEnvelopeError(ValueError):
    """Validation failure with a stable code. Never echoes envelope content."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _clean_text(value, cap=MAX_TEXT_CHARS):
    if not isinstance(value, str):
        return ""
    return value.strip()[:cap]


def _check_url(value):
    if value is None or value == "":
        return
    if not isinstance(value, str):
        raise ReviewEnvelopeError("envelope_invalid_url")
    parsed = urlparse(value.strip())
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise ReviewEnvelopeError("envelope_host_rejected")


def relative_time_bucket(text, *, edited=False):
    """Map a relative time label (zh/ja/en/ko) into a coarse recency bucket.

    Returns one of ``1m``, ``3m``, ``1y``, ``older``, or ``unknown``.
    Never invents an exact date.
    """
    if not isinstance(text, str) or not text.strip():
        return "unknown"
    cleaned = _EDITED_RE.sub("", text.strip()).lower()
    if re.search(r"(\bjust now\b|\btoday\b|\byesterday\b|剛剛|刚刚|今天|昨天|たった今|今日|昨日|방금|오늘|어제)", cleaned):
        return "1m"
    match = re.search(
        r"(\d+|a|an|one|一|ひと|한)\s*(?:個|个|か|ヶ|ケ)?\s*"
        r"(second|sec|minute|min|hour|hr|day|week|wk|month|mo|year|yr"
        r"|秒|分|分鐘|分钟|時間|小時|小时|日|天|週|周|週間|月|個月|个月|か月|ヶ月|年"
        r"|초|분|시간|일|주|개월|달|년)s?",
        cleaned,
    )
    if not match:
        return "unknown"
    raw_num, unit = match.group(1), match.group(2)
    num = 1 if raw_num in ("a", "an", "one", "一", "ひと", "한") else int(raw_num)
    if unit in ("second", "sec", "minute", "min", "hour", "hr", "day", "week", "wk",
                "秒", "分", "分鐘", "分钟", "時間", "小時", "小时", "日", "天", "週", "周", "週間",
                "초", "분", "시간", "일", "주"):
        return "1m"
    if unit in ("month", "mo", "月", "個月", "个月", "か月", "ヶ月", "개월", "달"):
        if num <= 1:
            return "1m"
        if num <= 3:
            return "3m"
        if num <= 12:
            return "1y"
        return "older"
    if unit in ("year", "yr", "年", "년"):
        return "1y" if num <= 1 else "older"
    return "unknown"


def _is_edited(text, flag):
    if isinstance(flag, bool) and flag:
        return True
    return isinstance(text, str) and bool(_EDITED_RE.search(text))


def _clean_subratings(raw):
    if not isinstance(raw, dict):
        return {}
    out = {}
    for key in SUBRATING_KEYS:
        val = raw.get(key)
        if isinstance(val, int) and 1 <= val <= 5:
            out[key] = val
    return out


def _clean_place(raw):
    if not isinstance(raw, dict):
        return {}
    place = {}
    for key in _PLACE_KEYS:
        val = raw.get(key)
        if key in ("name", "cid", "feature_id") and isinstance(val, str) and val.strip():
            place[key] = val.strip()[:200]
        elif key == "rating" and isinstance(val, (int, float)) and 1 <= val <= 5:
            place[key] = float(val)
        elif key == "review_count" and isinstance(val, int) and val >= 0:
            place[key] = val
    return place


def parse_review_envelope(raw, *, target=DEFAULT_TARGET):
    """Validate one Google Maps review envelope and return sanitized aggregates only.

    The returned dict never includes raw review texts, reviewer PII, dedup hashes,
    cookies, or tokens.
    """
    if raw is None:
        raise ReviewEnvelopeError("envelope_empty")
    if isinstance(raw, (bytes, bytearray)):
        if len(raw) > MAX_ENVELOPE_BYTES:
            raise ReviewEnvelopeError("envelope_too_large")
        raw = raw.decode("utf-8", "ignore")
    if not isinstance(raw, str) or not raw.strip():
        raise ReviewEnvelopeError("envelope_empty")
    if len(raw.encode("utf-8", "ignore")) > MAX_ENVELOPE_BYTES:
        raise ReviewEnvelopeError("envelope_too_large")
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        raise ReviewEnvelopeError("envelope_invalid_json") from None
    if not isinstance(data, dict):
        raise ReviewEnvelopeError("envelope_invalid_shape")
    if data.get("source") != "google_maps":
        raise ReviewEnvelopeError("envelope_invalid_source")
    if data.get("purpose") != "reviews_deep_read":
        raise ReviewEnvelopeError("envelope_invalid_purpose")
    _check_url(data.get("page_url"))
    _check_url(data.get("final_url"))

    place = _clean_place(data.get("place"))
    login_state = data.get("login_state")
    if login_state not in ("signed_in", "signed_out"):
        login_state = "unknown"
    scroll_rounds = data.get("scroll_rounds")
    if not isinstance(scroll_rounds, int) or scroll_rounds < 0:
        scroll_rounds = 0
    scroll_rounds = min(scroll_rounds, MAX_SCROLL_ROUNDS)

    raw_comp = data.get("completeness") if isinstance(data.get("completeness"), dict) else {}
    target_n = raw_comp.get("target")
    if not isinstance(target_n, int) or target_n <= 0:
        target_n = target
    target_n = min(target_n, MAX_REVIEWS)
    reached_end = bool(raw_comp.get("reached_end", False))
    stop_reason = data.get("stop_reason") or raw_comp.get("stop_reason")
    if stop_reason not in STOP_REASONS:
        stop_reason = None

    raw_reviews = data.get("reviews")
    if raw_reviews is None:
        raw_reviews = []
    if not isinstance(raw_reviews, list):
        raise ReviewEnvelopeError("envelope_invalid_reviews")

    seen_hashes = set()
    seen_pairs = []
    duplicates_removed = 0
    expanded_count = 0
    original_count = 0
    truncated_unexpanded_count = 0
    translated_without_original_count = 0
    low_signal_count = 0
    usable_text_count = 0
    rating_dist = {str(star): 0 for star in (5, 4, 3, 2, 1)}
    recency_counts = {bucket: 0 for bucket in RECENCY_BUCKETS}
    recent_ratings = []
    sub_sums = {key: 0 for key in SUBRATING_KEYS}
    sub_counts = {key: 0 for key in SUBRATING_KEYS}
    dish_texts, dish_ratings = [], []
    collected = 0

    for item in raw_reviews:
        if collected >= MAX_REVIEWS:
            break
        if not isinstance(item, dict):
            continue
        rating = item.get("rating")
        if not (isinstance(rating, int) and 1 <= rating <= 5):
            continue
        rel_text = _clean_text(item.get("relative_time_text"), 120)
        edited = _is_edited(rel_text, item.get("edited"))
        text = _clean_text(item.get("text"))
        original_text = _clean_text(item.get("original_text"))
        translated = bool(item.get("translated", False))
        truncated = bool(item.get("text_truncated", False))
        expanded = bool(item.get("expanded", False))

        # In-memory exact + near-duplicate filtering (same rule as domain/reviews.py); hashes are never stored.
        digest = hashlib.sha256(f"{rating}\n{rel_text}\n{text}".encode("utf-8", "ignore")).hexdigest()
        pairs = _pairs(_plain(original_text or text))
        is_near_dup = any(
            pairs and other and len(pairs & other) >= 0.8 * max(len(pairs), len(other))
            for other in seen_pairs
        )
        if digest in seen_hashes or is_near_dup:
            duplicates_removed += 1
            continue
        seen_hashes.add(digest)
        if pairs:
            seen_pairs.append(pairs)

        collected += 1
        rating_dist[str(rating)] += 1
        bucket = relative_time_bucket(rel_text, edited=edited)
        recency_counts[bucket] += 1
        if bucket in ("1m", "3m"):
            recent_ratings.append(rating)
        if expanded:
            expanded_count += 1
        if original_text:
            original_count += 1
        degraded_truncated = truncated and not expanded
        if degraded_truncated:
            truncated_unexpanded_count += 1
        degraded_translated = translated and not original_text
        if degraded_translated:
            translated_without_original_count += 1

        subratings = _clean_subratings(item.get("subratings"))
        for key, val in subratings.items():
            sub_sums[key] += val
            sub_counts[key] += 1

        # Prefer original text for dish/drink mention extraction; skip degraded or low-signal/stock texts.
        candidate_text = original_text if original_text else ("" if translated else text)
        if not candidate_text or specific(candidate_text) < SPECIFIC:
            low_signal_count += 1
        elif not degraded_truncated:
            usable_text_count += 1
            dish_texts.append(candidate_text)
            dish_ratings.append(rating)

    if stop_reason in FAILURE_STATUSES:
        status = stop_reason
    elif login_state == "signed_out" and collected <= MIN_DEEP_READ_COUNT - 1:
        status = "login_required"
        stop_reason = stop_reason or "login_required"
    elif collected < MIN_DEEP_READ_COUNT:
        status = "partial"
        stop_reason = stop_reason or "partial"
    elif collected < target_n and not reached_end:
        status = "partial"
        stop_reason = stop_reason or "partial"
    else:
        status = "ok"
        if not stop_reason:
            stop_reason = (
                "max_reached" if collected >= MAX_REVIEWS
                else "reached_end" if reached_end
                else "target_reached"
            )

    subratings_avg = {
        key: {"avg": round(sub_sums[key] / sub_counts[key], 2), "count": sub_counts[key]}
        for key in SUBRATING_KEYS
        if sub_counts[key] > 0
    }
    dish_mentions = (extract_dishes(dish_texts, dish_ratings) + fruit_signals(dish_texts, dish_ratings))[:10] if dish_texts else []
    recent_avg = round(sum(recent_ratings) / len(recent_ratings), 2) if recent_ratings else None

    return {
        "source": "google_maps",
        "purpose": "reviews_deep_read",
        "status": status,
        "deep_read_complete": status == "ok" and collected >= MIN_DEEP_READ_COUNT,
        "login_state": login_state,
        "place": place,
        "completeness": {
            "target": target_n,
            "collected": collected,
            "duplicates_removed": duplicates_removed,
            "expanded_count": expanded_count,
            "original_count": original_count,
            "truncated_unexpanded_count": truncated_unexpanded_count,
            "translated_without_original_count": translated_without_original_count,
            "low_signal_count": low_signal_count,
            "usable_text_count": usable_text_count,
            "reached_end": reached_end,
            "scroll_rounds": scroll_rounds,
            "stop_reason": stop_reason,
        },
        "aggregates": {
            "rating_distribution": rating_dist,
            "recency_buckets": recency_counts,
            **({"recent_rating_avg": recent_avg} if recent_avg is not None else {}),
            **({"subratings_avg": subratings_avg} if subratings_avg else {}),
            **({"dish_mentions": dish_mentions} if dish_mentions else {}),
        },
        "raw_envelope_stored": False,
    }


_HONOR_PATTERNS = (
    ("michelin", re.compile(r"michelin|ミシュラン|米其林|미쉐린", re.I)),
    ("bib_gourmand", re.compile(r"bib gourmand|ビブグルマン|必比登|빕구르망", re.I)),
    ("50_best", re.compile(r"(world'?s|asia'?s) 50 best|50ベスト|50最佳", re.I)),
    ("tabelog_award", re.compile(r"tabelog award|食べログアワード|百名店", re.I)),
)


def honor_mentions(texts):
    """Counts of honor mentions across review texts; signal, not proof."""
    out = {}
    for name, pattern in _HONOR_PATTERNS:
        count = sum(1 for text in texts if pattern.search(text or ""))
        if count:
            out[name] = count
    return out


def _script_bucket(text):
    """Coarse language/script guess from review text only (no PII or storage)."""
    if not text:
        return "none"
    if re.search(r"[\u3040-\u30ff]", text):
        return "ja"
    if re.search(r"[\uac00-\ud7af]", text):
        return "ko"
    if re.search(r"[\u4e00-\u9fff]", text):
        return "zh"
    if re.search(r"[A-Za-z]", text):
        return "latin"
    return "other"


def _weighted_block(rows, histogram):
    """Post-stratify the biased union sample to the true rating histogram.

    Extreme sorts oversample 1-star and 5-star reviews, so raw mention
    shares overstate both praise and complaints. Each usable review is
    weighted by (histogram share of its rating) / (sample share), which
    makes weighted shares estimate the full review population. Effective
    sample size reports how much information survives the weighting.
    """
    if not rows or not isinstance(histogram, dict):
        return {}
    total_hist = sum(v for v in histogram.values() if isinstance(v, (int, float)) and v > 0)
    if not total_hist:
        return {}
    sample_counts = {}
    for rating, _, _ in rows:
        sample_counts[rating] = sample_counts.get(rating, 0) + 1
    weights = []
    for rating, _, _ in rows:
        hist_share = (histogram.get(str(rating)) or histogram.get(rating) or 0) / total_hist
        sample_share = sample_counts[rating] / len(rows)
        weights.append(hist_share / sample_share if sample_share else 0.0)
    weight_total = sum(weights)
    if not weight_total:
        return {}
    ess = weight_total ** 2 / sum(w * w for w in weights)
    block = {
        "effective_sample_size": round(ess, 1),
        "within_6m_share": round(
            sum(w for w, (_, recent, _) in zip(weights, rows) if recent) / weight_total, 3),
    }
    honors = {}
    for name, pattern in _HONOR_PATTERNS:
        share = sum(w for w, (_, _, text) in zip(weights, rows)
                    if pattern.search(text or "")) / weight_total
        if share:
            honors[name] = round(share, 3)
    if honors:
        block["honor_share"] = honors
    return block


def aggregate_union(items, *, today=None, histogram=None):
    """Aggregate signed-out union items into counts only; raw text never leaves.

    The sample is newest pages or, as a fallback, extreme sorts and language
    subsets, so this returns mention counts, recency buckets and aspect
    averages — never a mean rating. Rating distribution stays with the
    histogram from review_meta. With `histogram`, a `weighted` block
    post-stratifies shares to the true rating distribution.
    `within_6m_usable` below 10 means the recent window is thin.
    """
    today = today or date.today()
    seen_pairs, duplicates = [], 0
    buckets = {"1m": 0, "3m": 0, "6m": 0, "1y": 0, "older": 0, "unknown": 0}
    usable = within_6m = within_6m_usable = low_signal = 0
    original_text_count = translated_only_count = 0
    script_counts = {}
    sub_sums = {key: 0 for key in SUBRATING_KEYS}
    sub_counts = {key: 0 for key in SUBRATING_KEYS}
    dish_texts, dish_ratings = [], []
    rows = []
    rating_sample = {}
    collected = 0
    for item in items or []:
        if not isinstance(item, dict):
            continue
        raw_original = _clean_text(item.get("original_text"))
        text = raw_original or _clean_text(item.get("text"))
        pairs = _pairs(_plain(text))
        if pairs and any(other and len(pairs & other) >= 0.8 * max(len(pairs), len(other))
                         for other in seen_pairs):
            duplicates += 1
            continue
        if pairs:
            seen_pairs.append(pairs)
        collected += 1
        if raw_original:
            original_text_count += 1
        elif item.get("text"):
            translated_only_count += 1
        bucket = "unknown"
        published = item.get("published_at")
        if isinstance(published, str) and not item.get("published_at_relative"):
            try:
                days = (today - datetime.fromisoformat(published).date()).days
            except ValueError:
                days = None
            if days is not None:
                bucket = ("1m" if days <= 31 else "3m" if days <= 92 else
                          "6m" if days <= 183 else "1y" if days <= 366 else "older")
        buckets[bucket] += 1
        recent = bucket in ("1m", "3m", "6m")
        if recent:
            within_6m += 1
        rating = item.get("rating")
        if isinstance(rating, int) and 1 <= rating <= 5:
            rating_sample[str(rating)] = rating_sample.get(str(rating), 0) + 1
        if not text or specific(text) < SPECIFIC:
            low_signal += 1
        else:
            usable += 1
            dish_texts.append(text)
            dish_ratings.append(rating)
            if isinstance(rating, int) and 1 <= rating <= 5:
                rows.append((rating, recent, text))
            script = _script_bucket(text)
            script_counts[script] = script_counts.get(script, 0) + 1
            if recent:
                within_6m_usable += 1
        aspects = item.get("aspects") if isinstance(item.get("aspects"), dict) else {}
        for key, val in _clean_subratings(aspects).items():
            sub_sums[key] += val
            sub_counts[key] += 1
    subratings_avg = {
        key: {"avg": round(sub_sums[key] / sub_counts[key], 2), "count": sub_counts[key]}
        for key in SUBRATING_KEYS if sub_counts[key] > 0
    }
    ordinary_option_count = count_disambiguated_ordinary(dish_texts)
    return {
        "collected": collected,
        "duplicates_removed": duplicates,
        "usable_text_count": usable,
        "low_signal_count": low_signal,
        "original_text_count": original_text_count,
        "translated_only_count": translated_only_count,
        "recency_buckets": buckets,
        "within_6m": within_6m,
        "within_6m_usable": within_6m_usable,
        "browser_rescue_needed": within_6m_usable < 10,
        **({"rating_sample": rating_sample} if rating_sample else {}),
        **({"weighted": weighted} if (weighted := _weighted_block(rows, histogram)) else {}),
        **({"script_counts": script_counts} if script_counts else {}),
        **({"ordinary_option_count": ordinary_option_count} if ordinary_option_count else {}),
        **({"subratings_avg": subratings_avg} if subratings_avg else {}),
        **({"dish_mentions": (extract_dishes(dish_texts, dish_ratings) + fruit_signals(dish_texts, dish_ratings))[:10]}
           if dish_texts else {}),
        **({"honor_mentions": honors} if (honors := honor_mentions(dish_texts)) else {}),
    }
