"""Administrative components on an independently identified native venue profile."""
import re
from urllib.parse import urlsplit

from tabetai.domain.context_evidence import native_locality
from tabetai.domain.platforms import facts
from tabetai.providers.geography.tabelog_areas import PREFECTURES, area_path


def _text(value):
    return value if isinstance(value, str) and 0 < len(value) <= 180 and value == value.strip() else ""


def _tabelog_route(url):
    rule = facts("tabelog")
    if not isinstance(url, str):
        return None
    try:
        parsed = urlsplit(url)
        match = re.fullmatch(rule.context_menu_path, parsed.path)
        if (parsed.scheme == "https" and parsed.username is None and parsed.port in (None, 443)
                and parsed.hostname in rule.context_menu_hosts and match and not match.group("menu")):
            return match[1]
    except ValueError:
        pass
    return None


_JP_PREF = re.compile(r"^(北海道|東京都|京都府|大阪府|[一-龥]{2,4}県)")
_JP_LOCAL = re.compile(r"([一-龥々ヶケ]{1,8}?[区市])([一-龥々ぁ-んァ-ヶー0-9０-９-]*)")


def tabelog_postal(url, node):
    """Read the named Restaurant's PostalAddress, not its street text or list area."""
    route = _tabelog_route(url)
    ids = [_tabelog_route(node[k]) for k in ("url", "@id") if k in node]
    address = node.get("address")
    if (not route or not ids or any(value != route for value in ids)
            or not isinstance(address, dict) or address.get("@type") != "PostalAddress"):
        return {}
    prefecture, ident = route.split("/")[0], route.rsplit("/", 1)[1]
    city = _text(address.get("addressLocality"))
    region = _text(address.get("addressRegion"))
    route_labels = set(PREFECTURES.get(prefecture, ()))
    official_suffix = {"tokyo": "都", "kyoto": "府", "osaka": "府"}.get(prefecture, "県")
    region_labels = route_labels | {prefecture}
    if prefecture != "hokkaido":
        region_labels.update(name + official_suffix for name in route_labels if re.fullmatch("[一-龥]+", name))
    if not city or region.casefold() not in region_labels:
        return {}
    if prefix := _JP_PREF.match(city):
        pref = prefix[1]
        names = {pref, pref if pref == "北海道" else pref[:-1]}
        # The prefix of the compound locality, independent region and
        # actual branch route must agree before resolving the municipality.
        if pref not in region_labels:
            return {}
        match = _JP_LOCAL.fullmatch(city[prefix.end():])
        if not match:
            return {}
        admin = match[1]
        if admin.endswith("区"):
            key = pref + admin
            if not (path := area_path(key)) or path.split("/")[0] != prefecture:
                return {}
            city = key
        else:
            # Do not promote 八王子市 or another Tokyo prefecture city to Tokyo city.
            if (prefecture == "tokyo" or admin[:-1] not in names
                    or not (path := area_path(admin)) or path.split("/")[0] != prefecture):
                return {}
            city = admin
        region = None  # Already corroborated by the explicit native prefix above.
    elif city.endswith("市"):
        # The directory resolver maps several municipalities to the wider
        # prefecture. A separate exact city field must not promote a suburb.
        if prefecture == "tokyo" or city[:-1] not in route_labels:
            return {}
    return native_locality("tabelog", ident, "Restaurant.address", city=city, region=region,
                           country=address.get("addressCountry"))


# Official metropolitan forms. Do not match a city appearing inside a
# business name, a nearby address, a road name or arbitrary text.
_KR_METRO = re.compile(r"서울(?:특별시)?|(?:부산|대구|인천|광주|대전|울산)(?:광역시)?")
_KR_DISTRICT = r"[가-힣]{1,8}(?:구|군)"
_KR_NUMBER = r"[0-9]{1,5}(?:-[0-9]{1,5})?"
_KR_ROAD = re.compile(rf"([^ ]+) ({_KR_DISTRICT}) [가-힣0-9·.\-]{{1,40}}(?:대로|로|길) {_KR_NUMBER}(?: [0-9]{{1,3}}층)?")
_KR_LOT = re.compile(rf"([^ ]+) ({_KR_DISTRICT}) [가-힣0-9·.\-]{{1,25}}(?:동|가|리) (?:산 ?)?{_KR_NUMBER}(?: [0-9]{{1,3}}층)?")


_KR_ADMIN = re.compile(r"([^ ]+) ([가-힣]{1,12}(?:시|구|군)) ")


def naver_base(ident, base, listed_address=None):
    """Read Korean address fields on the exact numeric business.base.id."""
    if (not isinstance(base, dict) or not re.fullmatch(r"[0-9]{6,}", str(ident))
            or str(base.get("id")) != str(ident)):
        return {}
    observations = []
    cities = set()
    for field, grammar in (("roadAddress", _KR_ROAD), ("address", _KR_LOT)):
        value = base.get(field)
        if value is None or value == "":
            continue
        match = grammar.fullmatch(_text(value))
        if not match or not _KR_METRO.fullmatch(match[1]):
            return {}
        city = re.sub("특별시$|광역시$", "", match[1])
        cities.add((city, match[2]))
        observations.extend(native_locality("naver", ident, "business.base." + field,
                                           city=city).get("_branch_locality", []))
    if len(cities) != 1 or not observations:
        return {}
    # A localized listing may not have a comparable native address. When
    # it does, its explicit administrative components can veto a conflicting
    # profile, but never supply missing positive evidence.
    listing = _KR_ADMIN.match(_text(listed_address))
    if listing and (_KR_METRO.fullmatch(listing[1]) or listing[1].endswith("도")):
        if (re.sub("특별시$|광역시$", "", listing[1]), listing[2]) not in cities:
            return {}
    return {"_branch_locality": observations}
