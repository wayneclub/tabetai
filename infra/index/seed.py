"""Emit SQL for reviewed public identities only."""
import hashlib
import json
from pathlib import Path
import unicodedata

print("""CREATE TABLE IF NOT EXISTS venues (
 market TEXT NOT NULL, digest TEXT NOT NULL, name TEXT NOT NULL, area TEXT NOT NULL,
 provider TEXT NOT NULL, url TEXT NOT NULL, PRIMARY KEY(market,digest,provider,url)
) WITHOUT ROWID;""")
for row in json.loads(Path(__file__).with_name("seed.json").read_text())["venues"]:
    assert set(row) == {"name", "area", "provider", "url"}
    key = "\n".join(["JP"] + [" ".join(unicodedata.normalize("NFKC", row[k]).casefold().split())
                              for k in ("area", "name")])
    values = ("JP", hashlib.sha256(key.encode()).hexdigest(), row["name"], row["area"], row["provider"], row["url"])
    print("INSERT OR REPLACE INTO venues VALUES (" + ",".join("'" + v.replace("'", "''") + "'" for v in values) + ");")
