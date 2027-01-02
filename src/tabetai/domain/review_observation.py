"""Shared validation and evidence output for source-local rating comparisons."""
from datetime import date
from math import isfinite

from tabetai.domain.platforms import PLATFORMS


def result(kind, basis, *, reason, status="insufficient", label=None, sources=(), n=(), **extra):
    """A missing comparator is not a negative quality or authenticity signal."""
    return dict(kind=kind, basis=basis, status=status, reason=reason, label=label,
                sources=list(sources), n=list(n), **extra)


def exact_date(value):
    if type(value) is date:
        return value
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        d = date.fromisoformat(value)
    except ValueError:
        return None
    return d if d.isoformat() == value else None


def token(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 256


def number(value):
    return type(value) in (float, int) and -10**10 <= value <= 10**10 and isfinite(value)


def branch_key(row):
    """The anchor is a stable provider ID, not a fuzzy name, coordinate or chain."""
    source = row.get("provider")
    ident = row.get("provider_id") or row.get("id") or row.get("locationId")
    if not token(source) or source not in PLATFORMS or type(ident) not in (int, str):
        return None
    ident = str(ident).removeprefix(source + ":").strip()
    if not token(ident) or ident.casefold() in ("0", "none", "null"):
        return None
    return source + ":" + ident
