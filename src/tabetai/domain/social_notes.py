"""Pure domain helpers for RedNote (Xiaohongshu) food-note supplements.

Handles simplified-Chinese query building (keyword, Google ``site:`` discovery,
and hashtag ``type=54`` URLs), engagement/date parsing, branch-mismatch
filtering, recency-and-like ranking, and review-excerpt formatting.

No network calls, credentials, cookies, or browser automation live here.
"""

from __future__ import annotations

import math
import re
import unicodedata
import urllib.parse
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta, timezone

MIN_NOTES = 3
DEFAULT_MAX_NOTES = 60
DEFAULT_CARD_LINKS = 5
RECENT_DAYS = 180
MIN_SUBSTANCE_CHARS = 5

_CANONICAL_BASE = "https://www.rednote.com/discovery/item/"
_NOTE_ID_RE = re.compile(
    r"(?:^|/(?:discovery/item|explore|item)/)([0-9a-fA-F]{24})(?:[/?#]|$)"
)
_BARE_ID_RE = re.compile(r"^[0-9a-fA-F]{24}$")

_COUNT_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(万|萬|w|k|千)?", re.IGNORECASE)
_YMD_RE = re.compile(r"(20\d{2})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?")
_MD_CN_RE = re.compile(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_MD_DASH_RE = re.compile(r"(?<![\d\-/])(\d{1,2})\s*[-/]\s*(\d{1,2})(?![\d\-/])")
_EPOCH_STR_RE = re.compile(r"^\d{10,13}$")
_REL_RE = re.compile(r"(\d+)\s*(分钟|小时|天|日|周|星期|个月|月|年)前")

_PUNCT_RE = re.compile(r"[\W_・|｜/\\]+")

# Regions/branches that commonly collide on famous Japanese restaurant chains.
_KNOWN_AREAS = (
    "尖沙咀", "铜锣湾", "中环", "旺角", "香港",
    "台北", "台中", "高雄", "台南", "台湾",
    "上海", "北京", "广州", "深圳", "杭州", "成都",
    "新加坡", "曼谷", "首尔", "首爾", "纽约", "洛杉矶", "伦敦", "墨尔本", "悉尼", "温哥华", "多伦多",
    "大阪", "梅田", "难波", "心斋桥", "京都", "镰仓", "横滨",
    "福冈", "博多", "札幌", "北海道", "冲绳", "名古屋", "神户",
    "成田机场", "成田", "羽田机场", "羽田", "关西机场",
)

# Home-cooking / instant-noodle / grocery posts that are not restaurant visits.
_NON_VISIT_MARKERS = (
    "超市买", "方便面", "泡面", "速食", "自制", "复刻", "在家做",
    "预制", "外卖包装", "代购", "礼盒",
)

# Ads, ticket/reservation resales, recruitment, or pure "looking for info" posts.
_LOW_VALUE_MARKERS = (
    "出预约", "转预约", "转定位", "转让预约", "代排", "求代排",
    "招聘", "招人", "诚聘", "兼职", "广告", "商务合作",
    "加微信", "加vx", "私信", "优惠券", "团购券",
)

_QUESTION_ONLY_MARKERS = (
    "求推荐", "有人去过吗", "有人吃过吗", "值得去吗", "怎么预约", "需要预约吗",
)

_HASHTAG_INLINE_RE = re.compile(r"#[^\s#\[\]]+")
_SUBSTANCE_RE = re.compile(r"[a-zA-Z0-9\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+")

# Related-area clusters so e.g. "银座" doesn't reject "东京" (or vice versa).
_AREA_CLUSTERS = (
    frozenset({"东京", "银座", "东银座", "新宿", "涩谷", "涉谷", "表参道", "青山", "六本木",
               "丸之内", "大手町", "日本桥", "浅草", "上野", "秋叶原", "池袋", "品川",
               "惠比寿", "目黑", "中目黑", "赤坂", "麻布", "筑地", "丰洲", "神乐坂"}),
    frozenset({"大阪", "梅田", "难波", "心斋桥", "天王寺", "北新地"}),
    frozenset({"京都", "祇园", "河原町", "先斗町", "岚山"}),
    frozenset({"香港", "尖沙咀", "铜锣湾", "中环", "旺角"}),
    frozenset({"台北", "信义", "东区", "中山", "大安", "西门"}),
)


def _identity(text: str) -> str:
    return text


def _norm(text: str, simplify: Callable[[str], str] | None = None) -> str:
    """Normalize to NFKC, simplified Chinese (when provided), lowercase, stripped of punctuation."""
    s = unicodedata.normalize("NFKC", text or "").strip()
    s = (simplify or _identity)(s).casefold()
    return _PUNCT_RE.sub("", s)


def _simp(text: str, simplify: Callable[[str], str] | None = None) -> str:
    """Trim and apply ``simplify`` (e.g. OpenCC traditional -> simplified)."""
    return (simplify or _identity)(unicodedata.normalize("NFKC", text or "").strip())


def extract_note_id(url_or_id: str) -> str | None:
    """Return the 24-hex RedNote note id from a URL or bare id, else None."""
    raw = (url_or_id or "").strip()
    if not raw:
        return None
    if _BARE_ID_RE.match(raw):
        return raw.lower()
    m = _NOTE_ID_RE.search(raw)
    return m.group(1).lower() if m else None


def clean_note_url(url_or_id: str) -> str | None:
    """Return the canonical token-free RedNote URL for a note id or URL."""
    note_id = extract_note_id(url_or_id)
    return f"{_CANONICAL_BASE}{note_id}" if note_id else None


def _double_encode(text: str) -> str:
    """Match RedNote web router encoding for ``keyword`` query parameters."""
    return urllib.parse.quote(urllib.parse.quote(text, safe=""), safe="")


def build_queries(
    name: str,
    area: str = "",
    *,
    aliases: Sequence[str] = (),
    hashtags: Sequence[str] = (),
    recency: str = "y",
    simplify: Callable[[str], str] | None = None,
) -> dict:
    """Build simplified-Chinese search queries and URLs for a single restaurant.

    Args:
        name: Restaurant name in any script (converted via ``simplify`` when given).
        area: City/district label (e.g. ``銀座`` or ``东京``).
        aliases: Optional alternate names/readings.
        hashtags: Optional extra hashtags (leading ``#`` is stripped).
        recency: Google ``tbs=qdr:<recency>`` window: ``"d"``, ``"w"``, ``"m"``,
            ``"y"``, or ``""`` to disable time filtering.
        simplify: Optional traditional-to-simplified converter (injected at CLI/client layer).
    """
    s_name = _simp(name, simplify)
    s_area = _simp(area, simplify)
    if s_area and s_area in s_name:
        keyword = s_name
    else:
        keyword = " ".join(part for part in (s_area, s_name) if part)

    compact_name = _PUNCT_RE.sub("", s_name)
    # Keep Google queries simple: live checks showed (inurl:...) and quotes hurt recall,
    # and clean_note_url() already drops non-note pages downstream.
    google_variants: list[str] = []
    seen_q: set[str] = set()
    for term in (
        compact_name,
        keyword,
        *(_simp(a, simplify) for a in aliases if _simp(a, simplify)),
    ):
        term = term.strip()
        if not term:
            continue
        q_str = f"site:rednote.com {term}".strip()
        if q_str.casefold() not in seen_q:
            seen_q.add(q_str.casefold())
            google_variants.append(q_str)

    google_query = google_variants[0] if google_variants else f"site:rednote.com {keyword}".strip()
    google_params = {"q": google_query}
    if recency in {"d", "w", "m", "y"}:
        google_params["tbs"] = f"qdr:{recency}"
    google_search_url = "https://www.google.com/search?" + urllib.parse.urlencode(google_params)
    google_search_urls = [
        {
            "query": q_str,
            "url": "https://www.google.com/search?"
            + urllib.parse.urlencode(
                {"q": q_str, **({"tbs": f"qdr:{recency}"} if recency in {"d", "w", "m", "y"} else {})}
            ),
        }
        for q_str in google_variants
    ]

    rednote_search_url = (
        f"https://www.rednote.com/search_result?keyword={_double_encode(keyword)}&type=51"
    )

    raw_tags: list[str] = []
    if compact_name:
        raw_tags.append(compact_name)
    if s_area and compact_name and _PUNCT_RE.sub("", s_area) not in compact_name:
        raw_tags.append(f"{_PUNCT_RE.sub('', s_area)}{compact_name}")
    for extra in (*aliases, *hashtags):
        cleaned = _PUNCT_RE.sub("", _simp(extra, simplify).lstrip("#"))
        if cleaned:
            raw_tags.append(cleaned)

    seen_tags: set[str] = set()
    hashtag_urls: list[dict[str, str]] = []
    for tag in raw_tags:
        key = tag.casefold()
        if key in seen_tags:
            continue
        seen_tags.add(key)
        hashtag_urls.append({
            "tag": tag,
            "url": f"https://www.rednote.com/search_result?keyword={_double_encode(tag)}&type=54",
        })

    return {
        "keyword": keyword,
        "google_query": google_query,
        "google_search_url": google_search_url,
        "google_search_urls": google_search_urls,
        "rednote_search_url": rednote_search_url,
        "hashtag_urls": hashtag_urls,
        "recency": recency if recency in {"d", "w", "m", "y"} else "",
    }


def parse_like_count(raw: object) -> int:
    """Parse RedNote count strings like ``'2.4万'``, ``'1.2k'``, ``'1,234'``, or ``62``."""
    if raw is None or isinstance(raw, bool):
        return 0
    if isinstance(raw, (int, float)):
        return max(0, int(raw))
    text = str(raw).strip().replace(",", "")
    if not text or text.startswith("-"):
        return 0
    m = _COUNT_RE.search(text)
    if not m:
        return 0
    value = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit in ("万", "萬", "w"):
        value *= 10_000
    elif unit in ("k", "千"):
        value *= 1_000
    return max(0, int(round(value)))


def parse_note_date(
    raw: object,
    *,
    today: date | None = None,
    simplify: Callable[[str], str] | None = None,
) -> date | None:
    """Parse RedNote date strings into a ``datetime.date``, or ``None``.

    Supports Unix epoch timestamps (seconds or milliseconds), ``YYYY-MM-DD``,
    ``编辑于 11-16``, ``7月1日``, and relative forms such as ``3天前``, ``2周前``,
    ``1个月前``, ``昨天``.
    """
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if not raw:
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        ts = float(raw)
        if ts > 1_000_000_000_000:
            ts /= 1000.0
        if 946_684_800 <= ts <= 4_102_444_800:  # 2000-01-01 .. 2100-01-01
            return datetime.fromtimestamp(ts, tz=timezone.utc).date()
        return None
    ref = today or date.today()
    text = _simp(str(raw), simplify)

    if _EPOCH_STR_RE.match(text):
        ts = float(text)
        if ts > 1_000_000_000_000:
            ts /= 1000.0
        if 946_684_800 <= ts <= 4_102_444_800:
            return datetime.fromtimestamp(ts, tz=timezone.utc).date()
        return None

    if "今天" in text or "刚刚" in text:
        return ref
    if "昨天" in text:
        return ref - timedelta(days=1)
    if "前天" in text:
        return ref - timedelta(days=2)

    m = _YMD_RE.search(text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None

    m = _REL_RE.search(text)
    if m:
        amount = int(m.group(1))
        unit = m.group(2)
        if unit in ("分钟", "小时"):
            return ref
        if unit in ("天", "日"):
            return ref - timedelta(days=amount)
        if unit in ("周", "星期"):
            return ref - timedelta(days=amount * 7)
        if unit in ("个月", "月"):
            return ref - timedelta(days=amount * 30)
        if unit == "年":
            return ref - timedelta(days=amount * 365)

    m = _MD_CN_RE.search(text) or _MD_DASH_RE.search(text)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        try:
            candidate = date(ref.year, month, day)
        except ValueError:
            return None
        if candidate > ref:
            try:
                candidate = date(ref.year - 1, month, day)
            except ValueError:
                return date(ref.year - 1, month, day - 1)
        return candidate

    return None


def _allowed_areas(area: str, simplify: Callable[[str], str] | None = None) -> set[str]:
    """Expand a target area into its compatible city/district cluster."""
    s_area = _simp(area, simplify)
    norm_area = _norm(s_area, simplify)
    allowed = {norm_area} if norm_area else set()
    for cluster in _AREA_CLUSTERS:
        if any(_norm(a, simplify) == norm_area or (_norm(a, simplify) and _norm(a, simplify) in norm_area) for a in cluster):
            allowed.update(_norm(a, simplify) for a in cluster)
    return allowed


def _name_tokens(
    name: str,
    area: str,
    aliases: Sequence[str],
    simplify: Callable[[str], str] | None = None,
) -> list[str]:
    """Return normalized match tokens for the restaurant name/aliases."""
    tokens: list[str] = []
    norm_area = _norm(area, simplify)
    for raw in (name, *aliases):
        t = _norm(raw, simplify)
        if len(t) >= 2:
            tokens.append(t)
        if norm_area and t.startswith(norm_area) and len(t) - len(norm_area) >= 1:
            short = t[len(norm_area):]
            if len(short) >= 1:
                tokens.append(short)
    return list(dict.fromkeys(tokens))


def has_review_substance(
    note: dict,
    *,
    min_chars: int = MIN_SUBSTANCE_CHARS,
    simplify: Callable[[str], str] | None = None,
) -> bool:
    """Return True if ``note`` contains real dining feedback rather than spam/noise."""
    title_raw = _simp(str(note.get("title") or ""), simplify)
    body_raw = _simp(str(note.get("body") or note.get("text") or ""), simplify)

    # Strip inline hashtags and emojis/punctuation before counting real characters.
    body_clean = _HASHTAG_INLINE_RE.sub("", body_raw)
    title_clean = _HASHTAG_INLINE_RE.sub("", title_raw)
    combined_raw = f"{title_clean} {body_clean}".casefold()

    if any(_norm(marker, simplify) in _norm(combined_raw, simplify) for marker in _LOW_VALUE_MARKERS):
        return False

    body_text = "".join(_SUBSTANCE_RE.findall(body_clean))
    title_text = "".join(_SUBSTANCE_RE.findall(title_clean))
    content_len = len(body_text) if body_text else len(title_text)

    # Drop pure question / "anyone been here?" posts unless paired with a real review body.
    if content_len < 40 and any(
        _norm(marker, simplify) in _norm(combined_raw, simplify) for marker in _QUESTION_ONLY_MARKERS
    ):
        return False

    return content_len >= max(0, min_chars)


def is_relevant_note(
    note: dict,
    *,
    name: str,
    area: str = "",
    aliases: Sequence[str] = (),
    blocked_branches: Sequence[str] = (),
    min_chars: int = MIN_SUBSTANCE_CHARS,
    simplify: Callable[[str], str] | None = None,
) -> bool:
    """Return True if ``note`` appears to be a substantive visit review of the target shop."""
    title_raw = _simp(str(note.get("title") or ""), simplify)
    body_raw = _simp(str(note.get("body") or note.get("text") or ""), simplify)
    tags_raw = " ".join(_simp(str(t), simplify) for t in (note.get("hashtags") or ()))

    norm_title = _norm(title_raw, simplify)
    norm_all = _norm(f"{title_raw} {body_raw} {tags_raw}", simplify)
    if not norm_all:
        return False

    # Reject home-cooking / grocery / instant-noodle posts flagged in the title.
    if any(_norm(marker, simplify) in norm_title for marker in _NON_VISIT_MARKERS):
        return False

    if not has_review_substance(note, min_chars=min_chars, simplify=simplify):
        return False

    # Reject titles mentioning another city/branch unless the target area appears
    # outside the restaurant's own name (so e.g. "大阪梅田｜银座篝" is rejected
    # even though the brand contains "银座").
    if area:
        allowed = _allowed_areas(area, simplify)
        norm_area = _norm(area, simplify)
        title_without_name = norm_title
        for raw_name in sorted((name, *aliases), key=len, reverse=True):
            token = _norm(raw_name, simplify)
            if len(token) >= 2:
                title_without_name = title_without_name.replace(token, "")
        title_has_exact_area = bool(norm_area) and norm_area in title_without_name
        if not title_has_exact_area:
            conflicts = (*_KNOWN_AREAS, *blocked_branches)
            for other in conflicts:
                norm_other = _norm(other, simplify)
                if not norm_other or norm_other in allowed:
                    continue
                if norm_other in title_without_name:
                    return False

    tokens = _name_tokens(name, area, aliases, simplify)
    if not tokens:
        return True
    # Prefer full name/alias match; allow short stripped token only if area is also present.
    full_tokens = [_norm(raw, simplify) for raw in (name, *aliases) if len(_norm(raw, simplify)) >= 2]
    if any(t in norm_all for t in full_tokens):
        return True
    if area:
        allowed = _allowed_areas(area, simplify)
        has_area = any(a and a in norm_all for a in allowed)
        if has_area and any(t in norm_all for t in tokens):
            return True
    return False


def note_score(
    note: dict,
    *,
    today: date | None = None,
    half_life_days: float = 180.0,
) -> float:
    """Score a note combining ``log1p(likes)`` and smooth recency decay.

    A 500-like note from last month ranks competitively against a multi-year-old
    viral post, while still rewarding strong engagement among recent reviews.
    """
    ref = today or date.today()
    likes = parse_like_count(note.get("likes") or note.get("liked_count"))
    note_date = parse_note_date(note.get("date") or note.get("date_text"), today=ref)

    engagement = math.log1p(likes)
    if note_date is None:
        freshness = 0.45
    else:
        age_days = max(0, (ref - note_date).days)
        freshness = 1.0 / (1.0 + age_days / max(1.0, half_life_days))

    # Weighted blend: both likes and recency contribute meaningfully.
    return round(engagement * 0.55 + freshness * 4.5, 4)


def _normalize_record(note: dict, *, today: date) -> dict | None:
    note_id = extract_note_id(str(note.get("note_id") or note.get("url") or ""))
    url = clean_note_url(note_id) if note_id else clean_note_url(str(note.get("url") or ""))
    if not note_id or not url:
        return None
    likes = parse_like_count(note.get("likes") or note.get("liked_count"))
    collects = parse_like_count(note.get("collects") or note.get("collected_count"))
    comments = parse_like_count(note.get("comments") or note.get("comment_count"))
    parsed_date = parse_note_date(note.get("date") or note.get("date_text"), today=today)
    title = str(note.get("title") or "").strip()
    body = str(note.get("body") or note.get("text") or "").strip()
    hashtags = [str(t).strip().lstrip("#") for t in (note.get("hashtags") or ()) if str(t).strip()]
    return {
        "note_id": note_id,
        "url": url,
        "title": title,
        "body": body,
        "date": parsed_date.isoformat() if parsed_date else "",
        "date_text": str(note.get("date_text") or note.get("date") or "").strip(),
        "likes": likes,
        "collects": collects,
        "comments": comments,
        "hashtags": hashtags,
        "score": note_score(
            {"likes": likes, "date": parsed_date},
            today=today,
        ),
    }


def _richness(record: dict) -> tuple[int, int, int]:
    return (len(record["body"]), len(record["title"]), record["likes"])


def select_notes(
    notes: Sequence[dict],
    *,
    name: str,
    area: str = "",
    aliases: Sequence[str] = (),
    blocked_branches: Sequence[str] = (),
    min_notes: int = MIN_NOTES,
    max_notes: int = DEFAULT_MAX_NOTES,
    recent_days: int = RECENT_DAYS,
    today: date | None = None,
    simplify: Callable[[str], str] | None = None,
) -> list[dict]:
    """Deduplicate, filter, rank, and cap RedNote notes for one restaurant.

    Prefers notes from the last ``recent_days`` (default 180 days / 6 months)
    for a representative summary pool up to ``max_notes``. Only backfills
    older notes when fewer than ``min_notes`` recent notes are available.
    """
    ref = today or date.today()
    limit = max(min_notes, max_notes) if max_notes > 0 else 0
    if limit == 0:
        return []

    by_id: dict[str, dict] = {}
    for raw in notes:
        if not isinstance(raw, dict):
            continue
        if not is_relevant_note(
            raw,
            name=name,
            area=area,
            aliases=aliases,
            blocked_branches=blocked_branches,
            simplify=simplify,
        ):
            continue
        record = _normalize_record(raw, today=ref)
        if record is None:
            continue
        existing = by_id.get(record["note_id"])
        if existing is None or _richness(record) > _richness(existing):
            by_id[record["note_id"]] = record

    ranked = sorted(
        by_id.values(),
        key=lambda r: (r["score"], r["date"], r["likes"], r["collects"]),
        reverse=True,
    )
    if recent_days <= 0:
        return ranked[:limit]

    cutoff = ref - timedelta(days=recent_days)
    recent: list[dict] = []
    older: list[dict] = []
    for record in ranked:
        parsed = parse_note_date(record.get("date"), today=ref)
        if parsed is not None and parsed >= cutoff:
            recent.append(record)
        else:
            older.append(record)

    if len(recent) >= min_notes:
        return recent[:limit]
    return (recent + older)[: max(min_notes, len(recent))]


def card_links(selected: Sequence[dict], *, limit: int = DEFAULT_CARD_LINKS) -> list[dict]:
    """Return the compact top-``limit`` note links to display on a restaurant card."""
    cap = max(0, limit)
    return [
        {
            "note_id": note["note_id"],
            "url": note["url"],
            "title": note.get("title", ""),
            "date": note.get("date", ""),
            "likes": note.get("likes", 0),
        }
        for note in selected[:cap]
    ]


def as_review_excerpts(selected: Sequence[dict]) -> list[dict]:
    """Format selected RedNote notes as one-note-per-review excerpts for Muse."""
    excerpts: list[dict] = []
    for note in selected:
        parts = [p for p in (note.get("title"), note.get("body")) if p]
        excerpts.append({
            "source": "rednote",
            "note_id": note["note_id"],
            "url": note["url"],
            "title": note.get("title", ""),
            "date": note.get("date", ""),
            "likes": note.get("likes", 0),
            "collects": note.get("collects", 0),
            "text": "\n".join(parts).strip(),
        })
    return excerpts
