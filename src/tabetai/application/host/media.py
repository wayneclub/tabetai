"""Materialize public card images before host publication, without model tokens."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import html
import json
from pathlib import Path
import re
import threading
import time

IMAGE_TAG = re.compile(r"<img\b[^>]*>", re.I)
# Generated cards paint photos as CSS backgrounds. Legacy cards may hold <img>.
PHOTO_BOX = re.compile(r'<div role="img"[^>]*></div>', re.I)
PAINTED_TAG = re.compile(r'<div\b[^>]*background-image:url\([^>]*>', re.I)
PICTURE = re.compile("|".join(p.pattern for p in (IMAGE_TAG, PHOTO_BOX, PAINTED_TAG)), re.I)
BACKGROUND = re.compile(r"background-image:url\((['\"]?)(.*?)\1\)", re.I)
OMITTED = "<!--photo-omitted-->"
SOURCE = re.compile(r"\bsrc\s*=\s*(['\"])(.*?)\1", re.I)
MAX_IMAGE_BYTES = 1024 * 1024
# The whole HTML file. Muse was seen to refuse a card of 1.07 MB and show one of 0.74 MB.
MAX_CARD_BYTES = 900 * 1024
MAX_IMAGES = 60  # ten cards of five, plus their comparison
EMBEDDED = re.compile(r"data:image/[^'\")]*")
MAX_TOTAL_BYTES = 10 * 1024 * 1024


def picture_source(tag):
    """Read the photo address from either generated form."""
    match = SOURCE.search(tag) if tag[:4].lower() == "<img" else BACKGROUND.search(tag)
    return html.unescape(match[2]) if match else ""


def image_mime(data):
    """Allow only raster signatures; HTML/error responses and SVG are rejected."""
    if data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n") and b"IEND" in data[-12:]:
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise ValueError("Unsupported or incomplete raster image")


class ImageStore:
    """One bounded download queue shared by enrichment and final embedding."""

    def __init__(self, directory, *, fetch_image, workers=3):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.fetch_image = fetch_image
        self._executor = ThreadPoolExecutor(max_workers=workers)
        self._lock = threading.Lock()
        self._futures = {}

    def _load(self, url):
        target = self.directory / (hashlib.sha256(url.encode()).hexdigest() + ".img")
        try:
            data = None
            if target.exists() and time.time() - target.stat().st_mtime < 12 * 3600:
                if target.stat().st_size <= MAX_IMAGE_BYTES:
                    data = target.read_bytes()
                    try:
                        image_mime(data)
                    except ValueError:
                        data = None
            if data is None:
                data = self.fetch_image(url)
                if len(data) > MAX_IMAGE_BYTES:
                    raise ValueError("Image exceeds byte budget")
                image_mime(data)
                target.write_bytes(data)
            return data
        except (OSError, ValueError):
            return None

    def prefetch(self, urls, *, chosen=False):
        """Start downloads. Guesses share a limit, which never holds back the pictures of `chosen` cards."""
        with self._lock:
            for url in urls:
                if url not in self._futures and (chosen or len(self._futures) < MAX_IMAGES):
                    self._futures[url] = self._executor.submit(self._load, url)

    def load(self, url):
        self.prefetch([url], chosen=True)
        with self._lock:
            future = self._futures.get(url)
        return future.result() if future is not None else None

    def close(self):
        self._executor.shutdown(wait=True)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def embed_images(summary_path, *, fetch_image, store=None, photos=5):
    """Embed up to five pictures per card; failed/over-budget pictures are omitted.

    Original click-through links and compact summary URLs remain unchanged.
    Base64 lives only in HTML files, never in the model-facing JSON response.
    """
    summary_path = Path(summary_path).resolve()
    root = summary_path.parent
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    paths = [card_path(root, row["card_html"]) for row in card_rows(summary) if row.get("card_html")]
    compare = summary.get("compare_html", root / "compare-card.html" if not summary.get("stage") else None)
    card_files = paths.copy()
    paths = [p for p in paths if p.is_file()]
    if compare and Path(compare).is_file():
        paths.append(card_path(root, compare))
    result = inline_files(root, paths, fetch_image=fetch_image, store=store, photos=photos)
    metrics = summary.setdefault("delivery_metrics", {})
    metrics.update(card_bytes=sum(p.stat().st_size for p in card_files if p.is_file()),
                   missing_cards=len(card_rows(summary)) - sum(p.is_file() for p in card_files),
                   comparison_bytes=Path(compare).stat().st_size if compare and Path(compare).is_file() else 0)
    result["delivery_metrics"] = metrics
    summary["media"] = result
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def card_rows(summary):
    return (summary.get("restaurants") or []) + (summary.get("more_restaurants") or [])


def card_path(root, value):
    path = Path(value).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Card paths must stay inside the summary directory")
    return path


def small_photo_tag(tag, resize):
    url = picture_source(tag)
    return tag.replace(html.escape(url, quote=True), html.escape(resize(url), quote=True)) if url else tag


def inline_files(root, paths, *, fetch_image, store=None, photos=5):
    """Apply the same image policy to a full batch or a rebuilt comparison."""
    started = time.monotonic()
    paths = list(dict.fromkeys(paths))
    documents = {p: p.read_text(encoding="utf-8") for p in paths}
    if photos == 1:
        from tabetai.domain.values import small_photo
        documents = {p: PICTURE.sub(lambda m: small_photo_tag(m[0], small_photo), doc)
                     for p, doc in documents.items()}
    requested, wanted, missing = [], {}, set()
    alternatives = {}
    for path, document in documents.items():
        sources = [source for match in PICTURE.finditer(document)
                   if (source := picture_source(match[0])) and not source.startswith("data:")]
        wanted[path] = list(dict.fromkeys(sources))[:photos]
        requested.extend(wanted[path])
        if photos == 1 and wanted[path] and 'class="hc-track"' in document:
            slides = [picture_source(m[0]) for m in PHOTO_BOX.finditer(document)]
            if slides and slides[0] == wanted[path][0]:
                alternatives[path] = [u for u in slides[1:3] if u and u.startswith("https://")]
    requested = list(dict.fromkeys(requested))
    requested = requested[:MAX_IMAGES]
    owned_store = store is None
    store = store or ImageStore(root / "_media", fetch_image=fetch_image)
    assets, raw_bytes = {}, 0
    try:
        store.prefetch(requested, chosen=True)
        # A single-photo card may use another slide from the same venue if the cover fails.
        # Keep the normal one-request path and both global limits.
        for url in requested:
            data = store.load(url)
            if data is None:
                missing.add(url)
            if data is not None and raw_bytes + len(data) <= MAX_TOTAL_BYTES:
                assets[url] = f"data:{image_mime(data)};base64," + base64.b64encode(data).decode("ascii")
                raw_bytes += len(data)
        for path, slides in alternatives.items():
            if wanted[path][0] not in missing:
                continue
            for url in slides:
                if url in assets:
                    break
                if url in requested or len(requested) >= MAX_IMAGES:
                    continue
                requested.append(url)
                data = store.load(url)
                if data is None:
                    missing.add(url)
                    continue
                if raw_bytes + len(data) <= MAX_TOTAL_BYTES:
                    inline = f"data:{image_mime(data)};base64," + base64.b64encode(data).decode("ascii")
                    if len(inline) + len(documents[path].encode()) <= MAX_CARD_BYTES:
                        assets[url] = inline
                        raw_bytes += len(data)
                        break
    finally:
        if owned_store:
            store.close()
    reports = []
    for path, document in documents.items():
        used, size, omitted = [], 0, [0]
        # Photos are counted as they are placed. Anything else embedded, such as a logo, is markup.
        markup = len(PICTURE.sub(lambda m: EMBEDDED.sub("", m[0]), document).encode("utf-8"))

        def replace_image(match):
            nonlocal size
            tag = match[0]
            painted = tag[:4].lower() != "<img"
            source = picture_source(tag)
            inline = assets.get(source)
            if source.startswith("data:image/"):
                try:
                    header, payload = source.split(",", 1)
                    data = base64.b64decode(payload, validate=True)
                    if len(data) <= MAX_IMAGE_BYTES and header == f"data:{image_mime(data)};base64":
                        inline = source
                except (ValueError, TypeError):
                    pass
            if not inline or len(used) >= photos or markup + size + len(inline) > MAX_CARD_BYTES:
                omitted[0] += 1
                # The hero also holds badges, so only its picture goes.
                keeps_content = painted and not tag.endswith("</div>")
                return BACKGROUND.sub("background-image:none;background-color:var(--c-soft)", tag) if keeps_content else OMITTED
            used.append(source)
            size += len(inline)
            if painted:
                return BACKGROUND.sub(lambda m: f"background-image:url('{inline}')", tag, count=1)
            tag = SOURCE.sub(lambda m: f'src="{inline}"', tag, count=1)
            return re.sub(r"\s+onerror\s*=\s*(['\"]).*?\1", "", tag, flags=re.I)

        updated = PICTURE.sub(replace_image, document)
        updated = re.sub(rf"<a\b[^>]*>\s*{OMITTED}\s*</a>", "", updated, flags=re.I).replace(OMITTED, "")
        if updated != document:
            path.write_text(updated, encoding="utf-8")
        reports.append({"card_html": str(path), "embedded": len(used), "omitted": omitted[0],
                        "failed": len(set(wanted[path]) & missing), "inline_bytes": size})
    result = {"mode": "inline", "unique_images": len(assets), "source_bytes": raw_bytes,
              "failed_images": len(requested) - len(assets), "cards": reports,
              "elapsed_s": round(time.monotonic() - started, 3), "host_verified": False}
    return result
