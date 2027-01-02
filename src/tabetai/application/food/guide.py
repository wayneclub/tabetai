"""One region and month of the prose food file, so the host never reads all of it."""
import re

from tabetai.knowledge.db_schema import fold

_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
_MONTH = r"\b(" + "|".join(_MONTHS) + r")\b"
_SPAN = re.compile(_MONTH + r"[^–,;:/()*]*(?:–\s*(?:early |mid-|late |mid )?" + _MONTH + ")?")
_REGIONS = "Regional specialties"
_BY_MONTH = "Seasonal local dishes by month"
_FESTIVALS = "Festivals & seasons"
_LOCAL = ("Crab varieties", "Seasonal fruit", "Ramen schools")


class GuideError(ValueError):
    def __init__(self, message, next_step, **details):
        super().__init__(message)
        self.payload = {"error": message, **details, "next_step": next_step}


def _sections(text):
    """({heading: body}, the headings that are regions), without the title of the file."""
    parts = re.split(r"^(#{2,3}) (.+)$", text, flags=re.M)
    sections, regions, group = {}, [], ""
    for level, title, body in zip(parts[1::3], parts[2::3], parts[3::3]):
        group = title if level == "##" else group
        sections[title] = body.strip()
        if level == "###" and group == _REGIONS:
            regions.append(title)
    return sections, regions


def _named(sections, start):
    return next(body for title, body in sections.items() if title.startswith(start))


def _bullets(body):
    return [line[2:] for line in body.splitlines() if line.startswith("- ")]


def _months(text, *, first=False):
    """Month numbers in a text: "Nov–Mar" is 11, 12, 1, 2, 3."""
    found = set()
    for start, end in _SPAN.findall(text)[:1 if first else None]:
        a, b = _MONTHS.index(start), _MONTHS.index(end or start)
        found |= {(a + i) % 12 + 1 for i in range((b - a) % 12 + 1)}
    return found


def _title(bullet):
    return " ".join(re.findall(r"\*\*(.+?)\*\*", bullet))


def _mentions(text, places):
    return any(re.search(rf"\b{re.escape(place)}\b", text, re.I) for place in places)


def _region(regions, area, prefecture):
    """The heading for a prefecture, or for a region named itself, such as 九州."""
    wanted = {fold(area), fold(prefecture or area)}
    return next((title for title in regions
                 if wanted & {fold(word) for word in re.split(r"\s*[(:,)]\s*", title) if word}), None)


def topic(text, wanted, *, require_unique=False):
    """One section by any word of its heading; optional exact unique match."""
    sections = {title: body for title, body in _sections(text)[0].items() if body}
    key = fold(wanted)
    matches = [title for title in sections if key and key in fold(title)]
    if require_unique:
        exact = [title for title in matches if fold(title) == key]
        matches = exact or matches
        if len(matches) > 1:
            raise GuideError(f"More than one topic matches {wanted!r}", "Use a full topic heading.", topics=matches)
    if not matches:
        raise GuideError(f"No topic is called {wanted!r}", "Use a word from `topics`.", topics=list(sections))
    title = matches[0]
    return {"topic": title, "text": sections[title]}


def local(text, month, *, area=None, prefecture=None, places=()):
    """What a place is known for, what is in season there, and what to book early."""
    sections, regions = _sections(text)
    result = {"month": month}
    if area:
        title = _region(regions, area, prefecture)
        if not title:
            raise GuideError(f"No region is known for {area!r}",
                             "Run the same command again at once with --area set to its prefecture, such as 福岡. "
                             "Do not ask the user.")
        result.update(region=title, famous=sections[title])
        # The month of a crab or fruit is the first one in its text. "Others" lists many.
        result["local"] = [
            bullet for name in _LOCAL for bullet in _bullets(_named(sections, name))
            if not bullet.startswith("**Others") and _mentions(bullet, places)
            and month in (_months(bullet, first=True) or {month})]
    result["in_season"] = next(b for b in _bullets(_named(sections, _BY_MONTH)) if month in _months(_title(b)))
    result["festivals"] = [b for b in _bullets(_named(sections, _FESTIVALS)) if month in _months(_title(b))]
    return {**result, "topics": [title for title, body in sections.items() if body and title not in regions]}

