"""Public database refresh is deliberately inactive until authorized publication."""


def refresh_status():
    """No public reviewed SQLite release exists; never call the obsolete feed."""
    return {"status": "fallback", "reason": "public_release_inactive", "fallback": "bundled"}
