"""Materialize public card images before host publication, without model tokens."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import html
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import threading
import time

from tabetai.application.host.card_image import card_webp
from tabetai.domain.values import photo_source_limit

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
                if target.stat().st_size <= photo_source_limit(url):
                    data = target.read_bytes()
                    try:
                        image_mime(data)
                    except ValueError:
                        data = None
            if data is None:
                data = self.fetch_image(url)
                if len(data) > photo_source_limit(url):
                    raise ValueError("Image exceeds byte budget")
                # Samsung camera files can append SEFT metadata after the PNG end chunk.
                # Only discard that trailer. The decoder still verifies the image.
                if data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"SEFT"):
                    end = b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
                    offset = data.rfind(end)
                    if offset >= 0:
                        data = data[:offset + len(end)]
                image_mime(data)
                target.write_bytes(data)
            return data
        except (OSError, ValueError):
            return None

    def _convert(self, read, budget, hero):
        # The raw read is always queued before this job on the same pool.
        data = read.result()
        if not data:
            return None
        key = hashlib.sha256(data).hexdigest()
        path = self.directory / f"{key}-{budget}-{int(hero)}-v4.webp"
        try:
            if path.is_file() and path.stat().st_size <= MAX_IMAGE_BYTES:
                cached = path.read_bytes()
                if (cached[:4] == b"RIFF" and cached[8:16] == b"WEBPVP8L"
                        and int.from_bytes(cached[4:8], "little") + 8 == len(cached)):
                    return cached
            result = card_webp(data, budget=budget, hero=hero)
            if len(result) > MAX_IMAGE_BYTES:
                return None
            with NamedTemporaryFile(dir=self.directory, delete=False) as temp:
                temp.write(result)
            Path(temp.name).replace(path)
            return result
        except (OSError, ValueError):
            return None

    def prepare(self, url, budget, hero):
        self.prefetch([url], chosen=True)
        with self._lock:
            return self._executor.submit(self._convert, self._futures[url], budget, hero)

    def prefetch(self, urls, *, chosen=False):
        """Start downloads. Guesses share a limit, which never holds back the pictures of `chosen` cards."""
        with self._lock:
            for url in urls:
                if url not in self._futures and (chosen or len(self._futures) < MAX_IMAGES):
                    self._futures[url] = self._executor.submit(self._load, url)

    def load(self, url, *, again=False):
        if again:
            with self._lock:
                self._futures.pop(url, None)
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
    requested, wanted, missing, listed, spares = [], {}, set(), {}, {}
    for path, document in documents.items():
        sources = [source for match in PICTURE.finditer(document)
                   if (source := picture_source(match[0])) and not source.startswith("data:")]
        listed[path] = list(dict.fromkeys(sources))
        wanted[path] = listed[path][:photos]
        requested.extend(wanted[path])
    requested = list(dict.fromkeys(requested))
    requested = requested[:MAX_IMAGES]
    owned_store = store is None
    store = store or ImageStore(root / "_media", fetch_image=fetch_image)
    assets, raw_bytes = {}, 0

    def embed(url, data):
        nonlocal raw_bytes
        if data is None or raw_bytes + len(data) > MAX_TOTAL_BYTES:
            return False
        assets[url] = f"data:{image_mime(data)};base64," + base64.b64encode(data).decode("ascii")
        raw_bytes += len(data)
        return True

    try:
        store.prefetch(requested, chosen=True)
        budgets, heroes = {}, set()
        for path, urls in wanted.items():
            markup = len(documents[path].encode("utf-8"))
            share = max(32 * 1024, (MAX_CARD_BYTES - markup) * 3 // (4 * max(1, len(urls))))
            for position, url in enumerate(urls):
                # Reserve more pixels for the cover than for subsequent slides.
                cap = 132 * 1024 if position == 0 else 96 * 1024
                budgets[url] = min(budgets.get(url, cap), share, cap)
            for tag in PICTURE.finditer(documents[path]):
                if "height:186px" in tag[0]:
                    heroes.add(picture_source(tag[0]))
        jobs = {url: store.prepare(url, budgets[url], url in heroes) for url in requested}
        for url, job in jobs.items():
            data = job.result()
            if data is None and url.startswith("https://dynamic-media-cdn.tripadvisor.com/"):
                from tabetai.domain.values import small_photo
                fallback = small_photo(url)
                if fallback != url:
                    data = store.prepare(fallback, budgets[url], url in heroes).result()
            if data is None:
                missing.add(url)
            embed(url, data)
        # A card whose photos all failed takes its next one, or asks for the first once more.
        for path, sources in listed.items():
            if photos and sources and not any(url in assets for url in wanted[path]):
                for url in [*sources[photos:], sources[0]]:
                    if url == sources[0]:
                        store.load(url, again=True)
                    if embed(url, store.prepare(url, budgets.get(url, 512 * 1024), url in heroes).result()):
                        spares[path] = url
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
                        if header == "data:image/webp;base64" and data[12:16] == b"VP8L":
                            inline = source
                        else:
                            inline = "data:image/webp;base64," + base64.b64encode(card_webp(data)).decode("ascii")
                except (OSError, ValueError, TypeError):
                    pass
            if not inline and not used and spares.get(path):
                source, inline = spares[path], assets[spares[path]]
            elif source in used and source == spares.get(path):
                inline = None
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
              "failed_images": sum(url not in assets for url in requested), "cards": reports,
              "elapsed_s": round(time.monotonic() - started, 3), "host_verified": False}
    return result
