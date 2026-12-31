"""Conservative street evidence for international restaurant listings.

Only compare the same script. A postal code or mall name alone is not a door.
A unit disagreement matters even when both pins point at the building entrance.
"""
from functools import lru_cache
import re
import unicodedata

_WORDS = {"street": "st", "road": "rd", "avenue": "ave", "av": "ave", "avenida": "ave", "boulevard": "blvd",
          "bd": "blvd", "drive": "dr", "lane": "ln", "place": "pl", "east": "e", "west": "w",
          "north": "n", "south": "s", "jalan": "jl", "thanon": "ถนน", "str": "strasse", "straße": "strasse"}
_ROAD = re.compile(r"\b(?:st|rd|ave|blvd|dr|ln|pl|jl|rue|bd|av|quai|cours|impasse|chemin|allée|via|piazza|corso|"
                   r"viale|calle|carrer|rua|straße|strasse|platz|allee|gracht|straat|soi|đường|phố)\b"
                   r"|ถนน|ซอย|路|街|道|巷|대로|로|길|strasse\b")
_UNIT = re.compile(r"(?:#|\b(?:unit|suite|ste|shop|lot)\s*#?\s*)([a-z]?\d+(?:-\d+)?[a-z]?)\b")
_FLOOR = re.compile(r"(?<![\d-])(b?\d{1,2})\s*(?:樓|층|/f\b|f\b|(?:st|nd|rd|th)?\s*floor\b)")
_ROOM = re.compile(r"(\d+)\s*(?:號?舖|号?铺|室|호)")
_SCRIPTS = tuple(map(re.compile, ("[가-힣]", "[ก-๙]", "[一-龥ぁ-ヺ]")))  # Korean, Thai, then Chinese and Japanese
_LATIN = re.compile("[A-Za-z]")
_SPACE = re.compile(r"[\s.,，、]+")
_DIGITS = re.compile(r"\d+")
_COUNTRY = re.compile(
    r",\s*(?:france|united kingdom|uk|england|scotland|wales|spain|españa|espana|italy|italia|germany|deutschland|"
    r"netherlands|nederland|belgium|belgique|belgië|switzerland|schweiz|suisse|svizzera|austria|österreich|"
    r"portugal|sweden|sverige|denmark|danmark|poland|polska|ireland|éire)\s*$"
)
_EU_POSTCODE = re.compile(r"(?:,\s*|\s+)(?:\d{5}|\d{4}\s?[a-z]{2}|\d{2}-\d{3})(?=\s+[a-z\u00c0-\u024f]|\s*$)")
_UK_POSTCODE = re.compile(r"(?:,\s*|\s+)[a-z]{1,2}\d[a-z\d]?\s*\d[a-z]{2}\s*$")
_ES_CALLE = re.compile(r"(?:^|(?<=[\s,]))c\s*/\s*(?=[a-z\u00c0-\u024f])")
_IT_PIAZZA = re.compile(r"\bp\.?\s*z{1,2}a\.?\s+(?=[a-z\u00c0-\u024f])")


@lru_cache(maxsize=4096)
def _street(raw):
    text = unicodedata.normalize("NFKC", raw).casefold().replace("臺", "台").replace("楼", "樓").replace("ß", "ss")
    if not any(script.search(text) for script in _SCRIPTS) and not re.search(r"đường|phố|[đĐ]", text):
        text = "".join(ch for ch in unicodedata.normalize("NFD", text) if unicodedata.category(ch) != "Mn")
    text = re.sub(r"^서울특별시", "서울", text)
    text = re.sub(r"\bno\.?\s*(?=\d)", "", text)
    text = _ES_CALLE.sub("calle ", text)
    text = _IT_PIAZZA.sub("piazza ", text)
    text = re.sub(r"(?<=[a-z])str\.(?=\s|,|\d|$)", "strasse", text)
    text = re.sub(r"[a-z]+", lambda m: _WORDS.get(m[0], m[0]), text)
    text = re.sub(r"\s*[‐‑–—−-]\s*", "-", text)
    text = _COUNTRY.sub("", text)
    text = _UK_POSTCODE.sub("", text)
    text = _EU_POSTCODE.sub(", ", text)
    if re.search(r"丁目|番地|[一-龥]+\d+-\d+-\d+", text) or not _ROAD.search(text):
        return None
    unit, floor = _UNIT.search(text), _FLOOR.search(text)
    line = _UNIT.sub("", _FLOOR.sub("", text))
    line = re.sub(r"(?<=\d)[\s,]+(?=\d)", "|", line)
    line = _SPACE.sub("", line)
    # Keep number ranges and sub-numbers intact. A 5/6 digit postcode alone
    # cannot distinguish the shops sharing a building.
    if not re.search(r"(?<!\d)\d{1,4}(?!\d)", line) or len(_DIGITS.sub("", line)) < 3:
        return None
    return line, unit and unit[1], floor and floor[1]


_VN_DOOR = re.compile(r"(?:^|[\s/])(?:số\s+)?(\d+[a-z]?(?:/\d+[a-z]?)*)\s+(?:đường\s+|phố\s+)?((?:[^\W\d]+\s*){2,})$")


def _vietnamese_doors(address):
    parts = unicodedata.normalize("NFC", str(address or "")).casefold().split(",")
    return [(found[1], found[2].split()) for part in parts if (found := _VN_DOOR.search(part.strip()))]


def same_vietnamese_door(a, b):
    """One house number on one street: "Lầu 1, Số 16 Đường Thảo Điền" and "1F 16 Thảo Điền"."""
    return any(one == other and (street[:len(road)] == road or road[:len(street)] == street)
               for one, street in _vietnamese_doors(a) for other, road in _vietnamese_doors(b))


def street_evidence(a, b):
    """True for the same numbered street line, False for conflicting doors."""
    if not a or not b:
        return None
    left, right = _street(str(a)), _street(str(b))
    if not left or not right:
        return None
    if left[0] != right[0]:
        if _DIGITS.sub("#", left[0]) == _DIGITS.sub("#", right[0]):
            return False
        return None
    if any(x and y and x != y for x, y in zip(left[1:], right[1:])):
        return False
    return True if left == right else None


def _inside(text):
    """The floor and unit numbers of an address, which a building's own address may leave out."""
    text = unicodedata.normalize("NFKC", text).casefold().replace("楼", "樓")
    return {found for pattern in (_UNIT, _FLOOR, _ROOM) for found in pattern.findall(text)}


def _written_in(script, text):
    """A city name in another script does not make a romanised street readable to a local driver."""
    return len(script.findall(text)) * 2 > len(_LATIN.findall(text))


def local_line(address, local):
    """`local`, the matched map place's address, when a driver there can read it and cannot read `address`.

    The caller has already proven that both are one restaurant. Another door number, or a floor or unit
    that only `address` has, keeps `address`."""
    script = next((s for s in _SCRIPTS if _written_in(s, local)), None)
    if not script or _written_in(script, address) or _inside(address) - _inside(local):
        return address
    doors, there = ([n for n in _DIGITS.findall(unicodedata.normalize("NFKC", text)) if len(n) < 5] for text in (address, local))
    # Korea numbers one door by lot and by road, so there the two forms may differ.
    if doors and doors[0] not in there and script is not _SCRIPTS[0]:
        return address
    return local
