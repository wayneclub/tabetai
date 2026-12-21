"""Tabetai presentation assets."""


from pathlib import Path

CARD_CSS = Path(__file__).with_name("card.css").read_text(encoding="utf-8")


def render_template(filename, /, **values):
    """Substitute pre-escaped values and trusted HTML fragments into a local template."""
    from string import Template

    source = Path(__file__).with_name("templates").joinpath(filename).read_text(encoding="utf-8")
    return Template(source).substitute(values)
