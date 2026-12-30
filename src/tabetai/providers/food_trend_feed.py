"""The trends that the weekly job learned last. One small public file: nothing about the user is sent."""
from http.client import HTTPException
import json
from urllib.request import Request

from tabetai.providers.transport.disk_cache import DiskCache
from tabetai.providers.venue_index import urlopen

URL = "https://raw.githubusercontent.com/wayneclub/tabetai/food-trends/food-trends-jp.json"
LIMIT = 64 * 1024
_ANSWERS = DiskCache("food-trends")


def read():
    """The file, or None. An answer is kept for a day and a failure for an hour."""
    kept = _ANSWERS.read_json(URL)
    if kept is not None:
        return kept or None
    data = {}
    try:
        with urlopen(Request(URL, headers={"User-Agent": "Tabetai/2.0", "Accept": "application/json"}), timeout=1) as response:
            raw = response.read(LIMIT + 1)
            if response.status == 200 and response.geturl() == URL and len(raw) <= LIMIT:
                data = json.loads(raw)
    except (OSError, HTTPException, ValueError, RecursionError):
        pass
    data = data if isinstance(data, dict) else {}
    _ANSWERS.write_json(URL, data, 86400 if data else 3600)
    return data or None
