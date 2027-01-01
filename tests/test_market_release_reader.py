"""Local canary reader: immutable pair, trust ledger, recovery and path bounds."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.food.market_release import build_release, canonical_bytes, parse_manifest
from tabetai.application.food import market_release_reader as reader
from tabetai.application.food.market_release_reader import ReadResult, load_market_release, local_reader
from tabetai.storage.food_knowledge import decode

ROOT = Path(__file__).resolve().parents[1]
AS_OF = "2026-12-31T20:00:00Z"


class Source:
    def __init__(self, raw, objects, *, fail=()):
        self.raw, self.objects = raw, objects
        self.fail = set(fail)
        self.calls = []

    def __call__(self, key, conditional):
        self.calls.append((key, conditional))
        if key in self.fail:
            return ReadResult(503)
        if key == "manifest.json":
            etag = '"' + sha256(self.raw).hexdigest() + '"'
            return ReadResult(304, etag=etag) if etag == conditional else ReadResult(200, self.raw, etag)
        if key not in self.objects:
            return ReadResult(404)
        return ReadResult(200, self.objects[key])

    @property
    def manifest(self):
        return parse_manifest(self.raw)

    def next(self, sequence, **fields):
        return Source(canonical_bytes({**self.manifest, "sequence": sequence, **fields}), self.objects)


class MarketReleaseReaderTest(TestCase):
    @classmethod
    def setUpClass(cls):
        knowledge = ROOT / "src/tabetai/knowledge"
        vocabulary = decode((knowledge / "food-v2.json").read_text())
        profiles = decode((knowledge / "regional-profiles.json").read_text())
        crosswalk = decode((ROOT / "docs/development/food-id-map.json").read_text())
        names = decode((knowledge / "food_names.json").read_text())
        cls.raw1, cls.objects1 = build_release(vocabulary, profiles, crosswalk, names, sequence=1, built_at=AS_OF)
        changed = deepcopy(vocabulary)
        changed["markets"]["JP"]["picks"].reverse()
        cls.raw2, cls.objects2 = build_release(changed, profiles, crosswalk, names, sequence=2, built_at=AS_OF)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cache = self.root / "cache"
        self.enterContext(patch.dict(os.environ, {"TABETAI_NO_CACHE": "0"}))
        self.one = Source(self.raw1, self.objects1)
        self.two = Source(self.raw2, self.objects2)

    def load(self, source, market="JP"):
        return load_market_release(market, source, cache_dir=self.cache)

    def state(self):
        return json.loads((self.cache / "state.json").read_bytes())

    def test_cold_warm_other_market_reuses_core_and_private_exact_bytes(self):
        first = self.load(self.one)
        self.assertEqual(first.status, "activated")
        self.assertEqual(first.pair.sequence, 1)
        self.assertEqual(self.one.calls, [
            ("manifest.json", None),
            (self.one.manifest["global"]["key"], None),
            (self.one.manifest["markets"]["JP"]["key"], None),
        ])
        digest = sha256(self.raw1).hexdigest()
        self.assertEqual((self.cache / "manifests" / (digest + ".json")).read_bytes(), self.raw1)
        for path in self.cache.rglob("*.json"):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.one.calls.clear()
        again = self.load(self.one)
        self.assertEqual((again.status, again.pair.sequence), ("not_modified", 1))
        self.assertEqual(self.one.calls, [("manifest.json", '"' + digest + '"')])
        self.one.calls.clear()
        second_market = self.load(self.one, "TW")
        self.assertEqual(second_market.pair.market, "TW")
        self.assertEqual(self.one.calls, [("manifest.json", '"' + digest + '"'),
                                          (self.one.manifest["markets"]["TW"]["key"], None)])
        self.assertEqual(set(self.state()["active"]), {"JP", "TW"})

    def test_corrupt_manifest_and_object_refetch_without_trusting_304(self):
        self.load(self.one)
        manifest = self.cache / "manifests" / (sha256(self.raw1).hexdigest() + ".json")
        core = self.cache / self.one.manifest["global"]["key"]
        manifest.write_bytes(b"corrupt")
        core.write_bytes(b"corrupt")
        self.one.calls.clear()
        result = self.load(self.one)
        self.assertEqual(result.status, "activated")
        self.assertEqual(self.one.calls, [("manifest.json", None), (self.one.manifest["global"]["key"], None)])
        self.assertEqual(manifest.read_bytes(), self.raw1)
        self.assertEqual(core.read_bytes(), self.objects1[self.one.manifest["global"]["key"]])

    def test_unsolicited_or_mismatched_304_gets_one_unconditional_attempt(self):
        calls=[]
        def missing(key, conditional):
            calls.append((key, conditional))
            return ReadResult(304)
        result=self.load(missing)
        self.assertEqual((result.status, result.reason), ("unavailable", "manifest_unavailable"))
        self.assertEqual(calls, [("manifest.json",None),("manifest.json",None)])
        self.load(self.one)
        calls.clear()
        def wrong(key, conditional):
            calls.append((key, conditional))
            if key=="manifest.json" and conditional:
                return ReadResult(304, etag='"wrong"')
            return self.one(key, conditional)
        self.assertEqual(self.load(wrong).status, "activated")
        self.assertEqual(calls[1], ("manifest.json", None))
        self.assertEqual(len(calls),2)

    def test_mismatched_body_etag_never_authorizes_a_future_304(self):
        calls=[]
        def forged(key,conditional):
            calls.append((key,conditional))
            if key=="manifest.json":
                return ReadResult(200,self.raw1,'"unrelated"') if conditional is None else ReadResult(304,etag='"unrelated"')
            return self.one(key,conditional)
        self.assertEqual(self.load(forged).status,"activated")
        self.assertIsNone(self.state()["etag"])
        calls.clear()
        self.assertEqual(self.load(forged).status,"activated")
        self.assertEqual(calls,[("manifest.json",None)])

    def test_same_sequence_conflict_and_incomplete_update_preserve_prior_verified_pair(self):
        self.load(self.one)
        conflict=self.one.next(1,built_at="2026-12-31T21:00:00Z")
        same=self.load(conflict)
        self.assertEqual((same.status,same.reason,same.pair.sequence),("fallback","same_sequence_conflict",1))
        failed=Source(self.raw2,self.objects2,fail=(self.two.manifest["markets"]["JP"]["key"],))
        result=self.load(failed)
        self.assertEqual((result.status,result.reason,result.pair.sequence),("fallback","artifact_unavailable",1))
        self.assertEqual(self.state()["sequence"],2)
        self.assertEqual(self.state()["active"]["JP"],[sha256(self.raw1).hexdigest()])
        replay=self.load(self.one)
        self.assertEqual((replay.status,replay.reason,replay.pair.sequence),("fallback","sequence_replay",1))
        updated=self.load(self.two)
        self.assertEqual((updated.status,updated.pair.sequence),("activated",2))
        self.assertEqual(len(self.two.calls),2)
        rollback=self.load(self.one.next(3))
        self.assertEqual((rollback.status,rollback.pair.sequence),("activated",3))
        self.assertEqual(rollback.pair.market_sha256,self.one.manifest["markets"]["JP"]["sha256"])

    def test_withdrawal_precedes_download_and_cannot_be_undone_by_rollback(self):
        self.load(self.one)
        self.load(self.two)
        old=self.one.manifest["markets"]["JP"]["sha256"]
        latest=self.two.manifest["markets"]["JP"]["sha256"]
        revoked=self.two.next(3,withdrawals=[latest])
        result=self.load(revoked)
        self.assertEqual((result.status,result.reason,result.pair.sequence),("fallback","artifact_withdrawn",1))
        self.assertEqual(revoked.calls,[("manifest.json",'"'+sha256(self.raw2).hexdigest()+'"')])
        self.assertEqual(self.state()["withdrawals"],[latest])
        self.assertEqual(self.state()["active"]["JP"],[sha256(self.raw1).hexdigest()])
        reissued=self.load(self.two.next(4))
        self.assertEqual((reissued.status,reissued.reason,reissued.pair.sequence),("fallback","artifact_withdrawn",1))
        denied=self.load(self.one.next(5,withdrawals=[old]))
        self.assertEqual((denied.status,denied.reason,denied.pair),("unavailable","artifact_withdrawn",None))
        self.assertEqual(self.state()["withdrawals"],sorted([old,latest]))
        self.assertEqual(self.load(self.one).pair,None)

    def test_withdrawal_persisted_even_when_replacement_market_download_fails(self):
        self.load(self.one)
        old=self.one.manifest["markets"]["JP"]["sha256"]
        new=self.two.next(2,withdrawals=[old])
        new.fail.add(new.manifest["markets"]["JP"]["key"])
        observed=[]
        def check(key, conditional):
            if key!="manifest.json":
                observed.append(self.state()["withdrawals"])
            return new(key,conditional)
        result=self.load(check)
        self.assertEqual((result.status,result.pair),("unavailable",None))
        self.assertEqual(observed,[[old]])
        self.assertEqual(self.state()["sequence"],2)
        self.assertNotIn("JP",self.state()["active"])
        self.assertEqual(self.load(self.one).pair,None)

    def test_failed_activation_rename_keeps_prior_pointer_and_accepted_high_water(self):
        self.load(self.one)
        real=os.replace
        calls=0
        def replace(src,dst,**kwargs):
            nonlocal calls
            if dst=="state.json":
                calls+=1
                if calls==2:
                    raise OSError("simulated atomic rename failure")
            return real(src,dst,**kwargs)
        with patch.object(reader.os,"replace",side_effect=replace):
            result=self.load(self.two)
        self.assertEqual((result.status,result.reason,result.pair.sequence),("fallback","cache_write_failed",1))
        self.assertEqual(self.state()["sequence"],2)
        self.assertEqual(self.state()["active"]["JP"],[sha256(self.raw1).hexdigest()])
        self.assertFalse(list(self.cache.rglob(".stage-*")))
        self.assertEqual(self.load(self.two).pair.sequence,2)

    def test_concurrent_updates_pin_pair_and_never_reactivate_lower_sequence(self):
        entered=Event();release=Event();new_asked=Event()
        def first(key, conditional):
            if key=="manifest.json":
                entered.set()
                if not release.wait(5):
                    raise RuntimeError("test did not release")
            return self.one(key,conditional)
        def second(key, conditional):
            new_asked.set()
            return self.two(key,conditional)
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending=pool.submit(self.load,first)
            self.assertTrue(entered.wait(5))
            newer=pool.submit(self.load,second)
            try:
                self.assertFalse(new_asked.wait(0.1))
            finally:
                release.set()
            self.assertEqual(pending.result(5).pair.sequence,1)
            self.assertEqual(newer.result(5).pair.sequence,2)
        self.assertEqual(self.state()["sequence"],2)
        self.assertEqual(self.load(self.one).pair.sequence,2)

    def test_corrupt_or_missing_trust_state_fails_closed(self):
        self.load(self.one)
        state=self.cache/"state.json"
        state.write_bytes(b"{}")
        self.one.calls.clear()
        result=self.load(self.one)
        self.assertEqual((result.status,result.reason),("unavailable","trust_state_corrupt"))
        self.assertEqual(self.one.calls,[])
        state.unlink()
        result=self.load(self.one)
        self.assertEqual((result.status,result.reason),("unavailable","trust_state_missing"))
        self.assertEqual(self.one.calls,[])

    def test_no_cache_reads_only_known_deny_and_never_writes(self):
        self.load(self.one)
        old=self.one.manifest["markets"]["JP"]["sha256"]
        self.load(self.two.next(2,withdrawals=[old]))
        snapshots={path.relative_to(self.cache):path.read_bytes() for path in self.cache.rglob("*") if path.is_file()}
        self.one.calls.clear()
        self.two.calls.clear()
        with patch.dict(os.environ,{"TABETAI_NO_CACHE":"1"}):
            rejected=self.load(self.one)
            self.assertEqual((rejected.status,rejected.reason),("unavailable","sequence_replay"))
            self.assertEqual(self.one.calls,[("manifest.json",None)])
            # Higher sequence that omits known deny cannot revive old bytes either.
            self.assertEqual(self.load(self.one.next(3)).reason,"artifact_withdrawn")
            allowed=self.load(self.two.next(4))
            self.assertEqual(allowed.reason,"no_cache_ephemeral")
            fresh=self.root/"not-created"
            self.assertEqual(load_market_release("JP",self.two,cache_dir=fresh).status,"activated")
            self.assertFalse(fresh.exists())
        self.assertEqual(snapshots,{path.relative_to(self.cache):path.read_bytes() for path in self.cache.rglob("*") if path.is_file()})

    def test_cache_capacity_does_not_activate_partial_pair(self):
        with patch.object(reader,"MAX_CACHE_BYTES",reader._STATE_MAX+4096):
            result=self.load(self.one)
        self.assertEqual((result.status,result.reason,result.pair),("unavailable","cache_capacity",None))
        self.assertEqual(self.state()["sequence"],1)
        self.assertEqual(self.state()["active"],{})

    def test_unsupported_market_and_explicit_ephemeral_do_not_touch_cache(self):
        self.assertEqual(load_market_release("FR",self.one,cache_dir=self.cache).status,"unsupported")
        self.assertFalse(self.cache.exists())
        self.assertEqual(self.one.calls,[])
        result=load_market_release("KR",self.one)
        self.assertEqual((result.status,result.reason,result.pair.market),("activated","ephemeral","KR"))
        self.assertFalse(self.cache.exists())

    def test_local_reader_path_bounds_symlinks_and_exact_conditional(self):
        release=self.root/"release";release.mkdir();(release/"objects").mkdir()
        (release/"manifest.json").write_bytes(self.raw1)
        for key, raw in self.objects1.items():
            (release/key).write_bytes(raw)
        serve=local_reader(release)
        first=serve("manifest.json",None)
        self.assertEqual(first.body,self.raw1)
        self.assertEqual(serve("manifest.json",first.etag).status,304)
        self.assertEqual(serve("../manifest.json",None).status,400)
        self.assertEqual(serve("objects/"+("a"*64)+".json/..",None).status,400)
        path=release/self.one.manifest["global"]["key"]
        path.unlink()
        path.symlink_to(release/"manifest.json")
        self.assertNotEqual(serve(self.one.manifest["global"]["key"],None).status,200)
        linked=self.root/"linked";linked.symlink_to(release,target_is_directory=True)
        self.assertNotEqual(local_reader(linked)("manifest.json",None).status,200)
        self.assertEqual(load_market_release("JP",serve,cache_dir=linked).status,"unavailable")
        self.assertEqual(local_reader(self.root/"missing")("manifest.json",None).status,404)
