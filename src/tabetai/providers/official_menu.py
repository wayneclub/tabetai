"""Extract named dishes from a supplied restaurant page. No outbound requests."""
from html.parser import HTMLParser
import json
import re

from tabetai.domain.menu_fields import _is, _words, _price_fields, _source_notes, source_row_key


def _declared_locale(value):
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,3}", value) else None


def _objects(value):
    for obj in value if isinstance(value, list) else (value,):
        if isinstance(obj, dict):
            yield obj


def _structured(block):
    """Only walk menu relationships. Keep source sections, notes, offers and descriptions."""
    nodes = [node for root in _objects(block) for node in (root, *_objects(root.get("@graph")))]
    by_id = {n["@id"]: n for n in nodes if isinstance(n.get("@id"), str)}
    restaurants = [n for n in nodes if _is(n, "Restaurant")]
    if len(restaurants) > 1:
        return
    roots = (list(_objects(restaurants[0].get("hasMenu"))) if restaurants else
             [n for n in nodes if _is(n, "Menu")])
    pending = [(root, "", []) for root in reversed(roots)]
    seen = set()
    while pending:
        node, book, path = pending.pop()
        if isinstance(node.get("@id"), str):
            node = by_id.get(node["@id"], node)
        if id(node) in seen or not _is(node, None, "Menu", "MenuSection"):
            continue
        seen.add(id(node))
        label = _words(node.get("name"))
        if _is(node, "Menu") and label:
            book = label
        elif label:
            path = [*path, label]
        for item in _objects(node.get("hasMenuItem")):
            if isinstance(item.get("@id"), str):
                item = by_id.get(item["@id"], item)
            if not _is(item, None, "MenuItem") or not (name := _words(item.get("name"))):
                continue
            row = {"name": name}
            if locale := _declared_locale(item.get("inLanguage")):
                row["source_locale"] = locale
            if book:
                row["menu"] = book
            if path:
                row["section"] = " / ".join(path)
            if desc := _words(item.get("description")):
                row["description"] = desc[:600]
            if notes := _source_notes(item):
                row["notes"] = notes
            variants = []
            for offer in _objects(item.get("offers")):
                if isinstance(offer.get("@id"), str):
                    offer = by_id.get(offer["@id"], offer)
                if not _is(offer, None, "Offer", "AggregateOffer"):
                    continue
                prices = _price_fields(offer.get("price"), offer.get("priceCurrency"))
                if not prices:
                    low, high = offer.get("lowPrice"), offer.get("highPrice")
                    if low is not None and high is not None:
                        prices = _price_fields(f"{low}–{high}", offer.get("priceCurrency"))
                if not prices:
                    continue
                if label := _words(offer.get("name")):
                    prices["name"] = label
                variants.append(prices)
            if len(variants) == 1 and not variants[0].get("name"):
                row.update(variants[0])
            elif variants:
                row["variations"] = variants
            yield row
        pending.extend((child, book, path) for child in reversed(list(_objects(node.get("hasMenuSection")))))


class _MenuHTML(HTMLParser):
    """Read explicit fields in registered first-party HTML layouts."""
    def __init__(self, layout):
        super().__init__()
        self.layout = layout
        self.field = self.tag = None
        self.depth = 0
        self.text = []
        self.items = []
        self.by_content = {}
        self.blocks = []
        self.pending = None
        self.section = ""
        self.document_locale = None
        self.declared_locales = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "lang" in attrs or "xml:lang" in attrs:
            locale = _declared_locale(attrs.get("lang", attrs.get("xml:lang")))
            self.declared_locales.add(locale.lower() if locale else None)
            if tag == "html": self.document_locale = locale
        classes = set((attrs.get("class") or "").split())
        if self.field:
            # HTML list items may omit a closing tag. A new item or explicit
            # category heading ends that candidate; never consume all later rows.
            if self.layout == "priced_list" and self.field == "priced" and (
                    tag == "li" or tag == "h2" and "elementor-heading-title" in classes):
                self.depth = 1
                self.handle_endtag(self.tag)
            else:
                if tag == self.tag:
                    self.depth += 1
                return
        field = None
        if tag == "script" and attrs.get("type") == "application/ld+json":
            field = "script"
        elif self.layout == "titles":
            if classes & {"menu-section-title", "food-menu-section-title"} or tag == "h2":
                field = "section"
            elif classes & {"food-item-title", "menu-item-title"}:
                field = "title"
            elif classes & {"food-price", "food-item-price", "menu-item-price"}:
                field = "price"
            elif classes & {"food-item-description", "menu-item-description"}:
                field = "description"
        elif self.layout == "products" and tag == "h6" and "lte-header" in classes:
            field = "title" if "lte-title" in classes else "price" if "lte-price" in classes else None
        elif self.layout == "priced_list":
            if tag == "h2" and "elementor-heading-title" in classes:
                field = "section"
            elif tag == "li":
                field = "priced"
        elif self.layout == "priced_heading":
            if tag == "h2":
                field = "section"
            elif tag == "h4":
                field = "priced"
            elif tag == "p" and self.pending:
                field = "description"
        if field:
            self.field, self.tag, self.depth, self.text = field, tag, 1, []

    def handle_data(self, data):
        if self.field:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag != self.tag:
            return
        self.depth -= 1
        if self.depth:
            return
        field, self.field, self.tag = self.field, None, None
        value = "".join(self.text)
        if field == "script":
            try:
                self.blocks.extend(_objects(json.loads(value)))
            except (ValueError, RecursionError):
                pass
        elif field == "section":
            self.flush()
            self.section = _words(value)[:150]
        elif field == "title":
            self.flush()
            self.pending = {"name": value}
        elif field == "price" and self.pending:
            if re.search(r"\d", value) or re.fullmatch(r"(?i)M\.?P\.?|Market Price", value.strip()):
                self.pending.update(_price_fields(value))
        elif field == "description" and self.pending and _words(value):
            desc = self.pending.get("description", "")
            self.pending["description"] = " · ".join(v for v in (desc, _words(value)) if v)[:600]
        elif field == "priced":
            self.flush()
            priced = re.fullmatch(r"(.+?)\s*(?:[–—]|\|)\s*((?:[$€£¥₩]\s*)?\d+(?:[.,]\d+)*(?:\s*\|\s*\d+(?:[.,]\d+)*)*|M\.?P\.?|Market Price)", value.strip(), re.I)
            if priced:
                original = _words(priced[1])
                self.pending = {"name": original.rstrip(" *"), **_price_fields(priced[2])}
                if original != self.pending["name"]:
                    self.pending["name_original"] = original

    def flush(self):
        if self.pending:
            if self.section:
                self.pending["section"] = self.section
            # Product cards need an actual price field, not an arbitrary title.
            if self.layout != "products" or self.pending.get("price_text"):
                self.add(self.pending)
            self.pending = None

    def add(self, row):
        row = dict(row)
        name = _words(row.get("name"))
        if 1 < len(name) <= 150:
            row["name"] = name
            # Preserve every source field. An otherwise identical visible
            # and structured row may omit language metadata on one side;
            # retain the explicit language if present, never infer it from
            # a different row or merge conflicting declared languages.
            body = source_row_key({key: value for key, value in row.items() if key != "source_locale"})
            same = self.by_content.get(body, [])
            locale = row.get("source_locale")
            if same and (not locale or any(prior.get("source_locale") == locale for prior in same)):
                return
            if locale and (prior := next((entry for entry in same if not entry.get("source_locale")), None)):
                prior["source_locale"] = locale
                return
            if len(self.items) < 500:
                self.items.append(row)
                self.by_content.setdefault(body, []).append(row)


def parse_items(html, layout="structured"):
    """Read named rows and as-displayed fields only from known HTML layouts/schema relationships."""
    if not isinstance(html, str) or len(html) > 4_000_000:
        return []
    parser = _MenuHTML(layout)
    parser.feed(html)
    parser.close()
    parser.flush()
    # HTML language is declared for visible text; an override or mixed
    # declarations make the row-wide language unknown. JSON-LD content has
    # its own language metadata and is not inferred from the HTML document.
    if parser.document_locale and parser.declared_locales == {parser.document_locale.lower()}:
        for row in parser.items:
            row["source_locale"] = parser.document_locale
    for row in _structured(parser.blocks):
        parser.add(row)
    return parser.items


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


def menu_links(site, html):
    """Bounded, same-host visible menu navigation, with no inferred item evidence."""
    from urllib.parse import urljoin, urlsplit
    if not site_url(site):
        return []
    parser = _Links()
    parser.feed(html)
    parser.close()
    links = {}
    for href, label in parser.links:
        try:
            url = site_url(urljoin(site, href))
        except ValueError:
            continue
        if (not url or url.rstrip("/#") == site.rstrip("/#")
                or urlsplit(url).hostname != urlsplit(site).hostname):
            continue
        path = urlsplit(url).path.casefold()
        if re.search(r"delivery|takeaway|takeout|catering|pickup|order|kids|reserv|contact", path+" "+label.casefold()):
            continue
        if re.fullmatch(r"(?i)(our |food |dinner |lunch |brunch |drink |wine |main )?(menus?|menú|menù|speisekarte|la carte|carta|菜單|菜单|メニュー|메뉴|เมนู)", label):
            links.setdefault(url, label)
    return [{"url": url, "name": label} for url, label in links.items()]


def menu_link(site, html):
    """Legacy single-menu selector; ambiguity does not select an arbitrary page."""
    links = menu_links(site, html)
    return links[0]["url"] if len(links) == 1 else None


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


def read_site(row, fetch=None, *, market=None, selected=False):
    """Read a verified listed site and at most three same-host menu pages."""
    from tabetai.providers.transport import plain
    fetch = fetch or plain.fetch
    site = site_url(row.get("official_url"))
    if not site or not row.get("id") or not row.get("address") or (row.get("provider") != "google_maps" and not selected):
        return {}
    from tabetai.providers.menu_evidence import official_layout
    from urllib.parse import urlsplit
    known = official_layout(row, market) if row.get("provider")=="google_maps" else None
    if known and urlsplit(known[0]).hostname == urlsplit(site).hostname:
        page = fetch(known[0], timeout=3, same_host=True)
        items = [{**item, "source_url": known[0]} for item in parse_items(page, known[1])]
        return {"official_menu_url": known[0], "menu": items,
                "menu_status": "partial" if items else "unavailable", "menu_scope": "official_items"}
    html = fetch(site, timeout=3, same_host=True)
    if not branch_page(row, html):
        return {}
    links = menu_links(site, html)
    rows = []
    files, photos = [], []
    seen = set()

    def add(page, url):
        for item in parse_items(page, "products"):
            row = {**item, "source_url": url}
            key = source_row_key(row)
            if key not in seen:
                seen.add(key)
                rows.append(row)

    add(html, site)
    for link in links[:3]:
        url = link["url"]
        path = urlsplit(url).path.lower()
        if path.endswith(".pdf"):
            files.append(url)
        elif path.endswith((".jpg", ".jpeg", ".png", ".webp")):
            photos.append(url)
        else:
            try:
                page = fetch(url, timeout=2, same_host=True)
                if branch_page(row, page):
                    add(page, url)
            except (ValueError, OSError):
                continue
    if not rows and not links:
        return {}
    return {"official_menu_url": rows[0]["source_url"] if rows else links[0]["url"],
            "menu": rows, "menu_links": links, "menu_files": files, "menu_photos": photos,
            "menu_status": "partial", "menu_scope": "official_items" if rows else
            "menu_photos" if photos else "menu_link"}


def read_catalog_site(row, link, fetch=None):
    """Read a reviewed catalog-to-restaurant menu mapping, guarded at both ends."""
    from tabetai.providers.menu_evidence import catalog_official_layout
    from tabetai.providers.transport import plain
    entry = catalog_official_layout(row, link)
    if not entry:
        return {}
    url, layout, identity = entry
    try:
        page = (fetch or plain.fetch)(url, timeout=3, same_host=True)
    except (OSError, ValueError):
        return {}
    if not branch_page(identity, page):
        return {}
    rows = [{**item, "source_url": url, "source": "official_menu"} for item in parse_items(page, layout)]
    if not rows:
        return {}
    return {"menu": rows, "official_menu_url": url, "menu_status": "partial",
            "menu_scope": "official_items", "menu_source": "official_menu"}
