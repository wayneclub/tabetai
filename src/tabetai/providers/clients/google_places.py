"""Find places and reviews on Google Maps over plain HTTP: no browser, no key, no sign-in.

Reads the same public answers the Maps page reads. They are not a published API, so a changed
answer gives no place, never a guess. Field numbers are explained in
docs/integrations/google-maps-favorites.md and docs/architecture/data-integration.md.
"""
import gzip
import html
import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit

from tabetai.domain.google_place import feature_id, place_id, place_link
from tabetai.domain.values import forwards
from tabetai.providers.transport import web
from tabetai.providers.transport.web import page as fetch_plain
from tabetai.providers.transport.cooldown import REFUSED, Cooldown, refusal
from tabetai.providers.transport.disk_cache import DiskCache
from tabetai.providers.transport.errors import status_error

_HOST = "https://www.google.com"
_FEATURE = re.compile(r"0x0*[1-9a-f][0-9a-f]*:0x[0-9a-f]+", re.I)  # 0x0:... is a short id that lists ignore
_MAX_BODY = 8 * 1024 * 1024
_USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

REVIEW_SORTS = {"relevant": 1, "newest": 2, "highest": 3, "lowest": 4}
# Signed-out qv9Egd answers cap at 5 reviews with no page token, but the
# relevant/highest/lowest subsets change with the request language while
# newest does not (measured 2026-12-27). A union of sort/language variants
# therefore reads 30-40 full-text reviews in about a second. The sample is
# extreme sorts and language subsets, never a rating sample: rating
# distribution comes from the histogram only.
UNION_TARGET = 40
UNION_MAX_CALLS = 12
# Signed-out Maps `qv9Egd` stops at 5. Google Search's GetLocalBoqProxy feed
# is outside that limited view: measured 2026-12-27, page size 30 returned
# 30 newest reviews and a continuation token, with no cookies.
NEWEST_TARGET = 30
NEWEST_PAGE_SIZE = 30
NEWEST_MAX_PAGES = 2
UNION_EXTRA_LANGS = ("zh-TW", "en", "ko", "ja", "es")
_GL_BY_LANG = {"ja": "jp", "zh-TW": "tw", "zh-CN": "cn", "en": "us", "ko": "kr",
               "es": "es", "th": "th", "vi": "vn", "fr": "fr", "de": "de",
               "it": "it", "pt": "br"}
# Languages reviews of a place are likeliest written in, by its country.
# Relevant subsets follow the request language, so the union spends its
# extra calls where new subsets actually exist instead of a fixed list.
_COUNTRY_LANGS = {
    "JP": ("ja", "en", "zh-TW", "ko", "zh-CN"),
    "KR": ("ko", "en", "ja", "zh-TW", "zh-CN"),
    "TW": ("zh-TW", "en", "ja", "ko", "zh-CN"),
    "CN": ("zh-CN", "en", "ja", "ko", "zh-TW"),
    "HK": ("zh-TW", "zh-CN", "en", "ja", "ko"),
    "TH": ("th", "en", "zh-TW", "ja", "ko"),
    "VN": ("vi", "en", "ko", "ja", "zh-TW"),
    "US": ("en", "es", "zh-TW", "ko", "ja"),
    "MX": ("es", "en", "zh-TW", "ko", "ja"),
    "ES": ("es", "en", "fr", "de", "it"),
    "FR": ("fr", "en", "es", "de", "it"),
    "DE": ("de", "en", "fr", "it", "es"),
    "IT": ("it", "en", "fr", "de", "es"),
    "BR": ("pt", "es", "en", "ja", "ko"),
}


def union_langs(lang="ja", country=None):
    """Extra union languages for a place: country first, then product langs.

    The local language runs the four sorts; these five run `relevant`
    (the first two also highest/lowest). Measured 2026-12-27: a language
    with few reviews of the place adds about one review (es in Ginza),
    a likely one adds four or five.
    """
    ordered = []
    for candidate in (*_COUNTRY_LANGS.get((country or "").upper(), ()),
                      lang, *UNION_EXTRA_LANGS, "zh-CN"):
        if candidate != lang and candidate not in ordered:
            ordered.append(candidate)
    return tuple(ordered[:5])
_ASPECT_KEYS = {
    "GUIDED_DINING_FOOD_ASPECT": "food",
    "GUIDED_DINING_SERVICE_ASPECT": "service",
    "GUIDED_DINING_ATMOSPHERE_ASPECT": "atmosphere",
}
_DINING_KEYS = {
    "GUIDED_DINING_PRICE_RANGE": "price_range",
    "GUIDED_DINING_MEAL_TYPE": "meal_type",
    "GUIDED_DINING_MODE": "dining_mode",
    "GUIDED_DINING_GROUP_SIZE": "party_size",
    "GUIDED_DINING_WAIT_TIME": "wait_time",
    "GUIDED_DINING_RESERVATION": "reservation",
    "GUIDED_DINING_NOISE_LEVEL": "noise_level",
    "GUIDED_DINING_SEATING": "seating",
    "GUIDED_DINING_SEATING_TYPE": "seating",
    "GUIDED_DINING_RECOMMENDED_DISH": "recommended_dishes",
    "GUIDED_DINING_DISH_RECOMMENDATION": "recommended_dishes",
    "GUIDED_DINING_PARKING_OPTIONS": "parking_options",
    "GUIDED_DINING_PARKING_SPACE_AVAILABILITY": "parking_availability",
    "GUIDED_DINING_ACCESSIBILITY_TIPS": "accessibility_tips",
    "GUIDED_DINING_VEGETARIAN_OPTIONS_TIPS": "vegetarian_options",
    "GUIDED_DINING_TIPS_TOPICS": "tips_topics",
}


def _at(value, *path):
    for step in path:
        if not isinstance(value, list) or step >= len(value):
            return None
        value = value[step]
    return value


ANSWER_TTL_S = 900  # in memory only: raw reviews are never stored
_ANSWERS = {}


def _gl_for(lang, gl):
    return gl or _GL_BY_LANG.get(lang, "jp")


_FACTS = DiskCache("google-facts")
_FACTS_S = 900.0  # hours of today and the rating may change
_ALBUM_S = 12 * 3600.0


def _known(question, seconds, fetch, read):
    """Facts that a later command may use again. Only the facts: what guests wrote is never stored."""
    if fetch is not fetch_plain:
        return read()
    key = json.dumps(question, ensure_ascii=False)
    found = _FACTS.read_json(key)
    if found is None and (found := read()):
        _FACTS.write_json(key, found, seconds)
    return found


def _read(path, fetch, *, pause="google_maps", **query):
    cooldown = Cooldown(pause)
    if cooldown.remaining():
        raise status_error("", 429, "Google Maps is waiting after a recent request limit", None)
    try:
        text = fetch(f"{_HOST}{path}?{urlencode(query)}", timeout=8)
    except Exception as error:
        if (status := refusal(error)[0]):
            cooldown.start(refusal(error)[1] if status == 429 else REFUSED if pause == _ALBUM else None)
        raise
    if not text.startswith(")]}'"):
        raise ValueError("Google Maps answered in an unknown form")
    return json.loads(text[4:])


def _post_plain(url, body, *, timeout=8):
    """One answer for each question: the next five cards ask again about places the first batch has read."""
    kept = _ANSWERS.get((url, body))
    if kept and kept[0] > time.monotonic():
        return kept[1]
    text = _send(url, body, timeout)
    _ANSWERS[url, body] = time.monotonic() + ANSWER_TTL_S, text
    return text


def _send(url, body, timeout):
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
            "User-Agent": _USER_AGENT,
            "Accept-Encoding": "gzip",
        },
    )
    try:
        with web.urlopen(req, timeout) as reply:
            raw = reply.read(_MAX_BODY)
            if reply.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
    except HTTPError as error:
        error.close()
        raise status_error(
            url,
            error.code,
            "Google Maps request failed",
            error.headers.get("Retry-After") if error.headers else None,
        ) from error
    return raw.decode("utf-8", "replace")


def _read_batch(rpc_id, payload, post, **query):
    cooldown = Cooldown("google_maps")
    if cooldown.remaining():
        raise status_error("", 429, "Google Maps is waiting after a recent request limit", None)
    url = f"{_HOST}/maps/_/MapsWizUi/data/batchexecute?{urlencode({'rpcids': rpc_id, 'rt': 'c', **query})}"
    freq = json.dumps([[[rpc_id, json.dumps(payload, separators=(",", ":")), None, "generic"]]], separators=(",", ":"))
    body = urlencode({"f.req": freq}).encode("utf-8")
    try:
        text = post(url, body, timeout=8)
    except Exception as error:
        if (status := refusal(error)[0]):
            cooldown.start(refusal(error)[1] if status == 429 else None)
        raise
    if not text.startswith(")]}'"):
        raise ValueError("Google Maps answered in an unknown form")
    for line in text[4:].splitlines():
        if line.startswith('[["wrb.fr"'):
            outer = json.loads(line)
            inner = _at(outer, 0, 2)
            if inner is None:
                return None
            return json.loads(inner)
    raise ValueError("Google Maps batchexecute answer had no payload")


def _place_pb(feature):
    """Expanded preview/place protobuf selector that returns histogram and topics without `sig`."""
    return (
        f"!1m15!1s{feature}"
        "!3m12!1m3!1d3000!2d139.7!3d35.6!2m3!1f0!2f0!3f0!3m2!1i1024!2i768!4f13.1!9e0"
        "!12m4!2m3!1i360!2i120!4i8"
        "!13m57!2m2!1i203!2i100!3m2!2i10!5b1!6m6!1m2!1i86!2i86!1m2!1i408!2i240"
        "!7m33!1m3!1e1!2b0!3e3!1m3!1e2!2b1!3e2!1m3!1e2!2b0!3e3!1m3!1e8!2b0!3e3"
        "!1m3!1e10!2b0!3e3!1m3!1e10!2b1!3e2!1m3!1e10!2b0!3e4!1m3!1e9!2b1!3e2!2b1!9b0"
        "!15m8!1m7!1m2!1m1!1e2!2m2!1i195!2i195!3i20"
        "!14m3!1s0!7e81!15i10112"
        "!15m109!1m26!13m9!2b1!3b1!4b1!6i1!8b1!9b1!14b1!20b1!25b1"
        "!18m15!3b1!4b1!5b1!6b1!13b1!14b1!17b1!21b1!22b1!30b1!32b1!33m1!1b1!34b1!36e2"
        "!10m1!8e3!11m1!3e1!17b1!20m2!1e3!1e6!24b1!25b1!26b1!27b1!29b1!30m1!2b1"
        "!36b1!37b1!39m3!2m2!2i1!3i1!43b1!52b1!54m1!1b1!55b1!56m1!1b1!61m2!1m1!1e1"
        "!65m5!3m4!1m3!1m2!1i224!2i298"
        "!72m22!1m8!2b1!5b1!7b1!12m4!1b1!2b1!4m1!1e1!4b1"
        "!8m10!1m6!4m1!1e1!4m1!1e3!4m1!1e4!3sother_user_google_review_posts__and__hotel_and_vr_partner_review_posts!6m1!1e1!9b1"
        "!89b1!90m2!1m1!1e2!98m4!1b1!2b1!3b1!6b1!103b1!113b1!114m3!1b1!2m1!1b1"
        "!117b1!122m1!1b1!126b1!127b1!128m1!1b1!21m0!22m1!1e81"
        "!30m8!3b1!6m2!1b1!2b1!7m2!1e3!2b1!9b1!34m3!7b1!10b1!14b1!37i807"
    )


def _iso_from_micros(value):
    if not isinstance(value, int) or value <= 0:
        return None
    return datetime.fromtimestamp(value / 1_000_000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso_from_millis(value):
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    if not isinstance(value, int) or value <= 0:
        return None
    seconds = value / 1000 if value > 10**11 else value / 1_000_000
    return datetime.fromtimestamp(seconds, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fetch_uncached(url, timeout=8):
    """Review pages carry continuation tokens in the query; do not keep those URLs."""
    return fetch_plain(url, timeout=timeout, cache=False)


def _native_rating(raw, total, *, verified=True):
    from tabetai.domain.review_distribution import NATIVE_HISTOGRAM, native_histogram

    return {NATIVE_HISTOGRAM: native_histogram(raw, total, state="complete" if verified else "unverified_branch")}


def _parse_histogram(raw):
    if not (isinstance(raw, list) and len(raw) == 5 and all(isinstance(n, int) and n >= 0 for n in raw)):
        return None
    return {str(star): raw[star - 1] for star in (5, 4, 3, 2, 1)}


def _parse_topics(raw):
    topics = []
    for row in raw or []:
        label, count = _at(row, 1), _at(row, 3, 4)
        if isinstance(label, str) and label.strip() and isinstance(count, int) and count >= 0:
            topics.append({"label": label.strip(), "count": count})
    return topics


def _parse_aspects(raw_aspects):
    aspects, dining = {}, {}
    for entry in raw_aspects or []:
        code = _at(entry, 0, 0)
        if not isinstance(code, str):
            continue
        if code in _ASPECT_KEYS:
            score = _at(entry, 11, 0)
            if isinstance(score, int) and 1 <= score <= 5:
                aspects[_ASPECT_KEYS[code]] = score
        elif code in _DINING_KEYS:
            options = _at(entry, 2, 0)
            labels = [opt[1].strip() for opt in (options or []) if isinstance(_at(opt, 1), str) and opt[1].strip()]
            if labels:
                key = _DINING_KEYS[code]
                dining[key] = labels if key == "recommended_dishes" else labels[0]
    return aspects, dining


def _parse_photos(raw_photos):
    urls = []
    for photo in raw_photos or []:
        url = _at(photo, 1, 6, 0)
        if isinstance(url, str) and url.startswith("https://") and url not in urls:
            urls.append(url)
    return urls


def _parse_reply(raw_reply):
    # Only keep text and time; ignore any business/admin links.
    text = _at(raw_reply, 14, 0, 0)
    if not isinstance(text, str) or not text.strip():
        return None
    published = _iso_from_micros(_at(raw_reply, 1)) or _iso_from_micros(_at(raw_reply, 2))
    return {"text": text.strip(), **({"published_at": published} if published else {})}


def _parse_review(item):
    """Parse one review array from qv9Egd/preview/place without keeping reviewer identity."""
    rv = _at(item, 0)
    rid = _at(rv, 0)
    rating = _at(rv, 2, 0, 0)
    if not (isinstance(rid, str) and rid and isinstance(rating, int) and 1 <= rating <= 5):
        return None
    created = _iso_from_micros(_at(rv, 1, 2))
    updated = _iso_from_micros(_at(rv, 1, 3))
    relative = _at(rv, 1, 6)
    lang_info = _at(rv, 2, 14)
    language = _at(lang_info, 0) if isinstance(_at(lang_info, 0), str) else None
    translated = bool(lang_info[4]) if isinstance(lang_info, list) and len(lang_info) > 4 else False
    entries = _at(rv, 2, 15)
    original_text = _at(entries, 0, 0) if isinstance(_at(entries, 0, 0), str) else None
    translated_text = _at(entries, 1, 0) if isinstance(_at(entries, 1, 0), str) else None
    text = translated_text if translated_text is not None else original_text
    if translated_text is not None:
        translated = True
    aspects, dining = _parse_aspects(_at(rv, 2, 6))
    likes = _at(rv, 4, 6, 1, 0, 1)
    photos = _parse_photos(_at(rv, 2, 2))
    reply = _parse_reply(_at(rv, 3))
    out = {"review_id": rid, "rating": rating}
    if text is not None:
        out["text"] = text
    if original_text is not None:
        out["original_text"] = original_text
    if language:
        out["language"] = language
    if text is not None:
        out["translated"] = translated
    if created:
        out["published_at"] = created
        if updated and updated != created:
            out["updated_at"] = updated
    elif isinstance(relative, str) and relative.strip():
        out["published_at"] = relative.strip()
        out["published_at_relative"] = True
    if isinstance(relative, str) and relative.strip():
        out["relative_time"] = relative.strip()
    if aspects:
        out["aspects"] = aspects
    if dining:
        out["dining"] = dining
    if isinstance(likes, int) and likes > 0:
        out["likes"] = likes
    if photos:
        out["photos"] = photos
    if reply:
        out["owner_reply"] = reply
    return out


def _outside(link):
    """The restaurant's own page behind Google's redirect. It is often its booking page."""
    if not isinstance(link, str):
        return None
    if link.startswith("/url?"):
        link = parse_qs(urlsplit(link).query).get("q", [""])[0]
    return link if urlsplit(link).scheme in ("http", "https") else None


def _boq_text(value):
    if not isinstance(value, str):
        return None
    text = re.sub(r"<br\s*/?>", "\n", value, flags=re.I)  # the only tag this feed writes
    text = html.unescape(text).replace("\xa0", " ").strip()
    return text or None


def _parse_boq_review(record):
    """Parse one GetLocalBoqProxy review. Reviewer identity slots are dropped."""
    if not isinstance(record, list):
        return None
    rid, rating = _at(record, 5), _at(record, 1)
    if not (isinstance(rid, str) and rid and isinstance(rating, int) and 1 <= rating <= 5):
        return None
    original = _boq_text(_at(record, 27)) or _boq_text(_at(record, 28))
    translated_text = _boq_text(_at(record, 37)) if _at(record, 43) == 1 else None
    text = translated_text or original
    language = _at(record, 26) if isinstance(_at(record, 26), str) and _at(record, 26) else None
    relative = _at(record, 2, 0) if isinstance(_at(record, 2, 0), str) else None
    published = _iso_from_millis(_at(record, 2, 2))
    photos = []
    for photo in _at(record, 14) or []:
        url = photo[0] if isinstance(photo, list) else photo
        if (isinstance(url, str) and url.startswith("https://")
                and "googleusercontent.com" in url and url not in photos):
            photos.append(url)
    out = {"review_id": rid, "rating": rating}
    if text is not None:
        out["text"] = text
        out["translated"] = bool(translated_text)
    if original is not None:
        out["original_text"] = original
    if language:
        out["language"] = language
    if published:
        out["published_at"] = published
    elif isinstance(relative, str) and relative.strip():
        out["published_at"] = relative.strip()
        out["published_at_relative"] = True
    if isinstance(relative, str) and relative.strip():
        out["relative_time"] = relative.strip()
    if photos:
        out["photos"] = photos
    return out


def _boq_payload(feature, sort, page_size, token):
    args = [None] * 24
    args[1] = REVIEW_SORTS[sort]
    args[9] = page_size
    args[11] = [feature]
    args[16] = [1, 1, None, [[3], [4], [5], [6], [7]]]
    args[19] = token or ""
    args[23] = 0
    request = [None] * 10
    request[9] = args
    return [None, request]


def _read_boq(feature, *, lang, gl, sort, page_size, token, fetch):
    cooldown = Cooldown("google_maps")
    if cooldown.remaining():
        raise status_error("", 429, "Google Maps is waiting after a recent request limit", None)
    query = urlencode({
        "hl": lang,
        "gl": _gl_for(lang, gl),
        "reqpld": json.dumps(_boq_payload(feature, sort, page_size, token), separators=(",", ":")),
        "msc": "gwsrpc",
        "opi": "89978449",
    })
    url = f"{_HOST}/httpservice/web/PrivateLocalSearchUiDataService/GetLocalBoqProxy?{query}"
    try:
        text = fetch(url, timeout=12)
    except Exception as error:
        if (status := refusal(error)[0]):
            cooldown.start(refusal(error)[1] if status == 429 else None)
        raise
    if not isinstance(text, str) or not text.startswith(")]}'"):
        raise ValueError("Google Maps answered in an unknown form")
    data = json.loads(text[4:])
    node = _at(data, 1, 10)
    items = _at(node, 2) if isinstance(_at(node, 2), list) else []
    next_token = _at(node, 6)
    if not (isinstance(next_token, str) and next_token and next_token != token):
        next_token = None
    return items, next_token


_GOOGLE_PHOTO_SIZE_RE = re.compile(r"=w\d+-h\d+[^\"'&\s]*$")


def _sorted_photos(items):
    """What one place has among a list of photos: {"photos": the restaurant's own uploads, "covers": others}.

    Guests' photos are in the same lists, and only the tool that sent a photo tells them apart. The others were added
    to the place and not to a review. They serve only a card that would have no photo at all."""
    own, added = [], []
    for item in items:
        url, tool = _at(item, 6, 0), str(_at(item, 21, 6, 5, 2))
        if not isinstance(url, str) or "googleusercontent.com" not in url:
            continue
        url = _GOOGLE_PHOTO_SIZE_RE.sub("=w1200", url)
        if tool.startswith("bizbuilder:"):
            own.append(url)
        elif ":" in tool and "review" not in tool:
            added.append((not tool.endswith("_photo_post"), url))
    covers = [url for _, url in sorted(added, key=lambda photo: photo[0])]  # sorted() keeps Google's order
    return {**({"photos": list(dict.fromkeys(own))} if own else {}), **({"covers": list(dict.fromkeys(covers))[:8]} if covers else {})}


def _photo_facts(record):
    found = _sorted_photos([*(_at(record, 72, 0) or []), *(_at(record, 51, 0) or [])])
    street = _at(record, 37, 0, 0, 6, 0)  # Google's own picture of the door
    street = isinstance(street, str) and street.startswith(_STREET) and re.sub(r"&w=\d+&h=\d+", "&w=640&h=360", street)
    return {**found, **({"photo_url": found["photos"][0]} if found.get("photos") else {}), **({"street_url": street} if street else {})}


_STREET = "https://streetviewpixels-pa.googleapis.com/v1/thumbnail?"


def is_menu(url):
    """Whether a photo from Google is a picture of a menu or a notice. Google does not say so."""
    from tabetai.domain.printed_page import is_printed
    from tabetai.providers.transport.images import fetch_image

    return is_printed(fetch_image(re.sub(r"=w\d+(?:-rj)?$", "=w160-rj", url)))


_ALBUM = "google_album"


def _album_page(url, timeout=8):
    return fetch_plain(url, timeout=timeout, provider=_ALBUM)


def album(feature, *, fetch=fetch_plain):
    """More photos of a place than its page names: {"photos", "covers"}, with what there is.

    Google refuses these pages (403) while it still answers for places and ratings, so they have a pause of their own."""
    if not (isinstance(feature, str) and _FEATURE.fullmatch(feature)):
        raise ValueError("not a Google Maps feature id")
    return _known(["album", feature], _ALBUM_S, fetch, lambda: _read_album(feature, _album_page if fetch is fetch_plain else fetch))


def _read_album(feature, fetch):
    data = _read("/maps/rpc/photo/listentityphotos", fetch, pause=_ALBUM, authuser=0, hl="en", gl="us", pb=(
        f"!1e2!3m1!1s{feature}!5m50!2m2!1i203!2i100!3m2!2i20!5b1!7m33!1m3!1e1!2b0!3e3!1m3!1e2!2b1!3e2!1m3!1e2!2b0!3e3"
        "!1m3!1e8!2b0!3e3!1m3!1e10!2b0!3e3!1m3!1e10!2b1!3e2!1m3!1e10!2b0!3e4!1m3!1e9!2b1!3e2!2b1!9b0"
        "!15m8!1m7!1m2!1m1!1e2!2m2!1i195!2i195!3i20"))
    return _sorted_photos(_at(data, 0) or [])


def _place_price_range(record):
    """Extract a price range string from record[4][10], record[4][2], or review price answers."""
    for path in ((4, 10), (4, 2)):
        direct = _at(record, *path)
        if isinstance(direct, str) and direct.strip():
            return direct.strip()
    said = []
    for entry in _at(record, 175, 9, 0, 0) or []:
        attrs = _at(entry, 0, 2, 6) or []
        for attr in attrs:
            if isinstance(attr, list) and _at(attr, 0, 0) == "GUIDED_DINING_PRICE_RANGE":
                label = _spend_code(_at(attr, 2, 0, 0, 0, 0)) or _at(attr, 2, 0, 0, 1)
                if isinstance(label, str) and (low := re.search(r"\d[\d,]*", label)):
                    said.append((int(low[0].replace(",", "")), label.strip()))
    # Each guest names one band. The middle one is what a visit costs, not the first that was read.
    return sorted(said)[(len(said) - 1) // 2][1] if said else None


def _spend_code(code):
    """"E:GBP_30_TO_40" as "GBP 30–40" and "E:THB_2000_UP" as "THB 2000+": the same in every language."""
    found = re.fullmatch(r"E:([A-Z]{3})_(\d+)_(?:TO_(\d+)|UP)", code) if isinstance(code, str) else None
    return found and f"{found[1]} {found[2]}" + (f"–{found[3]}" if found[3] else "+")


def _place_amenities(record):
    """Extract About/Amenities attribute groups (e.g. accessibility, parking) from record[100][1]."""
    out = {}
    for group in _at(record, 100, 1) or []:
        if not isinstance(group, list) or len(group) < 3:
            continue
        key = group[0]
        if not isinstance(key, str) or not key:
            continue
        items = [x[1].strip() for x in (group[2] or []) if isinstance(x, list) and len(x) > 1 and isinstance(x[1], str) and x[1].strip()]
        if items:
            out[key] = items
    return out


def _dated_hours(record):
    """Only explicit local dates. Holiday warnings are not confirmed opening times."""
    result = {}
    days = _at(record, 203, 0)
    if not isinstance(days, list):
        return result
    for entry in days[:7]:
        try:
            if not isinstance(entry, list) or len(entry) < 6 or not isinstance(entry[2], list):
                continue
            day = datetime(*entry[2]).date()
            if day.isoweekday() != entry[1] or len(entry[2]) != 3:
                continue
            key = day.isoformat()
            note = _at(entry, 6, 2)
            if note == 2:
                result[key] = {"status": "uncertain"}
            elif entry[4] == 1 or note == 1:
                if entry[5] == 2:
                    result[key] = {"status": "closed"}
                elif entry[5] == 1 and entry[3]:
                    intervals = []
                    for part in entry[3]:
                        opening, closing = part[1]
                        start, end = _minute(opening), _minute(closing)
                        if end == start != 0:
                            raise ValueError
                        intervals.append([start, end if end > start else end + 1440])
                    result[key] = {"status": "special", "intervals": intervals}
        except (IndexError, TypeError, ValueError, KeyError, OverflowError):
            continue
    return result


def _week_hours(record):
    """The ordinary hours by day. `hours` has all seven days. A week with a changed day does not tell that day's usual
    hours, so it gives `some_hours`, which can be shown but cannot prove that a place is closed."""
    lines = []
    for entry in _at(record, 203, 0) or []:
        try:
            if _at(entry, 6, 2) == 1 or entry[4] == 1:
                continue
            spans = []
            for part in entry[3] or [] if entry[5] == 1 else []:
                start, end = (_minute(x) for x in part[1])
                end = 1440 if end == start == 0 else end
                spans.append("-".join(f"{x // 60:02d}:{x % 60:02d}" for x in (start, end)))
            if entry[5] == 1 and not spans or entry[5] not in (1, 2):
                continue
            lines.append((entry[1], f"{_DAY_NAMES[entry[1] - 1]} {', '.join(spans) or 'closed'}"))
        except (IndexError, TypeError, ValueError, KeyError):
            continue
    text = " / ".join(text for _, text in sorted(lines))
    return {"hours" if sorted(day for day, _ in lines) == list(range(1, 8)) else "some_hours": text} if lines else {}


_DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _minute(parts):
    """Google leaves zeros out: [] is midnight, and a place that never closes runs from [] to []."""
    if not isinstance(parts, list) or len(parts) > 2 or any(type(x) is not int for x in parts):
        raise ValueError
    hour, minute = (parts + [0, 0])[:2]
    if not 0 <= hour <= 24 or not 0 <= minute < 60 or hour == 24 and minute:
        raise ValueError
    return hour * 60 + minute


def _place(record):
    feature, name = _at(record, 10), _at(record, 11)
    lat, lng = _at(record, 9, 2), _at(record, 9, 3)
    if not (isinstance(feature, str) and _FEATURE.fullmatch(feature) and name and lat is not None and lng is not None):
        return None
    pid = place_id(feature)
    # Google sends the id too. Two that differ mean the fields have moved.
    if _at(record, 78) not in (None, pid):
        return None
    rating, reviews = _at(record, 4, 7), _at(record, 4, 8)
    about = [text for n in (0, 1) if isinstance(text := _at(record, 32, n, 1), str)]
    price_range = _place_price_range(record)
    amenities = _place_amenities(record)
    return {
        **({"dated_hours": hours} if (hours := _dated_hours(record)) else {}),
        **_week_hours(record),
        "name": name, "address": forwards(_at(record, 39) or _at(record, 18)), "telephone": _at(record, 178, 0, 0),
        "lat": lat, "lng": lng, "feature": feature, "place_id": pid, "url": place_link(name, pid),
        "rating": rating if isinstance(rating, (int, float)) and 1 <= rating <= 5 else None,
        "reviews": reviews if isinstance(reviews, int) and reviews > 0 else None,
        **({"histogram": bins} if (bins := _parse_histogram(_at(record, 175, 3))) else {}),
        **_native_rating(_at(record, 175, 3), reviews),
        **({"price_range": price_range} if price_range else {}),
        **_photo_facts(record),
        **({"amenities": amenities} if amenities else {}),
        **({"about": about[-1]} if about else {}),
        **({"kinds": kinds} if (kinds := [k for k in _at(record, 13) or [] if isinstance(k, str)]) else {}),
        **({"site": site} if (site := _outside(_at(record, 7, 0))) else {}),
        **({"time_zone": zone} if isinstance(zone := _at(record, 30), str) else {}),
        **({"booking": pages} if (pages := [page for offer in _at(record, 75, 0, 0, 2) or []
                                            if (page := _outside(_at(offer, 1, 2, 0)))]) else {}),
    }


# Where the English list names a shop otherwise than its sign and the other platforms do: 屋馬燒肉 is "Umai" there.
SHOP_NAMES = {"TW": "zh-TW", "KR": "ko", "HK": "zh-HK", "TH": "th", "CN": "zh-CN", "VN": "vi"}


def search(query, near=None, *, lang="ja", country="jp", fetch=fetch_plain):
    """Places for one search, best first. `near` is {"lat", "lng"}: without it a short name often finds nothing."""
    view = (f"!4m8!1m3!1d2000!2d{near['lng']}!3d{near['lat']}!3m2!1i1024!2i768!4f13.1!7i10!10b1",) if near else ()

    def read():
        data = _read("/search", fetch, tbm="map", hl=lang, gl=country, q=query, **({"pb": view[0]} if view else {}))
        return [place for row in _at(data, 0, 1) or [] if (place := _place(_at(row, 14)))]
    return _known(["search", query, near and [near["lat"], near["lng"]], lang, country], _FACTS_S, fetch, read) or []


def place(pid, *, lang="ja", country="jp", fetch=fetch_plain):
    """The facts of one known place, or None."""
    feature = feature_id(pid)
    if not feature:
        raise ValueError("not a Google place id")
    return _known(["place", feature, lang, country], _FACTS_S, fetch, lambda: _place(
        _at(_read("/maps/preview/place", fetch, authuser=0, hl=lang, gl=country, pb=_place_pb(feature)), 6)))


def review_meta(feature, *, lang="ja", gl=None, fetch=fetch_plain):
    """Rating, review total, 1–5 star histogram and review topics from preview/place (no `sig` needed)."""
    if not (isinstance(feature, str) and _FEATURE.fullmatch(feature)):
        raise ValueError("not a Google Maps feature id")
    return _known(["meta-v3", feature, lang, gl], _FACTS_S, fetch, lambda: _read_meta(feature, lang, gl, fetch))


def _read_meta(feature, lang, gl, fetch):
    data = _read("/maps/preview/place", fetch, authuser=0, hl=lang, gl=_gl_for(lang, gl), pb=_place_pb(feature))
    record = _at(data, 6)
    rating, total = _at(record, 4, 7), _at(record, 4, 8)
    histogram = _parse_histogram(_at(record, 175, 3))
    topics = _parse_topics(_at(record, 153, 0))
    returned = _at(record, 10)
    if returned is not None and returned != feature:
        return {}
    out = _photo_facts(record)
    # A signed-out metadata response already includes the same branch's
    # dining range and contact details. Do not request the place twice.
    if returned == feature and _at(record, 78) in (None, place_id(feature)):
        if price := _place_price_range(record):
            out["price_range"] = price
        if phone := _at(record, 178, 0, 0):
            out["telephone"] = phone
        out.update(_week_hours(record))
        if dated := _dated_hours(record):
            out["dated_hours"] = dated
    if isinstance(rating, (int, float)) and 1 <= rating <= 5:
        out["rating"] = rating
    if isinstance(total, int) and total >= 0:
        out["reviews"] = total
    if histogram:
        out["histogram"] = histogram
    # A rating-only or empty metadata answer retains its previous facts/cache
    # shape. The histogram capture is only relevant when the provider supplied
    # that field, including partial or invalid vectors. The card integration
    # already diagnoses a missing native histogram without altering this DTO.
    if _at(record, 175, 3) is not None:
        out.update(_native_rating(_at(record, 175, 3), total,
                                  verified=returned == feature and _at(record, 78) in (None, place_id(feature))))
    if topics:
        out["topics"] = topics
    if spend := _place_price_range(record):
        out["price_range"] = spend
    return out


def reviews(
    feature,
    *,
    lang="ja",
    gl=None,
    sort="newest",
    page_size=10,
    include_meta=True,
    fetch=fetch_plain,
    post=_post_plain,
):
    """Fetch unauthenticated single-call review signals via `qv9Egd` (plain HTTP, no cookies, no `sig`).

    Used for candidate discovery/ranking signals only. Deeper signed-in review reading uses the
    browser envelope path in `domain/google_reviews.py` (no pagination loop or cookie handoff here).
    Reviewers' names, avatars and account ids are dropped.
    """
    if not (isinstance(feature, str) and _FEATURE.fullmatch(feature)):
        raise ValueError("not a Google Maps feature id")
    if sort not in REVIEW_SORTS:
        raise ValueError(f"unknown review sort: {sort}")
    payload = [
        [[feature], None, None, None, None, [None, None, None, [[1], [3]]]],
        [max(1, min(int(page_size), 20)), ""],
        None,
        None,
        [None, None, None, None, None, None, 81],
        None,
        None,
        [None, 1, 1, None, 1, None, 1, None, None, None, None, [1, 1, None, [[1]]]],
        None,
        None,
        [3, 1, None, None, None, [2]],
        None,
        [REVIEW_SORTS[sort]],
    ]
    data = _read_batch("qv9Egd", payload, post, hl=lang, gl=_gl_for(lang, gl))
    seen, items = set(), []
    for raw in _at(data, 2) or []:
        parsed = _parse_review(raw)
        if parsed and parsed["review_id"] not in seen:
            seen.add(parsed["review_id"])
            items.append(parsed)
    result = {
        "items": items,
        "sort": sort,
        "language": lang,
    }
    if include_meta:
        try:
            meta = review_meta(feature, lang=lang, gl=gl, fetch=fetch)
        except Exception as error:
            if refusal(error)[0]:
                raise
            meta = {}
        result = {**meta, **result}
    return result


def reviews_union(
    feature,
    *,
    lang="ja",
    country=None,
    extra_langs=None,
    target=UNION_TARGET,
    max_calls=UNION_MAX_CALLS,
    include_meta=True,
    fetch=fetch_plain,
    post=_post_plain,
):
    """Union of signed-out qv9Egd sort/language variants for one chosen place.

    Batches run in parallel: the four sorts in the local language, then
    `relevant` in each extra language. Stops once `target` unique reviews
    are held, a batch adds fewer than 2, or `max_calls` is reached. Only
    for a place the user already chose; candidate ranking stays one call
    per place. Reviewer identity is dropped by `_parse_review` as usual.
    """
    if not (isinstance(feature, str) and _FEATURE.fullmatch(feature)):
        raise ValueError("not a Google Maps feature id")
    if extra_langs is None:
        extra_langs = union_langs(lang, country)
    # Relevant subsets yield most; extreme sorts in extra languages only
    # run when the target is still unmet, so hot places save those calls.
    batches = [
        [(sort, lang) for sort in ("relevant", "newest", "highest", "lowest")],
        [("relevant", extra) for extra in extra_langs if extra != lang],
        [
            (sort, extra)
            for extra in extra_langs[:2]
            if extra != lang
            for sort in ("highest", "lowest")
        ],
    ]
    seen, items, variants, calls = set(), [], [], 0
    for batch in batches:
        batch = batch[: max(0, max_calls - calls)]
        if not batch or len(items) >= target:
            break
        def one(variant):
            sort, variant_lang = variant
            return reviews(feature, lang=variant_lang, sort=sort,
                           include_meta=False, fetch=fetch, post=post)
        with ThreadPoolExecutor(max_workers=len(batch)) as pool:
            futures = [pool.submit(one, variant) for variant in batch]
            results = []
            for future in futures:
                try:
                    results.append(future.result())
                except Exception as error:
                    if refusal(error)[0]:
                        raise
                    results.append(None)
        calls += len(batch)
        added = 0
        for (sort, variant_lang), result in zip(batch, results):
            new = 0
            for item in (result or {}).get("items", []):
                if item["review_id"] not in seen:
                    seen.add(item["review_id"])
                    items.append(item)
                    new += 1
            added += new
            variants.append({"sort": sort, "language": variant_lang, "new": new,
                             **({} if result is not None else {"failed": True})})
        if added < 2:
            break
    result = {
        "items": items,
        "union": {
            "calls": calls,
            "unique": len(items),
            "target": target,
            "variants": variants,
            "sample": "extreme_sorts_language_subsets",
            "rating_basis": "histogram_only",
        },
    }
    if include_meta:
        try:
            meta = review_meta(feature, lang=lang, fetch=fetch)
        except Exception as error:
            if refusal(error)[0]:
                raise
            meta = {}
        result = {**meta, **result}
    return result


def reviews_newest(
    feature,
    *,
    lang="ja",
    gl=None,
    limit=NEWEST_TARGET,
    include_meta=True,
    fetch=_fetch_uncached,
):
    """Newest signed-out reviews from Google Search's GetLocalBoqProxy feed.

    Pages with an in-memory continuation token until `limit` unique reviews
    or `NEWEST_MAX_PAGES`. Tokens are never returned or stored. Candidate
    ranking stays on the one-call Maps `reviews()` path.
    """
    if not (isinstance(feature, str) and _FEATURE.fullmatch(feature)):
        raise ValueError("not a Google Maps feature id")
    limit = max(1, min(int(limit), NEWEST_TARGET * NEWEST_MAX_PAGES))
    seen, items, token, calls = set(), [], "", 0
    page_size = min(NEWEST_PAGE_SIZE, limit)
    while len(items) < limit and calls < NEWEST_MAX_PAGES:
        raw_items, token = _read_boq(
            feature, lang=lang, gl=gl, sort="newest", page_size=page_size,
            token=token, fetch=fetch)
        calls += 1
        added = 0
        for raw in raw_items:
            parsed = _parse_boq_review(raw)
            if parsed and parsed["review_id"] not in seen:
                seen.add(parsed["review_id"])
                items.append(parsed)
                added += 1
                if len(items) >= limit:
                    break
        if not token or added == 0:
            break
    result = {
        "items": items,
        "sort": "newest",
        "language": lang,
        "newest": {
            "calls": calls,
            "unique": len(items),
            "target": limit,
            "sample": "newest",
            "rating_basis": "histogram_only",
        },
        "union": {
            "calls": calls,
            "unique": len(items),
            "target": limit,
            "sample": "newest",
            "rating_basis": "histogram_only",
        },
    }
    if include_meta:
        try:
            meta = review_meta(feature, lang=lang, gl=gl, fetch=fetch)
        except Exception as error:
            if refusal(error)[0]:
                raise
            meta = {}
        result = {**meta, **result}
    return result


def reviews_chosen(
    feature,
    *,
    lang="ja",
    country=None,
    include_meta=True,
    ahead=False,
    fetch=_fetch_uncached,
    post=_post_plain,
):
    """Chosen-place reviews: newest HTTP pages first, sort/language union if that feed is empty.

    `ahead`: nothing is waited for yet, so these 4 s start before the quick requests that wait for their turn."""
    try:
        with web.ahead() if ahead else nullcontext():
            found = reviews_newest(feature, lang=lang, include_meta=include_meta, fetch=fetch)
        if found.get("items"):
            return found
    except Exception as error:
        if refusal(error)[0]:
            raise
    return reviews_union(feature, lang=lang, country=country, include_meta=include_meta, fetch=fetch, post=post)


def highlights(feature, *, fetch=fetch_plain):
    """The few review lines Google shows on a place, with their stars. Writers' names are not kept."""
    data = _read("/maps/preview/place", fetch, authuser=0, hl="ja", gl="jp", pb=f"!1m1!1s{feature}")
    found = []
    for row in _at(data, 6, 31, 1) or []:
        text, stars = _at(row, 1), next((n for n in (_at(row, 8), _at(row, 9)) if n in (1, 2, 3, 4, 5)), None)
        if isinstance(text, str) and text.strip('" '):
            found.append({"rating": stars, "excerpt": text.strip('" ')})
    return found
