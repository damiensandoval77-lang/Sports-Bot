"""Recover only missing proof from identical original public NFL snapshots.

Do not create new picks, change a frozen value, change a grade, or infer an
event from names. Unrecoverable and conflicting records remain withheld.
"""
import argparse
from collections import Counter
import csv
import io
import json
from pathlib import Path
import re
import subprocess

from reconcile_nfl_picks import (
    ROOT, ARCHIVE, GRADES, FIELDS, OUTPUT_FIELDS, EVIDENCE_FIELDS,
    KEY, normalize, read_csv, valid_frozen, write_csv_if_changed,
)

# Immutable, publicly published snapshot commits identified by the manifest
# history for Nov 14-24. A capture must also match the target row exactly.
REFS = (
    "af7772a2ca9c45367788e42b974df31e571de4bd",
    "51385bfb8f43f99c648301fd6ee8cbd9a05db368",
    "bbe14ea08a8873fefa845585ee2536996f898597",
    "6e366c59c6f12cc327132c6e56f1a4711451692a",
    "ad2ebd2cf4b3035cfeab9ecb054922106f51cb88",
    "7d7a6bfc5861f07b9502caa472e35011d67127a0",
    "ef5c9d32926eec4faad31b0b29eb777b04f76ae8",
    "edecac2f9c10ae38afc11b1de71dbe0f489a6518",
    "ce1c04217f2f25d3b681e5ad6f5f356d96d7ce4d",
    "119ee389e2481cfa5be9bf3c0f26e8825cffe231",
    "0f5ea3b8fa7cb0342b74d0729be5f0bcaeab4b67",
    "1e5383ca63efe476f7391d721b667b96c6907eb3",
    "d4455f94895dba347484439dc84d77fd02c2e902",
    "990af015e3565d90950135d7414e6162e3212bec",
    "9c8f2eaa433a562e3d8d12ee697ae1fd138dfcef",
    "dc434e5a5dc49cde67ff87abfe882e620729c5ba",
    "1167f2125e270a7daf8dd51cc89794e656638aab",
    "dfc6fcc345a2802b4bb013bc8e637fb449f64ed3",
    "b2ed9fcde18b3065e07bc40046b0f7928f3166ca",
    "c8161e298f77c2f5fc4ef964444b2aa09779505c",
    "7ea55fc6677ff0ed4bab35072f8f5f2b10868ceb",
)
BASE_FIELDS = tuple(k for k in FIELDS if k not in EVIDENCE_FIELDS)

def identity(row):
    row=normalize(row)
    return tuple(row[k] for k in KEY)

def exact_merge(original, receipt):
    a,b=normalize(original),normalize(receipt)
    if any(a[k]!=b[k] for k in BASE_FIELDS):
        return None
    if any(a[k] and b[k] and a[k]!=b[k] for k in EVIDENCE_FIELDS):
        return None
    out={**original,**{k:a[k] or b[k] for k in EVIDENCE_FIELDS}}
    return out if any(out[k]!=a[k] for k in EVIDENCE_FIELDS) else None

def classify(rows, schedule):
    # Use the production JS evidence predicate, not a second weaker validator.
    script="""const {proofGroup}=require('./scripts/export_nfl_standard_results.cjs');
const input=JSON.parse(require('fs').readFileSync(0,'utf8'));
console.log(JSON.stringify(input.map(x=>proofGroup(x.row,x.start))));"""
    output=subprocess.check_output(["node","-e",script],input=json.dumps([
        {"row":r,"start":schedule[r["game_id"]]["kickoff_utc"]} for r in rows
    ]),text=True,timeout=120)
    result=json.loads(output)
    if len(result)!=len(rows) or any(x not in ("legacy","withheld","supported") for x in result):
        raise ValueError("Unexpected proof classification")
    return result

def fetcher():
    if len(set(REFS))!=len(REFS) or not all(re.fullmatch(r"[a-f0-9]{40}", ref) for ref in REFS):
        raise ValueError("Historical source commit list contains invalid or duplicate IDs")
    received=0
    def fetch(ref,name):
        nonlocal received
        if ref not in REFS or (name!="latest_2026.json" and not re.fullmatch(r"latest_2026_\d{2}\.csv",name)):
            raise ValueError("Unapproved historical source")
        # Resolve the exact object via the authenticated origin checkout.
        # Fetch only the requested historical commit if not already present.
        if subprocess.run(["git","cat-file","-e",ref+"^{commit}"],capture_output=True).returncode:
            subprocess.run(["git","fetch","--no-tags","--depth=1","origin",ref],
                           check=True,capture_output=True,timeout=120)
        obj=ref+":docs/nfl/data/"+name
        size=int(subprocess.check_output(["git","cat-file","-s",obj],timeout=30))
        if size>16*1024*1024 or received+size>320*1024*1024:
            raise ValueError("Historical scan byte limit exceeded")
        blob=subprocess.check_output(["git","show",obj],timeout=30)
        if len(blob)!=size:
            raise ValueError("Historical object size mismatch")
        received+=len(blob)
        if len(blob)>16*1024*1024 or received>320*1024*1024:
            raise ValueError("Historical scan byte limit exceeded")
        return blob
    return fetch

def scan(targets, schedule, fetch, refs=REFS, check=classify):
    matches={}
    conflicts=set()
    searched=[]
    captures={r["captured_at"] for r in targets.values()}
    for ref in refs:
        m=json.loads(fetch(ref,"latest_2026.json"))
        if m.get("season")!=2026:
            raise ValueError("Wrong historical season")
        capture=m.get("captured_at")
        if capture not in captures:
            continue
        files=m.get("files")
        if not isinstance(files,list) or not files or len(files)>100 or len(set(files))!=len(files):
            raise ValueError("Invalid historical manifest")
        found=[]
        total=0
        for filename in files:
            if not re.fullmatch(r"latest_2026_\d{2}\.csv",filename):
                raise ValueError("Invalid historical chunk")
            rows=list(csv.DictReader(io.StringIO(fetch(ref,filename).decode("utf-8-sig"))))
            total+=len(rows)
            for r in rows:
                if r.get("captured_at")!=capture:
                    raise ValueError("Historical manifest timestamp mismatch")
                key=identity(r)
                if key in targets and valid_frozen(r,schedule):
                    merged=exact_merge(targets[key],r)
                    if merged is not None:
                        found.append((key,merged))
        if total!=m.get("rows"):
            raise ValueError("Historical manifest row count mismatch")
        searched.append({"commit":ref,"capture":capture,"rows":total,"exact_candidates":len(found)})
        states=check([r for _,r in found],schedule) if found else []
        for (key,r),state in zip(found,states):
            if state!="supported":
                continue
            prior=matches.get(key)
            if prior is not None and any(prior[k]!=r[k] for k in EVIDENCE_FIELDS):
                conflicts.add(key)
            matches[key]=r
    return {k:r for k,r in matches.items() if k not in conflicts},searched,len(conflicts)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--apply",action="store_true")
    args=p.parse_args()
    schedule={g["game_id"]:g for g in json.loads((ROOT/"schedule_2026.json").read_text())["games"]}
    graded=read_csv(GRADES)
    eligible=[r for r in graded if r.get("odds_type")=="standard"
              and r.get("grade_status")=="graded" and r.get("result") in ("More","Less")
              and r.get("won") in ("0","1") and valid_frozen(r,schedule)]
    targets={identity(r):r for r,s in zip(eligible,classify(eligible,schedule)) if s=="withheld"}
    summary=json.loads((ROOT/"standard_results_breakdown_2026.json").read_text())
    expected=sum(r.get("withheld",0) for r in summary["rows"])
    if summary.get("status")!="verified" or len(targets)!=expected:
        raise ValueError("Historical withheld set does not match published evidence count")
    recovered,searched,conflicts=scan(targets,schedule,fetcher())
    report={"method":"EXACT_IMMUTABLE_PUBLIC_SOURCE_ONLY","withheld_before":len(targets),
            "source_commits_examined":len(REFS),"matching_capture_snapshots":searched,
            "proof_conflicts":conflicts,"supported_candidates":len(recovered),
            "applied":0,"provider_requests":0}
    # Only apply to a record that is present, identical, and conflict-free in
    # both the immutable archive and the official grade. Never change outcomes.
    if args.apply and recovered:
        history=read_csv(ARCHIVE)
        hist_indices={}
        for i,r in enumerate(history):
            k=identity(r)
            if k in recovered:
                if k in hist_indices:
                    raise ValueError("Duplicate target archive identity")
                hist_indices[k]=i
        accepted={}
        for k,r in recovered.items():
            if k not in hist_indices:
                continue
            i=hist_indices[k]
            m=exact_merge(history[i],r)
            if m is None or any(m[f]!=r[f] for f in EVIDENCE_FIELDS):
                continue
            accepted[k]=(i,m)
        if accepted:
            for k,(i,row) in accepted.items():
                history[i]=row
            count=0
            for i,r in enumerate(graded):
                k=identity(r)
                if k in accepted:
                    m=exact_merge(r,recovered[k])
                    if m is None:
                        raise ValueError("Grade changed since candidate selection")
                    graded[i]=m
                    count+=1
            if count!=len(accepted):
                raise ValueError("Grade identity multiplicity mismatch")
            if any(s!="supported" for s in classify([r for _,r in accepted.values()],schedule)):
                raise ValueError("Recovered archive evidence failed production validator")
            write_csv_if_changed(ARCHIVE,history,FIELDS)
            write_csv_if_changed(GRADES,graded,OUTPUT_FIELDS)
            subprocess.run(["node","scripts/export_nfl_standard_results.cjs"],check=True)
            final=json.loads((ROOT/"standard_results_breakdown_2026.json").read_text())
            after=sum(r.get("withheld",0) for r in final["rows"])
            if final.get("status")!="verified" or expected-after!=count:
                raise ValueError("Recovered evidence count failed independent summary validation")
            report["applied"]=count
            report["withheld_after"]=after
    report.setdefault("withheld_after",expected)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
    print(json.dumps(report,sort_keys=True))

if __name__=="__main__":
    main()
