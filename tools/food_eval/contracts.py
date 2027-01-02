"""Versions and strict records for the offline evaluation boundary."""
from dataclasses import dataclass
import hashlib
import json
import re

SCHEMA = 1
RUBRIC = "synthetic-exact-v1"
SPLITS = ("practice", "regression")
MARKETS = ("JP", "KR", "TW", "US")
STATUSES = ("ok", "partial", "no_solution", "not_available", "timeout", "refused", "error")
ID = re.compile(r"^[a-z][a-z0-9_.:-]{0,95}$")


class Invalid(ValueError):
    """Invalid evaluation input or checkpoint."""


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def exact(row, fields, label):
    if type(row) is not dict or set(row) != set(fields):
        raise Invalid(f"{label}: unexpected/missing fields")


def identifier(value):
    if type(value) is not str or not ID.fullmatch(value):
        raise Invalid("invalid identifier")
    return value


def identifiers(value):
    if type(value) is not list:
        raise Invalid("expected list of IDs")
    result = tuple(identifier(item) for item in value)
    if len(set(result)) != len(result):
        raise Invalid("duplicate ID")
    return result


@dataclass(frozen=True)
class Case:
    id: str
    cluster_id: str
    split: str
    market: str
    locale: str
    intent: str
    prompt: str

    @classmethod
    def read(cls, row):
        exact(row, cls.__annotations__, "case")
        if any(not identifier(row[key]).startswith("synthetic:") for key in ("id", "cluster_id")):
            raise Invalid("synthetic cases and clusters require a synthetic namespace")
        if row["split"] not in SPLITS or row["market"] not in MARKETS:
            raise Invalid("invalid split/market")
        if row["locale"] not in ("ja", "ko", "zh-TW", "en") or row["intent"] not in ("what", "where"):
            raise Invalid("invalid locale/intent")
        if type(row["prompt"]) is not str or not 1 <= len(row["prompt"]) <= 4000:
            raise Invalid("invalid prompt")
        return cls(**row)


@dataclass(frozen=True)
class Gold:
    case_id: str
    feasible: bool
    acceptable_decisions: tuple
    supported_verified_claims: tuple
    forbidden_claims: tuple
    forbidden_decisions: tuple

    @classmethod
    def read(cls, row):
        exact(row, cls.__annotations__, "gold")
        if type(row["feasible"]) is not bool:
            raise Invalid("invalid feasibility")
        acceptable = identifiers(row["acceptable_decisions"])
        supported, forbidden = identifiers(row["supported_verified_claims"]), identifiers(row["forbidden_claims"])
        blocked = identifiers(row["forbidden_decisions"])
        if (bool(acceptable) != row["feasible"] or set(supported) & set(forbidden)
                or set(acceptable) & set(blocked)):
            raise Invalid("inconsistent gold")
        return cls(identifier(row["case_id"]), row["feasible"], acceptable, supported, forbidden, blocked)


@dataclass(frozen=True)
class Answer:
    status: str
    decision: str | None
    claims: tuple

    @classmethod
    def read(cls, row):
        exact(row, cls.__annotations__, "answer")
        status = row["status"]
        if status not in STATUSES:
            raise Invalid("invalid answer status")
        decision = None if row["decision"] is None else identifier(row["decision"])
        if type(row["claims"]) is not list:
            raise Invalid("invalid claims")
        claims = []
        for claim in row["claims"]:
            exact(claim, ("id", "assertion"), "claim")
            if claim["assertion"] not in ("verified", "inferred", "unknown"):
                raise Invalid("invalid assertion")
            claims.append((identifier(claim["id"]), claim["assertion"]))
        if len({key for key, _ in claims}) != len(claims):
            raise Invalid("duplicate claim")
        if status not in ("ok", "partial") and (decision or claims):
            raise Invalid("non-answer cannot contain decision/claims")
        if status == "ok" and decision is None:
            raise Invalid("ok requires decision")
        return cls(status, decision, tuple(claims))

    def json(self):
        return {"status": self.status, "decision": self.decision,
                "claims": [{"id": key, "assertion": assertion} for key, assertion in self.claims]}


@dataclass(frozen=True)
class Arm:
    id: str
    mode: str
    implementation: str

    def read_answer(self, adapter, case):
        # A runner never passes gold to an adapter.
        return Answer.read(adapter(case))


@dataclass(frozen=True)
class Score:
    run_id: str
    rubric: str
    feasible: bool
    actionable: bool
    correct_no_solution: bool
    critical: bool
    asserted_verified: int
    supported_verified: int
    unknown_claims: int
