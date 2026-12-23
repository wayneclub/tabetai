"""Bounded, pooled reads of public restaurant photos, separate from page I/O."""
import atexit
import os
from urllib.error import HTTPError

from tabetai.providers.http import PublicHTTP

MAX_IMAGE_BYTES = 1024 * 1024
image_client = PublicHTTP(allowed_hosts={"tblg.k-img.com", "imgfp.hotp.jp",
                                         "restaurant.img-ikyu.com", "img-ikyu.com", "www.img-ikyu.com",
                                         *(f"{n}.image.cdn.tablecheck.com" for n in range(1, 5)),
                                         *(f"cdn{n}.tablecheck.com" for n in range(4))}, binary=True,
                          max_bytes=MAX_IMAGE_BYTES, timeout=3, retry_timeouts=True,
                          concurrency=os.environ.get("TABETAI_IMAGE_CONCURRENCY", 6),
                          interval=os.environ.get("TABETAI_IMAGE_INTERVAL", 0.025))
atexit.register(image_client.close)


def fetch_image(url):
    headers = {"User-Agent": "restaurant-lookup/1.0", "Accept": "image/jpeg,image/png,image/webp"}
    try:
        return image_client.fetch(url, headers)
    except HTTPError as exc:
        large = url.replace("/320x320_rect_", "/640x640_rect_")
        if exc.code != 404 or large == url:
            raise
    return image_client.fetch(large, headers)
