"""Shared price, text, timestamp, and media helpers for normalized restaurant records."""
from datetime import datetime, timezone
import html as htmlmod
import re
from urllib.parse import unquote

from tabetai.domain.platforms import DEFAULT, GUEST_PHOTOS


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 Z format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def clean_html(text: str | None) -> str:
    """Strip HTML tags, unescape entities, and collapse whitespace."""
    return re.sub(r"\s+", " ", htmlmod.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


_PREFECTURE = re.compile(r"(?:東京都|北海道|京都府|大阪府|[一-龥]{2,3}県)")


def join_address(region, city, street) -> str | None:
    """One Japanese address. Some pages repeat the prefecture and city inside the later parts."""
    region, city, street = (re.sub(r"\s+", " ", str(part or "")).strip() for part in (region, city, street))
    region = {"京都": "京都府", "大阪": "大阪府", "東京": "東京都"}.get(region, region)
    if _PREFECTURE.match(street):
        return street
    return (city if _PREFECTURE.match(city) else region + city) + street or None


_BACKWARDS = re.compile(r"(\d+(?:之\d+)?號)(?:, *No\. *\d+號)?(\D.*?[路街道巷弄段])((?:[^路街道巷弄段]{1,4}里)?)(\w{1,3}[區鄉鎮市])(\w{2}[市縣])(?:台灣)? *(\d{3,6})?")


def forwards(address):
    """A Taiwanese address that Google gives from the number up: 42號中山一路東坡里新興區高雄市800."""
    if not (found := _BACKWARDS.fullmatch(address or "")):
        return address
    number, street, village, district, city, code = found.groups()
    return f"{code or ''}{city}{district}{village}{street}{number}"


def budget_low(b):
    """The first price in a budget text. Platforms write JPY 6,000, ¥6,000 or 6,000円.

    A range from zero gives its upper end, as Tabelog writes it."""
    m = re.search(r"(?:JPY\s*|[¥￥])([1-9][\d,]*)|(?<![\d,])([1-9][\d,]*)\s*円", b or "")
    return int((m.group(1) or m.group(2)).replace(",", "")) if m else None

def budget_midpoint(b):
    """Average-spend estimate from a budget text: midpoint of the range
    (¥3,000～¥3,999 -> 3500), or the single price when only one is given."""
    nums = [int((a or c).replace(",", "")) for a, c in
            re.findall(r"(?:JPY\s*|[¥￥])([1-9][\d,]*)|(?<![\d,])([1-9][\d,]*)\s*円", b or "")]
    if not nums:
        return None
    return round((min(nums) + max(nums)) / 2) if len(nums) > 1 else nums[0]

def smoking_status(info=None, r=None):
    """'non' / 'separated' / 'allowed' / None from the shop's smoking
    field and remarks. Never guess from absence."""
    info, r = info or {}, r or {}
    text = " ".join(str(x) for x in (info.get("non_smoking"), info.get("remarks"),
                                     r.get("non_smoking")) if x)
    if re.search(r"分煙|分烟|吸煙區|吸烟区|喫煙スペース|smoking area", text, re.I):
        return "separated"
    if re.search(r"喫煙可|吸煙可|可吸煙|可以吸煙|吸烟可|可吸烟|smoking allowed", text, re.I):
        return "allowed"
    if re.search(r"全席禁煙|全面禁煙|全店禁煙|全店禁菸|禁煙|禁菸|禁烟|non-?smoking|no smoking", text, re.I):
        return "non"
    return None


def phone_number(text):
    """The number, or None for a note such as +81-不明の為情報お待ちしております."""
    return text if len(re.findall(r"\d", str(text or ""))) >= 6 else None


def stated_price(row, info):
    """What the platform itself says a meal costs, once: "10 / 10" and "10 - 10" are one price."""
    text = next((x for x in (info.get("price_text"), row.get("price_text"), info.get("price_range"), row.get("price_range"),
                             (info.get("google") or {}).get("price_range"))
                 if isinstance(x, str) and x.strip()), "")
    text = re.sub(r"([\d,]+(?:\s*[-–]\s*[\d,]+)?)\s*(?:baht|บาท)", r"THB \1", text)
    text = re.sub(r"([\d,]+(?:\s*[-–]\s*[\d,]+)?)\s*KRW", r"₩\1", text)
    text = re.sub(r"มากกว่า\s*", "> ", re.sub(r"ต่ำกว่า\s*", "< ", text))
    text = " / ".join(dict.fromkeys(x.strip() for x in text.split(" / ")))
    same = re.fullmatch(r"(\D*)([\d,]+)\s*[-–]\s*\D*([\d,]+)", text)
    return (same[1] + same[2] if same and same[2] == same[3] else text) or None


_MENU_PRICE = re.compile(r"(₩|NT\$|HK\$|US\$|\$|€|£|THB )\s*([\d,]+(?:\.\d+)?)")


def menu_price_range(info):
    """The middle half of the prices on a menu in another currency than the yen, or None below four prices.

    A soda and a platter for four are left out at the ends. A dish may serve two, so this never says what a guest pays."""
    found = [match.groups() for item in info.get("menu") or ()
             if (match := _MENU_PRICE.fullmatch(str(item.get("price_text") or item.get("price") or "").strip()))]
    signs = {sign for sign, _ in found}
    if len(found) < 4 or len(signs) != 1:
        return None
    prices = sorted((float(number.replace(",", "")), number) for _, number in found)
    low, high = prices[len(prices) // 4][1], prices[-1 - len(prices) // 4][1]
    return signs.pop() + (low if low == high else f"{low}–{high}")


def is_basement(address):
    """Basement floor from an address: B1F, Ｂ２Ｆ, 地下1階."""
    return bool(re.search(r"[BＢ]\s*\d+\s*[FＦ階]|地下\s*\d+\s*[階FＦ]", address or ""))

def seat_count(info=None, r=None):
    """Total seats from the shop's seats field (e.g. 8席, 席数 20)."""
    info, r = info or {}, r or {}
    text = " ".join(str(x) for x in (info.get("seats"), r.get("seats")) if x)
    nums = [int(n) for n in re.findall(r"(\d+)\s*(?:席|seats?)", text, re.I)]
    return sum(nums) if len(nums) > 1 else (nums[0] if nums else None)


def filter_budget_range(rows: list[dict], *, budget_min: int | None = None,
                        budget_max: int | None = None, meal: str | None = None) -> list[dict]:
    """Filter normalized search rows by per-person budget_min/budget_max."""
    if budget_min is None and budget_max is None:
        return rows
    out = []
    for r in rows:
        val = (
            r.get("budget_lunch_low") or budget_low(r.get("budget_lunch"))
            if meal == "lunch"
            else budget_low(r.get("budget_dinner")) or r.get("budget_lunch_low") or budget_low(r.get("budget_lunch"))
        )
        if val is not None:
            if budget_min is not None and val < budget_min:
                continue
            if budget_max is not None and val > budget_max:
                continue
        out.append(r)
    return out


def sort_by_low_price(rows: list[dict]) -> list[dict]:
    """Sort normalized search rows ascending by lowest known dinner/lunch budget."""
    return sorted(
        rows,
        key=lambda r: (
            budget_low(r.get("budget_dinner"))
            or r.get("budget_lunch_low")
            or budget_low(r.get("budget_lunch"))
            or 10**9
        ),
    )


def _photo_key(u):
    """Photo dedup key: size variants of one image share the filename hash
    (e.g. 640x640_rect_<hash> and 150x150_square_<hash>)."""
    m = re.search(r"(?:_|/)([0-9a-f]{16,})\.jpg", u or "")
    if m:
        return m.group(1)
    folder, _, name = (u or "").rpartition("/")
    # Some sites name every photo alike and tell them apart by folder: .../abc/l.jpg, .../8e/caption.jpg?w=300
    return folder if re.match(r"(?:o|l|ls|m|ms|s|ss|\d+s|caption)\.jpg(?:[?]|$)", name) else re.sub(r"\?w=\d+$", "", name)


def _dedup_photos(urls, exclude=()):
    seen = {_photo_key(u) for u in exclude if u}
    out = []
    for u in urls:
        if u and _photo_key(u) not in seen:
            seen.add(_photo_key(u)); out.append(u)
    return out


def by_guest(url):
    """Whether the address says that a guest posted this photo. A resized copy holds the address inside its own."""
    return any(mark in unquote(url or "") for mark in GUEST_PHOTOS)


def restaurant_photos(info, fallback=None):
    """Ordered, unique photos of one restaurant from the pages it keeps itself, never from a review.

    Every photo of a card passes here. A platform that names the uploader is filtered in its adapter.
    `fallback` is the cover in a list. Covers may be a guest's, so they only follow, up to five photos."""
    own = _dedup_photos(url for url in (info.get("hero_photo_url"), *(info.get("hero_photo_urls") or ()),
                                        *(info.get("additional_photo_urls") or ())) if not by_guest(url))
    if len(own) < 5:
        covers = _dedup_photos((url for url in (fallback, info.get("photo_url"), *(info.get("cover_urls") or ()))
                                if url and not by_guest(url)), exclude=own)
        own += covers[:5 - len(own)]
    return own


def small_photo(url):
    """The site's own 320 px copy, for photos shown at 120 px or less."""
    if (url or "").startswith("https://tblg.k-img.com/"):
        return url.replace("/640x640_rect_", "/320x320_rect_")
    if (url or "").startswith("https://resizer.otstatic.com/"):
        return url.replace("width=640&height=360", "width=320&height=180")
    return url


def card_photos(info, fallback=None):
    """The files one card embeds: a large main photo, then small ones."""
    photos = restaurant_photos(info, fallback)[:5]
    return photos[:1] + [small_photo(url) for url in photos[1:]]


LARGE_PARTY_PEOPLE = 9


def large_party_feedback(people, slots):
    """9+ people: recommend phoning first -- feedback, not a ban.

    Verified 2026-12-22: Tabelog's owner support tells restaurants to
    raise their own online-booking party cap (multi-table bookings,
    earlier cutoffs for 10+), and course party ranges on the site run
    to 20/25/30 people. The cap is per restaurant / course / seat type,
    so 9+ is never hard-rejected here, but phoning is the recommended
    route (banquet/private-room terms negotiate better by phone): the
    agent suggests calling up front, and only books online when the
    user prefers it and slots exist. If none do, the agent tells the
    user this restaurant does not take
    that party size online and suggests phoning / a banquet plan --
    never silently splitting into multiple bookings.
    """
    if not people or people < LARGE_PARTY_PEOPLE:
        return None
    return {
        "large_party": True, "people": people,
        "platform_cap": None,
        "cap_is_per_restaurant": True,
        "online_slots_found": bool(slots),
        "recommend_phone_first": True,
        "action": ("recommend_phone_first_online_slots_available" if slots else
                   "tell_user_no_online_slots_for_party_size_suggest_phone_or_banquet"),
        "note": ("For 9+ people, recommend phoning the restaurant first "
                 "(give the number) -- banquet/private-room terms, table "
                 "layout, and cancellation terms negotiate better by "
                 "phone. Tabelog has no fixed 9-person platform limit; "
                 "each restaurant/course sets its own online party cap, "
                 "so if the user prefers online booking and slots exist, "
                 "book online as usual. No slots for this size means "
                 "this restaurant does not take it online -- suggest "
                 "phoning or a banquet/private-room plan, offer a "
                 "bookable alternative, and never split into multiple "
                 "bookings without explicit user approval."),
    }


def no_rating_yet(row, info):
    """The Tabelog page was read and gives no rating, which is not the same as a rating that was not found."""
    return bool((row.get("provider") or DEFAULT) == DEFAULT and info.get("name") and not info.get("_enrich_failed")
                and not row.get("rating") and not info.get("rating"))
