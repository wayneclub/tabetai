"""Bounded, pooled reads of public Tabelog image bytes, separate from page I/O."""
import atexit
import os

from tabetai.providers.http import PublicHTTP

MAX_IMAGE_BYTES = 1024 * 1024
image_client = PublicHTTP(allowed_hosts={"tblg.k-img.com"}, binary=True,
                          max_bytes=MAX_IMAGE_BYTES, timeout=3, retry_timeouts=True,
                          concurrency=os.environ.get("TABETAI_IMAGE_CONCURRENCY", 6),
                          interval=os.environ.get("TABETAI_IMAGE_INTERVAL", 0.025))
atexit.register(image_client.close)


def fetch_image(url):
    return image_client.fetch(url, {"User-Agent": "Tabetai/1.0", "Accept": "image/jpeg,image/png,image/webp"})
