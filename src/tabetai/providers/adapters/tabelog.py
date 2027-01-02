"""Read-only Tabelog transport, parsers, and catalog adapter."""
import argparse
import html as htmlmod
from html.parser import HTMLParser
import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError

from tabetai.providers.geography.profile_locality import tabelog_postal
from tabetai.ports.catalog import SearchQuery, VenueCatalog
from tabetai.providers.transport import plain
from tabetai.providers.transport.http import client
from tabetai.domain.awards import latest, with_text_honours
from tabetai.domain.context_evidence import native_locality, native_menu_title
from tabetai.domain.platforms import facts
from tabetai.domain.cuisines import DRINK_PLACES, cuisine_id
from tabetai.domain.ranking import _genre_tokens, course_meal
from tabetai.domain.signals import _ayce_info, _online_booking
from tabetai.providers.adapters.course_terms import terms
from tabetai.providers.geography.tabelog_areas import AREA_PATHS, LANDMARKS, area_path, landmark_info  # noqa: F401
from tabetai.domain.seat_sale import unlisted_reason
from tabetai.domain.seat_days import iso_days
from tabetai.domain.menu_fields import source_row_key
from tabetai.domain.values import _dedup_photos, budget_low, card_photos, filter_budget_range, phone_number, restaurant_photos, sort_by_low_price

BASE = "https://tabelog.com"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
_ACCEPT_LANG = {"tw": "zh-TW", "cn": "zh-CN", "kr": "ko", "th": "th", "en": "en"}


def fetch(url, locale="tw"):
    return client.fetch(url, {"User-Agent": UA,
                              "Accept-Language": _ACCEPT_LANG.get(locale, "en")})


def clean(s):
    return re.sub(r"\s+", " ", htmlmod.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()

def rst_id(url):
    m = re.search(r"/(\d{6,})/?$", (url or "").split("?")[0])
    return m.group(1) if m else None

def booking_url(url, locale="tw"):
    """Official booking entry: the mobile restaurant page (s.tabelog.com),
    which contains the online reservation flow. When logged out it redirects
    to Tabelog's official login page (LINE/Google/Apple etc. SSO)."""
    m = re.search(r"tabelog\.com/(?:tw/|en/|kr/|cn/|th/)?(.+?)/?$", url or "")
    if not m:
        return None
    return f"https://s.tabelog.com/{locale}/{m.group(1)}/"

# Area-code paths (verified against page titles): narrow by path so a keyword
# search does not mix in same-named restaurants elsewhere (e.g. searching the
# Ginza keyword also matches "Ginza" restaurants in Sapporo/Kumamoto).
# Keys are accepted input aliases in several languages.
# ---------- search ----------

def _honours(html, where):
    """The awards shown as badges in one part of a page. The badge class is the same in every language."""
    badges = re.findall(rf'class="[^"]*{where}[^"]*"(?:(?!</a>).){{0,900}}?c-badge-(award|hyakumeiten)--(\d{{4}})([a-z]*)',
                        html, re.S)
    return latest([("tabelog_award", name, int(year)) if kind == "award" else (kind, None, int(year))
                   for kind, year, name in badges])


def page_honours(page):
    """A restaurant page's current awards, from its header. A window further down lists past ones."""
    return _honours(page, "rdheader-badge-(?:award|hyakumeiten)__target")


def _area_genre(text):
    """"station / genres". A place far from any station lists its genres alone, which must not read as a station."""
    return f" / {text}" if text and "/" not in text and not re.search(r"(?:站|駅|역|Station)(?:\s|$)|\d\s*m\b", text) else text


def parse_list(page):
    """Parse an rstLst list page into a list of restaurant dicts."""
    out = []
    # After a short list Tabelog adds places that drop a condition: grills after four Singaporean restaurants.
    page = page.split('class="list-alleviate-suggest"', 1)[0]
    blocks = re.split(r'class="list-rst js-bookmark js-rst-cassette-wrap"', page)[1:]
    for b in blocks:
        m = re.search(r'data-detail-url="([^"]+)"', b)
        name = re.search(r'cpy-rst-name"[^>]*>([^<]+)<', b)
        if not (m and name):
            continue
        rating = re.search(r'list-rst__rating-val">(\d+(?:\.\d+)?)<', b)
        reviews = re.search(r'cpy-review-count">([\d,]+)<', b)
        area_genre = re.search(r'cpy-area-genre">(.*?)</div>', b, re.S)
        budgets = re.findall(r'c-rating-v3__val">([^<]+)<', b)
        award_m = re.search(r'list-rst__award-tooltip"[^>]*>(.*?)</', b, re.S)
        award = clean(award_m.group(1)) if award_m and clean(award_m.group(1)) else None
        item = {
            "name": clean(name.group(1)),
            "id": rst_id(m.group(1)),
            "url": m.group(1),
            "rating": float(rating.group(1)) if rating else None,
            "reviews": int(reviews.group(1).replace(",", "")) if reviews else None,
            "area_genre": _area_genre(clean(area_genre.group(1))) if area_genre else None,
            "budget_dinner": budgets[0].strip() if len(budgets) > 0 else None,
            "budget_lunch": budgets[1].strip() if len(budgets) > 1 else None,
            "online_booking": "list-rst__calendar-title" in b,
            "photo_url": (re.search(r'(https://tblg\.k-img\.com/restaurant/images/Rvw/[^"\'\s&]+\.jpg)', b)
                          or re.search(r'(https://tblg\.k-img\.com/[^"]+\.jpg)', b) or [None, None])[1],
            "available_times": sorted(set(
                f"{t[:2]}:{t[2:]}" for t in re.findall(r"visit_time=(\d{4})", b))),
            "honours": _honours(b, "list-rst__award"),
        }
        if award:
            item["award"] = award
        out.append(item)
    return out

# Kinds without a category of their own. The search reads mostly shop names, so the word is the
# short one shops use, and the parent category keeps 北京料理 out of 京料理.
GENRE_KEYWORDS = {
    "kaiseki": ("japanese", "懐石"), "kappo": ("japanese", "割烹"), "obanzai": (None, "おばんざい"), "kyoto_cuisine": ("japanese", "京料理"),
    "cantonese": ("chinese", "広東"), "shanghai": ("chinese", "上海"), "beijing": ("chinese", "北京"), "churrasco": (None, "シュラスコ"),
    "tsukemen": (None, "つけ麺"), "pancakes": (None, "パンケーキ"), "afternoon_tea": (None, "アフタヌーンティー"), "sashimi": (None, "刺身"),
    "whisky_bar": ("BC01", "ウイスキー"), "coffee": ("cafe", "コーヒー"), "matcha": ("cafe", "抹茶"),
    "japanese_tea": ("cafe", "日本茶"), "black_tea": ("cafe", "紅茶"),
}
# Its own category names, from https://tabelog.com/cat_lst/. An id that is already the name is not listed.
_GENRES = {
    "shabu": "RC0121", "sukiyaki": "RC010701", "buffet": "viking", "gyoza": "gyouza", "monjayaki": "monjya", "motsunabe": "motsu",
    "hamburg_steak": "hamburgersteak", "oden": "RC0108", "robatayaki": "RC019903", "fugu": "RC011212", "oyster": "RC011216", "conveyor_sushi": "RC010202",
    "kaisendon": "RC011105", "anago": "RC010503", "kamameshi": "RC019909", "kushiyaki": "RC010602", "mizutaki": "RC1404", "chanko": "RC1401",
    "okinawan": "okinawafood", "tofu": "RC019910", "hoto": "RC012404", "takoyaki": "RC010911", "yakisoba": "RC012402", "champon": "RC012405",
    "omurice": "RC020912", "spanish": "spain", "german": "RC021903", "russian": "RC021904", "hawaiian": "RC022003", "mexican": "RC041101",
    "taiwanese": "RC0306", "sichuan": "RC0305", "dimsum": "RC0307", "vietnamese": "RC040202", "indian": "RC040301", "indonesian": "RC040203",
    "singaporean": "RC040204", "turkish": "RC040401", "soup_curry": "RC1205", "gibier": "RC980505", "creative": "RC980201", "bakery": "pan",
    "karaage": "RC012504", "beer_garden": "RC210401", "teppanyaki": "RC020103", "korean": "korea", "gyutan": "RC019907", "crab": "RC011213",
    "dessert": "sweets", "jingisukan": "RC1302", "omakase": "sushi",
    "bar": "BC0101", "cocktail_bar": "BC0101",  # its name "bar" also holds every restaurant with a wine or sake bar label
    "wine_bar": "BC0103", "beer_bar": "BC0104", "sake_bar": "BC0106", "shochu_bar": "BC0107",
    "pub": "BC0102", "standing_bar": "RC2105", "dining_bar": "RC2102", "tea": "SC1007", "juice": "SC1008",
    "bubble_tea": "tapioca", "kanmi": "SC1003",
}


# `LstCosT`, the highest usual spend in the site's own steps
_PRICE_STEPS = {1: 1000, 2: 2000, 3: 3000, 4: 4000, 5: 5000, 6: 6000, 7: 8000, 8: 10000, 9: 15000, 10: 20000, 11: 30000}


def _search_filters(args):
    params = {}
    if getattr(args, "sort", None) == "rating":
        params["SrtT"] = "rt"
    apath = area_path(getattr(args, "area", None))
    words = []
    if getattr(args, "keyword", None):
        words.append(args.keyword)
    if getattr(args, "area", None) and not apath:
        words.append(args.area)  # unknown area: fall back to keyword (may mix in same-named places; note it in results)
    if words:
        params["sw"] = " ".join(words)
    if getattr(args, "genre", None):
        parent, word = GENRE_KEYWORDS.get(args.genre) or (_GENRES.get(args.genre, args.genre), None)
        if word:
            words.append(word); params["sw"] = " ".join(words)
        if parent:
            params["genre_name"] = parent
    if getattr(args, "vacancy_date", None):
        params["svd"] = args.vacancy_date.replace("-", "")
        params["vac_net"] = "1"
        if getattr(args, "vacancy_time", None):
            params["svt"] = args.vacancy_time.replace(":", "")
        if getattr(args, "people", None):
            params["svps"] = str(args.people)
    if getattr(args, "ayce_food", False):
        params["ChkTabehoudai"] = "1"
    if getattr(args, "private_room", False):
        params["ChkRoom"] = "1"
    steps = [code for code, top in _PRICE_STEPS.items() if top <= (getattr(args, "listed_within", None) or 0)]
    if steps:
        params.update(RdoCosTp="1" if getattr(args, "meal", None) == "lunch" else "2", LstCosT=str(steps[-1]))
    return apath, params


def search(args):
    apath, params = _search_filters(args)
    urls = []
    first = getattr(args, "start_page", 1)
    if not 1 <= first <= 3:
        raise ValueError("Invalid search page")
    for page_no in range(first, min(first + args.pages, 4)):
        p = dict(params)
        if page_no > 1:
            p["PG"] = str(page_no)
        base = f"{BASE}/{args.locale}/{apath}/" if apath else f"{BASE}/{args.locale}/rstLst/"
        urls.append(base + "?" + urllib.parse.urlencode(p))
    # pages are independent: fetch concurrently through the shared client
    with ThreadPoolExecutor(max_workers=min(len(urls), 3)) as ex:
        pages = list(ex.map(lambda u: fetch(u, args.locale), urls))
    results, seen = [], set()
    for page in pages:
        for r in parse_list(page):
            if r["url"] not in seen:
                seen.add(r["url"]); results.append(r)
    total = len(results)
    floor = getattr(args, "min_rating", None)
    if floor:
        # The usual floor is only a default. An area where no place reaches it still has a best one.
        steps = (floor, 3.4, 3.0) if getattr(args, "default_rating", False) else (floor,)
        for floor in steps:
            rated = [r for r in results if (r["rating"] or 0) >= floor]
            if rated:
                break
        results = rated
    if getattr(args, "max_lunch_budget", None):
        results = [r for r in results
                   if (budget_low(r.get("budget_lunch")) or 10**9) <= args.max_lunch_budget]
    results = filter_budget_range(
        results,
        budget_min=getattr(args, "budget_min", None),
        budget_max=getattr(args, "budget_max", None),
        meal=getattr(args, "meal", None),
    )
    by_word = getattr(args, "genre", None) in GENRE_KEYWORDS
    for r in results:
        r["budget_lunch_low"] = budget_low(r.get("budget_lunch"))
        if by_word:  # the label says only 酒吧, but the search for ウイスキー found it
            r["word_listed"] = True
    if getattr(args, "sort", None) == "low_price":
        results = sort_by_low_price(results)
    else:
        results.sort(key=lambda r: -(r["rating"] or 0))
    has_next = bool(re.search(r"""<a\b[^>]*(?:rel=["']next["']|c-pagination__arrow--next)""",
                              pages[-1], re.I))
    return {"query": params, "area_path": apath, "has_next": has_next, "parsed": total, "kept": len(results),
            **({"min_rating_used": floor} if floor and floor != args.min_rating else {}),
            "results": results[:args.limit]}

# ---------- detail ----------

def parse_menu_counts(page):
    """Read explicit navigation counts; absent labels remain unknown, not zero."""
    nav = re.search(r'<ol[^>]+class=[\"\'][^\"\']*party-menu[^\"\']*[\"\'][^>]*>(.*?)</ol>', page, re.S)
    if not nav:
        return {}
    labels = {"set menu": "courses", "コース": "courses", "套餐": "courses", "코스": "courses",
              "food": "food", "料理": "food", "菜餚": "food", "料理菜單": "food",
              "lunch": "lunch", "ランチ": "lunch", "午餐": "lunch", "점심": "lunch",
              "drink": "drink", "ドリンク": "drink", "飲品": "drink", "음료": "drink",
              "photos": "photos", "写真": "photos", "照片": "photos", "사진": "photos"}
    counts = {}
    for item in re.findall(r'<li\b[^>]*>(.*?)</li>', nav[1], re.S):
        label = re.search(r'rstdtl-navi__sublist-item-genre[\"\'][^>]*>(.*?)(?=<span)', item, re.S)
        count = re.search(r'rstdtl-navi__sublist-item-count[\"\'][^>]*>.*?<em>([\d,]+)</em>', item, re.S)
        key = labels.get(clean(label[1]).casefold()) if label else None
        if key and count:
            counts[key] = int(count[1].replace(",", ""))
    return counts


def as_written(note):
    """The shop's own words from a machine-translated field.

    The translation is not safe to read: a bare なし comes back as a polite note that a charge applies."""
    parts = re.split(r"\s*(?:原文|Original text)\s+", note or "", maxsplit=1)
    own = re.split(r"\s*(?:此部分內容|此部分内容|This section has been)", parts[-1])[0].strip()
    return own or None


def detail(args):
    url = args.url
    if not url.startswith("http"):
        raise ValueError("detail needs a full restaurant URL (from search results)")
    # normalize to the requested locale
    url = re.sub(r"tabelog\.com/(tw|en|kr|cn|th)/", f"tabelog.com/{args.locale}/", url)
    if not re.search(r"tabelog\.com/(tw|en|kr|cn|th)/", url):
        url = url.replace("tabelog.com/", f"tabelog.com/{args.locale}/", 1)
    page = fetch(url, args.locale)

    info = {"url": url, "id": rst_id(url),
            "booking_url": booking_url(url, args.locale)}

    if f'href="{_rst_base(url, args.locale)}dtlratings/"' in page:
        info["_has_rating_bands"] = True

    # Localized listings often retain the searchable branch name in the header.
    alias = re.search(r'class="display-name"[^>]*>.*?</h[12]>\s*<span class="alias">(.*?)</span>', page, re.S)
    if alias:
        label = clean(alias[1]).strip()
        if (label[:1], label[-1:]) in {("(", ")"), ("（", "）")}:
            label = label[1:-1].strip()
        if label:
            info["venue_alias"] = label

    # JSON-LD Restaurant
    for m in re.finditer(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
        try:
            data = json.loads(m.group(1))
        except Exception:
            continue
        if isinstance(data, list):
            data = next((d for d in data if isinstance(d, dict) and d.get("@type") == "Restaurant"), None)
            if not data: continue
        if not isinstance(data, dict) or data.get("@type") != "Restaurant":
            continue
        info["name"] = clean(data.get("name")) or None
        info["cuisine"] = clean(data.get("servesCuisine")) or None
        info["price_range"] = data.get("priceRange")
        info["telephone"] = phone_number(data.get("telephone"))
        address = data.get("address")
        source_url = data.get("url") or data.get("@id")
        if getattr(args, "directory_locality", False):
            info.update(tabelog_postal(url, data))
        elif isinstance(address, dict) and isinstance(source_url, str):
            try:
                source = urllib.parse.urlsplit(source_url)
                if (source.scheme == "https" and source.username is None and source.port in (None, 443)
                        and source.hostname in ("tabelog.com", "www.tabelog.com", "s.tabelog.com") and info.get("id")
                        and rst_id(source_url) == info["id"]):
                    info.update(native_locality("tabelog", info["id"], "Restaurant.address",
                                city=address.get("addressLocality"), region=address.get("addressRegion"),
                                country=address.get("addressCountry")))
            except ValueError:
                pass
        agg = data.get("aggregateRating") or {}
        if agg.get("ratingValue"):
            info["rating"] = float(agg["ratingValue"])
        if agg.get("ratingCount"):
            info["reviews"] = int(str(agg["ratingCount"]).replace(",", ""))
        geo = data.get("geo") or {}
        if geo.get("latitude"):
            info["geo"] = {"lat": geo["latitude"], "lng": geo["longitude"]}
        break

    # info table th/td (address, hours, budget, access, reservation policy, ...)
    table = {}
    for m in re.finditer(r"<th[^>]*>(.*?)</th>\s*<td[^>]*>(.*?)</td>", page, re.S):
        th, td = clean(m.group(1)), clean(m.group(2))
        if th and td and th not in table:
            table[th] = td
    def pick(*keys):
        for k in keys:
            for th, td in table.items():
                if k in th:
                    return td
        return None
    info["address"] = pick("地址", "住所", "Address")
    if info["address"]:
        info["address"] = re.sub(r"\s*(看大地圖|尋找週邊地區的餐廳|地図を見る).*$", "", info["address"]).strip()
    info["hours"] = pick("營業時間", "営業時間", "Opening hours", "Business hours")
    info["budget"] = pick("預算", "予算", "Budget") or info.get("price_range")
    info["access"] = pick("交通方式", "交通手段", "Access")
    info["reservation_policy"] = pick("預訂可/不可", "予約可否", "Reservations")
    info["seats"] = pick("座位數", "席数", "Seats")
    info["view_text"] = pick("景觀", "眺望", "View")  # detail-table view field, e.g. a scenic / night-view note
    info["remarks"] = pick("備註", "備考", "Remarks")
    # The charge row is separate from remarks. Chinese pages label it 服務費和附加費.
    info["service_charge_note"] = as_written(pick(
        "服務費和附加費", "服务费和附加费", "服務費", "服务费",
        "サービス料", "Service charge", "Cover charge"))
    info["private_room"] = pick("包廂", "包厢", "個室", "Private rooms")
    # The row lists what is sold, so a row without drinks is no "no".
    plans = next((table[k] for k in ("套餐", "コース", "Course") if k in table), None)
    info["drink_plans"] = plans if _ayce_info(plans)["drink"] else None
    info["non_smoking"] = pick("禁煙", "禁烟", "Non-smoking")
    info["children"] = pick("關於兒童", "关于儿童", "お子様連れ", "Family friendly")
    info["facilities"] = pick("空間、設備", "空间、设备", "空間・設備", "Space/facilities")
    info["services"] = next((table[k] for k in ("服務", "服务", "サービス", "Service") if k in table), None)
    info["occasions"] = re.sub(r"\s*(?:許多人推薦的用途|许多人推荐的用途|This occasion is recommended by many people)[。.]?",
                               "", pick("使用場景", "使用场景", "利用シーン", "Occasion") or "").strip() or None
    info["max_party"] = pick("最大宴席", "宴会最大", "Maximum party")
    info["dress_code"] = pick("服裝規定", "服装规定", "ドレスコード", "Dress code")
    info["payment_methods"] = pick("付款方式", "支払い方法", "支払方法", "お支払い", "Payment", "결제")
    info["closed"] = None
    if info["hours"]:
        m = re.search(r"(?:店休日|定休日|Closed)[：:\s]*(.+?)(?:※|■|$)", info["hours"])
        if m:
            info["closed"] = m.group(1).strip()
    # High-res hero images: 640x640_rect URLs embedded in the detail page JSON
    # (measured width 480-640). Never rewrite a 150x150_square size string by
    # hand; some rewritten sizes 404 or come back blank.
    heroes = shop_photos(page)
    info["hero_photo_urls"] = heroes
    info["hero_photo_url"] = heroes[0] if heroes else None
    info["honours"] = with_text_honours(page_honours(page), clean(page))
    # official-site link: external link in the detail table homepage row (for menu extraction / linking)
    info["official_url"] = None
    for m in re.finditer(r"<th[^>]*>(.*?)</th>\s*<td[^>]*>(.*?)</td>", page, re.S):
        th = clean(m.group(1))
        if any(k in th for k in ("網站", "公式", "ホームページ", "Homepage", "Official", "関連リンク", "相關連結")):
            ext = [u for u in re.findall(r'href="(https?://[^"]+)"', m.group(2))
                   if "tabelog.com" not in u and "google.com/maps" not in u]
            if ext:
                info["official_url"] = htmlmod.unescape(ext[0]); break
    info["menu_url"] = _rst_base(url, args.locale) + "dtlmenu/"
    info["online_booking"] = _online_booking(
        {**info, "online_booking": bool(
            "js-show-yoyaku-modal" in page or "potentialAction" in page) or None})
    info["courses"] = parse_courses(page, source_url=url)
    info["menu_counts"] = parse_menu_counts(page)
    info["overview_reviews"] = parse_overview_reviews(page)
    info["reviews_recent"] = list(info["overview_reviews"])
    info["course_count"] = info["menu_counts"].get("courses")
    for course_link in re.finditer(r'href=[\"\'][^\"\']+/party/[\"\'][^>]*>(.*?)</a>', page, re.S):
        total = re.search(r'[（(]\s*(\d+)\s*[）)]', clean(course_link[1]))
        if total:
            info["course_count"] = int(total[1])
            break
    return info


# ---------- card (info-card material: courses/photos/reviews/menu, plain HTTP) ----------

def _rst_base(url, locale):
    url = re.sub(r"tabelog\.com/(tw|en|kr|cn|th)/", f"tabelog.com/{locale}/", url)
    if not re.search(r"tabelog\.com/(tw|en|kr|cn|th)/", url):
        url = url.replace("tabelog.com/", f"tabelog.com/{locale}/", 1)
    return url.rstrip("/") + "/"

def _course_limits(name, rule):
    """The limits in a title, then the page's own "人數 2 - 10 可利用時間段 17:00 - 22:00", which wins."""
    limits, rule = terms(name), rule or ""
    if hours := re.search(r"(\d{1,2}:\d\d)\s*-\s*(\d{1,2}:\d\d)", rule):
        limits.update(start_time=hours[1].zfill(5), end_time=hours[2].zfill(5))
        rule = rule[: hours.start()]
    if party := re.search(r"(\d+)\s*(?:-\s*(\d+))?", rule):
        limits["min_people"] = int(party[1])
        if party[2]:
            limits["max_people"] = int(party[2])
    return limits


def _course_title_proof(source_url, course_url, title):
    """A linked course title on this exact branch's own page, not a summary."""
    if not source_url or not course_url:
        return {}
    try:
        source = urllib.parse.urlsplit(source_url)
        target = urllib.parse.urlsplit(urllib.parse.urljoin(source_url, course_url))
        # Country/locale path is independently read from both native URLs.
        base_path = r"/(?:(?:tw|en|kr|cn|th)/)?([a-z]+/A\d+/A\d+/(\d{6,}))"
        branch = re.fullmatch(base_path+r"(?:/party)?/?",source.path)
        linked = re.fullmatch(base_path+r"/party/\d+/?",target.path)
        if (source.scheme != "https" or target.scheme != "https"
                or source.hostname not in facts("tabelog").context_menu_hosts
                or target.hostname != source.hostname
                or any(u.username is not None or u.port not in (None,443) for u in (source,target))
                or not branch or not linked or branch.group(1) != linked.group(1)):
            return {}
        return native_menu_title("tabelog",branch.group(2),"restaurant.party.course_title",title)
    except ValueError:
        return {}


def parse_courses(page, *, source_url=None):
    out = []
    # Text-only courses have no image block. Split on the course container,
    # keeping the old image-only markup as a compatibility fallback.
    blocks = re.split(r'<(?:div|li)[^>]+class=[\"\']rstdtl-course-list(?:\s[^\"\']*)?[\"\'][^>]*>', page)[1:]
    if not blocks:
        blocks = re.split(r'class="rstdtl-course-list__img"', page)[1:]
    for b in blocks:
        link = re.search(r'href="([^"]+/party/\d+/)"', b)
        img = re.search(r'<img[^>]+src="(https://tblg[^"]+)"', b)
        title = re.search(r'rstdtl-course-list__course-title-text">(.*?)</', b, re.S)
        price = re.search(r'data-real-price="([\d,]+)"', b) or re.search(r'price-num">JPY<em>([\d,]+)</em>', b)
        summary = re.search(r'rstdtl-course-list__desc">(.*?)</p>', b, re.S)
        rule = re.search(r'rstdtl-course-list__course-rule">(.*?)</(?:div|dl)>', b, re.S)
        if not title:
            continue
        t = clean(title.group(1))
        rule = clean(rule.group(1))[:300] if rule else None
        out.append({
            "name": t,
            "meal": course_meal(t),
            "price_jpy": int(price.group(1).replace(",", "")) if price else None,
            "url": link.group(1) if link else None,
            "photo_url": img.group(1) if img else None,
            "summary": clean(summary.group(1))[:300] if summary else None,
            "rule": rule,
            **_course_title_proof(source_url, link.group(1) if link else None, t),
            **_course_limits(t, rule),
        })
    return out

def parse_photos(page, limit=4):
    """Extract actual HTML/lazy/JSON image URLs, preferring published large variants.

    Never manufacture size URLs: a rewritten path may not exist upstream.
    """
    page = htmlmod.unescape(page).replace(r"\/", "/")
    page = re.sub(r"\\u002[fF]", "/", page)
    imgs = re.findall(r"https://tblg\.k-img\.com/restaurant/images/Rvw/[^\s\"'<>\\]+?\.jpg(?:\?[^\s\"'<>\\]*)?", page)
    def size(url):
        match = re.search(r"/(\d+)x(\d+)_", url)
        return int(match[1]) * int(match[2]) if match else 0
    return _dedup_photos(sorted(imgs, key=size, reverse=True))[:limit]


def shop_photos(page, limit=8):
    """The photos that the restaurant shows at the top of its page and beside its own story.

    The page also holds photos that guests posted, in larger copies."""
    shown = re.findall(r'<img\b[^>]*\bclass="p-main-photos__slider-image"[^>]*>|'
                       r'class="rstdtl-top-kodawari__photo"[^>]*>\s*<img\b[^>]*>', page)
    found = (re.search(r'src="(https://tblg\.k-img\.com/[^"]+)"', tag) for tag in shown)
    return _dedup_photos(htmlmod.unescape(match[1]) for match in found if match)[:limit]


def parse_reviews(page, limit=3):
    """Pick rated, informative reviews: scan the page, sort by a fixed score,
    keep the top `limit`. Excerpts are not truncated here; whatever the page
    gives is shown as-is (including source-side truncation)."""
    cands = []
    for idx, b in enumerate(re.split(r'class="rvw-item js-rvw-item-clickable-area"', page)[1:]):
        title = re.search(r'rvw-item__title-target"[^>]*>(.*?)</a>', b, re.S)
        rating = re.search(r'c-rating-v3--val(\d+)', b)
        date = re.search(r'(20\d\d/\d{1,2})\s*訪問', clean(b))
        comment = re.search(r'rvw-item__rvw-comment[^"]*"[^>]*>(.*?)</div>', b, re.S)
        excerpt = clean(comment.group(1)) if comment else None
        if not excerpt and not title:
            continue
        # fixed pick score: rated first, then completeness (not source-truncated) and length, title bonus
        score = (1000 if rating else 0)
        score += 0 if (excerpt or "").rstrip().endswith(("...", "…")) else 300
        score += min(len(excerpt or ""), 400)
        score += 50 if title else 0
        cands.append((score, -idx, {
            "title": clean(title.group(1)) if title else None,
            "rating": (int(rating.group(1)) / 10) if rating else None,
            "visit": date.group(1) if date else None,
            "excerpt": excerpt,
        }))
    cands.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [c[2] for c in cands[:limit]]


def parse_overview_reviews(page, limit=3):
    """Original review samples actually rendered on the restaurant overview."""
    reviews = []
    for block in re.split(r'class=[\"\']rstdtl-top-rvwlst__list-item[\"\']', page)[1:]:
        comment = re.search(r'rstdtl-rvw__comment[\"\'][^>]*>(.*?)</p>', block, re.S)
        rating = re.search(r'c-rating-v3--val(\d+)', block)
        title = re.search(r'rstdtl-rvw__title-target[\"\'][^>]*>(.*?)</a>', block, re.S)
        date = re.search(r'rstdtl-rvw__dtl-date[\"\'][^>]*>(.*?)</p>', block, re.S)
        if not comment:
            continue
        excerpt = clean(re.sub(r'<a\b[^>]*>.*?</a>', '', comment[1], flags=re.S))
        if not excerpt:
            continue
        reviews.append({"title": clean(title[1]) if title else None,
                        "rating": int(rating[1]) / 10 if rating else None,
                        "visit": clean(date[1]) if date else None, "excerpt": excerpt})
        if len(reviews) >= limit:
            break
    return reviews


def rating_bands(page):
    """Complete half-point distribution, ascending. Exclude subsequent spend charts."""
    graph = page.partition('class="ratings-contents__graph"')[2].partition("</ul>")[0]
    pairs = {}
    for block in re.findall(r'<li class="ratings-contents__item">(.*?)</li>', graph, re.S):
        score = re.search(r'ratings-contents__item-score">([^<]+)<', block)
        count = re.search(r'ratings-contents__item-num-strong">([0-9,]+)<', block)
        if not score or not count or not count[1].replace(",", "").isdigit():
            return None
        label = score[1].strip()
        if label in pairs:
            return None
        pairs[label] = int(count[1].replace(",", ""))
    labels = [f"{i/10:.1f} - {(i+4)/10:.1f}" for i in range(10, 50, 5)] + ["5.0"]
    return [pairs[k] for k in labels] if set(pairs) == set(labels) else None


def newest_reviews(url, locale, page=1):
    """Address of a review list ordered by visit. The page has 20 reviews, each cut near 100 characters."""
    paged = f"PG={page}&" if page > 1 else ""
    return f"{_rst_base(url, locale)}dtlrvwlst/?{paged}srt=visit&sby=D&smp=1&lc=0&rvw_part=all&use_type=0"


def parse_review_list(page):
    """Every review on a list page, with the author facts that show how far to trust it."""
    items = []
    for block in page.split('class="rvw-item js-rvw-item-clickable-area"')[1:]:
        comment = re.search(r'rvw-item__rvw-comment[^"]*"[^>]*>(.*?)</div>', block, re.S)
        title = re.search(r'rvw-item__title-target"[^>]*>(.*?)</a>', block, re.S)
        rating = re.search(r"c-rating-v3--val(\d+)", block)
        visit = re.search(r"(20\d\d/\d{1,2})\s*[^<]{0,12}</span>", block)
        author = re.search(r"/rvwr/(\w+)/", block)
        count = re.search(r'rvw-item__rvwr-num"[^>]*>[^<\d]*([\d,]+)', block)
        items.append({"title": clean(title[1]) if title else None,
                      "rating": int(rating[1]) / 10 if rating and int(rating[1]) else None,
                      "visit": visit[1] if visit else None,
                      "excerpt": clean(comment[1]) if comment else "",
                      "author": author[1] if author else None,
                      "author_reviews": int(count[1].replace(",", "")) if count else None})
    return items


def review_sentences(page, words, limit=5):
    """How many reviews a list page holds, and their sentences with one of these words."""
    texts = re.findall(r'class="rvw-item__rvw-comment[^"]*">\s*<p>(.*?)</p>', page, re.S)
    found = []
    for text in texts:
        for part in re.split(r"<br\s*/?>|(?<=[。！？!?…])", text):
            line = clean(part)
            if line and line not in found and any(word in line.casefold() for word in words):
                found.append(line)
    return {"read": len(texts), "said": [line[:90] for line in found[:limit]]}


_MENU_YEN_AMOUNT = r"(?:(?:JPY\s*|[¥￥]\s*)\d[\d,]*(?:\s*円)?|\d[\d,]*\s*円)"
_MENU_YEN_END = r"(?:(?:JPY\s*|[¥￥]\s*)?\d[\d,]*(?:\s*円)?)"
_MENU_PRICE_NOTE = r"(?:\s*[（(][^()（）]{1,60}[)）])?"
_MENU_INLINE_PRICE = re.compile(
    rf"(?:(?:from|starting at)\s+)?{_MENU_YEN_AMOUNT}"
    rf"(?:\s*(?:[~〜～–−-]\s*{_MENU_YEN_END}|[~〜～]|より|から))?{_MENU_PRICE_NOTE}", re.I)
_MENU_MINIMUM = (
    re.compile(rf"(?P<qualifier>from|starting at)\s+(?P<amount>{_MENU_YEN_AMOUNT}){_MENU_PRICE_NOTE}", re.I),
    re.compile(rf"(?P<amount>{_MENU_YEN_AMOUNT})\s*(?P<qualifier>[~〜～]|より|から){_MENU_PRICE_NOTE}", re.I),
)


class _MenuParser(HTMLParser):
    """Collect only the current menu item and explicit adjacent section headings."""

    _void = frozenset("area base br col embed hr img input link meta param source track wbr".split())

    def __init__(self, source_url):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.section = None
        self.section_note = None
        self.heading = None
        self.item = None
        self.rows = []
        self.source_url = source_url

    def handle_starttag(self, tag, attrs):
        classes = set(dict(attrs).get("class", "").split())
        if tag not in self._void:
            self.stack.append((tag, classes))
        if "rstdtl-menu-lst__title" in classes:
            self.heading = []
            self.section_note = None
        if "rstdtl-menu-lst__info-inner" in classes:
            self.item = {"title": [], "price": [], "desc": [], "other": []}

    def handle_data(self, data):
        classes = set().union(*(frame[1] for frame in self.stack))
        if self.heading is not None and "rstdtl-menu-lst__title" in classes:
            self.heading.append(data)
        elif self.item is not None:
            if "rstdtl-menu-lst__menu-title" in classes:
                key = "title"
            elif "rstdtl-menu-lst__desc" in classes:
                key = "desc"
            elif any(c.startswith("rstdtl-menu-lst__price") or c.startswith("c-price") for c in classes):
                key = "price"
            else:
                key = "other"
            self.item[key].append(data)
        elif "rstdtl-menu-lst__ex" in classes:
            self.section_note = " ".join(part for part in (self.section_note, data.strip()) if part)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                popped = self.stack[i:]
                del self.stack[i:]
                break
        else:
            return
        classes = set().union(*(frame[1] for frame in popped))
        if "rstdtl-menu-lst__title" in classes and self.heading is not None:
            self.section = clean("".join(self.heading)) or None
            self.heading = None
        if "rstdtl-menu-lst__info-inner" in classes and self.item is not None:
            item, self.item = self.item, None
            name = clean("".join(item["title"]))
            if not name:
                return
            description = clean(" ".join(item["desc"])) or None
            price_text = clean(" ".join(item["price"])) or None
            if price_text is None:
                # Some menu pages put the amount directly after the item title.
                other = clean(" ".join(item["other"]))
                if _MENU_INLINE_PRICE.fullmatch(other):
                    price_text = other
            scalar = re.fullmatch(r"(?:JPY\s*|[¥￥]\s*)(\d[\d,]*)|(\d[\d,]*)円", price_text or "")
            exact = int((scalar.group(1) or scalar.group(2)).replace(",", "")) if scalar else None
            row = {"name": name, "price_jpy": exact, "desc": description}
            if price_text:
                row.update(price_text=price_text, currency="JPY")
                for pattern in _MENU_MINIMUM:
                    if lower := pattern.fullmatch(price_text):
                        digits = re.search(r"\d[\d,]*", lower["amount"]).group().replace(",", "")
                        row["price_qualifier_original"] = lower["qualifier"]
                        if len(digits) <= 12:
                            row["price_min"] = int(digits)
                        break
            if self.section:
                row["section"] = self.section
            if self.section_note:
                row["section_note"] = self.section_note
            if description:
                row["description"] = description
            if self.source_url:
                row["source_url"] = self.source_url
            self.rows.append(row)


def parse_menu(page, limit=None, *, source_url=None):
    parser = _MenuParser(source_url)
    parser.feed(page)
    parser.close()
    return parser.rows if limit is None else parser.rows[:limit]


def _fetch_external(url):
    return plain.fetch(url, timeout=25, agent=UA, same_host=True)


def parse_official_menu(official_url, limit=None, *, row=None):
    """Only extract rows from a source that explicitly identifies this branch."""
    from tabetai.providers.official_menu import branch_page, menu_links, parse_items, site_url

    official_url = site_url(official_url)
    if not official_url or not row:
        return [], None
    try:
        page = _fetch_external(official_url)
    except (OSError, ValueError):
        return [], None
    if not branch_page(row, page):
        return [], None
    links = menu_links(official_url, page)
    items, seen = [], set()

    def add(html, url):
        for item in parse_items(html, "products"):
            row = {**item, "source": "official_menu", "source_url": url}
            key = source_row_key(row)
            if key not in seen:
                seen.add(key)
                items.append(row)

    add(page, official_url)
    for link in links[:3]:
        url = link["url"]
        if urllib.parse.urlsplit(url).path.lower().endswith((".pdf", ".jpg", ".jpeg", ".png", ".webp")):
            continue
        try:
            menu_page = _fetch_external(url)
            if branch_page(row, menu_page):
                add(menu_page, url)
        except (OSError, ValueError):
            continue
    menu_url = items[0]["source_url"] if items else (links[0]["url"] if links else None)
    return (items if limit is None else items[:limit]), menu_url


def _gallery(base, locale, categories=(1, 3, 4)):
    # 1=food, 3=interior, 4=exterior. Backup cards (ranks 6-10) fetch food
    # only: the detail page already embeds up to 8 hero images for the strip.
    names = {1: "food_photo_urls", 3: "interior_photo_urls",
             4: "exterior_photo_urls"}
    with ThreadPoolExecutor(max_workers=max(1, len(categories))) as ex:
        futs = {c: ex.submit(fetch, base + f"dtlphotolst/{c}/smp2/", locale)
                for c in categories}
        out = {names[c]: parse_photos(f.result(), 4 if c == 1 else 2)
               for c, f in futs.items()}
    out.setdefault("food_photo_urls", [])
    out.setdefault("interior_photo_urls", [])
    out.setdefault("exterior_photo_urls", [])
    out["restaurant_photo_url"] = (out["interior_photo_urls"]
                                   or out["exterior_photo_urls"] or [None])[0]
    return out


def gallery(args):
    """Fetch only the additional photo collections for one venue."""
    base = _rst_base(args.url, args.locale)
    return {"url": base, **_gallery(base, args.locale,
                                    getattr(args, "categories", (1, 3, 4)))}


def _menu_material(info, lunch_page, menu_page, *, allow_external=True):
    menu_url = info.get("menu_url")
    lunch_url = menu_url + "lunch/" if isinstance(menu_url, str) and menu_url.endswith("/dtlmenu/") else None
    material = {"lunch_menu": parse_menu(lunch_page, source_url=lunch_url) if lunch_page else [],
                "menu": parse_menu(menu_page, source_url=menu_url) if menu_page else [],
                "official_menu": [], "official_menu_url": None,
                "_menus_deferred": False,
                "menu_status": ("loaded" if lunch_page is not None and menu_page is not None else
                                "partial" if lunch_page is not None or menu_page is not None else "unavailable")}
    counts = info.get("menu_counts") or {}
    # A fetched page that holds fewer rows than the advertised count is partial.
    # Empty strings also represent deliberately skipped pages.
    if any(isinstance(counts.get(kind), int) and len(material[field]) < counts[kind]
           for kind, field in (("food", "menu"), ("lunch", "lunch_menu"))):
        material["menu_status"] = "partial"
    if allow_external and not info.get("courses") and not material["lunch_menu"] and not material["menu"] and info.get("official_url"):
        material["official_menu"], material["official_menu_url"] = parse_official_menu(info["official_url"], row=info)
        if material["official_menu"]:
            material["menu"] = material["official_menu"]
            material["menu_status"] = "partial"
            material["menu_scope"] = "official_items"
        elif material["official_menu_url"]:
            material["menu_status"] = "partial"
            material["menu_scope"] = "menu_link"
    if isinstance(menu_url, str) and menu_url.endswith("/dtlmenu/"):
        # Menu photo listings explicitly warn that user-submitted snapshots
        # may be historical. Keep the branch's reference link separate from
        # authorized current visual menu assets and from exact dish rows.
        links = [menu_url]
        if isinstance(counts.get("photos"), int) and counts["photos"] > 0:
            links.append(menu_url+"photo/")
            material["menu_status"] = "partial"
            material["menu_scope"] = "listed_items_and_photo_links" if material["menu"] or material["lunch_menu"] else "menu_photo_links"
        material["menu_links"] = links
    if material["menu_status"] == "loaded" and not (material["menu"] or material["lunch_menu"]):
        if counts.get("food")==0 and counts.get("lunch")==0:
            material["menu_scope"]="no_advertised_items"
        else:
            material["menu_status"] = "unavailable"
    return material


def _optional_menu_page(url, locale):
    try:
        return fetch(url, locale)
    except (OSError, ValueError):
        return None


def card(args):
    """Fetch public detail, courses, reviews and optional menus/photos.
    Requests share the process-wide paced client. Photo categories: 1=food, 3=interior,
    4=exterior. Missing fields come back None/empty; never invent them."""
    base = _rst_base(args.url, args.locale)
    # detail/courses/reviews/menus/gallery are independent pages of the same
    # restaurant: fetch them concurrently through the one shared client.
    include_menus = getattr(args, "include_menus", True)
    # menu_mode="fallback" (menu-capable callers without a ranking plan): the
    # menu page only matters when there is no priced course to recommend.
    # Standalone `card` keeps menu_mode="always".
    _menu_mode = getattr(args, "menu_mode", "always")
    _meal = getattr(args, "meal", None)
    _always = include_menus and _menu_mode == "always"
    with ThreadPoolExecutor(max_workers=6) as ex:
        f_info = ex.submit(detail, argparse.Namespace(url=base, locale=args.locale))
        f_courses = ex.submit(fetch, base + "party/", args.locale)
        f_gallery = ex.submit(_gallery, base, args.locale) if getattr(args, "include_gallery", True) else None
        # Only the queried meal's menu page: a dinner card never shows the
        # lunch menu and vice versa. meal=None (standalone card) fetches both.
        f_lunch = ex.submit(_optional_menu_page, base + "dtlmenu/lunch/", args.locale) if _always and _meal != "dinner" else None
        f_menu = ex.submit(_optional_menu_page, base + "dtlmenu/", args.locale) if _always and _meal != "lunch" else None
        info = f_info.result()
        info["courses"] = parse_courses(f_courses.result(), source_url=base+"party/")
        if f_gallery is not None:
            info.update(f_gallery.result())
        # The detail page embeds pickup reviews; only fetch the reviews page
        # when it does not (one fewer request per candidate).
        if not info.get("reviews_recent"):
            try:
                info["reviews_recent"] = parse_reviews(
                    fetch(base + "dtlrvwlst/", args.locale),
                    getattr(args, "reviews", 3))
            except (OSError, ValueError):
                info["reviews_recent"] = []
        lunch_page = f_lunch.result() if f_lunch else ""
        menu_page = f_menu.result() if f_menu else ""
        if not include_menus:
            info["_menus_deferred"] = True
        elif _menu_mode == "fallback" and any((c.get("price_jpy") or 0) >= 1000 for c in info["courses"]):
            info.update(_menu_material(info, "", "", allow_external=False))
            info["menu_deferred"] = True  # courses fill the card; menu on demand
        else:
            pages = {"dtlmenu/lunch/": lunch_page, "dtlmenu/": menu_page}
            first, other = (("dtlmenu/lunch/", "dtlmenu/") if _meal == "lunch"
                            else ("dtlmenu/", "dtlmenu/lunch/"))
            if _menu_mode == "fallback":
                pages[first] = _optional_menu_page(base + first, args.locale)
            # An empty page for the queried meal falls back to the other page
            # rather than showing no menu at all (one extra fetch, rare).
            if (_meal or _menu_mode == "fallback") and not parse_menu(pages[first] or ""):
                pages[other] = _optional_menu_page(base + other, args.locale)
            info.update(_menu_material(info, pages["dtlmenu/lunch/"], pages["dtlmenu/"]))
            # Standalone full cards request all advertised categories; meal and
            # shortlist previews keep their existing request budget.
            if _always and _meal is None and (count := (info.get("menu_counts") or {}).get("drink")):
                drink_page = _optional_menu_page(base + "dtlmenu/drink/", args.locale)
                info["drink_menu"] = parse_menu(drink_page or "", source_url=base + "dtlmenu/drink/")
                if drink_page is None or len(info["drink_menu"]) < count:
                    if info["menu_status"] == "loaded":
                        info["menu_status"] = "partial"
    info.setdefault("menu_deferred", False)
    info["note"] = ("Plain-HTTP pre-check (/tw or /en); courses and prices are "
                    "confirmed on the Japanese booking page, and localized pages "
                    "may list fewer or different courses. Review excerpts are for "
                    "summarizing only; do not copy them wholesale.")
    return info



def availability_slots(rst_id_value, day, people, locale="tw", *, seat_only=False):
    """Bookable times for one date via Tabelog's official vacancy JSON API
    (tiny payload, no login) instead of a full vacancy-filtered search page
    per day. Returns every bookable time by default; seat_only=True restricts
    to seat-only plans. A course-only restaurant has no seat-only slot, so
    seat_only=True would report it empty even when it is bookable -- discovery
    keeps the complete set so such places are not hidden. Routed through the
    shared client: pacing, cache (90s), and the 401/403/429 hard stop apply."""
    params = {"rst_id": rst_id_value, "svd": day.replace("-", ""),
              "svps": people or 2}
    if seat_only:
        params["seat_only"] = "true"
    text = fetch(f"{BASE}/{locale}/booking/calendar/find_vacancy?"
                 + urllib.parse.urlencode(params), locale)
    selection = (json.loads(text).get("selection") or {})
    rows = selection.values() if isinstance(selection, dict) else selection
    return sorted({row["time"] for row in rows
                   if isinstance(row, dict) and row.get("time")})


def batch_availability_status(rst_ids, locale="tw"):
    """Read date-level booking statuses for many restaurants in one JSON request.

    Verified against find_vacancy: 1 and 2 have bookable slots; 0, 3 and 4 have
    none; an empty date_list means no online status was returned."""
    ids = list(dict.fromkeys(str(rid).strip() for rid in rst_ids if str(rid).strip().isdigit()))
    if not ids:
        return {}
    params = [("rst_id_list[]", rid) for rid in ids]
    text = fetch(f"{BASE}/contents/reserve_date_status_list?" + urllib.parse.urlencode(params), locale)
    items = (json.loads(text) or {}).get("reserve_status_by_restaurant_list") or []
    result = {}
    for item in items:
        if not isinstance(item, dict) or item.get("rst_id") is None:
            continue
        rid = str(item["rst_id"])
        days = {}
        for entry in item.get("date_list") or []:
            if isinstance(entry, dict) and entry.get("date") and isinstance(entry.get("status"), int):
                days[str(entry["date"])] = entry["status"]
        result[rid] = days
    return result


_DAY_STATES = {0: "full", 1: "open", 2: "open", 3: "closed", 4: "closed"}


def day_states(statuses):
    """The batch statuses of one restaurant in the shared words of `domain.seat_days`."""
    return iso_days(statuses, _DAY_STATES)


def after_calendar(rst_id_value, day, locale="tw"):
    """sold_out, not_open_yet or None for a day without seats that lies after the date calendar.

    That calendar always ends with the month after next, while some shops sell further, so its end proves
    nothing. The days around tell. They are read for two people, because a large party finds no seat anywhere."""
    return unlisted_reason(day, lambda near: bool(availability_slots(rst_id_value, near, 2, locale)), selling=True)


def _calendar_marks(rst_id_value, locale):
    params = {"rst_id": rst_id_value}
    text = fetch(f"{BASE}/{locale}/booking/calendar/find_vacancy_date_with_status?" + urllib.parse.urlencode(params), locale)
    return {f"{row['year']:04d}-{row['month']:02d}-{row['day']:02d}": row.get("available") for row in json.loads(text).get("list") or []}


def calendar_states(rst_id_value, locale="tw"):
    """One restaurant's days up to the end of the month after next, in the shared words. The batch has two weeks."""
    return {day: _DAY_STATES[mark] for day, mark in _calendar_marks(rst_id_value, locale).items() if mark in _DAY_STATES}


def seat_state(rst_id_value, day, locale="tw"):
    """Why a day without listed seats has none: sold_out, no_booking_day, not_open_yet, or None when unclear.

    The calendar marks 0 as full, 1 and 2 as bookable, 3 as a closed day and 4 as past the deadline."""
    marks = _calendar_marks(rst_id_value, locale)
    if not {1, 2} & set(marks.values()):
        return None  # nothing is sold online now, which may have many reasons
    if day in marks:
        return {0: "sold_out", 1: "sold_out", 2: "sold_out", 3: "no_booking_day", 4: "no_booking_day"}.get(marks[day])
    return after_calendar(rst_id_value, day, locale) if day > max(marks) else None


class TabelogCatalog:
    """Translate the discovery interface to the existing provider commands."""

    # Lists show a translated name only (博多站前通店). The page adds the original one.
    list_names_inexact = True
    filters_ayce = True  # `ayce_food` lists only places marked 食べ放題
    filters_rooms = True  # `private_room` lists only places marked 個室
    filters_prices = True  # `listed_within` lists only places whose usual spend stays under an amount
    search_matches_names = True  # only shops whose name or text has the word

    def __init__(self, search_fn=search, detail_fn=detail, card_fn=card, gallery_fn=gallery):
        self._search = search_fn
        self._detail = detail_fn
        self._card = card_fn
        self._gallery = gallery_fn

    def search(self, query: SearchQuery) -> list[dict]:
        return self._search(query)["results"]

    def context_directory_page(self, query):
        """One native, area-scoped page. Unknown geography never becomes a wider keyword search."""
        if not self.area_known(query.area):
            raise ValueError("Unknown Tabelog directory area")
        return self.search(query)

    def context_lead_detail(self, row, locale):
        info = self.detail(row["url"], locale, directory_locality=True)
        # detail.id names the requested URL; the JSON-LD locality is emitted
        # only for a Restaurant identifying the same branch in the response.
        return {**info, "_source_profile_verified": bool(info.get("_branch_locality"))}

    def search_page(self, query: SearchQuery):
        result = self._search(query)
        return result["results"], result.get("has_next")

    @staticmethod
    def discovery_filters(query: SearchQuery) -> dict:
        path, params = _search_filters(query)
        return {"area_path": path, "parameters": params}

    @staticmethod
    def area_scope(area):
        return area_path(area)

    @staticmethod
    def area_known(area) -> bool:
        return area_path(area) is not None

    @staticmethod
    def landmark(area):
        return landmark_info(area)

    @staticmethod
    def restaurant_id(url: str) -> str | None:
        return rst_id(url)

    @staticmethod
    def booking_link(url: str, locale: str) -> str | None:
        return booking_url(url, locale)

    def detail(self, url: str, locale: str, *, directory_locality=False) -> dict:
        return self._detail(argparse.Namespace(url=url, locale=locale, directory_locality=directory_locality))

    def enrich(self, venue: dict, locale: str, *, include_gallery: bool = True,
               meal: str | None = None, menu_mode: str = "always") -> dict:
        return self._card(argparse.Namespace(url=venue["url"], reviews=3, locale=locale,
                                             include_gallery=include_gallery, meal=meal,
                                             menu_mode=menu_mode))

    @staticmethod
    def review_mentions(url: str, locale: str, words) -> dict:
        """What the twenty newest reviews say with these words. One request, shared with `reviews_on`."""
        return review_sentences(fetch(newest_reviews(url, locale), locale), words)

    review_list = 20, 3  # reviews on a page, and the most pages worth a request

    def review_pages(self, venue: dict) -> int:
        """List pages to ask for at once. The dates on the first one decide about the others.

        A place with many reviews nearly always needs two. None when its pages come from elsewhere."""
        return 0 if self._detail is not detail else 2 if (venue.get("reviews") or 0) >= 400 else 1

    @staticmethod
    def reviews_on(venue: dict, locale: str, page: int) -> list:
        return parse_review_list(fetch(newest_reviews(venue["url"], locale, page), locale))

    @staticmethod
    def rating_bands_for(venue, locale):
        return rating_bands(fetch(_rst_base(venue["url"], locale) + "dtlratings/", locale))

    @staticmethod
    def reviews_in(venue: dict, lang: str) -> list:
        """Reviews to show a guest who does not read the pages' Chinese. Tabelog has them in English and Korean."""
        locale = {"en": "en", "ko": "kr"}.get(lang)
        return parse_reviews(fetch(_rst_base(venue["url"], locale) + "dtlrvwlst/", locale), 3) if locale else []

    @staticmethod
    def assisted_pacing():
        client.assisted_pacing()

    @property
    def blocked_status(self):
        return client.blocked_status

    @staticmethod
    def http_stats() -> dict:
        return dict(client.stats)

    def enrich_for_ranking(self, venue: dict, locale: str) -> dict:
        return self._card(argparse.Namespace(url=venue["url"], reviews=3, locale=locale,
                                             include_gallery=False, include_menus=False))

    def prefetch_detail(self, venue: dict, locale: str) -> dict:
        return self.detail(_rst_base(venue["url"], locale), locale)

    @staticmethod
    def forget_details(venues, locale: str) -> None:
        """Free the request queue from early reads of places that were not chosen."""
        client.forget([_rst_base(venue["url"], locale) for venue in venues])

    @staticmethod
    def put_off_menus(venue, locale: str) -> None:
        """The course and dish pages of this place are for its card alone, so all other pages go first."""
        base = _rst_base(venue["url"], locale)
        client.put_off([base + "party/", base + "dtlmenu/"])

    def enrich_shortlist(self, venue: dict, locale: str, *, on_photos=None, detail=None,
                         defer_courses=False) -> dict:
        """Reuse three complete rated excerpts. Fetch missing evidence concurrently."""
        base = _rst_base(venue["url"], locale)
        info = self.detail(base, locale) if detail is None else dict(detail)
        if on_photos:
            on_photos(card_photos(info))
        samples = (info.get("overview_reviews") or [])[:3]
        total_reviews = venue.get("reviews")
        if total_reviews is None:
            total_reviews = info.get("reviews")
        sampled = (
            (len(samples) == 3 and all(
                r.get("rating") is not None and (r.get("excerpt") or "").strip() for r in samples))
            or (total_reviews is not None and len(samples) >= total_reviews and all(
                (r.get("excerpt") or "").strip() for r in samples))
        )
        courses = info.get("courses") or []
        total = info.get("course_count")
        incomplete = total != 0 and (not courses or total is None or len(courses) < total)
        if incomplete and defer_courses:
            info["_courses_deferred"], incomplete = True, False
        course_source = "course_list" if incomplete else "detail"
        with ThreadPoolExecutor(max_workers=2) as ex:
            reviews = None if sampled else ex.submit(fetch, base + "dtlrvwlst/", locale)
            info["courses"] = parse_courses(fetch(base + "party/", locale), source_url=base+"party/") if incomplete else courses
            info["reviews_recent"] = samples if sampled else parse_reviews(reviews.result(), 3)
        info["_menus_deferred"] = True
        info["_directory_only"] = True
        info["data_sources"] = {"courses": course_source, "reviews": "overview_sample" if sampled else "review_list"}
        return info

    def identity(self, venue: dict, locale: str) -> dict:
        """Lists carry no position or phone, so the page says which restaurant a row is."""
        return self.detail(venue["url"], locale)

    def courses(self, venue: dict, locale: str) -> list[dict]:
        """The full course list, when the restaurant page shows only a part."""
        source_url = _rst_base(venue["url"], locale) + "party/"
        return parse_courses(fetch(source_url, locale), source_url=source_url)

    def menus(self, venue: dict, locale: str, info: dict) -> dict:
        base = _rst_base(venue["url"], locale)
        counts = info.get("menu_counts") or {}
        # Read the advertised drinks on explicit full-menu requests. On
        # shortlist cards only bars and cafes need the extra request.
        drinks = counts.get("drink") and (not info.get("_directory_only") or any(
            cuisine_id(token) in DRINK_PLACES for token in _genre_tokens(venue)))
        with ThreadPoolExecutor(max_workers=3) as ex:
            drink = ex.submit(_optional_menu_page, base + "dtlmenu/drink/", locale) if drinks else None
            lunch = ex.submit(_optional_menu_page, base + "dtlmenu/lunch/", locale) if counts.get("lunch") != 0 else None
            menu = ex.submit(_optional_menu_page, base + "dtlmenu/", locale) if counts.get("food") != 0 else None
            material = _menu_material(info, lunch.result() if lunch else "", menu.result() if menu else "",
                                      allow_external=not info.get("_directory_only"))
            if drink:
                drink_page = drink.result()
                material["drink_menu"] = parse_menu(drink_page or "", source_url=base + "dtlmenu/drink/")
                if drink_page is None or len(material["drink_menu"]) < counts["drink"]:
                    material["menu_status"] = "partial" if any(material.get(k) for k in ("menu", "lunch_menu", "drink_menu")) else material["menu_status"]
                elif material["drink_menu"] and material["menu_status"] == "unavailable":
                    material["menu_status"] = "loaded"
                links = material.setdefault("menu_links", [])
                links.append(base + "dtlmenu/drink/")
            return material


    def gallery(self, venue: dict, locale: str, *, categories=(1, 3, 4)) -> dict:
        return self._gallery(argparse.Namespace(url=venue["url"], locale=locale,
                                                categories=categories))

    def availability_slots(self, venue: dict, day: str, people, locale: str) -> list:
        venue_id = venue.get("id") or rst_id(venue.get("url"))
        try:
            return availability_slots(venue_id, day, people, locale)
        except HTTPError as error:
            # Asking for the times of a place that sells nothing online is an error 400. Its list of dates is empty then.
            if error.code != 400 or batch_availability_status([venue_id], locale).get(str(venue_id)) != {}:
                raise
            unsold = ValueError("This restaurant takes no online booking")
            unsold.payload = {"reason": "no_online_booking"}
            raise unsold from error

    def seat_state(self, venue: dict, day: str, people, locale: str, time: str | None = None) -> str | None:
        return seat_state(venue.get("id") or rst_id(venue.get("url")), day, locale)

    day_states = staticmethod(day_states)

    def batch_availability_status(self, rst_ids, locale: str = "tw") -> dict[str, dict[str, int]]:
        return batch_availability_status(rst_ids, locale)


def create_catalog() -> VenueCatalog:
    return TabelogCatalog(search_fn=search, detail_fn=detail, card_fn=card, gallery_fn=gallery)
