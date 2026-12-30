"""Weekly search interest from the public Google Trends pages. There is no official promise that this keeps working."""
from http.cookiejar import CookieJar
import json
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, build_opener

ROOT = "https://trends.google.com/trends/"
FOOD = 71  # the category "Food & Drink": 茶碗 the bowl and a band named after a dish stay out
PAUSE_S = 2.0


class Refused(Exception):
    """Google asked for a break. Stop: more requests only make the pause longer."""


class GoogleTrends:
    def __init__(self, *, pause=PAUSE_S, opener=None):
        self._pause, self._open = pause, opener or build_opener(HTTPCookieProcessor(CookieJar()))
        self._open.addheaders = [("User-Agent", "Mozilla/5.0 (compatible; tabetai-food-trends/1.0)"), ("Accept-Language", "en")]
        self._started = False

    def _read(self, path, **query):
        if not self._started:
            self._started = True
            self._send(ROOT)  # sets the cookie that the data requests need
        time.sleep(self._pause)
        body = self._send(f"{ROOT}api/{path}?{urlencode({'hl': 'en-US', 'tz': 0, **query})}")
        return json.loads(body[body.index("{"):])

    def _send(self, url):
        for wait in (30, 90, None):
            try:
                with self._open.open(url, timeout=20) as answer:
                    return answer.read().decode("utf-8", "replace")
            except HTTPError as error:
                if error.code not in (429, 500, 502, 503) or wait is None:
                    raise Refused(f"http_{error.code}") from None
                time.sleep(wait)

    def _widget(self, word, country, span, name, category=FOOD):
        request = {"comparisonItem": [{"keyword": word, "geo": country, "time": span}], "category": category, "property": ""}
        found = self._read("explore", req=json.dumps(request))["widgets"]
        return next((widget for widget in found if widget["id"] == name), None)

    def weeks(self, word, country, category=FOOD):
        """[(start of the week in seconds, 0 to 100)] of the last five years, whole weeks only."""
        widget = self._widget(word, country, "today 5-y", "TIMESERIES", category)
        if not widget:
            return []
        data = self._read("widgetdata/multiline", req=json.dumps(widget["request"]), token=widget["token"])
        return [(int(row["time"]), row["value"][0]) for row in data["default"]["timelineData"] if not row.get("isPartial")]

    def rising(self, word, country):
        """Searches that grew most within a year, next to `word`, or in all of food when it is empty."""
        widget = self._widget(word, country, "today 12-m", "RELATED_QUERIES")
        if not widget:
            return []
        data = self._read("widgetdata/relatedsearches", req=json.dumps(widget["request"]), token=widget["token"])
        return [row["query"] for row in data["default"]["rankedList"][-1]["rankedKeyword"]]
