"""HTTP status errors with no response stream to hand to the caller."""

from email.message import Message
from urllib.error import HTTPError


def status_error(url, code, message, headers=None):
    """`headers` are the reply's headers, or only its Retry-After value."""
    if isinstance(headers, (str, int)):
        wait, headers = str(headers), Message()
        headers["Retry-After"] = wait
    error = HTTPError(url, code, message, headers, None)
    error.close()
    return error
