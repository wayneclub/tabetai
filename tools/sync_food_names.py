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


def compile_names(checkout, *, include_parallel=True, core_entities=None, inputs=None):
    """Compile a lexical projection from the selected authority, never installed assets."""
    if inputs is None:
        from food_authoring_registry import load_authoring
        inputs = load_authoring(Path(checkout))
    if core_entities is None:
        core_entities = inputs.core["entities"]
    with TemporaryDirectory() as folder:
        out = Path(folder) / "corpus"
        # The importer owns IDs and joins extra names. The time only stamps records dropped here.
        import_topology(inputs.topology_path, [], out, as_of="2026-01-01T00:00:00Z",
                        labels_path=inputs.labels_path, draft_paths=inputs.draft_paths)
        rows = [json.loads(line) for line in (out / "entities.jsonl").read_text(encoding="utf-8").splitlines() if line]
    entities = names_from_records(rows)
    if include_parallel and inputs.shard_paths:
        from parallel_learning import project_names

        # A staged selection must be present and valid; never silently omit it.
        entities = project_names(checkout, entities, core_entities=core_entities, inputs=inputs)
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


def compile_category_names(checkout, names, *, inputs=None):
    """Every name that means one category. Compiled here because indexing all names took 160 ms per run."""
    index = names_index(names["entities"])
    aliases, categories = {}, {}
    if inputs is None:
        from food_authoring_registry import load_authoring
        inputs = load_authoring(Path(checkout))
    for key, (labels, _) in inputs.categories.items():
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


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, nargs="?", default=ROOT)
    parser.parse_args()
    parser.error("Partial runtime writes are disabled. Use python3 tools/food_knowledge.py sync --write to compile the complete authority.")
