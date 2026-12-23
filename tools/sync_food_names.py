"""Compile lexical hints only from the local draft topics."""
from argparse import ArgumentParser
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_names(directory):
    entities = {}
    for path in sorted(directory.glob("*.json")):
        for key, item in json.loads(path.read_text(encoding="utf-8"))["entities"].items():
            if key in entities:
                raise ValueError(f"Duplicate food ID {key}")
            entities[key] = {field: item[field] for field in ("labels", "aliases")}
    if not entities:
        raise ValueError("Missing food names")
    return {"schema_version": 1, "status": "names_only", "entities": entities}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, nargs="?", default=ROOT)
    args = parser.parse_args()
    names = compile_names(args.checkout / "src/tabetai/knowledge/drafts")
    out = ROOT / "src/tabetai/knowledge/food_names.json"
    out.write_text(json.dumps(names, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(len(names["entities"]))
