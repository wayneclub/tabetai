"""Prepare bounded local menu evidence batches for the existing Muse host.

No network, OCR, model execution, or publication. Native PDF review is retained
separately from original visual evidence. A new run directory is immutable after
preparation; continuation reads and verifies the same local assets.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageOps

from tabetai.application.menu_asset_core import MAX_ASSET_BYTES
from tabetai.application.menu_asset_native import parse_native_review

MAX_SOURCES = 20
MAX_SOURCE_PAGES = 30
MAX_VISUAL_ASSETS = 72
MAX_RUN_PAGES = 60
MAX_REGION_REFERENCES = 4096
MAX_RUN_BYTES = 160_000_000
MAX_MANIFEST_BYTES = 12_000_000
MAX_INPUT_PIXELS = 24_000_000
MAX_WIDTH = 1200
MAX_HEIGHT = 1600
OVERLAP = 120
MAX_PDF_SIDE = 3000
_ASSET_NAME = re.compile(r"asset-[0-9]{4}\.png\Z")
_ID = re.compile(r"[A-Za-z0-9._:-]{1,150}\Z")
_HEX = re.compile(r"[0-9a-f]{64}\Z")
_SCHEMA = "tabetai-menu-muse-assets-v1"


def _source(value, order):
    source_id, url, path = value["source_id"], value["source_url"], Path(value["path"])
    if not isinstance(source_id, str) or not _ID.fullmatch(source_id):
        raise ValueError("invalid menu asset source ID")
    if not isinstance(url, str) or len(url) > 4000 or any(c.isspace() or ord(c)<32 for c in url):
        raise ValueError("source must be an HTTPS URL")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError("source must be an HTTPS URL without credentials")
    if not path.is_absolute() or not path.is_file() or path.suffix.lower() not in (".pdf", ".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"):
        raise ValueError("explicit local image or PDF file required")
    if not 0 < path.stat().st_size <= MAX_ASSET_BYTES:
        raise ValueError("menu asset exceeds local input bounds")
    return {"source_id": source_id, "source_url": url, "source_order": order}, path


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _json_bytes(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _positions(length, window):
    if length <= window:
        return [0]
    # Keep every source pixel. Overlap preserves dishes spanning a tile edge.
    positions = list(range(0, length-window+1, window-OVERLAP))
    last = length-window
    if positions[-1] != last:
        positions.append(last)
    return positions


def _tiles(image):
    im = ImageOps.exif_transpose(image)
    w, h = im.size
    if not (0 < w and 0 < h and w*h <= MAX_INPUT_PIXELS):
        raise ValueError("image dimensions exceed menu asset bounds")
    # Preserve native pixels; tile wide/tall source pages instead of shrinking
    # tiny text. The maximum per visual attachment is 1200 x 1600 pixels.
    if im.mode in ("RGBA", "LA", "P") and ("transparency" in im.info or im.mode in ("RGBA", "LA")):
        rgba = im.convert("RGBA")
        base = Image.new("RGBA", im.size, "white")
        base.alpha_composite(rgba)
        im = base.convert("RGB")
    else:
        im = im.convert("RGB")
    lefts, tops = _positions(w, MAX_WIDTH), _positions(h, MAX_HEIGHT)
    for row, top in enumerate(tops):
        for column, left in enumerate(lefts):
            right, bottom = min(w, left+MAX_WIDTH), min(h, top+MAX_HEIGHT)
            data = io.BytesIO()
            im.crop((left, top, right, bottom)).save(data, format="PNG", compress_level=6)
            yield data.getvalue(), {"row": row+1, "column": column+1,
                   "rows": len(tops), "columns": len(lefts), "x": left/w, "y": top/h,
                   "width": (right-left)/w, "height": (bottom-top)/h,
                   "original_width": w, "original_height": h,
                   "asset_width": right-left, "asset_height": bottom-top}


def _command(args, timeout=35):
    return subprocess.run(args, check=True, capture_output=True, timeout=timeout).stdout


def _pdf_count(path):
    if not shutil.which("pdfinfo"):
        return None
    out = _command(["pdfinfo", str(path)])
    match = re.search(rb"(?m)^Pages:\s+(\d+)\s*$", out)
    return int(match[1]) if match else None


def _prepare_pdf(data, group, emit):
    # PDF tools consume a private temporary copy of exactly the bytes hashed.
    with tempfile.TemporaryDirectory(prefix="tabetai-muse-pdf-") as temp_dir:
        temp = Path(temp_dir)
        pdf = temp/"input.pdf"
        pdf.write_bytes(data)
        pages = None
        if shutil.which("pdftotext"):
            try:
                xml = _command(["pdftotext", "-bbox-layout", str(pdf), "-"])
                if len(xml) > MAX_MANIFEST_BYTES:
                    raise ValueError("native PDF text exceeds bounds")
                pages = len(ET.fromstring(xml).findall(".//{*}page"))
                if not 0 < pages <= MAX_SOURCE_PAGES:
                    raise ValueError("PDF page count exceeds bounds")
                group["native_text"] = parse_native_review(xml)
            except (ValueError, OSError, TypeError, KeyError, OverflowError, ET.ParseError, subprocess.SubprocessError):
                group["limitations"].append("native_pdf_text_unavailable")
        else:
            group["limitations"].append("pdftotext_unavailable")
        try:
            physical_pages = _pdf_count(pdf)
        except (OSError, subprocess.SubprocessError):
            physical_pages = None
        if physical_pages is not None:
            if pages is not None and pages != physical_pages:
                group["limitations"].append("native_pdf_page_count_mismatch")
                group["native_text"]=None
            pages=physical_pages
        group["page_count"] = pages
        if not pages or pages > MAX_SOURCE_PAGES:
            group["limitations"].append("pdf_page_count_unknown_or_exceeds_bound")
            return
        if not shutil.which("pdftoppm"):
            group["limitations"].append("pdf_visual_render_unavailable")
            group["unprepared_pages"].extend(range(1,pages+1))
            return
        # Native text cannot establish drawn legends, menu layout, or images.
        # Preserve source visual regions even when native text rows are available.
        for page in range(1, pages+1):
            out = temp/f"page-{page}"
            try:
                _command(["pdftoppm", "-f", str(page), "-l", str(page), "-scale-to", str(MAX_PDF_SIDE),
                          "-singlefile", "-png", str(pdf), str(out)])
                with Image.open(out.with_suffix(".png")) as image:
                    if not emit(image, page):
                        group["limitations"].append("visual_asset_bound_reached")
                        group["unprepared_pages"].extend(range(page, pages+1))
                        break
            except (ValueError, OSError, subprocess.SubprocessError, Image.DecompressionBombError):
                group["limitations"].append("pdf_page_render_failed")
                group.setdefault("unprepared_pages", []).append(page)


def _prepare_image(data, group, emit):
    with Image.open(io.BytesIO(data)) as image:
        if image.format not in ("PNG", "JPEG", "WEBP", "TIFF"):
            raise ValueError("unsupported image format")
        pages = getattr(image, "n_frames", 1)
        group["page_count"] = pages
        if not 0 < pages <= MAX_SOURCE_PAGES:
            group["limitations"].append("image_page_count_exceeds_bound")
            return
        for page in range(1, pages+1):
            image.seek(page-1)
            if not emit(image, page):
                group["limitations"].append("visual_asset_bound_reached")
                group["unprepared_pages"].extend(range(page, pages+1))
                break


def _batch(root, manifest, offset):
    if (manifest.get("schema") != _SCHEMA or type(offset) is not int or offset < 0
            or not isinstance(manifest.get("assets"), list) or len(manifest["assets"]) > MAX_VISUAL_ASSETS):
        raise ValueError("invalid menu asset continuation")
    size = manifest["batch_size"]
    if type(size) is not int or not 1 <= size <= 6 or offset % size or offset > len(manifest["assets"]):
        raise ValueError("invalid menu asset batch offset")
    selected = []
    for asset in manifest["assets"][offset:offset+size]:
        name, sha = asset["filename"], asset["content_sha256"]
        if not _ASSET_NAME.fullmatch(name) or not _HEX.fullmatch(sha):
            raise ValueError("invalid visual asset reference")
        path = root/name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 8_000_000 or _sha(path.read_bytes()) != sha:
            raise ValueError("prepared visual asset missing or changed")
        selected.append({**asset, "path": str(path)})
    next_offset = offset+len(selected)
    continuation = {"run_id": manifest["run_id"], "offset": next_offset} if next_offset<len(manifest["assets"]) else None
    return {"schema": _SCHEMA, "run_id": manifest["run_id"], "run_root": str(root),
            "source_groups": manifest["source_groups"] if offset == 0 else [
                {**g, "native_text": None} for g in manifest["source_groups"]],
            "page_hashes": manifest["page_hashes"], "assets": selected,
            "total_assets": len(manifest["assets"]), "batch_offset": offset,
            "continuation": continuation, "unprepared_sources": manifest["unprepared_sources"],
            "complete": False, "auto_publish": False}


def prepare_menu_muse_assets(sources, run_root, *, batch_size=6, allow_empty=False):
    """Prepare first batch from explicit local sources and an unused run path.

    Sources are mappings ``{path, source_url, source_id}``. Duplicate source
    contents are processed once but all original URL/ID associations survive.
    Use continuation to request further visual batches of at most six assets.
    The selected-menu workflow may allow an empty manifest if all inputs
    were revalidated from complete local page readings.
    """
    if type(batch_size) is not int or not 1 <= batch_size <= 6:
        raise ValueError("menu visual batches must contain one to six assets")
    if not isinstance(sources, (list, tuple)) or not (0 if allow_empty else 1) <= len(sources) <= MAX_SOURCES:
        raise ValueError("menu source count exceeds bounds")
    entries = [_source(s, i) for i, s in enumerate(sources, 1)]
    if len({s["source_id"] for s, _ in entries}) != len(entries):
        raise ValueError("duplicate menu source ID")
    root = Path(run_root)
    if not root.is_absolute() or not root.parent.is_dir() or root.exists() or root.is_symlink():
        raise ValueError("fresh absolute menu run path required")
    root.mkdir(mode=0o700, exist_ok=False)
    root = root.resolve()
    groups, by_hash, assets = [], {}, []
    visual_by_hash = {}
    written_bytes = 0
    emitted_pages = 0
    region_references = 0
    for source, path in entries:
        data = path.read_bytes()
        if not 0 < len(data) <= MAX_ASSET_BYTES:
            raise ValueError("source changed or exceeds menu asset bound")
        sha = _sha(data)
        if sha in by_hash:
            by_hash[sha]["sources"].append(source)
            continue
        group = {"content_sha256": sha, "sources": [source], "page_count": None,
                 "native_text": None, "limitations": [], "unprepared_pages": []}
        groups.append(group)
        by_hash[sha] = group

        def emit(image, page):
            nonlocal written_bytes, emitted_pages, region_references
            if emitted_pages >= MAX_RUN_PAGES:
                return False
            emitted_pages += 1
            for payload, region in _tiles(image):
                if region_references >= MAX_REGION_REFERENCES:
                    return False
                region_references += 1
                tile_sha = _sha(payload)
                evidence = {"source_sha256": sha, "page": page, "region": region}
                if tile_sha in visual_by_hash:
                    visual_by_hash[tile_sha]["evidence"].append(evidence)
                    continue
                if len(assets) >= MAX_VISUAL_ASSETS or written_bytes+len(payload) > MAX_RUN_BYTES:
                    return False
                filename = f"asset-{len(assets)+1:04d}.png"
                with os.fdopen(os.open(root/filename,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0),0o600),"wb") as f:
                    f.write(payload)
                written_bytes += len(payload)
                asset = {"filename": filename, "content_sha256": tile_sha, "evidence": [evidence]}
                assets.append(asset)
                visual_by_hash[tile_sha] = asset
            return True

        try:
            if data.startswith(b"%PDF-"):
                _prepare_pdf(data, group, emit)
            else:
                _prepare_image(data, group, emit)
        except (ValueError, OSError, Image.DecompressionBombError):
            group["limitations"].append("unsupported_or_failed_local_asset")
    # Attach full provenance to every returned visual attachment even when its
    # pixels were shared across sources or multiple regions of the same menu.
    for asset in assets:
        for evidence in asset["evidence"]:
            evidence["sources"] = by_hash[evidence["source_sha256"]]["sources"]
    # Cache identity includes all regions and tile content hashes of a complete
    # source page, never URLs, source IDs or run-specific paths. A page stopped
    # midway through a resource limit has no cache identity.
    page_regions = {}
    for asset in assets:
        for evidence in asset["evidence"]:
            key = evidence["source_sha256"], evidence["page"]
            page_regions.setdefault(key, []).append({"region": evidence["region"],
                                                     "content_sha256": asset["content_sha256"]})
    page_hashes = {}
    for group in groups:
        source_hash = group["content_sha256"]
        hashes = []
        for page in range(1, min(group["page_count"] or 0, MAX_SOURCE_PAGES)+1):
            if page in group["unprepared_pages"]:
                continue
            regions = page_regions.get((source_hash,page), [])
            if not regions:
                continue
            r = regions[0]["region"]
            if len({(item["region"]["row"], item["region"]["column"]) for item in regions}) != r["rows"] * r["columns"]:
                continue
            ordered = sorted(regions, key=lambda item: (item["region"]["row"], item["region"]["column"]))
            hashes.append({"page": page, "sha256": _sha(_json_bytes(ordered))})
        page_hashes[source_hash] = hashes
        if hashes or group["page_count"]:
            complete={item["page"] for item in hashes}
            group["unprepared_pages"]=sorted(set(group["unprepared_pages"]) |
                 (set(range(1,min(group["page_count"] or 0,MAX_SOURCE_PAGES)+1))-complete))
    unprepared = [g["content_sha256"] for g in groups if g["limitations"] or g["unprepared_pages"]]
    manifest = {"schema": _SCHEMA, "batch_size": batch_size, "source_groups": groups,
                "page_hashes": page_hashes, "assets": assets, "unprepared_sources": unprepared}
    # Larger native text evidence is never silently dropped; fail explicitly.
    manifest["run_id"] = _sha(_json_bytes(manifest))
    payload = _json_bytes(manifest)
    if len(payload)>MAX_MANIFEST_BYTES:
        raise ValueError("menu asset manifest exceeds bound")
    with os.fdopen(os.open(root/"manifest.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0),0o600),"wb") as f:
        f.write(payload)
    return _batch(root, manifest, 0)


def continue_menu_muse_assets(run_root, continuation):
    """Read the next immutable batch using the previous result's token."""
    root = Path(run_root)
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise ValueError("invalid prepared run root")
    manifest_path = root/"manifest.json"
    if (manifest_path.is_symlink() or not manifest_path.is_file()
            or not 0 < manifest_path.stat().st_size <= MAX_MANIFEST_BYTES):
        raise ValueError("invalid prepared run manifest")
    manifest = json.loads(manifest_path.read_bytes())
    claimed = manifest.pop("run_id", None)
    if not isinstance(claimed, str) or _sha(_json_bytes(manifest)) != claimed:
        raise ValueError("prepared menu manifest changed")
    manifest["run_id"] = claimed
    if (not isinstance(continuation, dict) or continuation.get("run_id") != claimed
            or type(continuation.get("offset")) is not int or continuation["offset"] <= 0):
        raise ValueError("invalid prepared run continuation")
    return _batch(root.resolve(), manifest, continuation["offset"])
