"""Compile the runtime name index from the food graph, its extra labels and the draft topics."""
from argparse import ArgumentParser
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.storage.food_import import import_topology  # noqa: E402

FOOD_NODES = {"dish", "ingredient"}  # places, seasons and moods in the graph are no food


def compile_names(checkout):
    knowledge, muse = checkout / "src/tabetai/knowledge", checkout / "integrations/muse"
    with TemporaryDirectory() as folder:
        out = Path(folder) / "corpus"
        # The importer owns IDs and joins extra names. The time only stamps records dropped here.
        import_topology(muse / "FOOD-TOPOLOGY.json", [], out, as_of="2026-01-01T00:00:00Z",
                        labels_path=knowledge / "labels/food-labels-draft.json", draft_paths=[knowledge / "drafts"])
        rows = [json.loads(line) for line in (out / "entities.jsonl").read_text(encoding="utf-8").splitlines() if line]
    entities = {}
    for row in rows:
        if row["legacy"] and row["legacy"]["original_type"] not in FOOD_NODES:
            continue
        labels = {lang: name for lang, name in row["labels"].items() if name}
        entities[row["id"]] = {"labels": labels, "aliases": {
            lang: [name for name in names if name != labels.get(lang)] for lang, names in row["aliases"].items()}}
    if not entities:
        raise ValueError("Missing food names")
    return {"schema_version": 1, "status": "names_only", "entities": entities}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, nargs="?", default=ROOT)
    args = parser.parse_args()
    names = compile_names(args.checkout)
    out = ROOT / "src/tabetai/knowledge/food_names.json"
    out.write_text(json.dumps(names, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(len(names["entities"]))
