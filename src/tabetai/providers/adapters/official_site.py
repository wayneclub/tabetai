"""From a restaurant's own site to the booking pages it links to."""

import re
from html import unescape
from urllib.parse import urljoin, urlsplit

from tabetai.domain.values import clean_html
from tabetai.domain.venue import names, phone_number, proven_by_contact, same_address, same_phone, similar_name
from tabetai.providers.adapters import resty
from tabetai.providers.transport.cooldown import refusal
from tabetai.providers.transport.plain import fetch as plain_fetch

MORE_PAGES = 2  # links followed on the same site when the first page has no booking link
MOST_READS = 3  # booking pages worth reading to find the branch

# system: (its links, the page to open). The first four have seats we can read, in the order to ask them.
SYSTEMS = {
    "resty": (resty.LINK, None),
    "tablecheck": (re.compile(r"tablecheck\.com/(?:[a-z]{2}(?:-[A-Za-z]{2})?/)?(?:shops/)?([\w-]+)/reserve"),
                   "https://www.tablecheck.com/en/shops/{}"),
    "ikyu": (re.compile(r"restaurant\.ikyu\.com/(\d{4,})"), "https://restaurant.ikyu.com/{}/"),
    "hotpepper": (re.compile(r"hotpepper\.jp/(strJ\w+)"), "https://www.hotpepper.jp/{}/"),
    # Its new pages hold a table while the visitor chooses, so its seats are not read.
    "toreta": (re.compile(r"yoyaku\.toreta\.in/([\w-]+)"), "https://yoyaku.toreta.in/{}/"),
    # Their rules or their own refusal keep programs off these booking pages. The user gets the link.
    "omakase": (re.compile(r"//omakase\.in/(?:[a-z]{2}/)?r/(\w+)"), "https://omakase.in/ja/r/{}"),
    "autoreserve": (re.compile(r"//autoreserve\.com/(?:[\w-]+/)?restaurants/(\w+)"), "https://autoreserve.com/ja/restaurants/{}"),
    "res-reserve": (re.compile(r"//res-reserve\.com/(?:[\w-]+/)?restaurants/([\w-]+)"), "https://res-reserve.com/ja/restaurants/{}"),
    "opentable": (re.compile(r"opentable\.(?:com|jp|co\.jp)/(?:[a-z]{2}(?:-[A-Z]{2})?/)?r/([\w-]+)"), "https://www.opentable.com/r/{}"),
    "gnavi": (re.compile(r"//r\.gnavi\.co\.jp/([a-z0-9]{6,})"), "https://r.gnavi.co.jp/{}/"),
}
READABLE = ("resty", "tablecheck", "ikyu", "hotpepper", "toreta")
_PHONE = r"(?<!\d)0\d{1,4}[-(（ ]\d{1,4}[-)） ]\d{3,4}(?!\d)"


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
        before, after = around.setdefault(link.groups(), ["", ""])
        around[link.groups()] = [f"{before} {_text(page[start:link.start()])}", f"{after} {_text(page[link.end():end])}"]
    return around


def _hint(around, venue):
    """How well the words beside a link fit the restaurant: 3 phone, 2 address, 1 name. Only its page proves it."""
    for text in around:
        if any(same_phone(number, venue.get("telephone")) for number in re.findall(_PHONE, text)):
            return 3
    for text in around:
        name, *_ = re.split(r"\s*(?:\d{3}-\d{4}|〒)", text.strip())
        if similar_name(name, venue.get("name")):
            return 2 if same_address(re.split(_PHONE, text)[0], venue.get("address")) else 1
    words = re.sub(r"\s", "", " ".join(around))
    return int(any(len(label) >= 3 and label in words for label in (re.sub(r"\s", "", n) for n in names(venue))))


def _worth_reading(page, venue):
    """Links whose own page can prove the branch, the likeliest first."""
    ranked = []
    for order, system in enumerate(READABLE):
        rows = {ref: _hint(around, venue) for ref, around in _links(system, page).items()}
        best = max(rows.values(), default=0)
        if best or len(rows) <= MOST_READS:  # never try the branches of a chain one by one
            ranked += [(-hint, order, system, ref) for ref, hint in rows.items() if hint == best]
    return [_link(system, ref) for _, _, system, ref in sorted(ranked, key=lambda row: row[:2])][:MOST_READS]


def _link(system, ref):
    return {"system": system, "ref": ref, "url": resty.form_url(ref) if system == "resty" else SYSTEMS[system][1].format(ref[0])}


def _only_links(pages, venue):
    """Other systems, when the site is about this one restaurant: its phone is the only one there."""
    text = " ".join(re.sub(rf"(?i)(?:fax|ファックス|ＦＡＸ)\W{{0,8}}{_PHONE}", " ", _text(page)) for page in pages)
    phones = {number for match in re.findall(_PHONE, text) if (number := phone_number(match))}
    chain = any(len({ref for page in pages for ref in _links(system, page)}) > 1 for system in READABLE)
    if chain or phones != {phone_number(venue.get("telephone"))}:
        return []
    refs = {system: {ref for page in pages for ref in _links(system, page)} for system in SYSTEMS if system not in READABLE}
    return [_link(system, *found) for system, found in refs.items() if len(found) == 1]


def booking_links(url, venue, fetch=plain_fetch):
    """What the site links to: `read` can prove the branch and mostly has seats, `open` is only a link."""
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
            for href, label in re.findall(r'<a\b[^>]*href="([^"#]+)"[^>]*>(.*?)</a>', page, re.S):
                target = urljoin(url, href)
                if (_site(target) == _site(url) and target not in urls and len(urls) <= MORE_PAGES
                        and (re.search(r"reserv|booking|yoyaku", href, re.I) or "予約" in label)):
                    urls.append(target)
    return {"read": [], "open": _only_links(pages, venue), "seen": seen}


def toreta(link, place, args, fetch=plain_fetch):
    """The branch of a Toreta page. None when it is another one."""
    page = fetch(link["url"])

    def said(name):
        found = re.search(rf'<(?:h3|p) class="{name}">(.*?)</', page, re.S)
        return clean_html(found[1]) if found else None

    phone = re.search(r'contact_info:phone_number"\s+content="([^"]+)"', page)
    shop = {"name": said("name"), "address": said("address"), "telephone": phone[1] if phone else said("tel")}
    by = proven_by_contact(place, shop)
    return by and {"state": "seats_not_read", "form_url": link["url"], "phone": shop["telephone"],
                   "match": {"by": by, "name": shop["name"], "address": shop["address"], "phone": shop["telephone"]}}
