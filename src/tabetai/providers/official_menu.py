"""Extract named dishes from a supplied restaurant page. No outbound requests."""
from html.parser import HTMLParser
import json
import re


def _objects(value):
    for obj in value if isinstance(value, list) else (value,):
        if isinstance(obj, dict):
            yield obj


def _is(node, *kinds):
    """Schema.org allows one type or a list of types."""
    types = node.get("@type")
    return any(kind in kinds for kind in (types if isinstance(types, list) else [types]))


def _structured(block):
    """Only walk menu relationships. Ignore reviews, lists of nearby places and ad text."""
    nodes = [node for root in _objects(block) for node in (root, *_objects(root.get("@graph")))]
    by_id = {n["@id"]: n for n in nodes if isinstance(n.get("@id"), str)}
    restaurants = [n for n in nodes if _is(n, "Restaurant")]
    if len(restaurants) > 1:
        return
    roots = (list(_objects(restaurants[0].get("hasMenu"))) if restaurants else
             [n for n in nodes if _is(n, "Menu")])
    seen = set()
    while roots:
        node = roots.pop()
        if isinstance(node.get("@id"), str):
            node = by_id.get(node["@id"], node)
        if id(node) in seen:
            continue
        if not _is(node, None, "Menu", "MenuSection"):
            continue
        seen.add(id(node))
        for item in _objects(node.get("hasMenuItem")):
            if isinstance(item.get("@id"), str):
                item = by_id.get(item["@id"], item)
            if _is(item, None, "MenuItem") and isinstance(item.get("name"), str):
                yield item["name"]
        roots.extend(_objects(node.get("hasMenuSection")))


class _MenuHTML(HTMLParser):
    def __init__(self, layout):
        super().__init__()
        self.layout = layout
        self.field = None
        self.text = []
        self.items = {}
        self.blocks = []
        self.product = self.price = False
        self.pending = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if self.layout == "products" and "lte-item" in classes:
            self.pending = None
        if self.layout == "products" and tag == "h6" and "lte-header" in classes:
            self.product, self.price = "lte-title" in classes, "lte-price" in classes
            self.field = tag
        elif tag == "script" and attrs.get("type") == "application/ld+json":
            self.field = "script"
        elif self.layout == "titles" and any(c in classes for c in ("food-item-title", "menu-item-title")):
            self.field = tag
        elif (self.layout, tag) in (("priced_heading", "h4"), ("priced_list", "li")):
            self.field = tag
        else:
            return
        self.text = []

    def handle_data(self, data):
        if self.field:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag != self.field:
            return
        self.field = None
        value = "".join(self.text)
        if tag == "script":
            try:
                self.blocks.extend(_objects(json.loads(value)))
            except (ValueError, RecursionError):
                pass
        elif self.layout == "products":
            if self.product:
                self.pending = value
            elif self.price and self.pending and re.search(r"\d", value):
                self.add(self.pending)
                self.pending = None
        elif self.layout == "titles":
            self.add(value)
        else:
            priced = re.fullmatch(r"(.+?)\s*(?:[–—]|\|)\s*\$?\d+(?:\.\d+)?(?:\s*\|\s*\d+)*", value.strip())
            if priced:
                self.add(priced[1].rstrip(" *"))

    def add(self, name):
        name = " ".join(name.split())
        if 1 < len(name) <= 150 and len(self.items) < 500:
            self.items.setdefault(name.casefold(), {"name": name})


def parse_items(html, layout="structured"):
    """Non-schema layouts are selected only by the caller for a known menu page."""
    if not isinstance(html, str) or len(html) > 4_000_000:
        return []
    parser = _MenuHTML(layout)
    parser.feed(html)
    parser.close()
    for title in _structured(parser.blocks):
        parser.add(title)
    return list(parser.items.values())


class _Links(HTMLParser):
    """Only visible navigation anchors, never scripts or arbitrary embedded URLs."""
    def __init__(self):
        super().__init__()
        self.links = []
        self.href = None
        self.label = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href, self.label = dict(attrs).get("href"), []

    def handle_data(self, data):
        if self.href:
            self.label.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            self.links.append((self.href, " ".join(self.label).strip()))
            self.href = None


def site_url(value):
    """Allow HTTPS restaurant sites, excluding social, delivery and booking directories."""
    from urllib.parse import urlsplit
    if not isinstance(value, str) or not value.isascii() or re.search(r"[\\\s]", value):
        return None
    try:
        p = urlsplit(value)
        if (p.scheme != "https" or p.port not in (None, 443) or not p.hostname or p.username is not None
                or p.query or p.fragment or "." not in p.hostname or "%" in p.hostname):
            return None
    except ValueError:
        return None
    excluded = ("facebook", "instagram", "whatsapp", "tiktok", "google.", "linktr.ee", "ubereats",
                "tripadvisor", "opentable", "twitter", "yelp", "wa.me", "wixsite", "bit.ly", "square.site",
                "doordash", "foodpanda", "order.", "grab.", "deliveroo", "justeat", "resy.com")
    if not any(word in p.hostname for word in excluded):
        return value


def menu_link(site, html):
    """A navigation link is not evidence that a dish is served."""
    from urllib.parse import urljoin, urlsplit
    if not site_url(site):
        return None
    parser = _Links()
    parser.feed(html)
    parser.close()
    links = set()
    for href, label in parser.links:
        try:
            url = site_url(urljoin(site, href))
        except ValueError:
            continue
        if (not url or url.rstrip("/#") == site.rstrip("/#") or "#" in url
                or urlsplit(url).hostname != urlsplit(site).hostname):
            continue
        path = urlsplit(url).path.casefold()
        if re.search(r"delivery|takeaway|takeout|catering|drink|wine|pickup|order|kids|brunch|lunch|reserv|contact", path+" "+label.casefold()):
            continue
        if re.fullmatch(r"(?i)(our |food |dinner |main )?(menus?|menú|menù|speisekarte|la carte|carta|菜單|菜单|メニュー|메뉴|เมนู)", label):
            links.add(url)
    return next(iter(links)) if len(links) == 1 else None


def branch_page(row, html):
    """Require the full listed name and a numbered street on a visible page."""
    from html import unescape

    def words(value):
        return " ".join(re.findall(r"[^\W_]+", value.casefold()))

    address = (row.get("address") or "").split(",")
    street = address[0]
    name, street = words(row.get("name") or ""), words(street)
    if len(name) < 3 or len(street) < 7 or not any(c.isdigit() for c in street):
        return False
    text = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1\s*>", " ", html)
    body = " " + words(unescape(re.sub(r"<[^>]+>", " ", text))) + " "
    if f" {name} " not in body:
        return False
    if f" {street} " in body:
        return True
    # The same numbered street may be printed street-first on the restaurant page.
    parts = re.fullmatch(r"(\d+[a-z]?) ([^\W\d_]{5,}) (?:st|street)", street)
    city = words(address[1]).split() if len(address) > 1 else []
    return bool(parts and city and len(city[0]) >= 4 and
                f" {parts[2]} {parts[1]} {city[0]} " in body)


def read_site(row, fetch=None, *, market=None):
    """Read the listed restaurant site and at most one menu on the same host."""
    from tabetai.providers.transport import plain
    fetch = fetch or plain.fetch
    site = site_url(row.get("official_url"))
    if not site or not row.get("id") or not row.get("address") or row.get("provider") != "google_maps":
        return {}
    from tabetai.providers.menu_evidence import official_layout
    from urllib.parse import urlsplit
    known = official_layout(row, market)
    if known and urlsplit(known[0]).hostname == urlsplit(site).hostname:
        page = fetch(known[0], timeout=3, same_host=True)
        return {"official_menu_url": known[0], "menu": parse_items(page, known[1])}
    html = fetch(site, timeout=3, same_host=True)
    if not branch_page(row, html):
        return {}
    link = menu_link(site, html)
    items = parse_items(html, "products")
    if items:
        return {"official_menu_url": site, "menu": items}
    if not link:
        return {}
    result = {"official_menu_url": link}
    if not link.lower().endswith(".pdf"):
        try:
            page = fetch(link, timeout=2, same_host=True)
            if branch_page(row, page):
                result["menu"] = parse_items(page, "products")
        except (ValueError, OSError):
            pass
    return result
