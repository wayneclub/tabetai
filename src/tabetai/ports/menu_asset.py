"""HTTP validators for the fixed representation of a selected menu asset."""

from email.utils import parsedate_to_datetime
import re

# Changing request representation or visual preparation invalidates old descriptors.
REPRESENTATION_VERSION = "menu-image-public-v1"


class InvalidMenuBody(ValueError):
    """A fresh HTTP response did not contain one complete menu representation."""


def validators(etag=None, last_modified=None):
    """Return one bounded conditional validator; prefer a strong ETag.

    Weak entity tags are not a guarantee of byte-identical representation.
    Last-Modified is a fallback when the server has no usable strong tag.
    """
    if type(etag) is str and len(etag) <= 512 and re.fullmatch(r'"[!#-~]*"', etag):
        return {"etag": etag}
    if type(last_modified) is str and len(last_modified) <= 80 and re.fullmatch(
            r"[A-Za-z0-9, :+-]+", last_modified):
        try:
            parsed = parsedate_to_datetime(last_modified)
            if parsed.tzinfo is not None:
                return {"last_modified": last_modified}
        except (ValueError, TypeError, OverflowError):
            pass
    return {}
