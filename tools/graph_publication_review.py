#!/usr/bin/env python3
"""Verify an operator's private evidence bundle. Never generate or publish a site."""
import argparse
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import subprocess

from graph_preview import ROOT, ASSETS, LANGS, SEEDS, page, projection
from tools import quality_scorecard as q


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def visual_pin(data):
    records = [(lang, sha(page(lang,data).encode("utf-8"))) for lang in LANGS]
    records.extend((name,sha((ASSETS/name).read_bytes())) for name in ("atlas.js","atlas.css"))
    import json
    return sha(json.dumps(records, separators=(",",":")).encode())


def verify(folder, *, data, current_sha, as_of):
    """Check v1 quality receipts AND explicit graph-specific rights/review binding.

    Receipt identities/attestations are externally audited; hashes are integrity
    checks, not proof that somebody reviewed a graph. Never output the receipts.
    """
    q.identifier(current_sha, q.COMMIT_SHA, "checkout")
    aggregate, aggregate_sha = q.strict_json(folder/"aggregate.json")
    q.validate(aggregate)
    approval, _ = q.strict_json(folder/"approval.json")
    review, _ = q.strict_json(folder/"graph-review.json")
    q.object_keys(review, {"schema","scope","status","locales","catalog_sha256","projection_sha256",
                           "quality_aggregate_sha256","human_review_receipt_sha256","reviewed_at_utc"},
                  "graph review")
    q.require(type(review["schema"]) is int and review["schema"]==1 and review["scope"]=="graph_identity_candidate"
              and review["status"]=="independent_source_rights_and_projection_review"
              and type(review["locales"]) is list and sorted(review["locales"])==sorted(LANGS)
              and review["catalog_sha256"]==data["db_sha256"]
              and review["projection_sha256"]==visual_pin(data)
              and review["quality_aggregate_sha256"]==aggregate_sha
              and aggregate["release"]=={"sha":current_sha,"version":data["version"]},
              "graph review is not bound to this exact candidate")
    reports={}
    for s in aggregate["sections"]:
        h=s["source"]["report_sha256"]
        if h not in reports:
            obj,actual=q.strict_json(folder/"reports"/(h+".json"))
            q.require(actual==h,"source report digest mismatch")
            reports[h]=obj
    q.bound_source_reports(aggregate,reports)
    evidence=sha((folder/"evidence.receipt").read_bytes())
    independent=sha((folder/"quality-review.receipt").read_bytes())
    graph_review=sha((folder/"graph-review.receipt").read_bytes())
    q.require(len({evidence,independent,graph_review})==3
              and review["human_review_receipt_sha256"]==graph_review,
              "separate bound graph-specific review receipt required")
    q.approval_gate(aggregate,aggregate_sha,approval,as_of=as_of,
                    evidence_sha256=evidence,human_review_sha256=independent)
    q.require(q.utc(approval["reviewed_at_utc"],"quality review time") <=
              q.utc(review["reviewed_at_utc"],"graph review time") <= as_of,
              "graph review is premature or future-dated")
    return {"scope":"graph_identity_candidate","publication":"not_performed",
            "candidate_eligible_for_manual_review":True}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed",choices=SEEDS,default=SEEDS[0])
    p.add_argument("--review-dir",type=Path,help="omit to print the preview fingerprint only")
    a=p.parse_args()
    try:
        data=projection(a.seed)
        if a.review_dir is None:
            print(visual_pin(data))
            return
        if subprocess.check_output(["git","status","--porcelain","--untracked-files=all"],cwd=ROOT).strip():
            raise ValueError("clean committed checkout is required for candidate validation")
        rev=subprocess.check_output(["git","rev-parse","HEAD"],text=True,cwd=ROOT).strip()
        print(verify(a.review_dir,data=data,current_sha=rev,as_of=datetime.now(timezone.utc))["publication"])
    except (TypeError,KeyError,ValueError,OSError,subprocess.SubprocessError) as e:
        p.exit(2,"graph review: "+str(e)+"\n")


if __name__=="__main__":
    main()
