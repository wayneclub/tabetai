"""Photos on a restaurant's own site, for a place whose platforms have none that it chose itself."""
import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from urllib.parse import urljoin, urlsplit

from tabetai.providers.profiles import PROFILES
from tabetai.providers.transport import images, plain

PAGE_S, FILE_S = 4, 3
MOST = 3
LEAST_BYTES = 15_000  # smaller files are logos and icons
_WIDE = 600  # pixels, enough for the main photo of a card
_NOT_FOOD = re.compile(r"logo|icon|favicon|placeholder|avatar|badge|banner|sprite|qr[-_]?code|\.svg|\.gif|\.png", re.IGNORECASE)
_SOCIAL = ("facebook.com", "instagram.com", "line.me", "linktr.ee", "twitter.com", "x.com", "tiktok.com")
_PLATFORMS = frozenset(host for profile in PROFILES for host in profile.hosts)


def _own_site(url):
    host = (urlsplit(url).hostname or "").lower()
    return bool(host) and host not in _PLATFORMS and not any(host == s or host.endswith("." + s) for s in _SOCIAL)


def _attributes(tag):
    return {name.lower(): unescape(a or b) for name, a, b in re.findall(r"""([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""", tag)}


def _large_copy(srcset):
    """The smallest copy that is wide enough."""
    sizes = sorted((int(width), link) for link, width in re.findall(r"(\S+)\s+(\d+)w", srcset or ""))
    return next((link for width, link in sizes if width >= _WIDE), None)


def photo_links(page, url):
    """What the site shows of itself: its share picture, the one in its restaurant data, then wide pictures."""
    found = []
    for tag in re.findall(r"<meta\b[^>]*>", page, re.IGNORECASE):
        meta = _attributes(tag)
        if (meta.get("property") or meta.get("name") or "").lower() in ("og:image", "twitter:image"):
            found.append(meta.get("content"))
    for block in re.findall(r'"image"\s*:\s*(\[[^\]]*\]|"[^"]+")', page):
        found += [link.replace("\\/", "/") for link in re.findall(r'"(https?:[^"]+)"', block)]
    for tag in re.findall(r"<img\b[^>]*>", page, re.IGNORECASE):
        image = _attributes(tag)
        if not _NOT_FOOD.search(f"{image.get('alt', '')} {image.get('class', '')}"):
            found.append(_large_copy(image.get("srcset") or image.get("data-srcset")))
    links = dict.fromkeys(urljoin(url, link.strip()).split("#")[0] for link in found if link and link.strip())
    return [link for link in links if link.startswith(("https://", "http://")) and not _NOT_FOOD.search(link)]


def _file(link):
    """The address, once its file proved to be a photo that fits a card."""
    try:
        data = plain.read(link, timeout=FILE_S, most=images.MAX_IMAGE_BYTES + 1)
    except (OSError, ValueError):
        return None
    photo = data.startswith(b"\xff\xd8\xff") or data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if not photo or not LEAST_BYTES <= len(data) <= images.MAX_IMAGE_BYTES:
        return None
    images.keep(link, data)
    return link


class SitePhotos:
    official_lookup = True  # it needs nothing but the address of the site

    def counterpart(self, place, market, locale="tw"):
        url = place.get("official_url")
        if not url or place.get("own_photos") or not _own_site(url):
            return None
        links = photo_links(plain.fetch(url, timeout=PAGE_S, language="en"), url)[:MOST]
        if not links:
            return None
        with ThreadPoolExecutor(max_workers=len(links)) as pool:
            photos = list(filter(None, pool.map(_file, links)))
        return {"photo_urls": photos} if photos else None
