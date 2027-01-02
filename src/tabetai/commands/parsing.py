"""Shared lightweight CLI syntax and calendar validation."""
import argparse
import json
import re
from datetime import date


class JsonArgumentParser(argparse.ArgumentParser):
    """Return the established JSON error envelope without the full usage list."""

    def error(self, message):
        print(json.dumps({"error": message}, ensure_ascii=False))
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
