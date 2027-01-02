"""Run a fixed fixture grid with immutable, resumable per-attempt checkpoints."""
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from .adapters import fixture_arms
from .contracts import Answer, Invalid, SCHEMA, digest, exact
from .dataset import MAX_FILE, parse
from .scoring import report

ROOT = Path(__file__).resolve().parents[2]


def identity():
    """Record the checkout plus evaluator source identity, not model latency."""
    sha = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"],
                         capture_output=True, text=True, check=True).stdout.strip()
    paths = sorted([*Path(__file__).parent.glob("*.py"), ROOT / "tools/run_food_eval.py"])
    code = {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    return {"commit": sha, "evaluator_sha256": digest(code)}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def save_once(path, value):
    """Publish a fully written JSON record without overwriting another attempt."""
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="wb", delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode() + b"\n")
            file.flush()
            os.fsync(file.fileno())
            os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def load_record(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE:
        raise Invalid("invalid checkpoint")
    return parse(path.read_bytes())


def run(dataset, split, out, *, resume=False, adapters=None):
    cases = [case for case in dataset.cases if case.split == split]
    if not cases:
        raise Invalid("split has no cases")
    arms = fixture_arms(dataset.answers) if adapters is None else adapters
    if not arms or any(arm.mode != "fixture" for arm, _ in arms) or len({arm.id for arm, _ in arms}) != len(arms):
        raise Invalid("only distinct fixture arms are supported")
    plan = {"schema_version": SCHEMA, "dataset_sha256": dataset.hash, "split": split,
            "code": identity(), "arms": [asdict(arm) for arm, _ in arms],
            "cases": [case.id for case in cases], "mode": "synthetic_replay_only",
            "knowledge": None, "host_model": None, "network": False}
    plan_hash = digest(plan)
    out = Path(out).resolve()
    if out.is_relative_to(ROOT):
        raise Invalid("keep checkpoint output outside the repository")
    if resume:
        if load_record(out / "plan.json") != plan:
            raise Invalid("checkpoint plan identity differs")
    else:
        try:
            out.mkdir(parents=True, exist_ok=False)
        except FileExistsError as error:
            raise Invalid("output exists; use --resume with the same dataset and code") from error
        save_once(out / "plan.json", plan)

    def run_id(case, arm):
        return digest({"plan": plan_hash, "case": case.id, "arm": arm.id, "attempt": 1})

    expected = {run_id(case, arm) for case in cases for arm, _ in arms}
    actual = {p.stem for p in out.glob("*.json") if p.name != "plan.json"}
    if not actual <= expected:
        raise Invalid("unplanned checkpoint record")

    runs = []
    for case in cases:
        for arm, adapter in arms:
            key = run_id(case, arm)
            path = out / (key + ".json")
            if path.exists():
                item = load_record(path)
                exact(item, ("run_id", "plan_sha256", "case_id", "arm_id", "attempt", "start_at",
                             "end_at", "elapsed_ms", "answer", "record_sha256"), "run")
                if item["record_sha256"] != digest({k: v for k, v in item.items() if k != "record_sha256"}):
                    raise Invalid("checkpoint content hash mismatch")
                if (item["run_id"], item["plan_sha256"], item["case_id"], item["arm_id"], item["attempt"]) != (
                        key, plan_hash, case.id, arm.id, 1):
                    raise Invalid("checkpoint identity differs")
                if type(item["elapsed_ms"]) not in (float, int) or not 0 <= item["elapsed_ms"] < float("inf"):
                    raise Invalid("invalid checkpoint latency")
                Answer.read(item["answer"])
            else:
                start = now()
                begun = time.monotonic_ns()
                try:
                    value = arm.read_answer(adapter, case)
                except TimeoutError:
                    value = Answer("timeout", None, ())
                except Exception:
                    # Preserve the planned denominator without leaking exception text.
                    value = Answer("error", None, ())
                item = {"run_id": key, "plan_sha256": plan_hash, "case_id": case.id,
                        "arm_id": arm.id, "attempt": 1, "start_at": start, "end_at": now(),
                        "elapsed_ms": (time.monotonic_ns() - begun) / 1_000_000,
                        "answer": value.json()}
                item["record_sha256"] = digest(item)
                save_once(path, item)
            runs.append(item)
    return report(dataset, cases, runs)
