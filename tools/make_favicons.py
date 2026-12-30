"""Generate transparent PNG favicons and favicon.ico from site/assets/brand/favicon.svg.

Google search results need a square raster favicon (PNG/ICO, at least 48px);
an SVG-only icon shows as the generic globe. The generated files are build
artifacts created during the Pages deploy, so they are not committed.
"""
from pathlib import Path

import cairosvg
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "site" / "assets" / "brand" / "favicon.svg"
# iOS fills transparent apple-touch icons with black, so that one keeps the white-backed logo.
APPLE_SRC = ROOT / "site" / "assets" / "brand" / "logo-icon.svg"
SIZES = (16, 32, 48, 180, 192, 512)


def main() -> None:
    for size in SIZES:
        cairosvg.svg2png(
            url=str(APPLE_SRC if size == 180 else SRC),
            write_to=str(SRC.with_name(f"logo-icon-{size}.png")),
            output_width=size,
            output_height=size,
        )
    icons = [
        Image.open(SRC.with_name(f"logo-icon-{size}.png")).convert("RGBA")
        for size in (16, 32, 48)
    ]
    icons[0].save(
        ROOT / "site" / "favicon.ico",
        format="ICO",
        sizes=[(16, 16), (32, 32), (48, 48)],
        append_images=icons[1:],
    )
    print("favicons generated:", ", ".join(str(s) for s in SIZES), "+ favicon.ico")


if __name__ == "__main__":
    main()
