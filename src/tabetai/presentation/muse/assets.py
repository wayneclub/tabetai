"""Tabetai presentation assets."""

import base64
from functools import lru_cache
from pathlib import Path
from string import Template

from tabetai.domain.platforms import facts

_MUSE_DIR = Path(__file__).resolve().parent
# Inside the package, because an install copies only `src/tabetai`.
_PLATFORMS_DIR = _MUSE_DIR / "platforms"

CARD_CSS = _MUSE_DIR.joinpath("card.css").read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def dietary_card_css() -> str:
    """Keep the ordinary cards unchanged; add alert rules only when needed."""
    return CARD_CSS + _MUSE_DIR.joinpath("dietary-alert.css").read_text(encoding="utf-8")


@lru_cache(maxsize=None)
def platform_icon_data_uri(provider: str) -> str | None:
    """Return an offline base64 data URI for a local platform WebP logo, or None."""
    if not provider:
        return None
    path = _PLATFORMS_DIR / f"{provider}.webp"
    if not path.is_file():
        return None
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/webp;base64,{encoded}"


def platform_logo_html(provider: str, name: str = "", size: int = 20, *, radius: int | None = None) -> str:
    """Render a crisp offline rounded platform logo badge using CSS background-image (never <img>)."""
    import html as htmlmod

    look = facts(provider)
    name = name or look.badge or look.rating or provider
    uri = platform_icon_data_uri(provider)
    r = max(4, round(size * 0.28)) if radius is None else radius
    label = htmlmod.escape(str(name or ""), quote=True)
    if uri:
        bg = look.logo_bg or "#ffffff"
        bg_size = look.logo_size or "cover"
        return (
            f'<span role="img" aria-label="{label}" title="{label}" '
            f'style="display:inline-block;flex:0 0 {size}px;width:{size}px;height:{size}px;'
            f'border-radius:{r}px;background-color:{bg};background-image:url(\'{uri}\');'
            f'background-size:{bg_size};background-position:center;background-repeat:no-repeat;'
            f'background-origin:border-box;border:0;box-sizing:border-box;vertical-align:middle"></span>'
        )
    short = htmlmod.escape((name or "?")[:1].upper(), quote=True)
    return (
        f'<span role="img" aria-label="{label}" title="{label}" '
        f'style="display:inline-flex;align-items:center;justify-content:center;flex:0 0 {size}px;'
        f'width:{size}px;height:{size}px;border-radius:{r}px;background:var(--c-soft);'
        f'border:.5px solid var(--c-line);color:var(--c-ink);font-size:{max(10, size - 9)}px;'
        f'font-weight:800;line-height:1;box-sizing:border-box;vertical-align:middle">{short}</span>'
    )


def render_template(filename, /, **values):
    """Substitute pre-escaped values and trusted HTML fragments into a local template."""
    source = _MUSE_DIR.joinpath("templates", filename).read_text(encoding="utf-8")
    return Template(source).substitute(values)
