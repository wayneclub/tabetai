"""Generate PNG favicons, favicon.ico and the social preview PNG from their SVGs.

Google search results need a square raster favicon (PNG/ICO, at least 48px);
an SVG-only icon shows as the generic globe. The social preview PNG is
rendered from social-preview-1280x640.svg; its v3 filename keeps phones from
showing a cached copy of an older preview. The wordmark in that SVG is
outlined paths, not live text: the deploy runner has no CJK font, so text
rendered there as tofu boxes. The generated files are build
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
SOCIAL_SRC = SRC.with_name("social-preview-1280x640.svg")
SOCIAL_PNG = SRC.with_name("social-preview-v3-1280x640.png")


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
    cairosvg.svg2png(url=str(SOCIAL_SRC), write_to=str(SOCIAL_PNG),
                     output_width=1280, output_height=640)
    print("favicons generated:", ", ".join(str(s) for s in SIZES),
          "+ favicon.ico +", SOCIAL_PNG.name)


if __name__ == "__main__":
    main()
