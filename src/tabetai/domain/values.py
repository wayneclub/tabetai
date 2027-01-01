"""Shared price, text, timestamp, and media helpers for normalized restaurant records."""
from datetime import datetime, timezone
import html as htmlmod
import math
import re
from urllib.parse import unquote, urlsplit, parse_qs

from tabetai.domain.platforms import DEFAULT, GUEST_PHOTOS
from tabetai.domain.spend import normalize_price
from tabetai.domain.street_address import local_line, street_evidence


def venue_labels(row, info):
    """Resolve display fields once for both translation and presentation."""
    area, separator, genre = str(row.get("area_genre") or "").partition("/")
    categories = info.get("categories") or row.get("categories") or []
    category = categories if isinstance(categories, str) else next(
        (value for value in categories if isinstance(value, str) and value.strip()), "")
    kind = genre.strip() or row.get("cuisine") or info.get("cuisine") or category
    locality = area.strip() if separator else row.get("station") or ""
    return locality, str(kind).strip()


def venue_address(row, info):
    """Only a matched Maps place may fill a missing platform address."""
    google = info.get("google") or row.get("google") or {}
    address = next((value for value in (info.get("address"), row.get("address"), google.get("address"))
                    if isinstance(value, str) and value.strip()), None)
    # Some translated listings keep the street but replace the locality and omit
    # the postcode. Retain branch units and never substitute a different street.
    local = google.get("address")
    if address and google.get("place_id") and isinstance(local, str):
        street, _, locality = address.partition(",")
        if (re.fullmatch(r"[一-龥 ]+", locality) and re.search(r"[A-Za-z]", street)
                and not re.search(r"[樓層室店舖號]", locality)
                and not re.search(r"[一-龥]", local)
                and street_evidence(street, local.partition(",")[0]) is True):
            return local
        return local_line(address, local)
    return address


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
    observation = normalize_price({"budget_lunch": b}, "JP", "lunch", DEFAULT)
    return round(observation.estimate) if observation.estimate is not None else None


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
_CODED_PRICE = re.compile(r"([\d,]+(?:\.\d+)?)\s*(KRW|TWD|HKD|USD|EUR|GBP|THB)")  # "9,500 KRW" on Kakao
_CODE_SIGNS = {"KRW": "₩", "TWD": "NT$", "HKD": "HK$", "USD": "US$", "EUR": "€", "GBP": "£", "THB": "THB "}


def _menu_price(item):
    text = str(item.get("price_text") or item.get("price") or "").strip()
    if match := _MENU_PRICE.fullmatch(text):
        return match.groups()
    match = _CODED_PRICE.fullmatch(text)
    return (_CODE_SIGNS[match[2]], match[1]) if match else None


def menu_price_range(info):
    """The middle half of the prices on a menu in another currency than the yen, or None below four prices.

    A soda and a platter for four are left out at the ends. A dish may serve two, so this never says what a guest pays."""
    found = [price for item in info.get("menu") or () if (price := _menu_price(item))]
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
        period = meal or ("dinner" if r.get("budget_dinner") else "lunch")
        price = normalize_price(r, "JP", period, r.get("provider") or DEFAULT)
        if price.overlaps(budget_min, budget_max):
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
    if u.startswith("https://img1.kakaocdn.net/cthumb/"):
        u = parse_qs(urlsplit(u).query).get("fname", [u])[0]
    if u.startswith("https://search.pstatic.net/common/?"):
        original = parse_qs(urlsplit(u).query).get("src")
        if original:
            u = original[0]
    if ".orstatic.com/" in u:
        return re.sub(r"(?<=[0-9A-F]{12})(?:mx|lv)\.jpg$", ".jpg", u)
    if "googleusercontent.com/" in u:
        return u.split("=w", 1)[0]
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


def venue_branch(row, info):
    """Only split an unstructured suffix when the linked map agrees."""
    branch = row.get("branch_name") or info.get("branch_name")
    if isinstance(branch, str) and branch.strip():
        return branch.strip()
    google = info.get("google") or {}
    if not row.get("branch_id") or not google.get("place_id") or google["place_id"] != row.get("google_place_id"):
        return ""
    parts = re.split(r"\s+[-–—]\s*", row.get("name") or "", maxsplit=1)
    if len(parts) == 2 and all(parts):
        query = parse_qs(urlsplit(google.get("url") or "").query)
        if query.get("query_place_id") == [google["place_id"]] and query.get("query") == [" ".join(parts)]:
            return parts[1]
    return ""


def card_menu_items(info, limit=10):
    """Do not present menu documents as dishes or count them against the preview."""
    if info.get("menu_hints_only") or info.get("menu_source") in ("popular_dishes","booking_upgrades"):
        return []
    items = (info.get("lunch_menu") or []) + (info.get("menu") or [])
    result = []
    for item in items:
        if (not isinstance(item, dict) or not item.get("name") or item in result
                or item.get("source") in ("menu_link","menu_file","document","booking_upgrade","dish_hint","review","section")
                or (item.get("files") and item.get("url") in (info.get("menu_files") or []))):
            continue
        result.append(item)
        if limit is not None and len(result) >= limit:
            break
    return result


_MENU_TEXT_FIELDS = ("name", "name_original", "section", "category", "menu", "description", "desc", "summary", "menu_description", "channel", "price_qualifier", "availability",
                     "description_original", "desc_original", "price_text", "price_original",
                     "price_currency_status", "currency", "source", "source_url", "meal", "variant",
                     "price_min", "price_max", "discounted_price_text", "variant_group", "section_note",
                     "section_original", "description_source", "source_item_id", "photo_url", "menu_updated",
                     "source_locale", "translation_locale", "name_translation", "description_translation",
                     "category_original", "category_translation", "variant_original", "variant_translation",
                     "channel_original", "availability_original", "price_qualifier_original")
_MENU_NUMBER_FIELDS = ("price", "price_jpy", "price_min", "price_max", "discounted_price", "menu_book_order")


_SOURCE_MENU_LABEL = re.compile(
    r"(?i)\b(?:spicy|mild|vegetarian|vegan|gluten[- ]free|allergens?|contains|not spicy|not vegetarian)\b|"
    r"微辣|中辣|大辣|特辣|不辣|辣味|全素|純素|纯素|素食|蛋奶素|五辛|含有|"
    r"辛口|辛い|ベジタリアン|ヴィーガン|アレルギー|매운|맵지|채식|비건|알레르기")


def menu_source_annotations(item):
    """Extract the exact source phrase, not an inferred dietary classification."""
    result = []
    for key in ("name_original", "name", "description_original", "description", "desc", "section_note"):
        if key in ("description_original", "description", "desc") and item.get("description_source") in ("ai_mate_desc", "recommend_reasons"):
            continue
        value = item.get(key)
        if not isinstance(value, str) or not _SOURCE_MENU_LABEL.search(value):
            continue
        # Preserve the enclosing phrase (including negation and qualifications).
        # If it is too long, keep the full original description separately.
        for phrase in re.split(r"[;；\n]", value):
            phrase = phrase.strip()
            if 0 < len(phrase) <= 300 and _SOURCE_MENU_LABEL.search(phrase):
                if not any(v["text"] == phrase for v in result):
                    result.append({"field": key, "text": phrase})
    return result[:20]


def menu_record(item):
    """Copy bounded source menu fields, never infer price, ingredients or dietary claims."""
    if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"].strip():
        return {}
    out = {}
    for key in _MENU_TEXT_FIELDS:
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            limit = 1000 if key == "source_url" else 600 if key in ("description", "desc", "summary", "description_original", "desc_original", "description_translation") else 250
            out[key] = value.strip()[:limit]
    for key in _MENU_NUMBER_FIELDS:
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            out[key] = value.strip()[:250]
        elif isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            out[key] = value
    for key in ("serving", "sold_out"):
        if isinstance(item.get(key), bool):
            out[key] = item[key]
    for key in ("notes", "notes_original", "notes_translation", "translation_fields", "dietary_labels", "labels", "tags", "allergens", "source_tags", "recommend_reasons"):
        value = item.get(key)
        values = value if isinstance(value, list) else [value]
        notes = [v.strip()[:300] for v in values[:30] if isinstance(v, str) and v.strip()]
        if notes:
            out[key] = list(dict.fromkeys(notes))
    for key in ("variations", "options", "choices"):
        values = item.get(key)
        if not isinstance(values, list):
            continue
        variants = []
        for value in values[:50]:
            if isinstance(value, str) and value.strip():
                variants.append(value.strip()[:300])
            elif isinstance(value, dict):
                entry = {k: v.strip()[:250] if isinstance(v, str) else v for k, v in value.items()
                         if k in ("name", "price", "price_original", "price_text", "currency", "price_jpy", "price_currency_status",
                                  "price_min", "price_max", "price_qualifier", "price_qualifier_original", "description", "group")
                         and isinstance(v, (str, int, float)) and not isinstance(v, bool)
                         and (not isinstance(v, float) or math.isfinite(v))}
                if entry:
                    # Preserve explicitly attested nested language separately;
                    # null/invalid means unknown, not the parent item's locale.
                    if "source_locale" in value:
                        declared=value["source_locale"]
                        entry["source_locale"]=declared.strip()[:250] if isinstance(declared,str) and declared.strip() else None
                    variants.append(entry)
        if variants:
            out[key] = variants
    if not out.get("currency") and not out.get("price_jpy") and not out.get("price_currency_status"):
        price = out.get("price_text") or out.get("price")
        if price is not None:
            text = str(price)
            if re.fullmatch(r"\s*[$¥₩]?\s*\d[\d,.]*(?:\s*[-–～|]\s*\d[\d,.]*)*\s*", text):
                out["price_currency_status"] = "symbol_only" if any(c in text for c in "$¥₩") else "not_stated"
    if not out.get("section") and out.get("category"):
        out["section"] = out["category"]
    if not (out.get("description") or out.get("desc") or out.get("description_original")) and out.get("menu_description"):
        out["description"] = out["menu_description"]
    if annotations := menu_source_annotations(out):
        out["source_annotations"] = annotations
    return out


def full_menu_items(info):
    """All source menu rows, including drinks, distinct from the card preview limit."""
    records = []
    if info.get("menu_hints_only") or info.get("menu_source") in ("popular_dishes","booking_upgrades"):
        return records
    primary = info.get("menu") or []
    for group in ("menu", "lunch_menu", "drink_menu", "supplemental_menu"):
        values = info.get(group) or []
        if not isinstance(values, list):
            continue
        for item in values:
            if group == "lunch_menu" and item in primary:
                continue
            if not isinstance(item, dict) or item.get("source") in ("menu_link","menu_file","document","booking_upgrade","dish_hint","review","section") or (item.get("files") and item.get("url") in (info.get("menu_files") or [])):
                continue
            if row := menu_record(item):
                row["menu_group"] = group
                if row.get("source") == "official_menu" and row.get("source_url"):
                    row["source_provider"] = "official"
                elif provider := info.get("menu_provider") or info.get("provider"):
                    row["source_provider"] = provider
                if not row.get("source_url"):
                    source=info.get("menu_source_url") or (info.get("url") if not info.get("menu_provider") else None)
                    if isinstance(source,str): row["source_url"]=source
                records.append(row)
    return records


def menu_description(item):
    """Use identical text for translation keys and visible menu details."""
    desc = item.get("summary") or item.get("desc") or item.get("description")
    if isinstance(desc, str) and item.get("description_source") in ("ai_mate_desc", "recommend_reasons"):
        desc = "AI: " + desc
    original = item.get("name_original")
    status = "Sold out (source)" if item.get("sold_out") is True else "Not serving (source)" if item.get("serving") is False else None
    parts = [item.get("section"), status, original if original != item.get("name") else None,
             item.get("section_note"), desc, item.get("description_original")]
    if item.get("discounted_price") or item.get("discounted_price_text"):
        discount = item.get("discounted_price_text") or item["discounted_price"]
        parts.append(str(discount))
    for key in ("notes", "dietary_labels", "labels", "tags", "allergens", "source_tags"):
        values = item.get(key)
        parts.extend(values if isinstance(values, list) else [values])
    for key in ("options", "choices", "variations"):
        values = item.get(key)
        for option in values if isinstance(values, list) else [values]:
            if isinstance(option, dict):
                name = option.get("name") or ""
                price = option.get("price_text") or option.get("price") or option.get("price_jpy") or ""
                option = " ".join(str(v) for v in (name, price, option.get("description")) if v)
            parts.append(option)
    return " · ".join(dict.fromkeys(v.strip() for v in parts if isinstance(v, str) and v.strip()))


def eligible_photo(url):
    if not isinstance(url, str) or not url or by_guest(url):
        return False
    source = unquote(url).split("?fname=")[-1].split("?")[0].split("=w")[0]
    if re.search(r"/(?:menus|logos|avatars)/|/(?:logo|menu[-_]board|placeholder)\.(?:png|jpe?g|webp)$", source, re.I):
        return False
    return True


def restaurant_photos(info, fallback=None):
    """Ordered, unique photos of one restaurant from the pages it keeps itself, never from a review.

    Every photo of a card passes here. A platform that names the uploader is filtered in its adapter.
    `fallback` is the cover in a list. Covers may be a guest's, so they only follow, up to five photos."""
    # Some catalogs call the entire package gallery menu_photos, including
    # plated meals. Honor explicit board classifications in that case.
    boards = {_photo_key(u) for u in info.get("menu_board_urls", info.get("menu_photos")) or ()
              if isinstance(u, str)}
    for field in ("dish_photos", "food_photo_urls"):
        boards.difference_update(_photo_key(u) for u in info.get(field) or () if isinstance(u, str))

    def usable(url):
        return eligible_photo(url) and _photo_key(url) not in boards

    own = _dedup_photos(url for url in (info.get("hero_photo_url"), *(info.get("hero_photo_urls") or ()),
                                        *(info.get("additional_photo_urls") or ())) if usable(url))
    if len(own) < 5:
        covers = _dedup_photos((url for url in (fallback, info.get("photo_url"), *(info.get("cover_urls") or ()))
                                if usable(url)), exclude=own)
        own += covers[:5 - len(own)]
    return own


def photo_source_limit(url):
    """Manager uploads on this host are original PNGs with no size selector."""
    return (4 if url.startswith("https://ugc-images.catchtable.co.kr/shop/manager/images/") else 1) * 1024 * 1024


def small_photo(url):
    """The site's own 320 px copy, for photos shown at 120 px or less."""
    if (url or "").startswith("https://dynamic-media-cdn.tripadvisor.com/"):
        return url.replace("?w=800&h=500", "?w=300&h=300")
    if (url or "").startswith("https://tblg.k-img.com/"):
        return url.replace("/640x640_rect_", "/320x320_rect_")
    if (url or "").startswith("https://resizer.otstatic.com/"):
        return url.replace("width=640&height=360", "width=320&height=180")
    return url


def hero_photo(url):
    """Use known full-width derivatives only on hosts that actually serve them."""
    if url.startswith("https://dynamic-media-cdn.tripadvisor.com/"):
        return url.replace("?w=300&h=300", "?w=800&h=500")
    if re.fullmatch(r"https://s3-media\d+\.fl\.yelpcdn\.com/bphoto/[\w-]+/l\.jpg", url):
        return url[:-5] + "o.jpg"
    return url


def photo_link(url):
    """Open a larger copy without charging its bytes to the inline carousel."""
    if url.startswith("https://dynamic-media-cdn.tripadvisor.com/"):
        return url.replace("?w=800&h=500", "?w=1600&h=1000")
    return url


def card_photos(info, fallback=None):
    """All hero slides occupy the same width. Reserve thumbnails for compact cards."""
    return [hero_photo(url) for url in restaurant_photos(info, fallback)[:5]]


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
                 "phone. There is no fixed 9-person platform limit; "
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
