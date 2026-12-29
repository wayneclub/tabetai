"""Loss-preserving quarantine import of legacy FOOD assets; never executes rules."""

from collections import Counter, defaultdict
import hashlib
from pathlib import Path

from tabetai.storage.food_knowledge import (
    MAX_CORPUS_BYTES,
    MAX_FILE_BYTES,
    MAX_RECORD_BYTES,
    MAX_RECORDS,
    canonical,
    decode,
    upgrade,
    validate_record,
)


LANGUAGES = ("ja", "en", "zh-TW", "zh-CN", "ko")
KINDS = {
    "region": "place",
    "city": "place",
    "theme_park": "place",
    "dish": "dish_family",
    "ingredient": "ingredient",
    "festival": "occasion",
    "service": "service_style",
    "taste": "sensory_descriptor",
    "season": "context_concept",
    "weather": "context_concept",
    "context": "context_concept",
    "meal_time": "context_concept",
}
MIXED_DISHES = {
    "izakaya": "venue_format",
    "family_restaurant": "venue_format",
    "yatai": "venue_format",
    "omakase": "service_style",
    "kobe_beef": "ingredient_variant",
    "cold_beer": "beverage",
    "hot_sake": "beverage",
}
RELATIONS = {
    "in_region": "associated_with_place",
    "specialty_of": "associated_with_place",
    "from_region": "associated_with_place",
    "made_with": "uses_ingredient",
    "lighter_alternative": "contrasts_with",
}
RULE_RELATIONS = {"avoid_when", "not_available_at", "booking_rule", "reserve_next_day"}


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _read(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("Input must be a bounded regular file")
    return path.read_bytes()


def _source(raw, title, as_of):
    digest = _hash(raw)
    key = "source:legacy:" + digest[:24]
    return {
        "schema_version": 2,
        "id": key,
        "kind": "legacy",
        "publisher": None,
        "title": title,
        "url": None,
        "language": "und",
        "retrieved_at": as_of,
        "published_at": None,
        "content_hash": digest,
        "rights": {"status": "unknown", "terms_url": None, "checked_at": None, "attribution": None},
        "evidence_group": key,
    }


def _labels(path):
    """Optional {entity_id: {language: name}} supplement for missing names."""
    if path is None:
        return {}
    content = decode(_read(path).decode("utf-8"))
    if content.get("schema_version") not in (1, 2) or not isinstance(content.get("labels"), dict):
        raise ValueError("Invalid label supplement")
    for key, names in content["labels"].items():
        if (
            not isinstance(names, dict)
            or (content["schema_version"] == 1 and set(names) - set(LANGUAGES))
            or not all(isinstance(name, str) and name.strip() for name in names.values())
        ):
            raise ValueError(f"Invalid label supplement entry: {key}")
    return content["labels"]


def _drafts(paths, entities, as_of):
    """Expand compact draft topics; provenance stays inference, never evidence."""
    known, claims, sources, topics = {e["id"] for e in entities}, {}, {}, []
    files = [f for p in map(Path, paths) for f in (sorted(p.glob("*.json")) if p.is_dir() else [p])]
    for path in files:
        raw = _read(path)
        content, source = decode(raw), _source(raw, path.name, as_of)
        if (
            not isinstance(content, dict)
            or content.get("schema_version") not in (1, 2)
            or content.get("status") != "draft"
        ):
            raise ValueError(f"Invalid draft topic file: {path}")
        source.update(
            id="source:draft:" + source["content_hash"][:24], kind="inference", title=content["title"]
        )
        source["evidence_group"] = source["id"]
        sources[source["id"]] = source
        topics.append((content, source))
        for key, row in content["entities"].items():
            if key in known:
                raise ValueError(f"Draft topic redefines entity: {key}")
            known.add(key)
            entities.append(
                {
                    "schema_version": 2,
                    "id": key,
                    "kind": key.split(":")[0],
                    "labels": row["labels"],
                    "aliases": {lang: row["aliases"].get(lang, []) for lang in dict.fromkeys((*LANGUAGES, *row["aliases"]))},
                    "source_ids": [source["id"]],
                    "review_status": "draft",
                    "classification_candidates": [],
                    "legacy": None,
                }
            )
    rows = {e["id"]: e for e in entities}
    for content, _ in topics:  # extra names for entities defined elsewhere
        for key, names in content.get("extra_names", {}).items():
            if key not in rows or (content["schema_version"] == 1 and set(names) - set(LANGUAGES)):
                raise ValueError(f"Extra names for an unknown entity or language: {key}")
            for lang, extra in names.items():
                aliases = rows[key]["aliases"].setdefault(lang, [])
                aliases += [name for name in extra if name not in aliases]
    for content, source in topics:  # topics may refer to one another
        for index, row in enumerate(content["claims"]):
            if row["subject"] not in known or row.get("object", row["subject"]) not in known:
                raise ValueError(f"Draft claim names an unknown entity: /claims/{index}")
            if "object" in row:
                value = {"kind": "entity_ref", "entity_id": row["object"]}
            elif "months" in row:
                value = {
                    "kind": "season",
                    "season_type": row["season_type"],
                    "months": row["months"],
                    "regional_offset_days": None,
                    "supply": "unknown",
                }
            else:
                value = {
                    "kind": "sensory",
                    "dimensions": row["dimensions"],
                    "aroma_ids": [],
                    "texture_ids": [],
                    "temperature": "unknown",
                }
            key = "claim:draft:" + _hash(canonical([row["subject"], row["predicate"], value]).encode())[:24]
            claims[key] = {
                "schema_version": 2,
                "id": key,
                "subject": row["subject"],
                "predicate": row["predicate"],
                "value": value,
                "source_ids": [source["id"]],
                "evidence": [{"source_id": source["id"], "locator": f"/claims/{index}"}],
                "verified_at": None,
                "scope": {"region_ids": [], "months": [], "year": None, "conditions": []},
                "exceptions": [],
                "freshness": {"layer": "static", "expires_at": None, "next_review_at": None},
                "confidence": "unknown",
                "assertion": row["assertion"],
                "basis": "recipe_inference",
                "evidence_group": source["id"],
                "review_status": "draft",
                "reviewed_at": None,
                "reviewer": None,
                "supersedes": [],
                "legacy": None,
            }
    return list(claims.values()), sources


def write_corpus(out, records, *, release, changelog, status="quarantine"):
    """Write a new editorial directory only; no overwrite or installation."""
    filenames = {
        "entity": "entities.jsonl",
        "source": "sources.jsonl",
        "claim": "claims.jsonl",
        "fragment": "legacy-fragments.jsonl",
        "case": "cases.jsonl",
        "explanation": "explanations.jsonl",
    }
    payloads, files = {}, []
    total_records, total_bytes = 0, 0
    for kind in sorted(records):
        rows = sorted(records[kind], key=lambda row: row["id"])
        total_records += len(rows)
        if total_records > MAX_RECORDS:
            raise ValueError("Generated corpus exceeds record limit")
        lines = []
        for row in rows:
            issues = validate_record(kind, row)
            if issues:
                raise ValueError(f"Invalid generated {kind}: {issues}")
            row = upgrade(kind, row)
            line = (canonical(row) + "\n").encode("utf-8")
            if len(line) > MAX_RECORD_BYTES:
                raise ValueError("Generated record exceeds byte limit")
            lines.append(line)
        raw = b"".join(lines)
        total_bytes += len(raw)
        if len(raw) > MAX_FILE_BYTES or total_bytes > MAX_CORPUS_BYTES:
            raise ValueError("Generated corpus exceeds byte limit")
        name = filenames[kind]
        payloads[name] = raw
        files.append({"path": name, "kind": kind, "sha256": _hash(raw), "records": len(rows)})
    manifest = {
        "schema_version": 2,
        "release": release,
        "status": status,
        "files": files,
        "changelog": changelog,
    }
    issues = validate_record("manifest", manifest)
    if issues:
        raise ValueError(f"Invalid generated manifest: {issues}")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    for name, raw in payloads.items():
        (out / name).write_bytes(raw)
    (out / "manifest.json").write_text(canonical(manifest) + "\n", encoding="utf-8")
    return manifest


def import_topology(graph_path, prose_paths, out, *, as_of, labels_path=None, draft_paths=()):
    """Migrate all graph edges and full companion text without factual promotion."""
    raw = _read(graph_path)
    graph = decode(raw)
    if (
        not isinstance(graph, dict)
        or not isinstance(graph.get("nodes"), list)
        or not isinstance(graph.get("edges"), list)
    ):
        raise ValueError("Legacy topology requires nodes and edges arrays")
    if len(graph["nodes"]) + len(graph["edges"]) > 20000:
        raise ValueError("Legacy graph exceeds record limit")
    source = _source(raw, Path(graph_path).name, as_of)
    sources = {source["id"]: source}
    source_id, digest = source["id"], source["content_hash"]
    supplement = _labels(labels_path)
    entities, mapping, fragments, claims = [], {}, [], []
    reclassifications = []
    for index, node in enumerate(graph["nodes"]):
        original = node.get("id")
        if not isinstance(original, str) or original in mapping:
            raise ValueError("Missing or duplicate legacy node ID")
        original_kind = node.get("type")
        kind = KINDS.get(original_kind)
        if not kind:
            raise ValueError(f"Unknown legacy node type: {original_kind}")
        slug = original.split(":", 1)[-1]
        candidates = []
        if original_kind == "dish":
            if slug in MIXED_DISHES:
                candidates = [MIXED_DISHES[slug]]
                kind = "context_concept"
            else:
                candidates = ["dish_family", "dish_variant"]
        key = kind + ":" + slug
        if key in mapping.values():
            # Preserve identity when namespaces collapse (e.g. city/region).
            key = kind + ":" + original.replace(":", "-")
        mapping[original] = key
        if candidates:
            reclassifications.append({"legacy_id": original, "entity_id": key, "candidates": candidates})
        # Drafted names only fill gaps; they never replace the original label.
        extra = supplement.get(key, {})
        labels = {lang: node.get("label", {}).get(lang) or extra.get(lang) for lang in dict.fromkeys((*LANGUAGES, *extra, *node.get("label", {})))}
        entities.append(
            {
                "schema_version": 2,
                "id": key,
                "kind": kind,
                "labels": labels,
                "aliases": {lang: [label] if label else [] for lang, label in labels.items()},
                "source_ids": [source_id],
                "review_status": "reference_only",
                "classification_candidates": candidates,
                "legacy": {
                    "input_hash": digest,
                    "locators": [f"/nodes/{index}"],
                    "original_type": original_kind,
                    "original_relation": None,
                    "weights": [],
                    "notes": [],
                    "attributes_json": canonical(node),
                },
            }
        )
    groups = defaultdict(list)
    relation_counts = Counter()
    for index, edge in enumerate(graph["edges"]):
        if not isinstance(edge, dict) or edge.get("from") not in mapping or edge.get("to") not in mapping:
            raise ValueError(f"Dangling or malformed edge: /edges/{index}")
        if not isinstance(edge.get("rel"), str) or not edge["rel"]:
            raise ValueError(f"Missing edge relation: /edges/{index}")
        relation_counts[edge["rel"]] += 1
        groups[(edge["from"], edge["rel"], edge["to"])].append((index, edge))
    duplicates, conflicts = [], []
    for triple, rows in sorted(groups.items()):
        origin, relation, target = triple
        unique = sorted({canonical(edge) for _, edge in rows})
        if len(rows) > 1:
            duplicates.append(
                {
                    "from": origin,
                    "relation": relation,
                    "to": target,
                    "occurrences": len(rows),
                    "locators": [f"/edges/{i}" for i, _ in rows],
                }
            )
        if len(unique) > 1:
            conflicts.append(
                {
                    "from": origin,
                    "relation": relation,
                    "to": target,
                    "variants": [decode(value) for value in unique],
                }
            )
        # Distinct relation semantics remain separate even if the mapped
        # predicate coincides; use legacy_relation unless mapping is exact.
        predicate = RELATIONS.get(relation, "legacy_relation")
        if relation in {"in_region", "specialty_of", "from_region"}:
            predicate = "legacy_relation"
        layer = (
            "slow_changing"
            if relation in {"in_season", "occurs_in", "festival_food", "book_early"}
            else "real_time"
            if relation in {"booking_rule", "not_available_at"}
            else "static"
        )
        status = "quarantined" if relation in RULE_RELATIONS or len(unique) > 1 else "reference_only"
        key = "claim:legacy:" + _hash(canonical(triple).encode())[:24]
        # No legacy weight is interpreted as confidence or taste intensity.
        claims.append(
            {
                "schema_version": 2,
                "id": key,
                "subject": mapping[origin],
                "predicate": predicate,
                "value": {"kind": "entity_ref", "entity_id": mapping[target]},
                "source_ids": [source_id],
                "evidence": [{"source_id": source_id, "locator": f"/edges/{i}"} for i, _ in rows],
                "verified_at": None,
                "scope": {"region_ids": [], "months": [], "year": None, "conditions": []},
                "exceptions": [],
                "freshness": {"layer": layer, "expires_at": None, "next_review_at": None},
                "confidence": "unknown",
                "assertion": "possible",
                "basis": "legacy_import",
                "evidence_group": source_id,
                "review_status": status,
                "reviewed_at": None,
                "reviewer": None,
                "supersedes": [],
                "legacy": {
                    "input_hash": digest,
                    "locators": [f"/edges/{i}" for i, _ in rows],
                    "original_type": None,
                    "original_relation": relation,
                    "weights": [e["weight"] for _, e in rows if "weight" in e],
                    "notes": [e["note"] for _, e in rows if e.get("note")],
                    "attributes_json": canonical([e for _, e in rows]),
                },
            }
        )
    legacy_nodes, legacy_claims = len(entities), len(claims)
    drafted, draft_sources = _drafts(draft_paths, entities, as_of)
    claims += drafted
    sources.update(draft_sources)
    metadata = {key: value for key, value in graph.items() if key not in {"nodes", "edges"}}
    fragments.append(
        {
            "schema_version": 2,
            "id": "fragment:legacy:" + digest[:24],
            "source_id": source_id,
            "locator": "/meta-and-inference",
            "text": canonical(metadata),
            "review_status": "quarantined",
        }
    )
    for path in prose_paths:
        content = _read(path)
        item = _source(content, Path(path).name, as_of)
        sources[item["id"]] = item
        fragments.append(
            {
                "schema_version": 2,
                "id": "fragment:legacy:" + item["content_hash"][:24],
                "source_id": item["id"],
                "locator": "/document",
                "text": content.decode("utf-8"),
                "review_status": "quarantined",
            }
        )
    fragments = list({row["id"]: row for row in fragments}.values())
    report = {
        "schema_version": 2,
        "input_hash": digest,
        "nodes": legacy_nodes,
        "edges": len(graph["edges"]),
        "claims": legacy_claims,
        "draft_entities": len(entities) - legacy_nodes,
        "draft_claims": len(drafted),
        "duplicate_edges": sum(len(rows) - 1 for rows in groups.values()),
        "duplicate_groups": duplicates,
        "conflicting_duplicate_groups": conflicts,
        "relations": dict(sorted(relation_counts.items())),
        "reclassifications": reclassifications,
        "id_mapping": dict(sorted(mapping.items())),
        "quarantined_claims": sum(c["review_status"] == "quarantined" for c in claims),
        "source_hashes": sorted(s["content_hash"] for s in sources.values()),
        "warnings": [
            "all_claims_unverified",
            "instructions_quarantined",
            "weights_not_confidence",
            *(["translations_incomplete"] if any(None in e["labels"].values() for e in entities) else []),
            *(["supplied_labels_need_review"] if supplement else []),
        ],
    }
    write_corpus(
        out,
        {"entity": entities, "source": list(sources.values()), "claim": claims, "fragment": fragments},
        release="legacy-"
        + _hash("".join([digest, *sorted(s["content_hash"] for s in draft_sources.values())]).encode())[:12]
        if draft_sources
        else "legacy-" + digest[:12],
        changelog=["Quarantine import; no facts verified or rights approved."],
    )
    (Path(out) / "import-report.json").write_text(canonical(report) + "\n", encoding="utf-8")
    return report
