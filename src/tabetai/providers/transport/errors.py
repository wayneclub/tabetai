"""HTTP status errors with no response stream to hand to the caller."""

from urllib.error import HTTPError


def status_error(url, code, message, headers=None):
    error = HTTPError(url, code, message, headers, None)
    error.close()
    return error
