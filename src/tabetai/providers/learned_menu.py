"""Shared branch-title overlays are disabled without verified source rights.

The local restaurant search and on-demand source-bound menu readers remain
independent. Do not consume either legacy cached or remote learned entries.
"""
from tabetai.providers import knowledge_service

URL = knowledge_service.MENUS


def read(options):
    """No shared title grant is configured, so there is no overlay or I/O."""
    return {}
