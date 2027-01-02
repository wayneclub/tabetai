"""Shared lightweight CLI syntax and calendar validation."""
import argparse
import json
import re
from datetime import date


class JsonArgumentParser(argparse.ArgumentParser):
    """Return the established JSON error envelope without the full usage list."""

    def error(self, message):
        print(json.dumps({"error": message, **getattr(self, "error_fields", {})}, ensure_ascii=False))
        self.exit(2, f"{self.prog}: error: {message}\n")


def calendar_day(value, field, *, today, there, error):
    """Validate an asked local calendar day using the common CLI wording."""
    flag = "--" + field.replace("_", "-")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        error(f"{flag} must be YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        error(f"{flag} {value} is not a real calendar date")
    if parsed < today:
        error(f"{flag} {value} is in the past {there} "
              f"(today {there} is {today.isoformat()}); confirm the date")
    return parsed


def occasion_id(text):
    """Exact typed theme identifier, not a calendrical occurrence."""
    if not isinstance(text, str) or len(text) > 180 or not re.fullmatch(r"occasion:[a-z0-9_][a-z0-9_.:-]*", text):
        raise argparse.ArgumentTypeError("use an exact typed occasion: identifier, only if requested or verified")
    return text
