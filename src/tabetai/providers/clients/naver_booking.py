"""Read which tables a Korean restaurant sells on Naver Booking, signed out. It never books."""

from __future__ import annotations

import json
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
  }
}"""

DAY_QUERY = """query hourlySchedule($scheduleParams: ScheduleParams) {
  schedule(input: $scheduleParams) {
    bizItemSchedule {
      hourly {
        unitStartTime unitStock unitBookingCount stock bookingCount occupiedBookingCount
        isBusinessDay isSaleDay isUnitBusinessDay isUnitSaleDay isHoliday
      }
    }
  }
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


def table_items(business: str, *, opener: Callable | None = None) -> list[dict[str, Any]]:
    """What the restaurant sells as a table, each with the party sizes it takes.

    `least` and `most` are None where one booking counts tables, so the size of the party is asked on the page only."""
    rows = _ask("bizItems", ITEMS_QUERY, {"input": {"businessId": business, "lang": "ko", "projections": "RESOURCE"}},
                business, opener).get("bizItems")
    if not isinstance(rows, list):
        raise ValueError("Naver Booking gave no list of what is on sale")
    items = []
    for row in rows:
        state = row.get("bookableSettingJson") or {}
        if row.get("bizItemSubType") not in _TABLES or row.get("isClosedBooking") or state.get("isPaused") or state.get("isOpened") is False:
            continue
        sizes = row.get("bookingCountSettingJson") or {}
        most = sizes.get("maxBookingCount") or row.get("maxBookingCount")
        by_table = row.get("bookingCountType") == "ARRANGEMENT" or not most
        items.append({"id": str(row["bizItemId"]), "name": row.get("name"),
                      "least": None if by_table else sizes.get("minBookingCount") or row.get("minBookingCount") or 1,
                      "most": None if by_table else most})
    return items


def _left(slot: dict[str, Any]) -> int:
    """People that still fit into this start time, counted as the booking page counts them."""
    if slot.get("isHoliday") or not all(slot.get(key) for key in ("isBusinessDay", "isSaleDay", "isUnitBusinessDay", "isUnitSaleDay")):
        return 0
    here = (slot.get("unitStock") or 0) - (slot.get("unitBookingCount") or 0)
    if slot.get("stock") is None:
        return here
    return min(here, slot["stock"] - (slot.get("bookingCount") or 0) - (slot.get("occupiedBookingCount") or 0))


def day_schedule(business: str, item: str, day: str, *, opener: Callable | None = None) -> list[dict[str, Any]]:
    """The start times of one item on one day: `time`, `on_sale` and the people `left`."""
    data = _ask("hourlySchedule", DAY_QUERY, {"scheduleParams": {
        "businessTypeId": _RESTAURANT, "businessId": business, "bizItemId": item, "startDateTime": f"{day}T00:00:00",
        "endDateTime": f"{day}T23:59:59", "fixedTime": True, "includesHolidaySchedules": True}}, business, opener)
    hourly = ((data.get("schedule") or {}).get("bizItemSchedule") or {}).get("hourly")
    if not isinstance(hourly, list):
        raise ValueError("Naver Booking gave no times for this day")
    return [{"time": slot["unitStartTime"][11:16], "on_sale": bool(slot.get("isUnitBusinessDay") and slot.get("isUnitSaleDay")),
             "left": _left(slot)} for slot in hourly if str(slot.get("unitStartTime") or "").startswith(day)]
