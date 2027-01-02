#!/usr/bin/env python3
"""Validate prospective workload or score manually captured licensed packets."""
import argparse, json
from pathlib import Path
from food_eval.comparator import ARMS, report, review_index, validate_capture, validate_schedule
from food_eval.contracts import Invalid,digest

DEFAULT=Path(__file__).resolve().parents[1]/"evals/food/comparator-v1/manifest.json"

def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path else []

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("validate","plan","blind-index","report"))
    p.add_argument("--manifest",type=Path,default=DEFAULT)
    p.add_argument("--split",choices=("shakedown","pilot","full"),default="pilot")
    p.add_argument("--captures",type=Path);p.add_argument("--judgments",type=Path)
    p.add_argument("--references",type=Path)
    p.add_argument("--blind-key-file",type=Path,help="private 32+ byte coordinator key, never committed")
    p.add_argument("--arms",nargs="+",choices=ARMS,default=list(ARMS))
    a=p.parse_args()
    try:
        cases=validate_schedule(json.loads(a.manifest.read_text()))
        if a.action=="validate": result=dict(scope="public_prospective_not_sealed",cases=len(cases),sha256=digest(cases))
        elif a.action=="plan": result=dict(scope="public_prospective_not_sealed",cases=[r for r in cases if r["split"]==a.split],arms=a.arms)
        elif a.action=="blind-index":
            if not a.blind_key_file: raise Invalid("private --blind-key-file required")
            rows=lines(a.captures);selected={c["case_id"]:c for c in cases if c["split"]==a.split};seen=set()
            for row in rows:
                pair=row.get("case_id"),row.get("arm")
                if pair in seen or pair[0] not in selected or pair[1] not in a.arms: raise Invalid("duplicate/out-of-plan attempt")
                validate_capture(row,selected[pair[0]]);seen.add(pair)
            result=review_index(rows,selected,a.blind_key_file.read_bytes())
        else: result=report(cases,lines(a.captures),lines(a.judgments),arms=a.arms,split=a.split,references=lines(a.references),
                            key=a.blind_key_file.read_bytes() if a.blind_key_file else None)
    except (Invalid,OSError,ValueError) as e: p.exit(2,f"comparator: {e}\n")
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
if __name__=="__main__":main()
