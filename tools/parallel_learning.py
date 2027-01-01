#!/usr/bin/env python3
"""Validate isolated regional learning shards without approving core identities."""
from argparse import ArgumentParser
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.storage.food_import import import_topology
from tabetai.storage.food_index import fold, normalize
from tabetai.storage.food_knowledge import canonical, decode, load_corpus, validate_record

SHARDS = {
    "us-east-south": "US", "us-west-midwest": "US",
    "kr-north-central": "KR", "kr-south-jeju": "KR",
    "tw-north-central": "TW", "tw-south-east-islands": "TW",
}
OPTIONAL = {"kr-menu-800-labels": "KR"}
DEPTH = {f"{market.lower()}-depth-20270101": market for market in ("JP", "US", "KR", "TW")}
ROOT_FIELDS = {"schema_version", "status", "shard_id", "ledger", "mapping_candidates"}
LEDGER_FIELDS = {"schema_version", "status", "market", "sources", "entities", "lexical", "claims"}
LEXICAL_FIELDS = {"entity_id", "locale", "name", "action", "source_id", "locator"}
MAPPING_FIELDS = {"entity_id", "proposed_v2_id", "proposed_parent", "proposed_relation", "status",
                  "region_ids", "source_ids", "evidence", "ambiguity"}
ACTIONS = {"new", "existing", "label", "alias"}
RELATIONS = {"same", "broader", "narrower", "related", "none"}
PUBLIC_KINDS = {"dish_family", "dish_variant", "ingredient", "ingredient_variant",
                "beverage", "sauce", "seasoning", "stock", "technique", "preparation", "cut"}
LANG = re.compile(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})*")
CORE_ID = re.compile(r"[a-z][a-z0-9_]{0,63}")
MAX_SHARD_BYTES = 2 * 1024 * 1024
# These source-backed concepts remain draft only. A broad local name or
# unresolved cultural/identity scope must not become a global lexical alias.
MANUAL_HOLDS = {
    "dish_variant:keweenaw_pasty": "generic_pasty_name_wider_than_regional_variant",
    "dish_variant:lanyu_boiled_flying_fish": "community_context_review",
    "dish_variant:laulau": "source_identity_and_rights_review",
    "ingredient:dasulgi": "vernacular_identity_review",
    "dish_variant:tainan_beef_soup": "generic_label_wider_than_regional_variant",
    "dish_variant:tainan_shrimp_rice": "generic_label_wider_than_regional_variant",
    "dish_variant:yilan_garlic_rou_geng": "generic_label_wider_than_regional_variant",
}
# A particular translated spelling may be generic even when the native
# identity is precise. Preserve those source cells in the draft ledger,
# without publishing them as equivalent names.
LOCALE_HOLDS = {
    (("sauce:" if key == "ssamjang" else "dish_variant:") + key, locale)
    for key, locales in {
        "sundaegukbap": ("en", "zh-CN", "zh-TW"),
        "jeonbok_naejangjuk": ("en", "ja", "zh-CN", "zh-TW"),
        "dodari_ssukguk": ("en",),
        "dogani_tang": ("en", "ja", "zh-CN", "zh-TW"),
        "jeonbok_ttukbaegi": ("en", "ja", "zh-CN", "zh-TW"),
        "agwijjim": ("en", "zh-CN", "zh-TW"),
        "ssamjang": ("zh-CN", "zh-TW"),
        "memil_jeonbyeong": ("ja",),
        "gamja_ongsimi": ("ja", "zh-CN"),
        "bingtteok": ("ja",),
    }.items() for locale in locales
}
PROJECTION_FIELDS = {"schema_version", "status", "base_names_sha256", "shard_sha256", "accepted_rows", "holds"}


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def digest(value):
    return sha256(canonical(value).encode()).hexdigest()


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and value.isprintable()


def _fields(value, fields):
    return isinstance(value, dict) and set(value) == fields


def _authority(checkout, inputs):
    if inputs is None:
        from food_authoring_registry import load_authoring

        return load_authoring(Path(checkout))
    return inputs


def load_shards(checkout=ROOT, *, allow_partial=False, inputs=None):
    inputs = _authority(checkout, inputs)
    paths = {p.stem: p for p in inputs.shard_paths}
    require(len(paths) == len(inputs.shard_paths), "Repeated shard filenames")
    supported = SHARDS | OPTIONAL | DEPTH
    require(set(paths) <= supported.keys(), "Unexpected shard filenames")
    require(paths and (allow_partial or SHARDS.keys() <= paths.keys()), "Missing parallel shard")
    shards, hashes = [], {}
    for key in supported:
        if key not in paths:
            continue
        p = paths[key]
        require(p.is_file() and not p.is_symlink() and p.stat().st_size <= MAX_SHARD_BYTES,
                "Invalid shard file: " + key)
        raw = p.read_bytes()
        value = decode(raw.decode("utf-8"))
        require(_fields(value, ROOT_FIELDS) and value["schema_version"] == 1
                and value["status"] == "draft" and value["shard_id"] == key, "Invalid shard wrapper: " + key)
        l = value["ledger"]
        fields = LEDGER_FIELDS | ({"reference_examples"} if key in DEPTH and "reference_examples" in l else set())
        require(_fields(l, fields) and l["schema_version"] == 1 and l["status"] == "draft"
                and l["market"] == supported[key], "Invalid shard ledger: " + key)
        require(all(isinstance(l[t], list) for t in ("sources", "entities", "lexical", "claims"))
                and isinstance(value["mapping_candidates"], list), "Invalid shard row lists: " + key)
        if key in DEPTH:
            from food_reference_examples import validate_examples
            validate_examples(key, l)
        if key in OPTIONAL:
            require(not l["entities"] and not l["claims"] and not value["mapping_candidates"],
                    "Optional dataset shard is exact existing labels only")
        shards.append(value)
        hashes[key] = sha256(raw).hexdigest()
    return shards, hashes


def baseline(checkout, as_of, *, inputs=None):
    """Read the existing imported quarantine corpus, excluding parallel shards."""
    from build_regional_candidate_corpus import load_regional_ledgers, merge

    inputs = _authority(checkout, inputs)
    with TemporaryDirectory(prefix="tabetai-parallel-base-") as tmp:
        path = Path(tmp) / "base"
        import_topology(inputs.topology_path, inputs.fragment_paths, path, as_of=as_of,
                        labels_path=inputs.labels_path, draft_paths=inputs.draft_paths)
        _, records = load_corpus(path)
        return merge(records, load_regional_ledgers(inputs))


def _names(row):
    for lang, label in row["labels"].items():
        if label:
            yield lang, label
    for lang, aliases in row["aliases"].items():
        for alias in aliases:
            yield lang, alias


def _stored_name(row, locale, name):
    """Exact normalized spelling in one locale; preserve an established display form."""
    return next((term for term in (row["labels"].get(locale), *row["aliases"].get(locale, ()))
                 if term and normalize(term) == normalize(name)), None)


def _exact(row, locale, name):
    return _stored_name(row, locale, name) is not None


def _claim_key(row):
    # Match the quarantine corpus's scope-sensitive duplicate semantics.
    old = row["legacy"]["original_relation"] if row["predicate"] == "legacy_relation" and row["legacy"] else None
    return canonical([row["subject"], row["predicate"], row["value"], row["scope"], old])


def validate(shards, records, core, public_names):
    """Reject malformed records and cross references; report lexical holds separately."""
    base_entities = {r["id"]: r for r in records["entity"]}
    entities = dict(base_entities)
    source_records = {r["id"]: r for r in records["source"]}
    row_ids = {r["id"] for rows in records.values() for r in rows}
    source_duplicates, claim_duplicates = [], []
    source_urls = {(r["url"], r["language"]): r for r in source_records.values() if r["url"]}
    claim_keys = {_claim_key(r): r["id"] for r in records.get("claim", [])}
    lexical, mappings, owners = [], [], {}
    mapping_ids = {}
    for shard in shards:
        key, l = shard["shard_id"], shard["ledger"]
        local = set()
        for kind, field in (("source", "sources"), ("entity", "entities"), ("claim", "claims")):
            for row in l[field]:
                issues = validate_record(kind, row)
                require(not issues, f"{key}: {kind} schema: {issues[:2]}")
                r_id = row["id"]
                require(r_id not in row_ids, f"Duplicate entity/source/claim ID: {r_id}")
                row_ids.add(r_id)
                if kind == "source":
                    require(r_id.startswith("source:parallel:" + key + ":"), "Incorrect shard source namespace: " + r_id)
                    rights = row["rights"]["status"]
                    require(rights == "reference_only" or (key in (OPTIONAL | DEPTH) and rights == "redistribution_approved"
                            and row["content_hash"] and row["rights"]["attribution"]), "Unverified source redistribution: " + r_id)
                    require(row["url"] and row["retrieved_at"], "Missing acquired reference metadata: " + r_id)
                    previous = source_urls.setdefault((row["url"], row["language"]), row)
                    if previous["id"] != r_id:
                        source_duplicates.append({"source_id": r_id, "same_url_as": previous["id"],
                                                  "same_group": previous["evidence_group"] == row["evidence_group"]})
                    source_records[r_id] = row
                    local.add(r_id)
                elif kind == "entity":
                    require(row["review_status"] == "draft", "Candidate entity reviewed: " + r_id)
                    entities[r_id] = row
                    owners[r_id] = key
                    require(set(row["source_ids"]) <= local and row["source_ids"], "Entity source missing: " + r_id)
                else:
                    require(r_id.startswith("claim:parallel:" + key + ":"), "Incorrect claim namespace: " + r_id)
                    require(row["review_status"] == "draft" and not any(row[x] for x in
                            ("reviewer", "reviewed_at", "verified_at")), "Candidate claim reviewed: " + r_id)
                    require(set(row["source_ids"]) <= local and row["source_ids"], "Claim source missing: " + r_id)
                    require(row["predicate"] not in {"has_dietary_status", "has_service_parameters", "has_price_structure"},
                            "Candidate must not assert dietary or venue facts: " + r_id)
                    require(row["exceptions"], "Candidate lacks explicit scope limit: " + r_id)
        for row in l["lexical"]:
            require(_fields(row, LEXICAL_FIELDS) and row["action"] in ACTIONS
                    and _text(row["name"]) and LANG.fullmatch(row["locale"]) and _text(row["locator"])
                    and row["source_id"] in local, "Invalid lexical row: " + key)
            lexical.append((key, row))
        for row in shard["mapping_candidates"]:
            require(_fields(row, MAPPING_FIELDS) and row["status"] == "proposed"
                    and row["proposed_relation"] in RELATIONS and _text(row["ambiguity"])
                    and CORE_ID.fullmatch(row["proposed_v2_id"]) and row["proposed_parent"] in (None, *core)
                    and row["proposed_v2_id"] != row["proposed_parent"], "Invalid proposed mapping: " + key)
            ids = row["source_ids"]
            require(isinstance(ids, list) and ids and len(set(ids)) == len(ids) and set(ids) <= local,
                    "Mapping source missing: " + key)
            require(isinstance(row["evidence"], list) and row["evidence"] and all(
                    _fields(e, {"source_id", "locator"}) and _text(e["locator"]) for e in row["evidence"])
                    and set(ids) == {e["source_id"] for e in row["evidence"]}, "Mapping locator missing: " + key)
            other = mapping_ids.setdefault(row["proposed_v2_id"], row["entity_id"])
            require(other == row["entity_id"], "Conflicting proposed core ID: " + row["proposed_v2_id"])
            mappings.append((key, row))
    # Resolve all references after all shards load: shared exact IDs may be
    # introduced by a sibling. Source provenance remains local to its shard.
    for shard in shards:
        for row in shard["ledger"]["claims"]:
            require(row["subject"] in entities, "Unknown candidate subject: " + row["id"])
            if row["value"]["kind"] == "entity_ref":
                require(row["value"]["entity_id"] in entities, "Unknown candidate value: " + row["id"])
            require(all(r in entities and entities[r]["kind"] == "place" for r in row["scope"]["region_ids"]),
                    "Invalid candidate claim region: " + row["id"])
            signature = _claim_key(row)
            previous = claim_keys.setdefault(signature, row["id"])
            if previous != row["id"]:
                claim_duplicates.append({"claim_id": row["id"], "same_signature_as": previous})
    relations = defaultdict(set)
    for key, row in mappings:
        require(row["entity_id"] in entities, "Unknown proposed identity: " + key)
        require(isinstance(row["region_ids"], list) and row["region_ids"]
                and all(r in entities and entities[r]["kind"] == "place" for r in row["region_ids"]),
                "Unknown proposed region: " + row["entity_id"])
        relations[row["entity_id"]].add(row["proposed_relation"])
    # Both normalize and the CJK fold used by the installed names index are
    # considered. Context, vague names and non-same relations stay draft.
    forms = defaultdict(set)
    for id, item in public_names.items():
        for _, name in _names(item):
            forms[normalize(name)].add(id)
            forms[fold(name)].add(id)
    for key, row in lexical:
        id = row["entity_id"]
        require(id in entities, "Unknown lexical candidate identity: " + id)
        if id in owners:
            require(owners[id] == key and _exact(entities[id], row["locale"], row["name"]),
                    "New lexical row is not present on its draft entity: " + id)
        else:
            require(row["action"] != "new" and (row["action"] != "existing" or
                    _exact(entities[id], row["locale"], row["name"])), "Incorrect existing/new lexical action: " + id)
        forms[normalize(row["name"])].add(id)
        forms[fold(row["name"])].add(id)
    accepted, holds = [], []
    for key, row in lexical:
        id, lang, name = row["entity_id"], row["locale"], row["name"]
        e = entities[id]
        old = public_names.get(id)
        if row["action"] == "existing" or (old and _exact(old, lang, name)):
            continue
        conflicts = (forms[normalize(name)] | forms[fold(name)]) - {id}
        reason = None
        if id in MANUAL_HOLDS:
            reason = MANUAL_HOLDS[id]
        elif (id, lang) in LOCALE_HOLDS:
            reason = "generic_translated_label_wider_than_native_identity"
        elif e["kind"] not in PUBLIC_KINDS:
            reason = "context_or_place"
        elif relations[id] - {"same", "none"} or (id in base_entities and "none" in relations[id]):
            reason = "identity_relation_requires_review"
        elif conflicts:
            reason = "ambiguous_normalized_name"
        elif old and row["action"] == "label" and old["labels"].get(lang):
            reason = "existing_label_preserved"
        elif old and row["action"] == "alias" and not old["labels"].get(lang):
            reason = "no_canonical_label_for_alias"
        elif id in owners and row["action"] == "alias" and not e["labels"].get(lang):
            reason = "no_canonical_label_for_alias"
        if reason:
            holds.append({"shard_id": key, "entity_id": id, "locale": lang, "name": name,
                          "reason": reason, **({"conflicting_ids": sorted(conflicts)} if conflicts else {})})
        else:
            accepted.append({"shard_id": key, "row_sha256": digest(row)})
    return {"shards": len(shards), "sources": sum(len(s["ledger"]["sources"]) for s in shards),
            "entities": len(owners), "lexical": len(lexical),
            "claims": sum(len(s["ledger"]["claims"]) for s in shards),
            "proposed_mappings": len(mappings),
            "reference_examples": sum(len(s["ledger"].get("reference_examples", [])) for s in shards),
            "source_duplicates": source_duplicates,
            "claim_duplicates": claim_duplicates, "safe_projection_candidates": accepted, "holds": holds}


def projection_manifest(checkout, base_names, shards, hashes, report):
    """Explicit selection is pinned to source rows, not an approved core map."""
    return {"schema_version": 1, "status": "names_only",
            "base_names_sha256": digest(base_names), "shard_sha256": hashes,
            "accepted_rows": sorted(report["safe_projection_candidates"], key=lambda r: (r["shard_id"], r["row_sha256"])),
            "holds": report["holds"]}


def _selection(checkout, base_names, shards, hashes, *, inputs=None):
    path = _authority(checkout, inputs).projection_path
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_SHARD_BYTES,
            "Missing/invalid names-only projection manifest")
    data = decode(path.read_text(encoding="utf-8"))
    fields = PROJECTION_FIELDS | ({"reference_rows"} if "reference_rows" in data else set())
    require(_fields(data, fields) and data["schema_version"] == 1 and data["status"] == "names_only"
            and data["base_names_sha256"] == digest(base_names) and data["shard_sha256"] == hashes,
            "Projection baseline or shard digest changed; review required")
    lookup = {(s["shard_id"], digest(row)): row for s in shards for row in s["ledger"]["lexical"]}
    selected = set()
    require(isinstance(data["accepted_rows"], list) and isinstance(data["holds"], list), "Invalid projection selection")
    for row in data["accepted_rows"]:
        require(_fields(row, {"shard_id", "row_sha256"}), "Invalid selected lexical reference")
        key = (row["shard_id"], row["row_sha256"])
        require(key not in selected and key in lookup, "Unknown or repeated lexical projection hash")
        selected.add(key)
    from food_reference_examples import selected_examples
    selected_examples(data, shards)
    return selected


def project_names(checkout, base_names, *, shards=None, hashes=None, report=None, core_entities=None, inputs=None):
    """Project only selected exact labels and aliases; never copy claims or sources."""
    checkout = Path(checkout)
    inputs = _authority(checkout, inputs)
    if shards is None:
        shards, hashes = load_shards(checkout, inputs=inputs)
    selected = _selection(checkout, base_names, shards, hashes, inputs=inputs)
    if report is None:
        # A hand-edited selection cannot bypass source/identity validation
        # merely because the immutable shard hashes still match.
        records = baseline(checkout, "2026-01-01T00:00:00Z", inputs=inputs)
        core = inputs.core["entities"] if core_entities is None else core_entities
        report = validate(shards, records, core, base_names)
    safe = {(row["shard_id"], row["row_sha256"]) for row in report["safe_projection_candidates"]}
    require(selected <= safe, "Projection includes an ambiguous or held row")
    require(all(row["same_group"] for row in report["source_duplicates"]), "Repeated URL has inconsistent evidence lineage")
    published = deepcopy(base_names)
    new_entities = {e["id"]: e for s in shards for e in s["ledger"]["entities"]}
    pending = [(s["shard_id"], row) for s in shards for row in s["ledger"]["lexical"]
               if (s["shard_id"], digest(row)) in selected]
    # Canonical names before aliases, irrespective of source order.
    pending.sort(key=lambda item: item[1]["action"] == "alias")
    for key, row in pending:
        id, lang, name = row["entity_id"], row["locale"], row["name"]
        require(id not in MANUAL_HOLDS and row["action"] != "existing", "Held or existing row cannot be projected")
        entity = new_entities.get(id)
        if id not in published:
            require(entity and entity["kind"] in PUBLIC_KINDS, "Unknown/held new lexical identity")
            published[id] = {"labels": {}, "aliases": {l: [] for l in set(entity["labels"]) | set(entity["aliases"])}}
        item = published[id]
        if row["action"] == "alias":
            require(item["labels"].get(lang), "Alias cannot introduce a locale without its canonical label")
            if not _exact(item, lang, name):
                item["aliases"].setdefault(lang, []).append(name)
        else:
            require(not item["labels"].get(lang), "Projection cannot replace an existing canonical label")
            if entity is not None:
                require(entity["labels"].get(lang) == name, "Selected new label does not match draft definition")
            item["labels"][lang] = name
            item["aliases"].setdefault(lang, [])
    # All accepted labels/aliases remain globally unambiguous in both indexes,
    # and no source-free names are silently constructed.
    forms = defaultdict(set)
    for id, item in published.items():
        for _, name in _names(item):
            forms[normalize(name)].add(id)
            forms[fold(name)].add(id)
    for _, row in pending:
        id, name = row["entity_id"], row["name"]
        require(forms[normalize(name)] == {id} and forms[fold(name)] == {id},
                "Projected name collision: " + name)
    return published


def merge_drafts(checkout, records, core, base_names, *, inputs=None):
    """Merge source-bound draft evidence; public lexical selection is separate."""
    inputs = _authority(checkout, inputs)
    shards, hashes = load_shards(checkout, inputs=inputs)
    report = validate(shards, records, core, base_names)
    selected = _selection(checkout, base_names, shards, hashes, inputs=inputs)
    safe = {(row["shard_id"], row["row_sha256"]) for row in report["safe_projection_candidates"]}
    require(selected <= safe, "Projection includes an ambiguous or held row")
    require(project_names(checkout, base_names, shards=shards, hashes=hashes, report=report,
                          core_entities=core, inputs=inputs), "Empty names-only projection")
    aliases = {}
    source_rows = {r["id"]: r for r in records["source"]}

    def source_key(r):
        # Only exact repeated source identity/rights scope and same underlying
        # lineage can share a canonical reference. Original shards remain
        # intact with their independently consulted locators and metadata.
        return (r["url"], r["language"], r["content_hash"], r["rights"]["status"], r["evidence_group"])

    canonical_sources = {source_key(r): r["id"] for r in source_rows.values() if r["url"]}
    # Validate separate reference IDs first, then deduplicate known repeated
    # sources without inventing a second independent evidence group.
    require(all(row["same_group"] for row in report["source_duplicates"]), "Repeated URL has inconsistent evidence lineage")
    for shard in shards:
        for row in shard["ledger"]["sources"]:
            key = source_key(row)
            if key in canonical_sources:
                aliases[row["id"]] = canonical_sources[key]
            else:
                canonical_sources[key] = row["id"]
                aliases[row["id"]] = row["id"]
                records["source"].append(deepcopy(row))
    def remap(ids):
        return list(dict.fromkeys(aliases.get(i, i) for i in ids))

    entities = {r["id"]: r for r in records["entity"]}
    for shard in shards:
        for raw in shard["ledger"]["entities"]:
            row = deepcopy(raw)
            row["source_ids"] = remap(row["source_ids"])
            records["entity"].append(row)
            entities[row["id"]] = row
    # Preserve draft source rows and claims even when their lexical proposal
    # is not projected. Only selected additional labels on established
    # entities enter the merged lexical authoring view.
    for shard in shards:
        key = shard["shard_id"]
        for row in shard["ledger"]["lexical"]:
            entity = entities[row["entity_id"]]
            existing = _stored_name(entity, row["locale"], row["name"])
            if existing is None:
                if (key, digest(row)) not in selected:
                    continue
                if row["action"] == "label":
                    require(not entity["labels"].get(row["locale"]), "Cannot replace draft label")
                    entity["labels"][row["locale"]] = row["name"]
                    entity["aliases"].setdefault(row["locale"], [])
                elif row["action"] == "alias":
                    entity["aliases"].setdefault(row["locale"], []).append(row["name"])
                else:
                    raise ValueError("Missing selected name on draft entity")
            entity["source_ids"] = remap([*entity["source_ids"], row["source_id"]])
    claim_matches = {_claim_key(r): r for r in records["claim"]}
    for shard in shards:
        for raw in shard["ledger"]["claims"]:
            row = deepcopy(raw)
            row["source_ids"] = remap(row["source_ids"])
            row["evidence"] = [{"source_id": aliases.get(e["source_id"], e["source_id"]), "locator": e["locator"]}
                               for e in row["evidence"]]
            row["evidence_group"] = aliases.get(row["evidence_group"], row["evidence_group"])
            signature = _claim_key(row)
            if signature not in claim_matches:
                records["claim"].append(row)
                claim_matches[signature] = row
                continue
            # Retain the original claim identity. Only identical draft
            # semantics can combine corroborating sources and limitations.
            old = claim_matches[signature]
            require(old["review_status"] == "draft" and all(old[f] == row[f] for f in
                    ("assertion", "basis", "confidence")), "Conflicting duplicate claim needs review")
            old["source_ids"] = remap([*old["source_ids"], *row["source_ids"]])
            known = {(e["source_id"], e["locator"]) for e in old["evidence"]}
            old["evidence"].extend(e for e in row["evidence"] if (e["source_id"], e["locator"]) not in known)
            old["exceptions"] = list(dict.fromkeys([*old["exceptions"], *row["exceptions"]]))
    return report


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--checkout", type=Path, default=ROOT)
    options = parser.parse_args()
    checkout = options.checkout
    try:
        inputs = _authority(checkout, None)
        shards, hashes = load_shards(checkout, inputs=inputs)
        records = baseline(checkout, options.as_of, inputs=inputs)
        core = inputs.core["entities"]
        from sync_food_names import compile_names

        public = compile_names(checkout, include_parallel=False, core_entities=core, inputs=inputs)["entities"]
        report = validate(shards, records, core, public)
        print(json.dumps({"valid": True, "shard_sha256": hashes, **report}, ensure_ascii=False))
        return 0
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
        print(json.dumps({"valid": False, "error": str(error)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
