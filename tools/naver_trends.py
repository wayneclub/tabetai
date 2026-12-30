"""Weekly searches in Korea from the public Naver DataLab page. No key and no login.

The page's robots.txt allows only the front page, and nothing promises that it keeps working. So: few requests, a pause
between them, and the caller keeps its last file when this fails. The official way is the Naver API HUB, with a key.
"""
from datetime import date, timedelta
import html
from http.client import HTTPException
import json
import re
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = "https://datalab.naver.com/"
ANCHOR = "마라탕"   # in every request: the numbers of one answer are shares of its own highest point
GROUPS = 4         # dishes beside the anchor. The page takes five groups of up to twenty words.
PAUSE_S = 1.5
WAITS = (5, 20, 60, None)  # after a 502, which is common


class Unavailable(Exception):
    """The page refused, failed or changed."""


def _send(path, data=None):
    headers = {"User-Agent": "Mozilla/5.0 (compatible; tabetai-food-trends/1.0)",
               "Referer": ROOT + "keyword/trendSearch.naver"}
    with urlopen(Request(ROOT + path, data=data, headers=headers), timeout=20) as answer:
        return answer.read().decode("utf-8")


def parse(page):
    """{group: {first day of the week: value}} of a result page. A week without searches is missing there."""
    found = re.search(r'id="graph_data"[^>]*data-timedimension="week"[^>]*>(.*?)</div>', page, re.S)
    if not found:
        raise Unavailable("no weekly numbers on the page")
    return {row["title"]: {point["period"]: float(point["value"]) for point in row["data"]}
            for row in json.loads(html.unescape(found[1]))}


class NaverTrends:
    def __init__(self, today, *, send=_send, sleep=time.sleep):
        self._today, self._send, self._sleep = today, send, sleep

    def _ask(self, groups):
        query = {"qcType": "N", "timeUnit": "week", "gender": "", "age": "", "device": "",
                 "startDate": f"{self._today.year - 3}{self._today:%m}", "endDate": f"{self._today:%Y%m}",
                 "queryGroups": "__OUML__".join(f"{name}__SZLIG__{','.join(words)}" for name, words in groups.items())}
        for wait in WAITS:
            self._sleep(PAUSE_S)
            try:
                answer = json.loads(self._send("qcHash.naver", urlencode(query).encode()))
                if not answer.get("success"):
                    raise Unavailable(answer.get("message") or "no result")
                self._sleep(PAUSE_S)
                found = parse(self._send("keyword/trendResult.naver?" + urlencode({"hashKey": answer["hashKey"]})))
                if set(found) != set(groups):
                    raise Unavailable("the answer is about other words")
                return found
            except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError) as error:
                if wait is None:
                    raise Unavailable(str(error)) from None
                self._sleep(wait)

    def weeks(self, dishes):
        """{dish: [searches of each whole week, as a share of the anchor's average of the last 13 weeks]}.

        `dishes` is {dish: every spelling and former name}. A renamed dish would look like a new craze without them."""
        names, measured = [dish for dish in dishes if dish != ANCHOR], {}
        for start in range(0, max(len(names), 1), GROUPS):
            groups = {ANCHOR: dishes.get(ANCHOR, [ANCHOR]), **{dish: dishes[dish] for dish in names[start:start + GROUPS]}}
            found = self._ask(groups)
            days = [day for day in sorted(found[ANCHOR])
                    if date.fromisoformat(f"{day[:4]}-{day[4:6]}-{day[6:]}") + timedelta(days=6) < self._today]
            level = sum(found[ANCHOR][day] for day in days[-13:]) / 13
            if len(days) < 65 or not level:
                raise Unavailable("too few weeks")
            for dish in groups:
                if dish in dishes:
                    measured[dish] = [found[dish].get(day, 0) / level for day in days]
        return measured
