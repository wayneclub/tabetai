#!/usr/bin/env python3
"""Audit final embedded recommendation HTML without contacting a provider."""
import argparse
import base64
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
import re
import sys

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.application.host.media import MAX_CARD_BYTES


class Card(HTMLParser):
    def __init__(self):
        super().__init__()
        self.slides = []
        self.errors = []
        self.images = 0
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        classes = (values.get("class") or "").split()
        self.blocks.extend(k for k in classes if k in ("title-row", "venue-facts", "stat-strip", "intro"))
        style = values.get("style") or ""
        source = values.get("src") if tag == "img" else None
        background = re.search(r'''background-image:url\(['"]?([^'")]+)''', style)
        if background:
            source = background[1]
        if not source:
            return
        self.images += 1
        if not source.startswith("data:image/webp;base64,"):
            self.errors.append("external or non-WebP image")
            return
        try:
            raw = base64.b64decode(source.split(",", 1)[1], validate=True)
            if raw[8:16] != b"WEBPVP8L":
                self.errors.append("expected lossless WebP")
            with Image.open(BytesIO(raw), formats=("WEBP",)) as image:
                image.load()
                if "height:186px" in style:
                    self.slides.append(image.size)
        except (OSError, ValueError, Image.DecompressionBombError):
            self.errors.append("invalid image payload")


def audit(path, minimum):
    html = path.read_text(encoding="utf-8")
    card = Card()
    card.feed(html)
    card.close()
    if path.stat().st_size > MAX_CARD_BYTES:
        card.errors.append("exceeds the host byte limit")
    order = ["title-row", "venue-facts", "stat-strip", "intro"]
    expected = [name for name in order if name in card.blocks or name != "intro"]
    if card.blocks != expected:
        card.errors.append("missing or misplaced header sections")
    if len(card.slides) < minimum or len(card.slides) > 5:
        card.errors.append("unexpected slide count")
    if len(card.slides) > 1 and not all(k in html for k in ('class="hc-track"', 'class="hc-dots"', "scrollTo(")):
        card.errors.append("carousel markup incomplete")
    print(path.name, len(card.slides), "slides", card.slides, ", ".join(card.errors) or "OK")
    return not card.errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cards", type=Path, nargs="+")
    parser.add_argument("--min-slides", type=int, choices=range(6), default=0)
    args = parser.parse_args()
    return int(any([not audit(path, args.min_slides) for path in args.cards]))


if __name__ == "__main__":
    raise SystemExit(main())
