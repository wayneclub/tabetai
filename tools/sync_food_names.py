"""Compile the runtime name index from the food graph, its extra labels and the draft topics."""
from argparse import ArgumentParser
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.storage.food_catalog import names_index  # noqa: E402
from tabetai.storage.food_import import import_topology  # noqa: E402
from tabetai.storage.food_index import normalize  # noqa: E402

FOOD_NODES = {"dish", "ingredient"}  # places, seasons and moods in the graph are no food


def compile_names(checkout, *, include_parallel=True):
    editorial, muse = checkout / "editorial", checkout / "integrations/muse"
    with TemporaryDirectory() as folder:
        out = Path(folder) / "corpus"
        # The importer owns IDs and joins extra names. The time only stamps records dropped here.
        import_topology(muse / "FOOD-TOPOLOGY.json", [], out, as_of="2026-01-01T00:00:00Z",
                        labels_path=editorial / "labels/food-labels-draft.json", draft_paths=[editorial / "drafts"])
        rows = [json.loads(line) for line in (out / "entities.jsonl").read_text(encoding="utf-8").splitlines() if line]
    entities = names_from_records(rows)
    parallel = editorial / "parallel-learning"
    if include_parallel and any(parallel.glob("*.json")):
        from parallel_learning import project_names

        # With staged shards present, a missing or stale selection is
        # an error, not a silent regression to the earlier vocabulary.
        entities = project_names(checkout, entities)
    return {"schema_version": 2, "status": "names_only", "entities": entities}


def names_from_records(rows):
    """The pre-parallel projection, derived from the established authoring topics."""
    entities = {}
    for row in rows:
        if row["legacy"] and row["legacy"]["original_type"] not in FOOD_NODES:
            continue
        labels = {lang: name for lang, name in row["labels"].items() if name}
        entities[row["id"]] = {"labels": labels, "aliases": {
            lang: [name for name in names if name != labels.get(lang)] for lang, names in row["aliases"].items()}}
    if not entities:
        raise ValueError("Missing food names")
    return entities


def compile_category_names(checkout, names):
    """Every name that means one category. Compiled here because indexing all names took 160 ms per run."""
    index = names_index(names["entities"])
    aliases, categories = {}, {}
    source = checkout / "src/tabetai/knowledge/categories.json"
    for key, (labels, _) in json.loads(source.read_text(encoding="utf-8")).items():
        for label in labels:
            if aliases.setdefault(normalize(label), key) != key:
                raise ValueError("Ambiguous category label")
            for hit in index.resolve(label):
                if hit["kind"] in {"dish_family", "dish_variant", "venue_format"}:
                    categories.setdefault(hit["id"], set()).add(key)
    # Bridge extra names only when the same food maps to one category.
    for name in index.names:
        hits = index.resolve(name)
        if len(hits) == 1 and len(found := categories.get(hits[0]["id"], set())) == 1:
            aliases.setdefault(name, next(iter(found)))
    return aliases


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, nargs="?", default=ROOT)
    args = parser.parse_args()
    names = compile_names(args.checkout)
    write(ROOT / "src/tabetai/knowledge/food_names.json", names)
    write(ROOT / "src/tabetai/knowledge/category_names.json", compile_category_names(args.checkout, names))
    print(len(names["entities"]))
