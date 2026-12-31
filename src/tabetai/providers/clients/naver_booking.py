"""Read which tables a Korean restaurant sells on Naver Booking, signed out. It never books."""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any, Callable

from tabetai.providers.transport.reading import reader, reject_html, send

WEB_BASE = "https://booking.naver.com"
_MAX_BODY = 2 * 1024 * 1024
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_RESTAURANT = 6  # Naver's number for this kind of business
_TABLES = frozenset({"RESTAURANT_VISIT", "RESTAURANT_SPACE"})  # a business also sells cakes and pickup orders

ITEMS_QUERY = """query bizItems($input: BizItemsParams) {
  bizItems(input: $input) {
    bizItemId name bizItemType bizItemSubType bookingCountType isClosedBooking
    minBookingCount maxBookingCount bookingCountSettingJson bookableSettingJson
    additionalPropertyJson { arrangementCountSetting { isUsingHeadCount minHeadCount maxHeadCount } }
  }
}"""

# Some restaurants leave out the kind of an item. Its name then tells a table from a cake or a pickup order.
_TABLE_NAME = re.compile(r"예약|테이블|좌석|홀|룸|reserv|table|seat", re.I)
_GOODS_NAME = re.compile(r"케이크|케익|포장|픽업|배달|택배|선물|cake|pick-?up|take-?out|delivery|gift", re.I)

DAY_QUERY = """query hourlySchedule($scheduleParams: ScheduleParams) {
  schedule(input: $scheduleParams) {
    bizItemSchedule {
      hourly {
        unitStartTime unitStock unitBookingCount stock bookingCount occupiedBookingCount
        isBusinessDay isSaleDay isUnitBusinessDay isUnitSaleDay isHoliday minBookingCount maxBookingCount
      }
    }
  }
}"""

DAYS_QUERY = """query dailySchedule($scheduleParams: ScheduleParams) {
  schedule(input: $scheduleParams) { bizItemSchedule { daily { date } } }
}"""

_default_open = reader("naver", _MAX_BODY)


def booking_url(business: str) -> str:
    return f"{WEB_BASE}/booking/{_RESTAURANT}/bizes/{business}"


def _ask(operation: str, query: str, variables: dict[str, Any], business: str, opener: Callable | None) -> dict[str, Any]:
    url = f"{WEB_BASE}/graphql?opName={operation}"
    request = urllib.request.Request(
        url,
        data=json.dumps({"operationName": operation, "query": query, "variables": variables}).encode("utf-8"),
        headers={"Accept": "application/json", "Content-Type": "application/json", "Origin": WEB_BASE,
                 "Referer": booking_url(business), "User-Agent": _USER_AGENT},
        method="POST",
    )
    raw = send(request, 20.0, opener or _default_open, "Naver Booking", _MAX_BODY)
    reject_html(raw, url, "Naver Booking", provider="naver", record_refusal=opener is None)
    answer = json.loads(raw.decode("utf-8"))
    data = answer.get("data") if isinstance(answer, dict) else None
    if not isinstance(data, dict) or answer.get("errors"):
        raise ValueError("Naver Booking returned an unexpected payload")
    return data


def _is_table(row: dict[str, Any]) -> bool:
    kind, name = row.get("bizItemSubType"), row.get("name") or ""
    return kind in _TABLES or (not kind and row.get("bizItemType") == "STANDARD"
                               and bool(_TABLE_NAME.search(name)) and not _GOODS_NAME.search(name))


def table_items(business: str, *, opener: Callable | None = None) -> list[dict[str, Any]]:
    """What the restaurant sells as a table.

    `by_table`: what is left is a count of tables, not of people. `least` and `most` are then the party of one table, or
    None when the restaurant does not state it. A count of people has its limits on each start time, see `day_schedule`."""
    rows = _ask("bizItems", ITEMS_QUERY, {"input": {"businessId": business, "lang": "ko", "projections": "RESOURCE"}},
                business, opener).get("bizItems")
    if not isinstance(rows, list):
        raise ValueError("Naver Booking gave no list of what is on sale")
    items = []
    for row in rows:
        state = row.get("bookableSettingJson") or {}
        if not _is_table(row) or row.get("isClosedBooking") or state.get("isPaused") or state.get("isOpened") is False:
            continue
        sizes = row.get("bookingCountSettingJson") or {}
        least, most = (sizes.get(key) or row.get(key) for key in ("minBookingCount", "maxBookingCount"))
        by_table = row.get("bookingCountType") == "ARRANGEMENT"
        if by_table:
            heads = (row.get("additionalPropertyJson") or {}).get("arrangementCountSetting") or {}
            if not heads.get("isUsingHeadCount") and _GOODS_NAME.search(row.get("name") or ""):
                continue  # a cake or a snack may be filed as a visit
            least, most = (heads.get("minHeadCount"), heads.get("maxHeadCount")) if heads.get("isUsingHeadCount") else (None, None)
        items.append({"id": str(row["bizItemId"]), "name": row.get("name"), "least": least or None, "most": most or None,
                      "by_table": by_table})
    return items


def _left(slot: dict[str, Any]) -> int:
    """People that still fit into this start time, counted as the booking page counts them."""
    if slot.get("isHoliday") or not all(slot.get(key) for key in ("isBusinessDay", "isSaleDay", "isUnitBusinessDay", "isUnitSaleDay")):
        return 0
    here = (slot.get("unitStock") or 0) - (slot.get("unitBookingCount") or 0)
    if slot.get("stock") is None:
        return here
    return min(here, slot["stock"] - (slot.get("bookingCount") or 0) - (slot.get("occupiedBookingCount") or 0))


def _schedule(operation: str, query: str, business: str, item: str, first: str, last: str, opener: Callable | None) -> dict[str, Any]:
    data = _ask(operation, query, {"scheduleParams": {
        "businessTypeId": _RESTAURANT, "businessId": business, "bizItemId": item, "startDateTime": f"{first}T00:00:00",
        "endDateTime": f"{last}T23:59:59", "fixedTime": True, "includesHolidaySchedules": True}}, business, opener)
    return (data.get("schedule") or {}).get("bizItemSchedule") or {}


def days_on_sale(business: str, item: str, first: str, last: str, *, opener: Callable | None = None) -> list[str]:
    """The days that the restaurant opened for online booking of this item. A day in it may be full."""
    days = (_schedule("dailySchedule", DAYS_QUERY, business, item, first, last, opener).get("daily") or {}).get("date") or {}
    return sorted(day for day, state in days.items() if state.get("isSaleDay") and state.get("isBusinessDay") and not state.get("isHoliday"))


def schedule(business: str, item: str, first: str, last: str, *, opener: Callable | None = None) -> dict[str, list[dict[str, Any]]]:
    """The start times of one item on each day from `first` to `last`: `time`, `on_sale` and what is `left`.

    `least` and `most` are what one booking may take, counted like `left`. No `most` means as many as are left."""
    answer = _schedule("hourlySchedule", DAY_QUERY, business, item, first, last, opener)
    hourly = answer.get("hourly") or [] if "hourly" in answer else None  # empty when this item has no hours then
    if not isinstance(hourly, list):
        raise ValueError("Naver Booking gave no times for this day")
    days: dict[str, list[dict[str, Any]]] = {}
    for slot in hourly:
        start = str(slot.get("unitStartTime") or "")
        days.setdefault(start[:10], []).append(
            {"time": start[11:16], "on_sale": bool(slot.get("isUnitBusinessDay") and slot.get("isUnitSaleDay")),
             "left": _left(slot), "least": slot.get("minBookingCount") or None, "most": slot.get("maxBookingCount") or None})
    return days


def day_schedule(business: str, item: str, day: str, *, opener: Callable | None = None) -> list[dict[str, Any]]:
    """`schedule` of one day."""
    return schedule(business, item, day, day, opener=opener).get(day, [])
