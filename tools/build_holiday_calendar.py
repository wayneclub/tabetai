"""Regenerate bundled public holidays using the build-only python-holidays package."""

import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import holidays

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.domain.market_directory import MARKET_DIRECTORY


# Days that the package lists and that nobody has off. Children's Day in Thailand is always a Saturday.
_NO_DAY_OFF = {"TH": ("Children's Day", "วันเด็กแห่งชาติ")}

# Days that shops and offices keep but that the package files beside the public ones: Good Friday in Hong Kong,
# Midsummer Eve in Sweden, Carnival in Brazil and Portugal.
_ALSO_KEPT = {"HK": ("optional",), "MO": ("optional", "government"), "SE": ("de_facto",),
              "PT": ("optional",), "NL": ("optional",), "BR": ("optional",), "ID": ("government",)}
# The 110 provinces of Italy differ only by their patron saint. The bundle has those of the cities in the policy.
_LISTED_REGIONS_ONLY = {"IT"}
POLICY = ROOT / "src/tabetai/knowledge/calendar-policy.json"


def calendar(country, years, region=None):
    days = holidays.country_holidays(country, subdiv=region, observed=True, years=years, expand=False,
                                     categories=("public", *_ALSO_KEPT.get(country, ())))
    return {str(y): " ".join(sorted(d.strftime("%m%d") for d, name in days.items()
                                   if d.year == y and name not in _NO_DAY_OFF.get(country, ()))) for y in years}


def kept_by_most(regions, year):
    """Days off in at least half of a country, such as Good Friday in Switzerland, where each canton sets its own."""
    count = Counter(day for local in regions for day in local[year].split())
    return {day for day, times in count.items() if times * 2 >= len(regions)}


def build(year):
    years, policy = range(year - 2, year + 8), json.loads(POLICY.read_text(encoding="utf-8"))
    markets = {}
    for code in sorted(MARKET_DIRECTORY):
        local = {region.upper(): calendar(code, years, region) for region in holidays.country_holidays(code).subdivisions}
        national = {y: " ".join(sorted({*days.split(), *(kept_by_most(local.values(), y) if local else ())}))
                    for y, days in calendar(code, years).items()}
        # A year without a day is one that the package does not know. Sri Lanka announces its full moons yearly.
        national = {y: days for y, days in national.items() if days}
        named = set(policy.get(code, {}).get("city_regions", {}).values())
        markets[code] = {"national": national, "regions": {
            region: different for region, days in local.items()
            if (code not in _LISTED_REGIONS_ONLY or region in named)
            and (different := {y: v for y, v in days.items() if y in national and v != national[y]})}}
    return {"source": f"python-holidays {holidays.__version__}", "markets": markets}


def written(bundle):
    """One line for each market, so that a changed date shows as its country."""
    lines = ",\n".join(f"  {json.dumps(code)}: {json.dumps(days, sort_keys=True)}" for code, days in bundle["markets"].items())
    return f'{{"source": {json.dumps(bundle["source"])}, "markets": {{\n{lines}\n}}}}\n'


if __name__ == "__main__":
    path = ROOT / "src/tabetai/knowledge/public-holidays.json"
    path.write_text(written(build(date.today().year)), encoding="utf-8")
