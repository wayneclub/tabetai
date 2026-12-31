"""Lossless WebP encoding for card photos, with bounded display derivatives."""
from io import BytesIO
from math import sqrt


def _encode(photo):
    out = BytesIO()
    photo.save(out, "WEBP", lossless=True, exact=True, method=3)
    return out.getvalue()


def _tiled_banner(photo):
    """Reject repeated panels, not plain backgrounds or a pair of dishes."""
    from PIL import ImageChops, ImageStat

    sample = photo.convert("RGB").resize((150, 90))

    def difference(offset):
        left = sample.crop((0, 0, 150 - offset, 90))
        right = sample.crop((offset, 0, 150, 90))
        return sum(ImageStat.Stat(ImageChops.difference(left, right)).mean) / 3

    reference = difference(20)
    return reference > 24 and any(difference(x) < min(9, reference * 0.2) for x in range(38, 61))


def _graphic(photo):
    """Detect dense monochrome notices and high-contrast wordmarks."""
    from PIL import ImageChops, ImageFilter, ImageOps

    sample = ImageOps.fit(photo.convert("RGB"), (128, 96))
    pixels = [sample.getpixel((x, y)) for x in range(sample.width) for y in range(sample.height)]
    count = len(pixels)
    neutral = sum(max(p) - min(p) < 18 for p in pixels) / count
    gray = sample.convert("L")
    edges = ImageChops.difference(gray, gray.filter(ImageFilter.GaussianBlur(1)))
    busy = sum(edges.histogram()[28:]) / count
    dark = sum(max(p) < 50 for p in pixels) / count
    white = sum(min(p) > 228 for p in pixels) / count
    return ((neutral > .80 and busy > .07) or (neutral > .90 and dark > .25 and busy > .025)
            or (white > .85 and busy > .01))


def card_webp(data, *, budget=1024 * 1024, hero=False):
    """Use the oriented pixels as-is where possible. Only resize the display copy."""
    from PIL import Image, ImageFilter, ImageOps, features

    if not features.check("webp"):
        raise RuntimeError("Card images require Pillow with WebP support. Install requirements.txt.")
    try:
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as source:
            if source.width * source.height > 12_000_000 or getattr(source, "is_animated", False):
                raise ValueError("Unsupported photo size or animation")
            photo = ImageOps.exif_transpose(source)
            photo = photo.convert("RGBA" if photo.has_transparency_data else "RGB")
            w, h = photo.size
            if hero and w >= 240 and h >= 120 and (_tiled_banner(photo) or _graphic(photo)):
                raise ValueError("Graphic or repeated artwork is not a restaurant photo")
            if min(w, h) >= 120 and hero and (w < 500 or h < 250):
                scale = min(2, max(640 / w, 320 / h), 1600 / max(w, h))
                if scale > 1:
                    photo = photo.resize((round(w * scale), round(h * scale)), Image.Resampling.LANCZOS)
                    photo = photo.filter(ImageFilter.UnsharpMask(radius=1, percent=65, threshold=4))
            elif source.format == "WEBP" and data[12:16] == b"VP8L" and not source.info.get("exif") and len(data) <= budget:
                return data
            # The browser already center-crops the hero. Never crop a menu or comparison.
            if hero and photo.width * photo.height > budget:
                width = min(photo.width, photo.height * 2)
                photo = ImageOps.fit(photo, (width, max(1, width // 2)), method=Image.Resampling.LANCZOS)
            scale = min(1, sqrt(budget / (1.28 * photo.width * photo.height)))
            # Avoid an additional browser upscale on a phone when the card
            # has headroom. The final byte gate still owns the document limit.
            floor = min(1, 390 / photo.width) if hero and budget >= 96 * 1024 else 0
            for _ in range(3):
                scale = max(floor, scale)
                size = tuple(max(1, round(n * scale)) for n in photo.size)
                result = _encode(photo if size == photo.size else photo.resize(size, Image.Resampling.LANCZOS))
                if len(result) <= budget or scale == floor:
                    break
                scale *= .97 * sqrt(budget / len(result))
            return result
    except Image.DecompressionBombError as error:
        raise ValueError("Photo exceeds pixel limit") from error
