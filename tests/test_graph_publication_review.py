"""In-memory/scratch publication-gate controls only; no real human receipt is produced."""
from datetime import datetime, timedelta, timezone
from importlib import import_module
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tests"),str(ROOT/"tools")]
import graph_publication_review as gate


class GraphReviewTest(TestCase):
    def setUp(self):
        quality=import_module("test_quality_scorecard")
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)
        self.graph=gate.projection(gate.SEEDS[0])
        self.now=datetime.now(timezone.utc).replace(microsecond=0)
        agg=quality.observed_contract_fixture()
        agg["release"]["version"]=self.graph["version"]
        self.rev=agg["release"]["sha"]
        (self.folder/"reports").mkdir()
        s=agg["sections"][0]
        src=dict(scope="live_evaluation",schema_version=1,release_sha=self.rev,dataset=agg["benchmark"]["dataset"],
            artifact_sha256=s["source"]["artifact_sha256"],sections={s["id"]:{k:s[k] for k in
            ("counts","metrics","market","locale","task","unit","platform","model","conditions")}})
        raw=json.dumps(src).encode()
        h=gate.sha(raw)
        s["source"]["report_sha256"]=h
        (self.folder/"reports"/(h+".json")).write_bytes(raw)
        self.agg=agg
        self.dump("aggregate",agg)
        self.digest=gate.sha((self.folder/"aggregate.json").read_bytes())
        names=["evidence","quality-review","graph-review"]
        encoded=[("synthetic test only: "+n).encode() for n in names]
        for n,v in zip(names,encoded):
            (self.folder/(n+".receipt")).write_bytes(v)
        hashes=list(map(gate.sha,encoded))
        self.quality=quality.approval_for(agg,self.digest,*hashes[:2])
        self.dump("approval",self.quality)
        self.graph_review=dict(schema=1,scope="graph_identity_candidate",status="independent_source_rights_and_projection_review",
            locales=gate.LANGS[:],catalog_sha256=self.graph["db_sha256"],projection_sha256=gate.visual_pin(self.graph),
            quality_aggregate_sha256=self.digest,human_review_receipt_sha256=hashes[2],
            reviewed_at_utc=self.now.isoformat().replace("+00:00","Z"))
        self.dump("graph-review",self.graph_review)

    def dump(self,name,value):
        (self.folder/(name+".json")).write_text(json.dumps(value))

    def verify(self,**kw):
        return gate.verify(self.folder,data=self.graph,**(dict(current_sha=self.rev,as_of=self.now)|kw))

    def test_gate_never_publishes_and_does_not_accept_one_review_for_both(self):
        result=self.verify()
        self.assertEqual(result["publication"],"not_performed")
        (self.folder/"graph-review.receipt").write_bytes((self.folder/"quality-review.receipt").read_bytes())
        self.dump("graph-review",dict(self.graph_review,human_review_receipt_sha256=self.quality["human_review_receipt_sha256"]))
        with self.assertRaises(ValueError): self.verify()

    def test_wrong_catalog_file_release_revision_locale_or_dates_fail(self):
        with self.assertRaises(ValueError): self.verify(current_sha="d"*40)
        with self.assertRaises(ValueError): self.verify(as_of=self.now+timedelta(days=6))
        for extra in (dict(catalog_sha256="0"*64),dict(projection_sha256="0"*64),dict(locales=["en"]),
                      dict(reviewed_at_utc="2000-01-01T00:00:00Z"),dict(extra_private_text="should not escape")):
            self.dump("graph-review",dict(self.graph_review,**extra))
            with self.assertRaises(ValueError): self.verify()

    def test_missing_independent_or_missing_source_fails(self):
        (self.folder/"graph-review.receipt").unlink()
        with self.assertRaises(OSError):self.verify()
        next((self.folder/"reports").glob("*.json")).unlink()
        with self.assertRaises(OSError):self.verify()
