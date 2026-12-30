"""Which day it is at a restaurant."""
from datetime import datetime
from zoneinfo import ZoneInfo

HOME_ZONE = "Asia/Tokyo"
LAST_ZONE = "Etc/GMT+12"  # the last place on earth where a day is still today


def today_in(zone=None, now=None):
    """The date there. Without a known zone the day ends as late as anywhere, so a visit tonight is never called past."""
    return (now or datetime.now(ZoneInfo("UTC"))).astimezone(ZoneInfo(zone or LAST_ZONE)).date()
