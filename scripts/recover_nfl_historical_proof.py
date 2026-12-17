"""Recover only missing proof from identical original public NFL snapshots.

Do not create new picks, change a frozen value, change a grade, or infer an
event from names. Unrecoverable and conflicting records remain withheld.
"""
import argparse
from collections import Counter
import csv
import gzip
import io
import json
import os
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
# Original producer manifest history for the same historical date range.
# Only the already-published frozen schema and exact capture identities may
# leave the private relay. No raw snapshots or tokens are persisted.
PRIVATE_REFS = (
    "cae2d55c5b49323d834733dc0fcc97efc903c565",
    "97d990ce2e78e0ac77485e39bd0206bc0850ff4a",
    "bd17c0d4f809cda0e005d61c7b9e76c960b634bf",
    "5cc7b067f4d595143a9aedc1af5b25b9e7ab3168",
    "74887b91f5741dec64cf3773488267b2e3a7ef55",
    "1aebe9311e2c48610df8b1033f6227c39e70cc7a",
    "10d6ceed48c8ccf4bb13a1877113d20617e2a3b1",
    "43fcd2f6b519f2a11424871e871132d48c4ca1d5",
    "75b4d987fb9e5925fdaf459c4e4fc0497bfbac5c",
    "7cc1ca5d7a6f6c186e7f8a1f4329a9ffb482b7c7",
    "648eade9d73643c307dd61c15079773dfcb19aa5",
    "6329beb3a4e0d78e1aeda04fdacd46291529b196",
    "d6d2c1ff6864f3fee5f7ed5f811f03d412f0012a",
    "05a88c1bc971c90fa914dedb99ab159ebaa46fa1",
    "0346409c8adce1efec414bb6abbb47a736eeca9b",
    "7220154722cc75b65088bde0cb5e966bfd0f72cf",
    "3494db749adc73ae140f70bcdb151e1f97fef1f3",
    "830a706c902dbe00f2b47842ca720474fc470dc3",
    "6df6a5d83921f0ea118b832e8d5098797a8e9cfd",
    "bd5f057364d0a8428fa8398dc503f1de0c98f584",
    "8b40a1517adcceea1581cefab3dcbeb2f3ecfd8f",
    "c8e2ef9c6eefbd352d053d0282490ee0bcb2cfbe",
    "b1399fa3251a28651b63cc55030f7ad886472f38",
    "bac2dbd42cbb149ab9713f171b41c18b9453b2eb",
    "d2190ff3a06851772e059c4fbaffc3fb2befe086",
    "b3c2202a4d042351fec6a07986af540b2d5dba3c",
    "7299d030c7ef709ee93372d059f6210cbdc7d297",
    "735d2873807831f07278a7528e7a16144e3b87fb",
    "68c956ec820d9bb986d07f8ebb6a81ffa5408e1a",
    "cddb6a6150216deec4f2cb2f2579620a56ee6bc8",
    "0a447f2638df2c183dcca64e1b8fcfbcd451d3d5",
    "94433f152eec515ebcfdce9f1a3efcb291357821",
    "90c8796e54908d526af16f4796cf7c345e40d9a7",
    "f08277fd7bbd4d787b8ee2d90aa09ac8b46a1d09",
    "bdb4a87cb2495c5450295118ab66542f9be06932",
    "ea39c7fa06842f80c8e4260a16f03463c7699795",
    "d9494730bfa0f8a27c5d839ecebcd500ab4cfd0b",
    "d045f497ddf79bcd4afb8d5834f9741fc4455670",
    "33a878318ec5841f19d941b20b55d461744faf3a",
    "2f0a10d89c061c497fc0ca29f6195484c615e4c6",
    "85d915695fa20a799bca886508a7d9ebc5179d0f",
    "c7934683fb21d77df35adf3c876b7ea519d2654c",
    "f42ad3204cbcc6a2a0be168133fa07679925eba1",
    "8a9585926c6fa8fe2febede206d39833fe3fe8e2",
    "7c38096cff971c7d230ecb530c1e942cd16b84ef",
    "e4e9e0aa8f9a864349c0d521c1b8d03717b2f8ca",
    "e279fab37f7f80b941c385628f27ceae74b957f2",
    "3bc3d7c552893e5df7dff9b42c1d054d04f82342",
    "95c3350f9ae698b4b36047bcb6735e5f38b93b19",
    "896cf73d5d41941a0d7972f155ff81af5557a2cc",
    "305c7a8cfcedeff4bdddcd12745fbb0c24ee119f",
    "f969932ce972148f97e4a8149c10b479ca28e63f",
    "15a7364554aa19cbbec689efc9423081ff79ca6f",
    "cc9f47205865b043745e3db870b13b8259085ab5",
    "9f1eacd74d8c6828cc4adf9d1f0bbb006f42e0bd",
    "44f6053ad04e76d56fd584842762b412ff369269",
    "bfe3bed95b8697abcbb9519ef59711795b026f95",
    "6c7c8c442d4bf3d328340c2c8bb5cc26a2a695cf",
    "0cae9eed677a008fc91a188db9156692a954259b",
    "6543e43764023cf4e9f003ebcd7241deb6d8f104",
    "9c86ca6475b0bcb037553ce6d503ebecdda1a2f0",
    "1448bf44cfd1e2e0068c3f9e49e9d246722a2154",
    "7aa16082471c41f22d6234efaa4ea637a587b432",
    "dd0e5422c1bf0b75ffde046e197c6331da598864",
    "2c7cf4bf23455627c42cf2477072eb2bb79a98d6",
)
ORIGINAL_LEDGER_REF = "cc2396947501a545aed713353cd54154f5c94614"
ORIGINAL_LEDGER_PATH = "data/nfl/lines/pp_lines_2026.csv.gz"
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


def combined_fetcher(token, public_fetch=None, private_request=None):
    """Read immutable original producer snapshots with existing read-only relay."""
    if not token:
        raise ValueError("Private NFL historical read credential unavailable")
    if (len(set(PRIVATE_REFS))!=len(PRIVATE_REFS)
            or set(PRIVATE_REFS)&set(REFS)
            or not all(re.fullmatch(r"[a-f0-9]{40}", ref) for ref in PRIVATE_REFS)):
        raise ValueError("Invalid private historical source allowlist")
    if private_request is None:
        from sync_private_nfl_snapshot import request_bytes
        private_request=request_bytes
    public_fetch=public_fetch or fetcher()
    received=0
    def fetch(ref,name):
        nonlocal received
        if ref in REFS:
            return public_fetch(ref,name)
        if ref not in PRIVATE_REFS or (name!="latest_2026.json"
                and not re.fullmatch(r"latest_2026_\d{2}\.csv",name)):
            raise ValueError("Unapproved private historical source")
        blob=private_request(name,token,ref)
        if not isinstance(blob,bytes) or len(blob)>16*1024*1024 or received+len(blob)>320*1024*1024:
            raise ValueError("Private historical scan byte limit exceeded")
        received+=len(blob)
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


def original_ledger_rows(path):
    """Stream the private frozen ledger without writing any raw rows to disk."""
    path=Path(path)
    if path.stat().st_size>90*1024*1024:
        raise ValueError("Original ledger compressed size limit exceeded")
    total=0
    with gzip.open(path,"rb") as stream:
        def bounded_lines():
            nonlocal total
            while True:
                raw=stream.readline(1024*1024+1)
                if not raw:
                    break
                total+=len(raw)
                if len(raw)>1024*1024 or total>1536*1024*1024:
                    raise ValueError("Original ledger decompression limit exceeded")
                yield raw.decode("utf-8-sig" if total==len(raw) else "utf-8")
        reader=csv.DictReader(bounded_lines())
        if not reader.fieldnames or len(set(reader.fieldnames))!=len(reader.fieldnames) or not set(FIELDS).issubset(reader.fieldnames):
            raise ValueError("Original ledger missing frozen evidence fields")
        for i,row in enumerate(reader,1):
            if i>1_000_000 or None in row or any(row.get(k) is None for k in FIELDS):
                raise ValueError("Original ledger invalid or row limit exceeded")
            yield row

def scan_original_ledger(targets,schedule,rows,check=classify):
    """Original capture identity only; no approximate timestamp/float matching."""
    captures={r["captured_at"] for r in targets.values()}
    matches,conflicts={},set()
    pending=[]
    seen=exact=0
    def consume():
        if not pending:
            return
        states=check([r for _,r in pending],schedule)
        if len(states)!=len(pending):
            raise ValueError("Original ledger classification count mismatch")
        for (key,row),state in zip(pending,states):
            if state!="supported":
                continue
            prior=matches.get(key)
            if prior is not None and any(prior[k]!=row[k] for k in EVIDENCE_FIELDS):
                conflicts.add(key)
            matches[key]=row
        pending.clear()
    for row in rows:
        if row.get("captured_at") not in captures:
            continue
        seen+=1
        key=identity(row)
        if key not in targets or not valid_frozen(row,schedule):
            continue
        merged=exact_merge(targets[key],row)
        if merged is None:
            continue
        exact+=1
        pending.append((key,merged))
        if len(pending)>=500:
            consume()
    consume()
    return ({k:r for k,r in matches.items() if k not in conflicts},
            {"matching_capture_rows":seen,"exact_candidates":exact},len(conflicts))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--apply",action="store_true")
    mode=p.add_mutually_exclusive_group()
    mode.add_argument("--include-private",action="store_true",help="Scan pinned original producer snapshots through the read-only relay")
    mode.add_argument("--original-ledger",type=Path,help="Read pinned original frozen ledger from isolated checkout")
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
    if args.original_ledger:
        if os.environ.get("GITHUB_REPOSITORY")!="damiensandoval77-lang/Sports-Bot" or os.environ.get("GITHUB_REF")!="refs/heads/main":
            raise ValueError("Original ledger recovery requires trusted main")
        root=args.original_ledger.resolve().parents[3]
        if (args.original_ledger.resolve()!=root/ORIGINAL_LEDGER_PATH
                or subprocess.check_output(["git","-C",str(root),"rev-parse","HEAD"],text=True,timeout=30).strip()!=ORIGINAL_LEDGER_REF):
            raise ValueError("Original ledger is not the pinned private source")
        recovered,ledger_summary,conflicts=scan_original_ledger(targets,schedule,original_ledger_rows(args.original_ledger))
        report={"method":"EXACT_IMMUTABLE_ORIGINAL_LEDGER","withheld_before":len(targets),
                "source_commits_examined":1,"ledger_summary":ledger_summary,
                "proof_conflicts":conflicts,"supported_candidates":len(recovered),
                "applied":0,"provider_requests":0}
    else:
        if args.include_private:
            if os.environ.get("GITHUB_REPOSITORY")!="damiensandoval77-lang/Sports-Bot" or os.environ.get("GITHUB_REF")!="refs/heads/main":
                raise ValueError("Private historical recovery requires trusted main")
            refs=REFS+PRIVATE_REFS
            fetch=combined_fetcher(os.environ.get("NFL_PRIVATE_READ_TOKEN"))
        else:
            refs=REFS
            fetch=fetcher()
        recovered,searched,conflicts=scan(targets,schedule,fetch,refs=refs)
        report={"method":"EXACT_IMMUTABLE_ORIGINAL_AND_PUBLIC_SOURCE" if args.include_private else "EXACT_IMMUTABLE_PUBLIC_SOURCE_ONLY",
                "withheld_before":len(targets),"source_commits_examined":len(refs),
                "private_source_commits_examined":len(PRIVATE_REFS) if args.include_private else 0,
                "matching_capture_snapshots":searched,"proof_conflicts":conflicts,
                "supported_candidates":len(recovered),"applied":0,"provider_requests":0}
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
