"""Read-only adapter error contract; no transport or retry machinery."""

def refusal(error):
    """Return the refusing status and the server's wait, looking through wrapped errors."""
    asked = (getattr(error, "payload", None) or {}).get("retry_after_s")
    while error is not None:
        status = getattr(error, "code", None)
        if status in (401, 403, 429):
            headers = getattr(error, "headers", None)
            return status, asked or (headers.get("Retry-After") if headers else None)
        error = error.__cause__
    return None, None


def optional(read, missing):
    """Return (value, whether it was read) for a part that may fail alone. A refusal still stops."""
    try:
        return read(), True
    except (OSError, ValueError, RuntimeError) as error:
        if refusal(error)[0]:
            raise
        return missing, False
