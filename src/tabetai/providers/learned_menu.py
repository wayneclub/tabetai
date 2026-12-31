"""Fetch a bounded public release without sending user data or restaurant IDs."""
from http.client import HTTPException
import json
import os
from urllib.request import Request

from tabetai.domain.menu_release import BUNDLED, RULES
from tabetai.providers.transport.disk_cache import DiskCache
from tabetai.providers import knowledge_service
from tabetai.providers.venue_index import urlopen

URL = knowledge_service.MENUS
CACHE = DiskCache("menu-release")
LIMIT = 128 * 1024


def read(options):
    market = getattr(options, "market", None)
    term = getattr(options, "keyword", None) or getattr(options, "genre", None)
    if (market not in {"TW", "US", "KR", "CA"} or not term or getattr(options, "dish", None)
            or (getattr(options, "keyword", None) and getattr(options, "genre", None))
            or os.environ.get("TABETAI_MENU_RELEASE") == "0" or BUNDLED.identify(term, market) not in RULES):
        return {}
    data = CACHE.read_json(URL)
    if not isinstance(data, dict):
        try:
            with urlopen(Request(URL, headers={"User-Agent": "Tabetai/2.0"}), timeout=0.8) as response:
                if response.status != 200 or response.geturl() != URL:
                    return {}
                raw = response.read(LIMIT + 1)
            data = json.loads(raw) if len(raw) <= LIMIT else None
            if (not isinstance(data, dict) or data.get("schema") != 1 or
                    not isinstance(data.get("entries"), dict) or len(data["entries"]) > 250):
                return {}
            CACHE.write_json(URL, data, 120)
        except (OSError, HTTPException, ValueError, RecursionError):
            return {}
    return data.get("entries") if isinstance(data.get("entries"), dict) else {}
