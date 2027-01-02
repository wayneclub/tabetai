"""Validate and isolate a versioned public synthetic evaluation dataset."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from .contracts import Answer, Case, Gold, Invalid, SCHEMA, SPLITS, digest, exact, identifier

FILES = ("cases.jsonl", "gold.jsonl", "answers.jsonl")
SCOPE = "synthetic_fixture_only"
MAX_FILE = 2 * 1024 * 1024
ARMS = ("fixture-reference", "fixture-control")


def read_bytes(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE:
        raise Invalid(f"invalid dataset file: {path.name}")
    return path.read_bytes()


def parse(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise Invalid("duplicate JSON field")
            result[key] = value
        return result
    def reject_constant(_):
        raise Invalid("non-finite JSON")

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=reject_constant)


def rows(raw):
    return [parse(line) for line in raw.decode("utf-8").splitlines() if line.strip()]


def unique(records, key):
    result = {}
    for record in records:
        value = key(record)
        if value in result:
            raise Invalid(f"duplicate record {value}")
        result[value] = record
    return result


@dataclass(frozen=True)
class Dataset:
    manifest: dict
    hash: str
    cases: tuple
    gold: dict
    answers: dict

    @classmethod
    def load(cls, root):
        root = Path(root)
        manifest = parse(read_bytes(root / "manifest.json"))
        exact(manifest, ("dataset_id", "schema_version", "scope", "license", "files", "split_sha256"), "manifest")
        identifier(manifest["dataset_id"])
        if (type(manifest["schema_version"]) is not int or manifest["schema_version"] != SCHEMA
                or manifest["scope"] != SCOPE
                or manifest["license"] != "repository-original-synthetic"):
            raise Invalid("only this synthetic dataset schema/rights scope is supported")
        exact(manifest["files"], FILES, "files")
        data = {name: read_bytes(root / name) for name in FILES}
        for name, raw in data.items():
            if hashlib.sha256(raw).hexdigest() != manifest["files"][name]:
                raise Invalid(f"hash mismatch: {name}")
        cases = unique((Case.read(row) for row in rows(data["cases.jsonl"])), lambda case: case.id)
        gold = unique((Gold.read(row) for row in rows(data["gold.jsonl"])), lambda row: row.case_id)
        if not cases or set(cases) != set(gold):
            raise Invalid("case/gold IDs must match exactly")
        group_splits = {}
        prompt_splits = {}
        for case in cases.values():
            for index, key in ((group_splits, case.cluster_id),
                               (prompt_splits, " ".join(case.prompt.casefold().split()))):
                if index.setdefault(key, case.split) != case.split:
                    raise Invalid("cluster or duplicate prompt leaks across splits")
        if set(group_splits.values()) != set(SPLITS):
            raise Invalid("both synthetic splits must be present")
        split = [[case.id, case.cluster_id, case.split] for case in cases.values()]
        if digest(sorted(split)) != manifest["split_sha256"]:
            raise Invalid("split hash mismatch")
        answers = {}
        for row in rows(data["answers.jsonl"]):
            exact(row, ("case_id", "arm_id", "answer"), "fixture")
            key = row["case_id"], row["arm_id"]
            if key in answers:
                raise Invalid("duplicate fixture answer")
            answers[key] = Answer.read(row["answer"])
        if set(answers) != {(case, arm) for case in cases for arm in ARMS}:
            raise Invalid("fixture answers do not cover the exact case/arm grid")
        return cls(manifest, digest(manifest), tuple(cases.values()), gold, answers)
