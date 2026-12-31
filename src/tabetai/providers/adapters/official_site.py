"""From a restaurant's own site to the booking pages it links to."""

import re
from html import unescape
from urllib.parse import urljoin, urlsplit

from tabetai.domain.street_address import street_evidence
from tabetai.domain.values import clean_html
from tabetai.domain.venue import names, phone_number, same_address, same_phone, similar_name
from tabetai.providers.adapters import resty
from tabetai.providers.transport.cooldown import refusal
from tabetai.providers.transport.plain import fetch as plain_fetch

MORE_PAGES = 2  # links followed on the same site when the first page has no booking link
MOST_READS = 3  # booking pages worth reading to find the branch

# system: (its links, the page to open). The first seven have seats we can read, in the order to ask them.
# Left out on purpose: AutoReserve, an agent that can charge the diner for booking, ResReserve, whose restaurants
# are on Ikyu, and Gurunavi, which adds little to Hot Pepper. The user then gets the official site and the phone.
SYSTEMS = {
    "resty": (resty.LINK, None),
    "tablecheck": (re.compile(r"tablecheck\.com/(?:[a-z]{2}(?:-[A-Za-z]{2})?/)?(?:shops/)?([\w-]+)/reserve"),
                   "https://www.tablecheck.com/en/shops/{}"),
    "ikyu": (re.compile(r"restaurant\.ikyu\.com/(\d{4,})"), "https://restaurant.ikyu.com/{}/"),
    "hotpepper": (re.compile(r"hotpepper\.jp/(strJ\w+)"), "https://www.hotpepper.jp/{}/"),
    # Choosing a time on its page holds a table. The seats are read from its month list, which holds nothing.
    "toreta": (re.compile(r"yoyaku\.toreta\.in/([\w-]+)"), "https://yoyaku.toreta.in/{}/"),
    "sevenrooms": (re.compile(
        r"sevenrooms\.com/(?:(?:reservations|explore)/|[^\"'#\s]*\?[^\"'#\s]*\b(?:venue|venue_url_key)=)"
        r"([A-Za-z0-9][A-Za-z0-9_-]{1,120})",
        re.I,
    ), "https://www.sevenrooms.com/reservations/{}"),
    "thefork": (re.compile(
        r"(?:thefork\.(?:com|fr|co\.uk|es|it|de|nl|be|ch|pt|at|se|pl)|lafourchette\.com)/restaurant/([\w-]+-r\d+)",
        re.I,
    ), "https://www.thefork.com/restaurant/{}"),
    # Their rules or their own refusal keep programs off these booking pages. The user gets the link.
    "omakase": (re.compile(r"//omakase\.in/(?:[a-z]{2}/)?r/(\w+)"), "https://omakase.in/ja/r/{}"),
    "opentable": (re.compile(
        r"opentable\.(?:com|jp|co\.jp|co\.uk|fr|de|es|it|nl|be|ch|at|ie|pt|se|dk|pl|eu)"
        r"/(?:[a-z]{2}(?:-[A-Z]{2})?/)?r/([\w-]+)",
        re.I,
    ), "https://www.opentable.com/r/{}"),
    "resy": (re.compile(r"resy\.com/(cities/[a-z0-9-]+/venues/[a-z0-9-]+)", re.IGNORECASE), "https://resy.com/{}"),
    "zenchef": (re.compile(
        r"zenchef\.com/[^\"'#\s]*\b(?:rid|restaurantId)=(\d+)|"
        r"zc-widget-config[^>]*\bdata-restaurant=[\"']?(\d+)|"
        r"\bdata-restaurant=[\"']?(\d+)[\"']?[^>]*zc-widget-config", re.I
    ), "https://bookings.zenchef.com/results?rid={}"),
    # European direct-booking widgets: recognized for handoff until dedicated seat readers are added.
    "covermanager": (re.compile(
        r"covermanager\.com/(?:[a-z]{2}/)?(?:reserve/module_restaurant|reservation/module_restaurant|reserve)/(?!gtmcrossdomain)([\w-]+)", re.I
    ), "https://www.covermanager.com/reserve/module_restaurant/{}"),
    "resdiary": (re.compile(
        r"(?:booking\.resdiary\.com|resdiary\.com)/(?:widget/Standard|TablePlus/Widget/Standard|restaurant)/([\w-]+)",
        re.I,
    ), "https://booking.resdiary.com/widget/Standard/{}"),
    "dish": (re.compile(
        r"(?:reservation\.dish\.co/(?:widget|landingPage)/(hydra-[\w-]+)"
        r"|(?:reserve\.dish\.co|reservation\.dish\.co/shortlink)/(\d+))", re.I
    ), "https://reservation.dish.co/widget/{}"),
    "inline": (re.compile(r"inline\.app/booking/([^/\"'#\s?]+/[^/\"'#\s?]+)", re.I),
               "https://inline.app/booking/{}"),
    "chope": (re.compile(r"chope\.co/([a-z-]+-restaurants/restaurant/[\w-]+)", re.I),
              "https://www.chope.co/{}"),
    "reztoran": (re.compile(r"reztoran\.com/(?:restoranlar|restaurants)/([\w-]+)", re.I),
                 "https://www.reztoran.com/restoranlar/{}"),
    "eatapp": (re.compile(r"eatapp\.co/(?:[a-z]{2}/)?reserve/([\w-]+)", re.I),
               "https://eatapp.co/reserve/{}"),
}
READABLE = ("resty", "tablecheck", "ikyu", "hotpepper", "toreta", "sevenrooms", "thefork",
            "zenchef", "covermanager", "dish", "resdiary", "opentable", "resy",
            "inline", "chope", "reztoran", "eatapp")
_PHONE = r"(?<!\d)0\d{1,4}[-(（ ]\d{1,4}[-)） ]\d{3,4}(?!\d)"
_INTL_PHONE = re.compile(r"(?:\+|(?<!\d)00[\s.-]?)(?:[1-9]\d{0,2})[\s.-]?(?:\(\d+\)|\d)(?:[\s.-]?\d){6,14}")
_BOOKING_PAGE = re.compile(r"reserv|r[eé]serv|booking|yoyaku|buch(?:ung|en)|prenot|boek(?:en)?|boka|bestill|table", re.I)
_BOOKING_LABEL = re.compile(r"予約|r[eé]serv|book|reserv|prenot|buch|boek|boka", re.I)


def _site(url):
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def _text(html):
    # A cut at a link leaves its tag open on one side.
    return clean_html("<" + re.sub(r"<[^>]*$", "", html))


def _links(system, page):
    """{booking page: [the words before it, the words after it]}, up to the neighbouring links."""
    pattern, _ = SYSTEMS[system]
    found, around = list(pattern.finditer(page)), {}
    for i, link in enumerate(found):
        start = found[i - 1].end() if i else max(0, link.start() - 1500)
        end = found[i + 1].start() if i + 1 < len(found) else link.end() + 1500
        key = tuple(group for group in link.groups() if group is not None)
        before, after = around.setdefault(key, ["", ""])
        around[key] = [f"{before} {_text(page[start:link.start()])}", f"{after} {_text(page[link.end():end])}"]
    return around


def _hint(around, venue):
    """How well the words beside a link fit the restaurant: 3 phone, 2 address, 1 name. Only its page proves it."""
    venue_phone = venue.get("telephone")
    for text in around:
        found = re.findall(_PHONE, text) + [m.strip() for m in _INTL_PHONE.findall(text)]
        if any(same_phone(number, venue_phone) for number in found):
            return 3
    for text in around:
        name, *_ = re.split(r"\s*(?:\d{3}-\d{4}|〒)", text.strip())
        if similar_name(name, venue.get("name")):
            addr_text = _INTL_PHONE.sub(" ", re.split(_PHONE, text)[0])
            if same_address(addr_text, venue.get("address")) or street_evidence(addr_text, venue.get("address")) is True:
                return 2
            return 1
    words = re.sub(r"\s", "", " ".join(around))
    return int(any(len(label) >= 3 and label in words for label in (re.sub(r"\s", "", n) for n in names(venue))))


def _worth_reading(page, venue):
    """Links whose own page can prove the branch, the likeliest first."""
    ranked, tied = [], set()
    for order, system in enumerate(READABLE):
        rows = {ref: _hint(around, venue) for ref, around in _links(system, page).items()}
        best = max(rows.values(), default=0)
        if best or len(rows) <= MOST_READS:  # never try the branches of a chain one by one
            likely = [(-hint, order, system, ref) for ref, hint in rows.items() if hint == best]
            ranked += likely
            if len(likely) > 1:
                tied.add(system)  # nothing on the site says which one is meant
    return [{**_link(system, ref), **({"tied": True} if system in tied else {})} for _, _, system, ref in sorted(ranked, key=lambda row: row[:2])][:MOST_READS]


def _link(system, ref):
    if system == "resty":
        url = resty.form_url(ref)
    elif system == "dish" and ref[0].isdigit():
        url = f"https://reservation.dish.co/shortlink/{ref[0]}"
    else:
        url = SYSTEMS[system][1].format(ref[0])
    return {"system": system, "ref": ref, "url": url}


def _only_links(pages, venue):
    """Other systems, when the site is about this one restaurant: its phone is the only one there."""
    chain = any(len({ref for page in pages for ref in _links(system, page)}) > 1 for system in READABLE)
    if chain:
        return []
    venue_phone = venue.get("telephone")
    domestic = phone_number(venue_phone)
    if domestic:
        text = " ".join(re.sub(rf"(?i)(?:fax|ファックス|ＦＡＸ)\W{{0,8}}{_PHONE}", " ", _text(page)) for page in pages)
        phones = {number for match in re.findall(_PHONE, text) if (number := phone_number(match))}
        if phones != {domestic}:
            return []
    else:
        if not venue_phone:
            return []
        text = " ".join(re.sub(r"(?i)fax\W{0,8}\+[\d\s().-]{7,20}", " ", _text(page)) for page in pages)
        found_phones = [m.strip() for m in _INTL_PHONE.findall(text)]
        if not found_phones or not all(same_phone(p, venue_phone) for p in found_phones):
            return []
    refs = {system: {ref for page in pages for ref in _links(system, page)} for system in SYSTEMS if system not in READABLE}
    return [_link(system, *found) for system, found in refs.items() if len(found) == 1]


def booking_links(url, venue, fetch=plain_fetch):
    """What the site links to: `read` can prove the branch and mostly has seats, `open` is only a link."""
    direct_page = f'<a href="{unescape(url)}"></a>'
    if direct := _worth_reading(direct_page, venue):
        return {"read": direct, "open": [], "seen": True}
    urls, pages, seen = [url], [], False
    for step in range(1 + MORE_PAGES):
        if step >= len(urls):
            break
        try:
            page = fetch(urls[step])
        except (OSError, ValueError) as error:
            if step == 0 or refusal(error)[0]:
                raise
            continue
        page = re.sub(r"<!--.*?-->", " ", page, flags=re.S)  # closed branches stay in comments
        # Some sites are a page on a booking system themselves.
        page = f'<a href="{urls[step]}"></a> ' + unescape(page).replace("\\/", "/")
        pages.append(page)
        seen = seen or any(pattern.search(page) for pattern, _ in SYSTEMS.values())
        if read := _worth_reading(page, venue):
            return {"read": read, "open": _only_links(pages, venue), "seen": True}
        if any(_links(system, page) for system in READABLE):
            break
        if step == 0:
            for href, label in re.findall(r'<a\b[^>]*href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', page, re.S):
                target = urljoin(url, href)
                if (_site(target) == _site(url) and target not in urls and len(urls) <= MORE_PAGES
                        and (_BOOKING_PAGE.search(href) or _BOOKING_LABEL.search(label))):
                    urls.append(target)
    return {"read": [], "open": _only_links(pages, venue), "seen": seen}
