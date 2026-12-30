"""Regenerate bundled public holidays using the build-only python-holidays package."""

import json
import sys
from datetime import date
from pathlib import Path

import holidays

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.domain.market_places import PLACES


# Days that the package lists and that nobody has off. Children's Day in Thailand is always a Saturday.
_NO_DAY_OFF = {"TH": ("Children's Day", "วันเด็กแห่งชาติ")}


def calendar(country, years, region=None):
    days = holidays.country_holidays(country, subdiv=region, observed=True, years=years, expand=False)
    return {str(y): " ".join(sorted(d.strftime("%m%d") for d, name in days.items()
                                   if d.year == y and name not in _NO_DAY_OFF.get(country, ()))) for y in years}


def build(year):
    years = range(year - 2, year + 8)
    markets = {}
    for code in sorted(PLACES):
        national = calendar(code, years)
        regions = {}
        for region in holidays.country_holidays(code).subdivisions:
            local = calendar(code, years, region)
            regions[region.upper()] = {y: v for y, v in local.items() if v != national[y]}
        markets[code] = {"national": national, "regions": regions}
    return {"source": f"python-holidays {holidays.__version__}", "markets": markets}


if __name__ == "__main__":
    path = ROOT / "src/tabetai/knowledge/public-holidays.json"
    path.write_text(json.dumps(build(date.today().year), indent=2, sort_keys=True) + "\n")
