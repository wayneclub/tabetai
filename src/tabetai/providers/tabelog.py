"""Read-only Tabelog transport, parsers, and catalog adapter."""
import argparse
import html as htmlmod
import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from tabetai.ports.catalog import SearchQuery, VenueCatalog
from tabetai.providers.http import client
from tabetai.domain.signals import _online_booking
from tabetai.domain.values import _dedup_photos, budget_low, restaurant_photos

BASE = "https://tabelog.com"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
def fetch(url, locale="tw"):
    return client.fetch(url, {"User-Agent": UA,
                              "Accept-Language": "zh-TW" if locale == "tw" else "en"})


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
AREA_PATHS = {
    "kawaguchiko": "yamanashi/A1903/A190303",
    "富士吉田": "yamanashi/A1903/A190301", "fujiyoshida": "yamanashi/A1903/A190301",
    **dict.fromkeys(("河口湖駅", "河口湖站", "河口湖車站", "kawaguchiko station"), "yamanashi/A1903/A190303/R2844"),
    **dict.fromkeys(("富士山駅", "富士山站", "富士山車站", "mt fuji station", "fujisan station"), "yamanashi/A1903/A190301/R8813"),
    "銀座": "tokyo/A1301/A130101", "有樂町": "tokyo/A1301/A130102",
    "有楽町": "tokyo/A1301/A130102", "日比谷": "tokyo/A1301/A130102",
    "新橋": "tokyo/A1301/A130103", "汐留": "tokyo/A1301/A130103",
    "丸之內": "tokyo/A1302/A130201", "丸の内": "tokyo/A1302/A130201",
    "澀谷": "tokyo/A1303/A130301", "渋谷": "tokyo/A1303/A130301",
    "新宿": "tokyo/A1304/A130401", "池袋": "tokyo/A1305/A130501",
    "難波": "osaka/A2701/A270202", "なんば": "osaka/A2701/A270202",
    "梅田": "osaka/A2701/A270101", "大阪站": "osaka/A2701/A270101",
    "京都站": "kyoto/A2601/A260101", "京都駅": "kyoto/A2601/A260101",
    "上野": "tokyo/A1311/A131101", "御徒町": "tokyo/A1311/A131101", "上野御徒町": "tokyo/A1311/A131101",
    "淺草": "tokyo/A1311/A131102", "浅草": "tokyo/A1311/A131102",
    "六本木": "tokyo/A1307/A130701", "六本木一丁目": "tokyo/A1307/A130701", "乃木坂": "tokyo/A1307/A130701", "麻布十番": "tokyo/A1307/A130702",
    "ginza": "tokyo/A1301/A130101", "yurakucho": "tokyo/A1301/A130102",
    "hibiya": "tokyo/A1301/A130102", "shimbashi": "tokyo/A1301/A130103",
    "shiodome": "tokyo/A1301/A130103", "marunouchi": "tokyo/A1302/A130201",
    "shibuya": "tokyo/A1303/A130301", "shinjuku": "tokyo/A1304/A130401",
    "ikebukuro": "tokyo/A1305/A130501", "namba": "osaka/A2701/A270202",
    "umeda": "osaka/A2701/A270101", "osaka station": "osaka/A2701/A270101",
    "kyoto station": "kyoto/A2601/A260101", "ueno": "tokyo/A1311/A131101",
    "okachimachi": "tokyo/A1311/A131101", "asakusa": "tokyo/A1311/A131102",
    "roppongi": "tokyo/A1307/A130701",
    "nogizaka": "tokyo/A1307/A130701", "azabu-juban": "tokyo/A1307/A130702",
    "東京": "tokyo", "tokyo": "tokyo", "大阪": "osaka", "osaka": "osaka",
    "京都": "kyoto", "kyoto": "kyoto", "名古屋": "aichi", "nagoya": "aichi",
    "福岡": "fukuoka", "fukuoka": "fukuoka", "札幌": "hokkaido", "sapporo": "hokkaido",
    "神戶": "hyogo", "神戸": "hyogo", "kobe": "hyogo", "橫濱": "kanagawa", "横浜": "kanagawa",
    "yokohama": "kanagawa", "箱根": "kanagawa/A1410", "hakone": "kanagawa/A1410",
    "銀座駅": "tokyo/A1301/A130101", "新宿駅": "tokyo/A1304/A130401",
    "긴자": "tokyo/A1301/A130101", "신주쿠": "tokyo/A1304/A130401",
    "시부야": "tokyo/A1303/A130301", "우에노": "tokyo/A1311/A131101",
    "롯폰기": "tokyo/A1307/A130701", "난바": "osaka/A2701/A270202",
    "우메다": "osaka/A2701/A270101", "이케부쿠로": "tokyo/A1305/A130501",
    # Codes verified through the landmark table below.
    "鎌倉": "kanagawa/A1404/A140402",
    "镰仓": "kanagawa/A1404/A140402",
    "kamakura": "kanagawa/A1404/A140402",
    "祇園": "kyoto/A2601/A260301",
    "祇园": "kyoto/A2601/A260301",
    "gion": "kyoto/A2601/A260301",
    "奈良": "nara/A2901/A290101",
    "nara": "nara/A2901/A290101",
    "天神": "fukuoka/A4001/A400103",
}


# Landmark -> Tabelog area mapping (verified 2026-12-21 against Tabelog
# restaurant/area page URLs in or beside each landmark). Keys are accepted
# input aliases in several languages; values carry the area-code path, the
# Tabelog area name, and the nearest station(s). Note Kyoto/Osaka child
# codes do not extend the parent prefix (kyoto/A2601/A26xxxx,
# osaka/A2701/A2702xx) -- never assume prefix inheritance.
# The agent maps any other landmark from geographic knowledge to the
# nearest station/area and passes that area (or an explicit code path);
# this table only covers common sights so they never fall back to a
# Japan-wide keyword search.
LANDMARKS = {
    "大阪城": ("osaka/A2701/A270104", "天満橋・谷町四丁目", "大阪城公園/谷町四丁目"),
    "osaka castle": ("osaka/A2701/A270104", "天満橋・谷町四丁目", "大阪城公園/谷町四丁目"),
    "오사카성": ("osaka/A2701/A270104", "天満橋・谷町四丁目", "大阪城公園/谷町四丁目"),
    "東京鐵塔": ("tokyo/A1314/A131401", "浜松町・芝公園", "赤羽橋"),
    "東京タワー": ("tokyo/A1314/A131401", "浜松町・芝公園", "赤羽橋"),
    "tokyo tower": ("tokyo/A1314/A131401", "浜松町・芝公園", "赤羽橋"),
    "도쿄타워": ("tokyo/A1314/A131401", "浜松町・芝公園", "赤羽橋"),
    "淺草寺": ("tokyo/A1311/A131102", "浅草", "浅草"),
    "浅草寺": ("tokyo/A1311/A131102", "浅草", "浅草"),
    "senso-ji": ("tokyo/A1311/A131102", "浅草", "浅草"),
    "센소지": ("tokyo/A1311/A131102", "浅草", "浅草"),
    "清水寺": ("kyoto/A2601/A260301", "祇園", "清水五条/祇園四条"),
    "kiyomizu-dera": ("kyoto/A2601/A260301", "祇園", "清水五条/祇園四条"),
    "기요미즈데라": ("kyoto/A2601/A260301", "祇園", "清水五条/祇園四条"),
    "伏見稻荷": ("kyoto/A2601/A260601", "伏見稲荷・伏見桃山", "稲荷/伏見稲荷"),
    "伏見稲荷": ("kyoto/A2601/A260601", "伏見稲荷・伏見桃山", "稲荷/伏見稲荷"),
    "fushimi inari": ("kyoto/A2601/A260601", "伏見稲荷・伏見桃山", "稲荷/伏見稲荷"),
    "후시미이나리": ("kyoto/A2601/A260601", "伏見稲荷・伏見桃山", "稲荷/伏見稲荷"),
    "嵐山": ("kyoto/A2601/A260403", "嵯峨・嵐山・保津峡", "嵐山/嵯峨嵐山"),
    "arashiyama": ("kyoto/A2601/A260403", "嵯峨・嵐山・保津峡", "嵐山/嵯峨嵐山"),
    "아라시야마": ("kyoto/A2601/A260403", "嵯峨・嵐山・保津峡", "嵐山/嵯峨嵐山"),
    "東京晴空塔": ("tokyo/A1312/A131203", "押上", "押上"),
    "東京スカイツリー": ("tokyo/A1312/A131203", "押上", "押上"),
    "tokyo skytree": ("tokyo/A1312/A131203", "押上", "押上"),
    "도쿄스카이트리": ("tokyo/A1312/A131203", "押上", "押上"),
    "澀谷十字路口": ("tokyo/A1303/A130301", "渋谷", "渋谷"),
    "忠犬八公": ("tokyo/A1303/A130301", "渋谷", "渋谷"),
    "shibuya crossing": ("tokyo/A1303/A130301", "渋谷", "渋谷"),
    "hachiko": ("tokyo/A1303/A130301", "渋谷", "渋谷"),
    "明治神宮": ("tokyo/A1306/A130601", "原宿・表参道・青山", "原宿/明治神宮前"),
    "meiji jingu": ("tokyo/A1306/A130601", "原宿・表参道・青山", "原宿/明治神宮前"),
    "메이지신궁": ("tokyo/A1306/A130601", "原宿・表参道・青山", "原宿/明治神宮前"),
    "築地市場": ("tokyo/A1313/A131301", "築地", "築地/築地市場"),
    "築地場外市場": ("tokyo/A1313/A131301", "築地", "築地/築地市場"),
    "tsukiji": ("tokyo/A1313/A131301", "築地", "築地/築地市場"),
    "츠키지": ("tokyo/A1313/A131301", "築地", "築地/築地市場"),
    "道頓堀": ("osaka/A2701/A270202", "難波・日本橋・道頓堀", "なんば"),
    "dotonbori": ("osaka/A2701/A270202", "難波・日本橋・道頓堀", "なんば"),
    "도톤보리": ("osaka/A2701/A270202", "難波・日本橋・道頓堀", "なんば"),
    "通天閣": ("osaka/A2701/A270206", "恵美須・今宮・芦原", "恵美須町/動物園前"),
    "tsutenkaku": ("osaka/A2701/A270206", "恵美須・今宮・芦原", "恵美須町/動物園前"),
    "츠텐카쿠": ("osaka/A2701/A270206", "恵美須・今宮・芦原", "恵美須町/動物園前"),
    "金閣寺": ("kyoto/A2601/A260501", "金閣寺・北野天満宮周辺", "北野白梅町"),
    "kinkaku-ji": ("kyoto/A2601/A260501", "金閣寺・北野天満宮周辺", "北野白梅町"),
    "킨카쿠지": ("kyoto/A2601/A260501", "金閣寺・北野天満宮周辺", "北野白梅町"),
    "奈良公園": ("nara/A2901/A290101", "奈良市・近鉄奈良", "近鉄奈良"),
    "nara park": ("nara/A2901/A290101", "奈良市・近鉄奈良", "近鉄奈良"),
    "나라공원": ("nara/A2901/A290101", "奈良市・近鉄奈良", "近鉄奈良"),
    "鎌倉大佛": ("kanagawa/A1404/A140402", "鎌倉", "長谷"),
    "鎌倉大仏": ("kanagawa/A1404/A140402", "鎌倉", "長谷"),
    "kamakura daibutsu": ("kanagawa/A1404/A140402", "鎌倉", "長谷"),
    "가마쿠라 대불": ("kanagawa/A1404/A140402", "鎌倉", "長谷"),
    "河口湖": ("yamanashi/A1903/A190303", "河口湖・鳴沢", "河口湖"),
    "富士山河口湖": ("yamanashi/A1903/A190303", "河口湖・鳴沢", "河口湖"),
    "lake kawaguchi": ("yamanashi/A1903/A190303", "河口湖・鳴沢", "河口湖"),
    "가와구치호": ("yamanashi/A1903/A190303", "河口湖・鳴沢", "河口湖"),
    "札幌大通公園": ("hokkaido/A0101/A010102", "大通", "大通"),
    "大通公園": ("hokkaido/A0101/A010102", "大通", "大通"),
    "odori park": ("hokkaido/A0101/A010102", "大通", "大通"),
    "오도리공원": ("hokkaido/A0101/A010102", "大通", "大通"),
    "福岡天神": ("fukuoka/A4001/A400103", "天神", "天神"),
    "tenjin": ("fukuoka/A4001/A400103", "天神", "天神"),
    "텐진": ("fukuoka/A4001/A400103", "天神", "天神"),
    "名古屋城": ("aichi/A2301/A230109", "名古屋城周辺", "名古屋城/名城公園"),
    "nagoya castle": ("aichi/A2301/A230109", "名古屋城周辺", "名古屋城/名城公園"),
    "나고야성": ("aichi/A2301/A230109", "名古屋城周辺", "名古屋城/名城公園"),
    "姬路城": ("hyogo/A2805/A280501", "姫路", "姫路"),
    "姫路城": ("hyogo/A2805/A280501", "姫路", "姫路"),
    "himeji castle": ("hyogo/A2805/A280501", "姫路", "姫路"),
    "히메지성": ("hyogo/A2805/A280501", "姫路", "姫路"),
    "嚴島神社": ("hiroshima/A3402/A340202", "宮島", "宮島口"),
    "厳島神社": ("hiroshima/A3402/A340202", "宮島", "宮島口"),
    "itsukushima": ("hiroshima/A3402/A340202", "宮島", "宮島口"),
    "이츠쿠시마": ("hiroshima/A3402/A340202", "宮島", "宮島口"),
}

def landmark_info(area):
    """Mapping disclosure for a landmark --area, else None."""
    if not area: return None
    key = area.strip()
    hit = LANDMARKS.get(key) or LANDMARKS.get(key.lower())
    if not hit: return None
    return {"landmark": key, "area_path": hit[0], "area_name": hit[1],
            "nearest_station": hit[2]}

_AREA_PATH_RE = re.compile(r"^[a-z]+(?:/A\d{4}(?:/A\d{6})?)?$")

def area_path(area):
    if not area: return None
    area = area.strip()
    if "/" in area:  # explicit code path, e.g. tokyo/A1301/A130101; validated
        return area.strip("/") if _AREA_PATH_RE.match(area.strip("/")) else None
    hit = AREA_PATHS.get(area) or AREA_PATHS.get(area.lower())
    if hit: return hit
    lm = landmark_info(area)
    return lm["area_path"] if lm else None


# ---------- search ----------

def parse_list(page):
    """Parse an rstLst list page into a list of restaurant dicts."""
    out = []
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
        photos = list(dict.fromkeys(
            re.findall(r'(https://tblg\.k-img\.com/restaurant/images/Rvw/[^"\'\s&]+\.jpg)', b)
        ))[:5]
        holiday_m = re.search(r'list-rst__holiday-text"[^>]*>(.*?)</', b, re.S)
        holiday = clean(holiday_m.group(1)) if holiday_m and clean(holiday_m.group(1)) else None
        tags = [t for t in (clean(x) for x in re.findall(r'list-rst__search-word-item"[^>]*>(.*?)</', b, re.S)) if t]
        award_m = re.search(r'list-rst__award-tooltip"[^>]*>(.*?)</', b, re.S)
        award = clean(award_m.group(1)) if award_m and clean(award_m.group(1)) else None
        pr_m = re.search(r'list-rst__pr-title[^"]*"[^>]*>(.*?)</', b, re.S)
        pr_title = clean(pr_m.group(1)) if pr_m else None
        if not pr_title:
            pr_title = None
        item = {
            "name": clean(name.group(1)),
            "id": rst_id(m.group(1)),
            "url": m.group(1),
            "rating": float(rating.group(1)) if rating else None,
            "reviews": int(reviews.group(1).replace(",", "")) if reviews else None,
            "area_genre": clean(area_genre.group(1)) if area_genre else None,
            "budget_dinner": budgets[0].strip() if len(budgets) > 0 else None,
            "budget_lunch": budgets[1].strip() if len(budgets) > 1 else None,
            "online_booking": "list-rst__calendar-title" in b,
            "photo_url": photos[0] if photos else (re.search(r'(https://tblg\.k-img\.com/[^"]+\.jpg)', b) or [None, None])[1],
            "available_times": sorted(set(
                f"{t[:2]}:{t[2:]}" for t in re.findall(r"visit_time=(\d{4})", b))),
        }
        if photos:
            item["photos"] = photos
        if holiday:
            item["holiday"] = holiday
        if tags:
            item["tags"] = tags
        if award:
            item["award"] = award
        if pr_title:
            item["pr_title"] = pr_title
        out.append(item)
    return out

GENRE_KEYWORDS = {"teppanyaki": "鉄板焼", "korean": "韓国料理", "gyutan": "牛タン", "churrasco": "シュラスコ", "nabe": "鍋", "crab": "かに", "dessert": "スイーツ"}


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
        # Tabelog has no teppanyaki slug (genre_name=teppanyaki does not filter); narrow by keyword instead
        kw = GENRE_KEYWORDS.get(args.genre)
        if kw:
            words.append(kw); params["sw"] = " ".join(words)
        else:
            params["genre_name"] = {"hoto": "RC012404", "tofu": "RC019910", "shabu": "RC0121", "sukiyaki": "RC010701"}.get(args.genre, args.genre)
    if getattr(args, "vacancy_date", None):
        params["svd"] = args.vacancy_date.replace("-", "")
        params["vac_net"] = "1"
        if getattr(args, "vacancy_time", None):
            params["svt"] = args.vacancy_time.replace(":", "")
        if getattr(args, "people", None):
            params["svps"] = str(args.people)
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
    if getattr(args, "min_rating", None):
        results = [r for r in results if (r["rating"] or 0) >= args.min_rating]
    if getattr(args, "max_lunch_budget", None):
        results = [r for r in results
                   if (budget_low(r.get("budget_lunch")) or 10**9) <= args.max_lunch_budget]
    for r in results:
        r["budget_lunch_low"] = budget_low(r.get("budget_lunch"))
    results.sort(key=lambda r: -(r["rating"] or 0))
    has_next = bool(re.search(r"""<a\b[^>]*(?:rel=["']next["']|c-pagination__arrow--next)""",
                              pages[-1], re.I))
    return {"query": params, "area_path": apath, "has_next": has_next, "parsed": total, "kept": len(results),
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
              "photos": "photos", "写真": "photos", "照片": "photos", "사진": "photos"}
    counts = {}
    for item in re.findall(r'<li\b[^>]*>(.*?)</li>', nav[1], re.S):
        label = re.search(r'rstdtl-navi__sublist-item-genre[\"\'][^>]*>(.*?)(?=<span)', item, re.S)
        count = re.search(r'rstdtl-navi__sublist-item-count[\"\'][^>]*>.*?<em>([\d,]+)</em>', item, re.S)
        key = labels.get(clean(label[1]).casefold()) if label else None
        if key and count:
            counts[key] = int(count[1].replace(",", ""))
    return counts


def detail(args):
    url = args.url
    if not url.startswith("http"):
        raise ValueError("detail needs a full restaurant URL (from search results)")
    # normalize to the requested locale
    url = re.sub(r"tabelog\.com/(tw|en|kr|cn|th)/", f"tabelog.com/{args.locale}/", url)
    if not re.search(r"tabelog\.com/(tw|en)/", url):
        url = url.replace("tabelog.com/", f"tabelog.com/{args.locale}/", 1)
    page = fetch(url, args.locale)

    info = {"url": url, "id": rst_id(url),
            "booking_url": booking_url(url, args.locale)}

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
        info["name"] = data.get("name")
        info["cuisine"] = data.get("servesCuisine")
        info["price_range"] = data.get("priceRange")
        info["telephone"] = data.get("telephone")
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
    info["payment_methods"] = pick("付款方式", "支払い方法", "支払方法", "お支払い", "Payment", "결제")
    info["closed"] = None
    if info["hours"]:
        m = re.search(r"(?:店休日|定休日|Closed)[：:\s]*(.+?)(?:※|■|$)", info["hours"])
        if m:
            info["closed"] = m.group(1).strip()
    # High-res hero images: 640x640_rect URLs embedded in the detail page JSON
    # (measured width 480-640). Never rewrite a 150x150_square size string by
    # hand; some rewritten sizes 404 or come back blank.
    heroes = parse_photos(page, 8)
    info["hero_photo_urls"] = heroes[:8]
    info["hero_photo_url"] = heroes[0] if heroes else None
    info["awards"] = [a for a in ("百名店", "食べログアワード", "Tabelog Award", "BRONZE", "SILVER", "GOLD")
                      if a in page]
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
            "js-show-yoyaku-modal" in page or "potentialAction" in page)})
    info["courses"] = parse_courses(page)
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
    if not re.search(r"tabelog\.com/(tw|en)/", url):
        url = url.replace("tabelog.com/", f"tabelog.com/{locale}/", 1)
    return url.rstrip("/") + "/"

def parse_courses(page):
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
        out.append({
            "name": t,
            "meal": "lunch" if ("午餐" in t or "ランチ" in t or re.search(r"\blunch\b", t, re.I)) else
                    ("dinner" if ("晚餐" in t or "ディナー" in t or re.search(r"\bdinner\b", t, re.I)) else None),
            "price_jpy": int(price.group(1).replace(",", "")) if price else None,
            "url": link.group(1) if link else None,
            "photo_url": img.group(1) if img else None,
            "summary": clean(summary.group(1))[:300] if summary else None,
            "rule": clean(rule.group(1))[:300] if rule else None,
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


def parse_menu(page, limit=12):
    out = []
    for b in re.split(r'rstdtl-menu-lst__info-inner"', page)[1:]:
        title = re.search(r'rstdtl-menu-lst__menu-title">(.*?)</', b, re.S)
        price = re.search(r'JPY\s*([\d,]+)', b)
        desc = re.search(r'rstdtl-menu-lst__desc">(.*?)</', b, re.S)
        if title:
            out.append({"name": clean(title.group(1)),
                        "price_jpy": int(price.group(1).replace(",", "")) if price else None,
                        "desc": clean(desc.group(1))[:200] if desc else None})
        if len(out) >= limit:
            break
    return out

class _LimitedRedirect(urllib.request.HTTPRedirectHandler):
    max_redirections = 3

_external_opener = urllib.request.build_opener(_LimitedRedirect)

def _fetch_external(url):
    """Fetch an official-site page with SSRF/size limits: http(s) only, no
    private/loopback hosts, at most 3 redirects, 2 MB cap."""
    import ipaddress, socket
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("official url must be http(s)")
    host = parts.hostname.lower()
    if host in ("localhost",) or host.endswith((".local", ".internal")):
        raise ValueError("official url host not allowed")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError("official url host not allowed")
    except ValueError as e:
        if "not allowed" in str(e): raise
    url = urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=%")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with _external_opener.open(req, timeout=25) as r:
        final = urllib.parse.urlsplit(r.geturl())
        if final.scheme not in ("http", "https"):
            raise ValueError("official url redirect not allowed")
        return r.read(2_000_000).decode("utf-8", "ignore")

def parse_official_menu(official_url, limit=10):
    """Extract an official-site menu: find the menu subpage, pull item+price pairs.
    Returns [] when nothing can be extracted; never invent items. Names stay in
    the original language; translation/formatting follows SKILL.md."""
    try:
        page = _fetch_external(official_url)
    except Exception:
        return [], official_url
    menu_url = official_url
    cands = []
    for href, text in re.findall(r'href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
        t = clean(text)
        if any(k in t for k in ("店内メニュー", "メニュー", "お品書き")) or "menu" in href.lower():
            if any(k in t for k in ("ドリンク", "テイクアウト", "飲み物")):
                continue
            cands.append(urllib.parse.urljoin(official_url, htmlmod.unescape(href)))
    if cands:
        menu_url = cands[0]
        try:
            page = _fetch_external(menu_url)
        except Exception:
            pass
    # images and text separately: official-menu images pair with items in order as
    # left thumbnails in the menu UI; text-only when no image is found
    _imgs = []
    for _src in re.findall(r'<img[^>]+(?:src|data-src)="([^"]+)"', page):
        _u = urllib.parse.urljoin(menu_url, htmlmod.unescape(_src))
        if _u.startswith("http") and not any(k in _u.lower() for k in ("logo", "icon", "sprite", "favicon")) and _u not in _imgs:
            _imgs.append(_u)
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", page, flags=re.S)
    text = htmlmod.unescape(re.sub(r"<[^>]+>", "\n", text))
    joined = re.sub(r"\s+", "", text)
    items, seen = [], set()
    for name, price in re.findall(r"([一-龥ぁ-んァ-ヶー・（）()0-9０-９gｇ]{2,30}?)(?:単品)?([0-9,]{3,7})円", joined):
        name = re.sub(r"^.*?(?:税込価格|付きます|自由です|揚げ物|カツとカレー|追加の1品|おつまみ)", "", name)
        name = re.sub(r"^(?:上記写真[）)]?|定食|単品)+", "", name).strip("・（）()")
        if len(name) < 2 or name in ("定食", "単品") or name in seen or any(k in name for k in ("メニュー", "ホーム", "営業時間", "所在地")):
            continue
        seen.add(name)
        items.append({"name": name, "price_jpy": int(price.replace(",", "")),
                      "desc": None, "source": "official_menu",
                      "photo_url": _imgs[len(items)] if len(items) < len(_imgs) else None})
        if len(items) >= limit:
            break
    return items, menu_url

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
    material = {"lunch_menu": parse_menu(lunch_page) if lunch_page else [],
                "menu": parse_menu(menu_page) if menu_page else [],
                "official_menu": [], "official_menu_url": None,
                "_menus_deferred": False,
                "menu_status": ("loaded" if lunch_page is not None and menu_page is not None else
                                "partial" if lunch_page is not None or menu_page is not None else "unavailable")}
    if allow_external and not info.get("courses") and not material["lunch_menu"] and not material["menu"] and info.get("official_url"):
        material["official_menu"], material["official_menu_url"] = parse_official_menu(info["official_url"])
        if material["official_menu"]:
            material["menu"] = material["official_menu"]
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
        info["courses"] = parse_courses(f_courses.result())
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


class TabelogCatalog:
    """Translate the discovery interface to the existing provider commands."""

    def __init__(self, search_fn=search, detail_fn=detail, card_fn=card, gallery_fn=gallery):
        self._search = search_fn
        self._detail = detail_fn
        self._card = card_fn
        self._gallery = gallery_fn

    def search(self, query: SearchQuery) -> list[dict]:
        return self._search(query)["results"]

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

    def detail(self, url: str, locale: str) -> dict:
        return self._detail(argparse.Namespace(url=url, locale=locale))

    def enrich(self, venue: dict, locale: str, *, include_gallery: bool = True,
               meal: str | None = None, menu_mode: str = "always") -> dict:
        return self._card(argparse.Namespace(url=venue["url"], reviews=3, locale=locale,
                                             include_gallery=include_gallery, meal=meal,
                                             menu_mode=menu_mode))

    @staticmethod
    def http_stats() -> dict:
        return dict(client.stats)

    def enrich_for_ranking(self, venue: dict, locale: str) -> dict:
        return self._card(argparse.Namespace(url=venue["url"], reviews=3, locale=locale,
                                             include_gallery=False, include_menus=False))

    def prefetch_detail(self, venue: dict, locale: str) -> dict:
        return self.detail(_rst_base(venue["url"], locale), locale)

    def enrich_shortlist(self, venue: dict, locale: str, *, on_photos=None, detail=None,
                         defer_courses=False) -> dict:
        """Reuse three complete rated excerpts. Fetch missing evidence concurrently."""
        base = _rst_base(venue["url"], locale)
        info = self.detail(base, locale) if detail is None else dict(detail)
        if on_photos:
            on_photos(restaurant_photos(info)[:5])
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
            info["courses"] = parse_courses(fetch(base + "party/", locale)) if incomplete else courses
            info["reviews_recent"] = samples if sampled else parse_reviews(reviews.result(), 3)
        info["_menus_deferred"] = True
        info["_directory_only"] = True
        info["data_sources"] = {"courses": course_source, "reviews": "overview_sample" if sampled else "review_list"}
        return info

    def courses(self, venue: dict, locale: str) -> list[dict]:
        """The full course list, when the restaurant page shows only a part."""
        return parse_courses(fetch(_rst_base(venue["url"], locale) + "party/", locale))

    def menus(self, venue: dict, locale: str, info: dict) -> dict:
        base = _rst_base(venue["url"], locale)
        counts = info.get("menu_counts") or {}
        with ThreadPoolExecutor(max_workers=2) as ex:
            lunch = ex.submit(_optional_menu_page, base + "dtlmenu/lunch/", locale) if counts.get("lunch") != 0 else None
            menu = ex.submit(_optional_menu_page, base + "dtlmenu/", locale) if counts.get("food") != 0 else None
            return _menu_material(info, lunch.result() if lunch else "", menu.result() if menu else "",
                                  allow_external=not info.get("_directory_only"))

    def recommendation_photos(self, venue: dict, locale: str) -> dict:
        base = _rst_base(venue["url"], locale)
        return {"additional_photo_urls": parse_photos(fetch(base + "dtlphotolst/", locale), 8)}


    def gallery(self, venue: dict, locale: str, *, categories=(1, 3, 4)) -> dict:
        return self._gallery(argparse.Namespace(url=venue["url"], locale=locale,
                                                categories=categories))

    def availability_slots(self, venue: dict, day: str, people, locale: str) -> list:
        return availability_slots(venue.get("id") or rst_id(venue.get("url")),
                                  day, people, locale)


def create_catalog() -> VenueCatalog:
    return TabelogCatalog(search_fn=search, detail_fn=detail, card_fn=card, gallery_fn=gallery)
