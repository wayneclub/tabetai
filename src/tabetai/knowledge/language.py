"""Neutral exact language-tag casing; no food or network dependencies."""
import re

_LOCALE = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,3}")


def canonical_locale(value):
    """Preserve the requested region/script; only canonicalize tag casing."""
    if not isinstance(value, str) or not _LOCALE.fullmatch(value):
        return "und"
    language, *parts = value.split("-")
    return "-".join([language.lower(), *(part.title() if len(part) == 4 and part.isalpha()
                                        else part.upper() if len(part) == 2 and part.isalpha()
                                        else part.lower() for part in parts)])
