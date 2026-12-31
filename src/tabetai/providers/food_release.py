"""Conditional public vocabulary read. No user query or profile leaves the host."""
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request

from tabetai.providers import knowledge_service
from tabetai.providers.venue_index import urlopen

URL = knowledge_service.FOOD
LIMIT = 256 * 1024


def read(revision):
    request = Request(URL, headers={"User-Agent": "Tabetai/2.0", "If-None-Match": f'"food-v2-{revision}"', "Accept": "application/json"})
    try:
        with urlopen(request, timeout=0.8) as response:
            if response.status != 200 or response.geturl() != URL:
                return None
            raw = response.read(LIMIT + 1)
            return raw if 0 < len(raw) <= LIMIT else None
    except HTTPError as error:
        error.close()
        return b"" if error.code == 304 else None
    except (OSError, HTTPException):
        return None
