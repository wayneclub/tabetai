"""Local, typed personal state: dietary memory, preferences, feedback, history.

Everything stays in owner-only files in the user's workspace. Visit history
is read only after recorded consent, and revoking consent deletes the profile.
"""

from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path

from tabetai.application.workspace.bookings import BOOKINGS_DEFAULT, _today_jp
from tabetai.domain import food_policy as policy
from tabetai.domain.food import parse_instant
from tabetai.domain.signals import _allergy_booking_note_ja, _avoid_booking_note_ja, _no_raw_booking_note_ja
from tabetai.domain.taste import Taste, cuisines_in, derive_profile, price_band
from tabetai.storage import private_file as private
from tabetai.storage.food_knowledge import validate_record

PREFERENCES = "tabetai-preferences.json"
FEEDBACK = "tabetai-feedback.json"
PROFILE = "tabetai-taste-profile.json"
CONSENT = "tabetai-history-consent.json"
ASK_WINDOW_DAYS = 14
NOTE = "Local only; never upload, publish or quote this file."


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _path(value, name):
    return Path(value) if value else private.workspace(name)


def _checked(kind, record):
    issues = validate_record(kind, record)
    if issues:
        raise ValueError(json.dumps({"code": f"invalid_{kind}", "issues": issues[:10]}, ensure_ascii=False))
    record["schema_version"] = 2
    return record


def _identifier(prefix, *parts):
    return f"{prefix}:" + hashlib.sha256("\0".join(map(str, parts)).encode()).hexdigest()[:20]


# ---------- preferences ----------


def _hand_written(path, now):
    """Entries a host saved from SKILL.md fields before this command existed.

    Any entry that cannot be read is an error: a skipped allergy is unsafe.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except ValueError:
        return None  # private.load reports the corrupt file
    if isinstance(data, dict) and "schema_version" not in data:
        lists = [v for v in data.values() if isinstance(v, list)]
        data = lists[0] if len(lists) == 1 else None
    if not isinstance(data, list) or not all(isinstance(r, dict) and "type" in r for r in data):
        return None
    rows = []
    for row in data:
        kind = {"avoid": "dislike", "religious-ethical": "religious_ethical", "no-raw": "no_raw"}.get(
            row["type"], row["type"]
        )
        known = {k: row.get(k) for k in ("label_ja", "severity")}
        stamp = lambda v: v if isinstance(v, str) and "T" in v and v[-1:] == "Z" else None
        scope = row.get("scope") or "long_term"
        key = "no_raw" if kind == "no_raw" else row.get("ingredient")
        if kind in {"allergy", "dislike"} and isinstance(key, str) and key:
            rule = policy.constraint(kind, key, source="memory")
            key, known["label_ja"] = rule["key"], known["label_ja"] or rule["label_ja"]
        if known["severity"] not in {"mild", "severe"}:
            known["severity"] = "unknown" if kind == "allergy" else None
        # An old meal/trip note has no end date; keep it until someone removes it.
        rows.append(
            {
                "schema_version": 2,
                "id": _identifier("dietary", row.get("person") or "user", kind, key, scope),
                "type": kind,
                "ingredient": key,
                **known,
                "scope": scope,
                "person": row.get("person") or "user",
                "stated_at": stamp(row.get("stated_at")) or now,
                "confirmed_at": stamp(row.get("confirmed_at")),
                "expires_at": stamp(row.get("expires_at")),
                "status": row.get("status") or "active",
            }
        )
    return {"schema_version": 2, "dietary": rows, "preferences": []}


class Preferences:
    def __init__(self, path=None, now=None):
        self.path, self.now = _path(path, PREFERENCES), now or _now()
        self.data = _hand_written(self.path, self.now) or private.load(
            self.path, {"schema_version": 2, "dietary": [], "preferences": []}
        )
        for kind, rows in (("dietary_entry", self.data["dietary"]), ("preference", self.data["preferences"])):
            for row in rows:
                _checked(kind, row)

    def _live(self, row):
        return (
            row.get("status", "active") == "active"
            and not row.get("superseded_by")
            and (not row["expires_at"] or parse_instant(row["expires_at"]) > parse_instant(self.now))
        )

    def dietary(self, people=("user",)):
        return [
            r for r in self.data["dietary"] if self._live(r) and (people is None or r["person"] in people)
        ]

    def constraints(self, people=("user",), override=()):
        """Typed rules. Only a dislike can be lifted, and only for this meal."""
        rules, lifted = [], set()
        wanted = {policy.constraint("dislike", o, source="override")["key"] for o in override}
        for row in self.dietary(people):
            rule = policy.constraint(
                row["type"],
                "no_raw" if row["type"] == "no_raw" else row["ingredient"],
                source="memory",
                person=row["person"],
                label_ja=row["label_ja"],
                path="dietary_memory",
            )
            if rule["key"] in wanted and row["type"] == "dislike":
                lifted.add(rule["key"])
                continue
            rules.append(rule)
        if wanted - lifted:
            raise ValueError(
                f"only a remembered dislike can be overridden for one meal: {sorted(wanted - lifted)}"
            )
        return rules

    def _save(self):
        # Expired meal/trip statements are not kept as a hidden record.
        for name in ("dietary", "preferences"):
            self.data[name] = [
                r
                for r in self.data[name]
                if not r["expires_at"] or parse_instant(r["expires_at"]) > parse_instant(self.now)
            ]
        private.save(self.path, self.data)

    def record(self, record, *, consent=False, replaces=None):
        dietary = "type" in record
        if dietary:
            kind = record.get("type")
            key = "no_raw" if kind == "no_raw" else record.get("ingredient")
            record = {
                "schema_version": 2,
                "label_ja": None,
                "scope": "long_term",
                "person": "user",
                "severity": None,
                "stated_at": self.now,
                "confirmed_at": None,
                "expires_at": None,
                "status": "active",
                **record,
                "ingredient": key,
            }
            if kind in {"allergy", "dislike"} and isinstance(key, str) and key:
                rule = policy.constraint(kind, key, source="memory")
                record["ingredient"], record["label_ja"] = rule["key"], record["label_ja"] or rule["label_ja"]
            if kind == "religious_ethical" and key not in policy.RESTRICTIONS:
                raise ValueError(f"religious_ethical ingredient must be one of {policy.RESTRICTIONS}")
            record.setdefault(
                "id", _identifier("dietary", record["person"], kind, record["ingredient"], record["scope"])
            )
            if record["scope"] != "long_term" and not record["expires_at"]:
                raise ValueError("meal/trip restrictions need expires_at so they do not become permanent")
        _checked("dietary_entry" if dietary else "preference", record)
        if not dietary and record["scope"] == "persistent" and not consent:
            raise ValueError("a persistent taste preference needs the user's agreement (--agreed)")
        rows = self.data["dietary" if dietary else "preferences"]
        if replaces:
            old = next(
                (r for r in [*self.data["dietary"], *self.data["preferences"]] if r["id"] == replaces), None
            )
            if not old:
                raise ValueError(f"no saved entry {replaces}; nothing changed")
            if old["id"] == record["id"] or "superseded_by" not in old:
                self._drop(replaces)
            else:
                old["superseded_by"] = record["id"]
        rows[:] = [r for r in rows if r["id"] != record["id"]] + [record]
        self._save()
        return {"saved": record["id"], **self.show()}

    def _drop(self, key):
        found = 0
        for name in ("dietary", "preferences"):
            before = len(self.data[name])
            self.data[name][:] = [r for r in self.data[name] if r["id"] != key]
            found += before - len(self.data[name])
        return found

    def remove(self, key):
        if not self._drop(key):
            raise ValueError(f"no saved entry {key}; nothing removed")
        self._save()
        return {"removed": key, **self.show()}

    def show(self):
        def arguments(rows):
            pick = lambda kind: [r["ingredient"] for r in rows if r["type"] == kind]
            return {
                "allergy": pick("allergy"),
                "avoid": pick("dislike"),
                "no_raw": bool(pick("no_raw")),
                "religious_ethical": pick("religious_ethical"),
            }

        people = {}
        for row in self.dietary(None):
            people.setdefault(row["person"], []).append(row)
        return {
            "dietary": self.dietary(None),
            "preferences": [r for r in self.data["preferences"] if self._live(r)],
            "apply_by_person": {name: arguments(rows) for name, rows in sorted(people.items())},
            "file": str(self.path),
            "note": NOTE,
        }


def check_menu(rules, items):
    """Re-check chosen menu text before booking. No hit is never "safe"."""
    from argparse import Namespace

    rows = []
    for item in items:
        hits = [{k: v for k, v in policy.check_text(rule, item).items() if k != "source"} for rule in rules]
        rows.append({"item": item, "blocked": any(h["outcome"] == "conflict" for h in hits), "checks": hits})
    allergy = [r["key"] for r in rules if r["type"] == "allergy"]
    avoid = Namespace(avoid=",".join(r["key"] for r in rules if r["type"] == "dislike"))
    raw = Namespace(no_raw=any(r["key"] == "no_raw" for r in rules), prefer=None)
    names = {
        "halal": "ハラール",
        "vegetarian": "ベジタリアン",
        "vegan": "ヴィーガン",
        "no_pork": "豚肉不可",
        "no_alliums": "ねぎ・にんにく類不可",
    }
    diet = [names[r["key"]] for r in rules if r["key"] in names]
    notes = [
        _allergy_booking_note_ja(allergy),
        _avoid_booking_note_ja(avoid),
        _no_raw_booking_note_ja(raw),
        f"食事制限（{'・'.join(diet)}）があります。対応可能かご確認をお願いいたします。" if diet else None,
    ]
    return {
        "items": rows,
        "blocked": any(r["blocked"] for r in rows),
        "still_confirm": ["hidden_ingredients", "stocks_and_sauces", "cross_contact"] if rules else [],
        "booking_note_ja": "".join(n for n in notes if n) or None,
    }


# ---------- post-visit feedback ----------


def visit_key(booking):
    return hashlib.sha256(
        "\0".join(str(booking.get(k) or "") for k in ("url", "name", "date", "time")).encode()
    ).hexdigest()[:24]


class Feedback:
    def __init__(self, path=None, today=None):
        self.path, self.today = _path(path, FEEDBACK), today or _today_jp()
        self.data = private.load(
            self.path, {"schema_version": 2, "opted_out": False, "feedback": [], "asked": []}
        )
        for row in self.data["feedback"]:
            _checked("feedback", row)

    def eligible(self, bookings, *, mark=False, day_at=None):
        """At most one completed Tabi visit, and only when it teaches something."""
        base = {"visit": None, "today_jst": self.today.isoformat()}
        if self.data["opted_out"]:
            return {**base, "reason": "opted_out"}
        closed = {r["visit_key"] for r in self.data["feedback"]} | set(self.data["asked"])
        known = {(c, r["price_band"]) for r in self.data["feedback"] for c in r["cuisines"]}
        for booking in sorted(bookings, key=lambda b: b["date"], reverse=True):
            age = ((day_at(booking) if day_at else self.today) - date.fromisoformat(booking["date"])).days
            if (
                booking.get("status") not in {"confirmed", "completed"}
                or not 1 <= age <= ASK_WINDOW_DAYS
                or visit_key(booking) in closed
            ):
                continue
            total = str(booking.get("total") or "").replace(",", "")
            digits = "".join(c for c in total if c.isdigit())
            each = int(digits) // max(1, booking.get("people") or 1) if digits else None
            row = {
                "visit_key": visit_key(booking),
                "name": booking["name"],
                "date": booking["date"],
                "attendance": "confirmed" if booking["status"] == "completed" else "unknown",
                "cuisines": cuisines_in(booking["name"], booking.get("plan")),
                "price_band": price_band(each),
            }
            signals = {(c, row["price_band"]) for c in row["cuisines"]}
            if signals and signals <= known:
                continue  # the same signal was already collected
            if mark:
                self.data["asked"].append(row["visit_key"])
                private.save(self.path, self.data)
            return {**base, "visit": row, "reason": "new_signal", "marked": mark}
        return {**base, "reason": "nothing_to_ask"}

    def record(self, record):
        record = {
            "schema_version": 2,
            "source": "post_visit_feedback",
            "outcome": "answered",
            "overall": None,
            "would_return": None,
            "cuisines": [],
            "sensory": {},
            "aspects": {},
            "price_band": None,
            "area": None,
            "date": self.today.isoformat(),
            "confidence": "tentative",
            "note": None,
            **record,
        }
        record.setdefault("id", _identifier("feedback", record.get("visit_key")))
        _checked("feedback", record)
        date.fromisoformat(record["date"])
        if record["outcome"] != "answered" and (
            record["overall"] or record["sensory"] or record["aspects"] or record["would_return"] is not None
        ):
            raise ValueError("only an answered visit may carry a taste signal")
        rows = self.data["feedback"]
        rows[:] = [r for r in rows if r["visit_key"] != record["visit_key"]] + [record]
        private.save(self.path, self.data)
        return {
            "saved": record["id"],
            "used_as": "bounded_weight" if record["outcome"] == "answered" else "closed",
            "note": NOTE,
        }

    def remove(self, key):
        rows = self.data["feedback"]
        kept = [r for r in rows if r["id"] != key]
        if len(kept) == len(rows):
            raise ValueError(f"no feedback {key}; nothing removed")
        # Keep the visit closed so a deleted answer is not asked for again.
        self.data["asked"] = sorted({*self.data["asked"], *(r["visit_key"] for r in rows if r["id"] == key)})
        self.data["feedback"] = kept
        private.save(self.path, self.data)
        return {"removed": key}

    def opt(self, out):
        self.data["opted_out"] = out
        private.save(self.path, self.data)
        return {"opted_out": out}


# ---------- consented visit history ----------


class History:
    def __init__(self, consent=None, profile=None, today=None, now=None):
        self.consent_path, self.profile_path = _path(consent, CONSENT), _path(profile, PROFILE)
        self.today, self.now = today or _today_jp(), now or _now()

    def consent(self):
        return private.load(self.consent_path, {"schema_version": 2, "status": "not_asked", "at": None})

    def granted(self):
        return self.consent()["status"] == "granted"

    def set_consent(self, status):
        if status != "granted":
            # Delete first: a failure must not leave a profile without consent.
            deleted = private.delete(self.profile_path)
        private.save(self.consent_path, {"schema_version": 2, "status": status, "at": self.now})
        if status == "granted":
            return self.status()
        return {**self.status(), "profile_deleted": deleted}

    def status(self):
        row = self.consent()
        return {
            "consent": row["status"],
            "consent_at": row["at"],
            "may_offer": row["status"] in {"not_asked", "later"},
            "profile_exists": bool(self._stored()),
            "personalization": "taste_profile"
            if row["status"] == "granted" and self._stored()
            else "current_information_only",
        }

    def profile(self):
        """A profile without live consent is treated as absent and removed."""
        if not self.granted():
            # A legacy aggregate has its own consent model. Never delete it on a read.
            if self._stored():
                private.delete(self.profile_path)
            return None
        return self._stored()

    def _stored(self):
        """The saved profile; the first release's unversioned file counts as none."""
        if not self.profile_path.exists():
            return None
        try:
            return private.load(self.profile_path, {})
        except ValueError:
            try:
                old = json.loads(self.profile_path.read_text(encoding="utf-8"))
            except ValueError:
                old = None
            if isinstance(old, dict) and "taste_profile" in old and "schema_version" not in old:
                return None
            raise

    def refuse(self):
        return {"status": "consent_required", "consent_required": True, "fetched": False, **self.status()}

    def analyze(self, visits, info, *, bookings=(), save=True, allowed=None):
        """Keep shares only; the visit rows go out of scope here."""
        previous = (self.profile() or {}) if save else {}
        known = {(v["venue"], v["date"]) for v in visits}
        for row in bookings:
            venue = (row.get("url") or "").rstrip("/").split("/")[-1] or row["name"]
            if (venue, row["date"]) not in known:
                visits = [
                    *visits,
                    {
                        "venue": venue,
                        "date": row["date"],
                        "time": row.get("time"),
                        "status": row.get("status")
                        if row.get("status") in {"cancelled", "no_show"}
                        else "visited",
                        "people": row.get("people"),
                        "cuisines": cuisines_in(row["name"], row.get("plan")),
                    },
                ]
        profile = derive_profile(visits, self.today, excluded=previous.get("excluded_cuisines", ()))
        if not profile["visits_analyzed"]:
            return {
                "status": "no_usable_visits",
                "fetched": True,
                "skipped": profile["skipped"],
                "raw_history_stored": False,
                **info,
            }
        if not (allowed or self.granted)():  # revoked while pages were loading
            return self.refuse()
        if save:
            private.save(self.profile_path, profile)
        return {
            "status": "ok",
            "fetched": True,
            **info,
            "profile": profile,
            "profile_saved": save,
            "raw_history_stored": False,
            "note": NOTE,
        }

    def exclude(self, cuisine):
        profile = self.profile()
        if not profile:
            raise ValueError("no taste profile to correct")
        profile["cuisines"].pop(cuisine, None)
        profile["excluded_cuisines"] = sorted({*profile["excluded_cuisines"], cuisine})
        private.save(self.profile_path, profile)
        return {"profile": profile}

    def forget(self):
        return {"profile_deleted": private.delete(self.profile_path), **self.status()}


def taste(history, feedback):
    today = history.today
    combined = Taste(history.profile(), feedback.data["feedback"], today)
    return combined if combined.active else None


def bookings_rows(path=None):
    path = Path(path or BOOKINGS_DEFAULT)
    if not path.exists():
        return []
    rows = json.loads(path.read_text(encoding="utf-8")).get("bookings") or []
    return [r for r in rows if r.get("name") and r.get("date")]
