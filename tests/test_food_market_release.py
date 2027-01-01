"""The local canary is a reproducible projection, not a reviewed publisher."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.application.food.market_release import (
    MAX_ARTIFACT_BYTES, MAX_MANIFEST_BYTES, PILOT_MARKETS, build_release, canonical_bytes,
    compose_pair, parse_manifest,
)
from tabetai.domain.market_food import BUNDLED
from tabetai.domain.regional_profiles import _profiles
from tabetai.storage.food_knowledge import decode


def inputs():
    folder = ROOT / "src/tabetai/knowledge"
    read = lambda path: decode(path.read_text(encoding="utf-8"))
    return (read(folder / "food-v2.json"), read(folder / "regional-profiles.json"),
            read(ROOT / "docs/development/food-id-map.json"), read(folder / "food_names.json"))


CLOCK = "2026-12-31T00:00:00Z"


class MarketReleaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = inputs()
        cls.raw, cls.objects = build_release(*cls.data, sequence=1, built_at=CLOCK)
        cls.manifest = parse_manifest(cls.raw)

    def pair(self, market, manifest=None, objects=None):
        m = self.manifest if manifest is None else manifest
        o = self.objects if objects is None else objects
        return compose_pair(m, market, o[m["global"]["key"]], o[m["markets"][market]["key"]])

    def replace(self, field, edit, market="JP"):
        """Give a mutated object a correct hash so semantic validation is tested."""
        m, o = deepcopy(self.manifest), dict(self.objects)
        ref = m["global"] if field == "global" else m["markets"][market]
        body = decode(o[ref["key"]].decode())
        edit(body)
        raw = canonical_bytes(body)
        digest = sha256(raw).hexdigest()
        ref.update(version="sha256:" + digest, size=len(raw), sha256=digest, key=f"objects/{digest}.json")
        if field == "global":
            for d in m["markets"].values():
                d["compatible_core_sha256"] = [digest]
        o[ref["key"]] = raw
        return m, o

    def test_reproducible_existing_data_and_four_independent_overlays(self):
        self.assertEqual(build_release(*self.data, sequence=1, built_at=CLOCK), (self.raw, self.objects))
        self.assertEqual(set(self.manifest["markets"]), set(PILOT_MARKETS))
        self.assertEqual(len(self.objects), 5)
        self.assertEqual(self.manifest["channel"], "local_canary")
        core = decode(self.objects[self.manifest["global"]["key"]].decode())
        self.assertEqual(core["crosswalk"], self.data[2])
        self.assertEqual(core["entities"], BUNDLED.entities)
        self.assertNotIn("claims", core)
        for market in PILOT_MARKETS:
            pair = self.pair(market)
            self.assertEqual(pair.vocabulary.entities, BUNDLED.entities)
            self.assertEqual(pair.vocabulary.markets, BUNDLED.markets)
            self.assertEqual(pair.profiles, {key: row for key, row in _profiles().items() if row["market"] == market})
            self.assertEqual(pair.sequence, 1)
            self.assertEqual(pair.manifest_sha256, sha256(self.raw).hexdigest())
            self.assertEqual(pair.market_sha256, self.manifest["markets"][market]["sha256"])
            self.assertEqual(pair.core_sha256, self.manifest["global"]["sha256"])
            for key in pair.vocabulary.markets[market]["picks"]:
                self.assertIn(key, pair.profiles)
                for locale in ("en", "ja", "ko", "zh-CN", "zh-TW"):
                    self.assertEqual(pair.vocabulary.label(key, locale), BUNDLED.label(key, locale))
        # No artifact view is allowed to mutate the installed baseline.
        self.pair("JP").vocabulary.markets["JP"]["picks"].clear()
        self.assertTrue(BUNDLED.markets["JP"]["picks"])
        self.assertEqual(self.pair("JP").profiles, {k: v for k, v in _profiles().items() if v["market"] == "JP"})

    def test_market_version_changes_without_rewriting_other_objects(self):
        data = deepcopy(self.data)
        data[0]["markets"]["JP"]["picks"].reverse()
        raw, objects = build_release(*data, sequence=2, built_at=CLOCK)
        new = parse_manifest(raw)
        self.assertEqual(new["global"], self.manifest["global"])
        self.assertNotEqual(new["markets"]["JP"]["sha256"], self.manifest["markets"]["JP"]["sha256"])
        for market in ("US", "KR", "TW"):
            self.assertEqual(new["markets"][market], self.manifest["markets"][market])
        self.assertEqual(self.pair("JP", new, objects).vocabulary.markets["JP"]["picks"],
                         data[0]["markets"]["JP"]["picks"])
        # A new core must explicitly revalidate old market bytes.
        data[0]["revision"] += 1
        manifest2, objects2 = build_release(*data, sequence=3, built_at=CLOCK)
        m2 = parse_manifest(manifest2)
        self.assertNotEqual(m2["global"]["sha256"], new["global"]["sha256"])
        self.assertEqual(m2["markets"]["US"]["sha256"], new["markets"]["US"]["sha256"])
        self.assertNotEqual(m2["markets"]["US"]["compatible_core_sha256"], new["markets"]["US"]["compatible_core_sha256"])
        self.assertEqual(self.pair("US", m2, objects2).vocabulary.revision, data[0]["revision"])
        stale = deepcopy(m2)
        stale["markets"]["US"]["compatible_core_sha256"] = new["markets"]["US"]["compatible_core_sha256"]
        with self.assertRaises(ValueError):
            parse_manifest(canonical_bytes(stale))

    def test_strict_manifest_rejects_invalid_fields_and_wire_bytes(self):
        bad = (
            lambda m: m.update(schema_version=True),
            lambda m: m.update(channel="published"),
            lambda m: m.update(sequence=0),
            lambda m: m.update(sequence=2**53),
            lambda m: m.update(sequence=1.0),
            lambda m: m.update(built_at="2026-02-31T00:00:00Z"),
            lambda m: m.update(authoring_revision="approved"),
            lambda m: m.update(unknown="field"),
            lambda m: m["global"].update(size=MAX_ARTIFACT_BYTES + 1),
            lambda m: m["global"].update(key="../../untrusted.json"),
            lambda m: m["global"].update(key="https://example.com/foo.json"),
            lambda m: m["global"].update(version="v1"),
            lambda m: m["markets"].update(CA=m["markets"]["JP"]),
            lambda m: m["markets"]["JP"].update(compatible_core_sha256=["a"*64]),
            lambda m: m["markets"].update(US=m["markets"]["JP"]),
            lambda m: m.update(withdrawals=["b"*64, "a"*64]),
            lambda m: m.update(withdrawals=["a"*64, "a"*64]),
            lambda m: m.update(withdrawals=[{"record": "claim"}]),
        )
        for mutate in bad:
            invalid = deepcopy(self.manifest)
            mutate(invalid)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                parse_manifest(canonical_bytes(invalid))
        for raw in (self.raw[:-1], self.raw + b"\n", b'{"a":1,"a":2}\n', b'{"a":NaN}\n',
                    b'{"a":"\\ud800"}\n', b"\xff", b" " * (MAX_MANIFEST_BYTES + 1)):
            with self.assertRaises(ValueError):
                parse_manifest(raw)
        # A withdrawal-only manifest remains readable before any artifacts.
        m = deepcopy(self.manifest)
        m["markets"] = {}
        m["withdrawals"] = [m["global"]["sha256"]]
        self.assertEqual(parse_manifest(canonical_bytes(m)), m)
        with self.assertRaises(ValueError):
            compose_pair(m, "JP", self.objects[m["global"]["key"]],
                         self.objects[self.manifest["markets"]["JP"]["key"]])

    def test_invalid_hash_or_semantically_invalid_object_is_rejected(self):
        m, o = deepcopy(self.manifest), dict(self.objects)
        key = m["markets"]["JP"]["key"]
        o[key] = o[key][:-1] + b" "
        with self.assertRaises(ValueError):
            self.pair("JP", m, o)
        mutations = (
            ("global", lambda x: x["entities"].pop("sushi")),
            ("global", lambda x: x["entities"]["sushi"]["labels"].update(en="unknown")),
            ("global", lambda x: x["entities"]["sushi"].update(parents=["sushi"])),
            ("global", lambda x: x["crosswalk"]["foods"]["fan_tuan"].update(old="dish_family:onigiri")),
            ("global", lambda x: x.update(status="published")),
            ("global", lambda x: x.update(claims=[])),
            ("market", lambda x: x.update(market="KR")),
            ("market", lambda x: x.update(dietary_status="verified")),
            ("market", lambda x: x["profiles"]["sushi"].update(check=[])),
            ("market", lambda x: x["profiles"].pop("sushi")),
            ("market", lambda x: x["config"].update(picks=["missing"])),
            ("market", lambda x: x["config"].update(defaults={"invented": "sushi"})),
            ("market", lambda x: x.update(unknown="claim")),
        )
        for field, mutate in mutations:
            m, o = self.replace(field, mutate)
            with self.subTest(field=field, mutate=mutate), self.assertRaises(ValueError):
                self.pair("JP", m, o)
        m = deepcopy(self.manifest)
        m["withdrawals"] = [m["markets"]["JP"]["sha256"]]
        self.assertEqual(parse_manifest(canonical_bytes(m)), m)
        with self.assertRaises(ValueError):
            self.pair("JP", m)
        self.assertIsNotNone(self.pair("KR", m))

    def test_builder_rejects_dropped_or_changed_packaged_inputs(self):
        for field, edit in (
            (0, lambda v: v["entities"].pop("sushi")),
            (1, lambda v: v["sushi"].update(check=[])),
            (2, lambda v: v.update(status="draft")),
            (3, lambda v: v["entities"].pop("dish_family:sushi")),
        ):
            data = deepcopy(self.data)
            edit(data[field])
            with self.assertRaises(ValueError):
                build_release(*data, sequence=1, built_at=CLOCK)

    def test_cli_generates_only_immutable_artifacts_and_refuses_existing_output(self):
        with TemporaryDirectory() as directory:
            out = Path(directory) / "first"
            args = [sys.executable, str(ROOT / "tools/build_food_market_release.py"),
                    "--out", str(out), "--sequence", "1", "--as-of", CLOCK]
            result = subprocess.run(args, cwd=directory, capture_output=True, check=True)
            self.assertEqual(json.loads(result.stdout)["status"], "local_canary")
            self.assertEqual((out / "manifest.json").read_bytes(), self.raw)
            self.assertEqual({p.relative_to(out).as_posix(): p.read_bytes() for p in (out / "objects").glob("*.json")},
                             self.objects)
            self.assertNotEqual(subprocess.run(args, cwd=directory, capture_output=True).returncode, 0)
            self.assertEqual((out / "manifest.json").read_bytes(), self.raw)
            bad = Path(directory) / "bad"
            failed = [*args]
            failed[failed.index("--out") + 1] = str(bad)
            failed[failed.index("--sequence") + 1] = "0"
            self.assertNotEqual(subprocess.run(failed, cwd=directory, capture_output=True).returncode, 0)
            self.assertFalse(bad.exists())
