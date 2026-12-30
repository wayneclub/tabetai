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

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if tag == "script" and attrs.get("type") == "application/ld+json":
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
