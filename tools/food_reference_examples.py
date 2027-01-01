"""Compile explicitly admitted source-attributed examples, separate from reviewed facts."""
from collections import defaultdict
from pathlib import Path

from tabetai.knowledge.db_schema import REFERENCE_CONTEXT_PREFIX, MAX_REFERENCE_CONTEXTS, fold, normalize
from tabetai.knowledge.reference_examples import (
    MAX_EXAMPLES_PER_ID, MAX_SELECTED_EXAMPLES, nfc, validate_row,
)
from tabetai.storage.food_knowledge import decode


def validate_examples(key, ledger):
    rows = ledger.get("reference_examples", [])
    if type(rows) is not list or len(rows) > MAX_SELECTED_EXAMPLES:
        raise ValueError("Invalid reference example list")
    from parallel_learning import digest, require

    seen = set()
    local = {r["id"] for r in ledger["sources"]}
    for row in rows:
        validate_row(row)
        sig = digest(row)
        require(row["market"] == ledger["market"] and set(row["source_ids"]) <= local
                and sig not in seen, "Invalid or repeated local reference example: " + key)
        seen.add(sig)


def selected_examples(projection, shards):
    from parallel_learning import DEPTH, digest, require

    candidates = {(s["shard_id"], digest(r)): (s, r)
                  for s in shards if s["shard_id"] in DEPTH
                  for r in s["ledger"].get("reference_examples", [])}
    selection = projection.get("reference_rows", [])
    require(type(selection) is list and len(selection) <= MAX_SELECTED_EXAMPLES,
            "Invalid reference example selection")
    result = []
    seen = set()
    for ref in selection:
        require(type(ref) is dict and set(ref) == {"shard_id", "row_sha256"}
                and all(type(v) is str for v in ref.values()), "Invalid reference selection key")
        key = ref["shard_id"], ref["row_sha256"]
        require(key in candidates and key not in seen, "Unknown or duplicate reference selection")
        seen.add(key)
        result.append(candidates[key])
    return result


def _source_refs(shard, row):
    from parallel_learning import digest, require

    local = {r["id"]: r for r in shard["ledger"]["sources"]}
    sources = []
    for key in row["source_ids"]:
        src = local[key]
        rights = src["rights"]
        require(src["kind"] not in {"legacy", "inference"} and rights["attribution"],
                "Unattested reference source")
        sources.append({"source_id": key, "publisher": src["publisher"], "url": src["url"],
                        "language": src["language"], "retrieved_at": src["retrieved_at"],
                        "rights_status": rights["status"], "terms_url": rights["terms_url"],
                        "checked_at": rights["checked_at"], "source_record_sha256": digest(src),
                        "content_hash": src["content_hash"]})
    return sources


def project_reference_examples(checkout, registry, *, inputs):
    from parallel_learning import DEPTH, digest, load_shards, require

    shards, hashes = load_shards(checkout, inputs=inputs)
    data = decode(Path(inputs.projection_path).read_text(encoding="utf-8"))
    require(data["shard_sha256"] == hashes, "Reference shard digest changed; review required")
    refs = {r[1]: r for r in registry["ref_rows"]}
    by_pk = {r[0]: r for r in registry["ref_rows"]}
    canonical_ids = {r[0]: r[1] for r in registry["entity_rows"]}
    forms = defaultdict(set)
    for form, pk, _ in registry["lookup_rows"]:
        forms[form].add(by_pk[pk][2])
    # The names-only mechanical gate catches lexical collisions. New
    # depth rows must also remain distinct in the complete canonical
    # vocabulary, including existing core search labels and aliases.
    selected = {(r["shard_id"], r["row_sha256"]) for r in data["accepted_rows"]}
    for shard in shards:
        if shard["shard_id"] not in DEPTH:
            continue
        for lexical in shard["ledger"]["lexical"]:
            if (shard["shard_id"], digest(lexical)) not in selected:
                continue
            ref = refs.get(lexical["entity_id"])
            spelling = lexical["name"]
            require(ref is not None and forms[normalize(spelling)] == forms[fold(spelling)] == {ref[2]},
                    "Depth label cross-canonical collision: " + lexical["entity_id"] + " " + lexical["locale"] + " " + spelling)
    contexts = defaultdict(list)
    for shard, row in selected_examples(data, shards):
        ref = refs.get(row["entity_id"])
        require(ref is not None, "Reference example lacks an admitted identity")
        _, ref_id, canonical_pk, tier, payload, _ = ref
        locale = row["source_locale"]
        aliases = payload["aliases"] if tier == "names_only" else {}
        labels = [payload["labels"].get(locale), *aliases.get(locale, [])]
        # Exact language-tagged label, not an untagged or broad legacy alias.
        name = row["source_name"]
        require(any(label and nfc(label) == name for label in labels),
                "Unattested exact reference name: " + ref_id)
        require(forms[normalize(name)] == forms[fold(name)] == {canonical_pk},
                "Ambiguous reference name: " + name)
        example = {**row, "shard_id": shard["shard_id"], "row_sha256": digest(row),
                   "source_refs": _source_refs(shard, row),
                   "dietary_status": "unverified", "requires_menu_check": True,
                   "summary_basis": "independently_authored_source_example"}
        validate_row(example, runtime=True)
        key = REFERENCE_CONTEXT_PREFIX + canonical_ids[canonical_pk]
        contexts[key].append(example)
        require(len(contexts[key]) <= MAX_EXAMPLES_PER_ID, "Too many examples for one identity")
    require(len(contexts) <= MAX_REFERENCE_CONTEXTS, "Too many reference contexts")
    return dict(contexts)
