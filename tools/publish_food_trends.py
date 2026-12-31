"""Publish validated public market feeds to the learning Worker independently."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

from daily_learning import call, ROOT
sys.path.insert(0, str(ROOT / "src"))
from tabetai.domain import food_trends, market_trends


def publish(folder):
    today = datetime.now(timezone(timedelta(hours=9))).date()
    failed = []
    for market in ("JP", "TW", "KR", "US"):
        path = folder / f"food-trends-{market.lower()}.json"
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            current = food_trends.current if market == "JP" else market_trends.current
            if data["market"] != market or len(current(data, today)) != len(data["trends"]):
                raise ValueError("invalid trend rows")
            print(call("/trends", data))
        except Exception as exc:
            failed.append(f"{market} {type(exc).__name__}")
    if failed:
        raise SystemExit(", ".join(failed))


if __name__ == "__main__":
    publish(Path(sys.argv[1]))
