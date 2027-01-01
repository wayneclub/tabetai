"""Compile canonical identities and lookup rows from approved authoring inputs.

This is a pure projection; it does not merge source labels, grant culinary
review, edit the authoring corpus or read a generated runtime asset. Short
search IDs remain canonical. A typed lexical reference maps to one of them
only through the exact approved ``same`` crosswalk. All other relations are
kept as directed metadata (old identity relative to core).
"""
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.knowledge.db_schema import APPROVED_CROSSWALK_SHA256
from tabetai.storage.food_index import normalize, fold

SEARCH = "search_only"
LEXICAL = "names_only"
NORMALIZED = 1
FOLDED = 2
CORE_ID = re.compile(r"[a-z][a-z0-9_]{0,63}")
LEXICAL_ID = re.compile(r"[a-z][a-z0-9_]*:[a-z][a-z0-9_-]*")
LOCALE = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*")
SHA256 = re.compile(r"[0-9a-f]{64}")
RELATIONS = {"same", "broader", "narrower", "related", "none"}


def _require(condition, detail):
    if not condition:
        raise ValueError("Invalid food identity registry: " + detail)


def _shape(value, fields):
    return isinstance(value, dict) and set(value) == fields


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and value.isprintable()


def _locale(value):
    return isinstance(value, str) and LOCALE.fullmatch(value)


def _labels(value):
    return isinstance(value, dict) and bool(value) and all(_locale(locale) and _text(text)
                                                           for locale, text in value.items())


def _texts(value):
    return isinstance(value, list) and all(_text(text) for text in value)


def _core(value):
    _require(_shape(value, {"schema_version", "revision", "status", "entities", "markets"})
             and type(value["schema_version"]) is int and value["schema_version"] == 2
             and type(value["revision"]) is int and value["revision"] > 0 and value["status"] == SEARCH
             and isinstance(value["entities"], dict) and bool(value["entities"]), "core status or schema")
    entities = value["entities"]
    for ident, row in entities.items():
        _require(isinstance(ident, str) and CORE_ID.fullmatch(ident)
                 and _shape(row, {"labels", "aliases", "parents", "tags"}) and _labels(row["labels"])
                 and "en" in row["labels"] and _texts(row["aliases"])
                 and _texts(row["parents"]) and _texts(row["tags"]), "core row: " + str(ident))
        _require(set(row["parents"]) <= entities.keys(), "unknown parent: " + ident)
    return entities


def _lexical(value):
    _require(_shape(value, {"schema_version", "status", "entities"}) and type(value["schema_version"]) is int
             and value["schema_version"] == 2 and value["status"] == LEXICAL
             and isinstance(value["entities"], dict) and bool(value["entities"]), "lexical status or schema")
    entities = value["entities"]
    for ident, row in entities.items():
        _require(isinstance(ident, str) and LEXICAL_ID.fullmatch(ident)
                 and _shape(row, {"labels", "aliases"}) and _labels(row["labels"])
                 and isinstance(row["aliases"], dict)
                 and all(_locale(locale) and _texts(names) for locale, names in row["aliases"].items()),
                 "lexical row: " + str(ident))
    # The prior lexical projection used sort_keys=True on every JSON object.
    # Preserve its established ID and locale order for lookup/display ties,
    # regardless of the internal importer insertion order. Lists retain their
    # original order and no name or evidence value is changed.
    return {ident: {"aliases": dict(sorted(row["aliases"].items())),
                    "labels": dict(sorted(row["labels"].items()))}
            for ident, row in sorted(entities.items())}


def _approved(value, core, lexical):
    _require(_shape(value, {"schema_version", "status", "vocabulary_revision", "foods"})
             and type(value["schema_version"]) is int and value["schema_version"] == 1
             and value["status"] == "approved" and type(value["vocabulary_revision"]) is int
             and value["vocabulary_revision"] > 0 and isinstance(value["foods"], dict), "crosswalk approval")
    raw = (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
    digest = sha256(raw).hexdigest()
    _require(digest == APPROVED_CROSSWALK_SHA256, "crosswalk changed; explicit identity review required")
    rows = value["foods"]
    _require(set(rows) == set(core), "crosswalk coverage")
    same = {}
    for ident, row in rows.items():
        _require(isinstance(row, dict) and {"old", "relation"} <= set(row) <= {"old", "relation", "different", "note"},
                 "crosswalk row: " + ident)
        old, relation = row["old"], row["relation"]
        _require(isinstance(relation, str) and relation in RELATIONS and (old is None) == (relation == "none")
                 and (old is None or isinstance(old, str) and old in lexical), "crosswalk reference: " + ident)
        different = row.get("different", {})
        _require(isinstance(different, (dict, list)) and all(isinstance(ref, str) and ref in lexical for ref in different)
                 and old not in different, "different identity reference: " + ident)
        if relation == "same":
            _require(old not in same, "repeated same identity: " + str(old))
            same[old] = ident
    return same, digest


def generate_identity_registry(core: dict, names: dict, crosswalk: dict, *, source_digest: str) -> dict:
    """Return deterministic rows for the SQLite compiler; no IO or data mutation.

    ``entity_rows`` contain unique canonical IDs. ``ref_rows`` preserve each
    original ordered core or typed lexical row, its tier, and canonical key.
    ``lookup_rows`` contain one (form, reference) edge with independent bits
    for full normalized and folded matches. IDs themselves use the reference
    table, not the spelling index. ``menu_rows`` gate EXACT tagged core labels
    against same-locale and untagged alias collisions; a caller still checks
    NFC-exact source wording and target locale, not a normalized alias.
    """
    _require(isinstance(source_digest, str) and SHA256.fullmatch(source_digest), "source digest")
    strict = _core(core)
    lexical = _lexical(names)
    same, approval = _approved(crosswalk, strict, lexical)
    _require(not set(strict) & set(lexical), "core/lexical identifier collision")

    entity_rows, ref_rows, relation_rows, menu_rows = [], [], [], []
    entity_pk, ref_pk = {}, {}
    forms, normalized, locale_forms = defaultdict(int), defaultdict(set), defaultdict(set)
    name_rows = 0

    def entity(ident, tier, ordinal):
        pk = len(entity_rows) + 1
        entity_pk[ident] = pk
        entity_rows.append((pk, ident, tier, ordinal))

    for ordinal, ident in enumerate(strict):
        entity(ident, SEARCH, ordinal)
    for ordinal, ident in enumerate(lexical):
        if ident not in same:
            entity(ident, LEXICAL, ordinal)

    def reference(ident, tier, ordinal, row):
        pk = len(ref_rows) + 1
        ref_pk[ident] = pk
        canonical_id = same.get(ident, ident)
        ref_rows.append((pk, ident, entity_pk[canonical_id], tier, deepcopy(row), ordinal))
        return pk, canonical_id

    def add(pk, canonical_id, locale, text):
        nonlocal name_rows
        normal, folded = normalize(text), fold(text)
        _require(bool(normal) and bool(folded), "empty lookup form")
        forms[normal, pk] |= NORMALIZED
        forms[folded, pk] |= FOLDED
        normalized[normal].add(canonical_id)
        locale_forms[locale, normal].add(canonical_id)
        name_rows += 1

    for ordinal, (ident, row) in enumerate(strict.items()):
        pk, canonical_id = reference(ident, SEARCH, ordinal, row)
        for locale, text in row["labels"].items():
            add(pk, canonical_id, locale, text)
        for alias in row["aliases"]:
            add(pk, canonical_id, "und", alias)
    for ordinal, (ident, row) in enumerate(lexical.items()):
        pk, canonical_id = reference(ident, LEXICAL, ordinal, row)
        for locale, text in row["labels"].items():
            add(pk, canonical_id, locale, text)
        for locale, aliases in row["aliases"].items():
            for alias in aliases:
                add(pk, canonical_id, locale, alias)
    for ident, row in strict.items():
        binding = crosswalk["foods"][ident]
        relation_rows.append((entity_pk[ident], ref_pk.get(binding["old"]), deepcopy(binding)))
        for locale, text in row["labels"].items():
            norm = normalize(text)
            hits = locale_forms[locale, norm] | locale_forms["und", norm]
            menu_rows.append((entity_pk[ident], locale, int(locale != "und" and hits == {ident})))

    lookup_rows = [(form, pk, flags) for (form, pk), flags in sorted(forms.items())]
    ambiguities = {form: sorted(ids) for form, ids in sorted(normalized.items()) if len(ids) > 1}
    counts = {"canonical_entities": len(entity_rows), "references": len(ref_rows),
              "core_entities": len(strict), "lexical_refs": len(lexical), "approved_same": len(same),
              "normalized_ambiguities": len(ambiguities), "menu_labels": len(menu_rows),
              "menu_blocked": sum(not eligible for _, _, eligible in menu_rows), "lookup_edges": len(lookup_rows),
              "normalized_edges": sum(bool(flags & NORMALIZED) for _, _, flags in lookup_rows),
              "folded_edges": sum(bool(flags & FOLDED) for _, _, flags in lookup_rows), "name_rows": name_rows}
    _require(counts["canonical_entities"] == len(strict) + len(lexical) - len(same), "canonical count")
    return {"schema_version": 2, "status": SEARCH, "source_digest": source_digest,
            "crosswalk_status": "approved", "crosswalk_revision": crosswalk["vocabulary_revision"],
            "crosswalk_approval_sha256": approval, "entity_rows": entity_rows, "ref_rows": ref_rows,
            "lookup_rows": lookup_rows, "relation_rows": relation_rows, "menu_rows": menu_rows,
            "ambiguities": ambiguities, "counts": counts}
