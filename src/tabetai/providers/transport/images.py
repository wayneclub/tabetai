"""Bounded, pooled reads of public restaurant photos, separate from page I/O."""
import atexit
import os
from urllib.error import HTTPError
from urllib.parse import quote

from tabetai.providers.transport.http import PublicHTTP
from tabetai.providers.profiles import PROFILES

MAX_IMAGE_BYTES = 1024 * 1024
image_client = PublicHTTP(allowed_hosts={host for profile in PROFILES for host in profile.images}, binary=True,
                          max_bytes=MAX_IMAGE_BYTES, timeout=3, retry_timeouts=True,
                          concurrency=os.environ.get("TABETAI_IMAGE_CONCURRENCY", 6),
                          interval=os.environ.get("TABETAI_IMAGE_INTERVAL", 0.025))
atexit.register(image_client.close)
_kept = {}  # files of restaurants' own sites, read with the page that names them


def keep(url, data):
    """Hold a file that was already read. Its host is on no list, so it is never asked for again."""
    _kept[url] = data


def fetch_image(url):
    if url in _kept:
        return _kept[url]
    url = quote(url, safe="%/:?#[]@!$&'()*+,;=~")  # restaurants name their files in Chinese too
    headers = {"User-Agent": "restaurant-lookup/1.0", "Accept": "image/jpeg,image/png,image/webp"}
    try:
        return image_client.fetch(url, headers)
    except HTTPError as exc:
        exc.close()
        large = url.replace("/320x320_rect_", "/640x640_rect_")
        if exc.code != 404 or large == url:
            raise
    return image_client.fetch(large, headers)
