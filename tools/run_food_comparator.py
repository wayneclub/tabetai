#!/usr/bin/env python3
"""Validate prospective workload or score manually captured licensed packets."""
import argparse
import json
from pathlib import Path
from food_eval import host_comparator as host
from food_eval import host_protocol as protocol
from food_eval.comparator import ARMS, report, review_index, validate_capture, validate_schedule
from food_eval.contracts import Invalid, digest

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT/"evals/food/comparator-v1/manifest.json"
HOST_DEFAULT = ROOT/"evals/food/comparator-v2/manifest.json"


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path else []


def host_action(a, manifest):
    if a.arms is not None and tuple(a.arms)!=protocol.ARMS:
        raise Invalid("host-v2 always compares the two preregistered arms")
    if a.action=="validate":
        cases=protocol.validate_manifest(manifest)
        return dict(schema=protocol.SCHEMA,scope=manifest["scope"],cases=len(cases),
                    sha256=manifest["case_sha256"])
    if a.action=="plan":
        return protocol.plan(manifest,a.split)
    captures=lines(a.captures)
    references=lines(a.references)
    registration=json.loads(a.registration.read_text()) if a.registration else None
    key=a.blind_key_file.read_bytes() if a.blind_key_file else None
    kwargs=dict(reference_dir=a.reference_dir,registration_pin=a.registration_sha256,trace_dir=a.trace_dir)
    if a.action in ("blind-index","blind-packets","register"):
        selected,_,attempts=protocol.validate_run(manifest,a.split,registration,references,captures,**kwargs)
        if a.action=="register":
            if registration is None or captures:
                raise Invalid("register requires a frozen registration without captures")
            return dict(schema=protocol.SCHEMA,scope=manifest["scope"],registration_sha256=digest(registration),
                        workload_sha256=manifest["case_sha256"],planned_cases=len(selected))
        if not key:
            raise Invalid("private --blind-key-file required")
        packets=protocol.blind_packets(attempts.values(),selected,key,a.packet_dir)
        if a.action=="blind-index":
            return [{k:p[k] for k in ("blind_id","case_id","prompt","packet_sha256")} for p in packets]
        return packets
    return host.report(manifest,captures,lines(a.judgments),split=a.split,registration=registration,
                       references=references,key=key,packet_dir=a.packet_dir,**kwargs)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("validate","plan","blind-index","report","register","blind-packets"))
    p.add_argument("--protocol",choices=("v1","host-v2"),default="v1")
    p.add_argument("--manifest",type=Path)
    p.add_argument("--split",choices=("shakedown","pilot","full"),default="pilot")
    p.add_argument("--captures",type=Path);p.add_argument("--judgments",type=Path)
    p.add_argument("--references",type=Path)
    p.add_argument("--registration",type=Path)
    p.add_argument("--registration-sha256",help="digest independently archived before attempts")
    p.add_argument("--reference-dir",type=Path,help="private reference packets, named by canonical digest")
    p.add_argument("--trace-dir",type=Path,help="private execution trace receipts, named by canonical digest")
    p.add_argument("--packet-dir",type=Path,help="private neutral answer packets, named by canonical digest")
    p.add_argument("--blind-key-file",type=Path,help="private 32+ byte coordinator key, never committed")
    p.add_argument("--arms",nargs="+",choices=(*ARMS,*protocol.ARMS))
    a=p.parse_args()
    try:
        if a.protocol=="host-v2":
            result=host_action(a,json.loads((a.manifest or HOST_DEFAULT).read_text()))
        else:
            if a.action in ("register","blind-packets") or (a.arms and not set(a.arms)<=set(ARMS)):
                raise Invalid("host-v2 action or arm requires --protocol host-v2")
            arms=a.arms or list(ARMS)
            cases=validate_schedule(json.loads((a.manifest or DEFAULT).read_text()))
            if a.action=="validate": result=dict(scope="public_prospective_not_sealed",cases=len(cases),sha256=digest(cases))
            elif a.action=="plan": result=dict(scope="public_prospective_not_sealed",cases=[r for r in cases if r["split"]==a.split],arms=arms)
            elif a.action=="blind-index":
                if not a.blind_key_file: raise Invalid("private --blind-key-file required")
                rows=lines(a.captures);selected={c["case_id"]:c for c in cases if c["split"]==a.split};seen=set()
                for row in rows:
                    pair=row.get("case_id"),row.get("arm")
                    if pair in seen or pair[0] not in selected or pair[1] not in arms: raise Invalid("duplicate/out-of-plan attempt")
                    validate_capture(row,selected[pair[0]]);seen.add(pair)
                result=review_index(rows,selected,a.blind_key_file.read_bytes())
            else: result=report(cases,lines(a.captures),lines(a.judgments),arms=arms,split=a.split,references=lines(a.references),
                                key=a.blind_key_file.read_bytes() if a.blind_key_file else None)
    except (Invalid,OSError,ValueError) as e: p.exit(2,f"comparator: {e}\n")
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))


if __name__=="__main__":
    main()
