"""Safely mirror frozen NFL pregame snapshots from the owner's private repo.

Requires a fine-grained GitHub token with ONLY Contents:read access to
damiensandoval77-lang/Nfl-Bot. Token is GitHub Actions secret, NEVER written
to logs, files, Pages, or browser code. No token: fail visibly, keep old board.
"""
import base64
import csv
import io
import json
import os
import re
import tempfile
import urllib.request
import urllib.error
from datetime import datetime,timezone
from pathlib import Path
from nfl_quote_only import build_quote_only, COVERAGE_FILENAME, FILENAME as QUOTE_ONLY_FILENAME
from recent_catch_rate_receipt import valid_point_only, METHOD

SOURCE_REPO="damiensandoval77-lang/Nfl-Bot"
YEAR=2026
DEST=Path("docs/nfl/data")
REQUIRED={"captured_at","game_id","player_id","target","line",
          "projection_id","pick","model_pct"}
SAFE=re.compile(r"^latest_2026_\d{2}\.csv$")

class PrivateAccessRejected(Exception):
    """Non-retryable authorization or repository access rejection."""

def github_json(url, token):
    req=urllib.request.Request(url,headers={
        "Authorization":"Bearer "+token,
        "Accept":"application/vnd.github+json",
        "User-Agent":"DamesPicks-NFL-Private-Snapshot-Relay",
        "X-GitHub-Api-Version":"2022-11-28"})
    try:
        with urllib.request.urlopen(req,timeout=35) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code in (401,403,404):
            raise PrivateAccessRejected(
                f"Private NFL source HTTP {exc.code}; verify approved read-only repository access") from None
        raise

def resolve_source_commit(token):
    data=github_json(f"https://api.github.com/repos/{SOURCE_REPO}/git/ref/heads/main",token)
    obj=data.get("object",{})
    sha=obj.get("sha","")
    if obj.get("type")!="commit" or not re.fullmatch(r"[0-9a-f]{40}",sha):
        raise ValueError("Private NFL source did not resolve to a valid commit")
    return sha

def request_bytes(relative, token, source_commit):
    if not re.fullmatch(r"[0-9a-f]{40}",source_commit):
        raise ValueError("Invalid pinned source commit")
    if relative not in (f"latest_{YEAR}.json", COVERAGE_FILENAME) and not SAFE.fullmatch(relative):
        raise ValueError("Unsafe private NFL file name")
    url=f"https://api.github.com/repos/{SOURCE_REPO}/contents/docs/data/{relative}?ref={source_commit}"
    data=github_json(url,token)
    encoded=data.get("content")
    if not encoded and data.get("sha"):
        sha=data["sha"]
        if not re.fullmatch(r"[0-9a-f]{40}",sha):
            raise ValueError("Invalid private NFL blob identity")
        data=github_json(f"https://api.github.com/repos/{SOURCE_REPO}/git/blobs/{sha}",token)
        encoded=data.get("content")
    if not encoded or data.get("encoding")!="base64":
        raise ValueError(f"No readable file bytes from private NFL snapshot: {relative}")
    return base64.b64decode(encoded)


def timestamp(value):
    try:
        date=datetime.fromisoformat(value.replace("Z","+00:00"))
        return date.astimezone(timezone.utc) if date.tzinfo else None
    except (ValueError,TypeError,AttributeError):return None

def validate_payload(manifest,content):
    if manifest.get("season")!=YEAR:
        raise ValueError("Private NFL manifest has wrong season")
    files=manifest.get("files")
    if not isinstance(files,list) or not files or len(files)>40 or len(set(files))!=len(files):
        raise ValueError("Incomplete/duplicated NFL chunk manifest")
    if any(not SAFE.fullmatch(name) for name in files):
        raise ValueError("Unsafe file name in private manifest")
    capture=timestamp(manifest.get("captured_at"))
    if not capture:raise ValueError("Invalid private NFL snapshot capture timestamp")
    if set(files)!=set(content):raise ValueError("NFL snapshot chunk set incomplete")
    total=0
    game_ids=set()
    for name in files:
        try:
            text=content[name].decode("utf-8-sig")
        except (UnicodeError,AttributeError):
            raise ValueError("Non-UTF8 NFL line chunk")
        reader=csv.DictReader(io.StringIO(text))
        if not reader.fieldnames or not REQUIRED.issubset(reader.fieldnames):
            raise ValueError(f"Missing NFL frozen prop fields in {name}")
        rows=list(reader)
        if not rows:raise ValueError("Zero-row NFL chunk")
        if len(rows)>250:raise ValueError("NFL chunk exceeds 250-line limit")
        for row in rows:
            if row["captured_at"]!=manifest["captured_at"]:
                raise ValueError("Mixed timestamps in frozen NFL capture")
            if not all(row.get(k) for k in ("game_id","player_id","target","projection_id")):
                raise ValueError("Blank NFL frozen prediction identity")
            if row["pick"] not in ("More","Less"):
                raise ValueError("Invalid frozen betting side")
            try:
                line=float(row["line"])
                try: method=json.loads(row.get("matchup_evidence") or "{}").get("method")
                except (ValueError,TypeError,AttributeError): method=None
                valid_model=valid_point_only(row) if method==METHOD else 0<=float(row["model_pct"])<=100
                if not (-1e9<line<1e9 and valid_model):
                    raise ValueError()
            except (ValueError,TypeError):
                raise ValueError("Invalid frozen line or confidence")
            game_ids.add(row["game_id"])
        total+=len(rows)
    if total!=manifest.get("rows") or total<5:
        raise ValueError(f"Incomplete private NFL capture: {total} vs {manifest.get('rows')}")
    if not game_ids:raise ValueError("No games represented by private odds snapshot")
    return total

def newer_health_metadata(local, incoming, now):
    """Accept a later audit of the same frozen capture, never a new prediction."""
    old=local.get("pipeline_health") or {}
    audit=incoming.get("pipeline_health")
    health=incoming.get("health")
    if not isinstance(audit,dict) or not isinstance(health,dict):return None
    checked=timestamp(audit.get("checked_at"))
    previous=timestamp(old.get("checked_at")) if isinstance(old,dict) else None
    capture=timestamp(local.get("captured_at"))
    if (not checked or not capture or not capture<=checked<=now or
        (previous and checked<=previous) or
        timestamp(audit.get("latest_capture"))!=capture or
        timestamp(health.get("captured_at"))!=capture or
        type(health.get("rows")) is not int or health["rows"]!=local.get("rows")):
        return None
    return dict(local,health=health,pipeline_health=audit)


def sync(fetch, dest=DEST, source_commit=None, now=None):
    now=now or datetime.now(timezone.utc)
    manifest=json.loads(fetch(f"latest_{YEAR}.json").decode("utf-8"))
    capture=timestamp(manifest.get("captured_at"))
    if not capture or capture>now:
        raise ValueError("Invalid or future private NFL capture; preserve frozen snapshot")
    filenames=manifest.get("files",[])
    if not isinstance(filenames,list) or not filenames or len(filenames)>40:
        raise ValueError("Invalid manifest; not downloading anything")
    if any(not isinstance(x,str) or not SAFE.fullmatch(x) for x in filenames):
        raise ValueError("Unsafe chunk names")
    existing=Path(dest)/f"latest_{YEAR}.json"
    quote_path=Path(dest)/QUOTE_ONLY_FILENAME

    def quote_export(blobs):
        # Every fetch is bound to the same immutable private commit by main().
        # The receipt and modeled chunks must also share the exact capture.
        coverage=json.loads(fetch(COVERAGE_FILENAME).decode("utf-8"))
        schedule_path=Path(dest)/f"schedule_{YEAR}.json"
        schedule=json.loads(schedule_path.read_text(encoding="utf-8")) if schedule_path.exists() else {}
        previous=json.loads(quote_path.read_text(encoding="utf-8")) if quote_path.exists() else None
        quotes=build_quote_only(manifest,blobs,coverage,schedule,source_commit,previous)
        return json.dumps(quotes,sort_keys=True,indent=2)+"\n"

    local=None
    complete=False
    if existing.exists():
        try:
            local=json.loads(existing.read_text(encoding="utf-8"))
            old_time=timestamp(local.get("captured_at"))
            new_time=timestamp(manifest.get("captured_at"))
            if old_time and new_time and old_time>=new_time:
                # Check the actual existing CSVs too: a corrupt/incomplete
                # local transfer at the same timestamp must be repairable.
                local_files=local.get("files",[])
                complete=bool(local_files) and all(
                    isinstance(name,str) and SAFE.fullmatch(name) and
                    (Path(dest)/name).exists() for name in local_files)
                if complete:
                    try:
                        local_data={name:(Path(dest)/name).read_bytes() for name in local_files}
                        validate_payload(local,local_data)
                    except (OSError,ValueError,UnicodeError):
                        complete=False
        except (OSError,ValueError,TypeError):
            complete=False
    if complete:
        if old_time==new_time:
            # Equal capture timestamps do not imply equal data. A later health
            # check must retain the exact frozen manifest and source CSV bytes.
            immutable=lambda value:{k:v for k,v in value.items() if k not in ("health","pipeline_health")}
            if immutable(local)!=immutable(manifest):
                raise ValueError("Same-capture private NFL manifest changed; preserve frozen snapshot")
            updated=newer_health_metadata(local,manifest,now)
            if updated is not None:
                source_blobs={name:fetch(name) for name in filenames}
                validate_payload(manifest,source_blobs)
                if source_blobs!=local_data:
                    raise ValueError("Same-capture private NFL chunks changed; preserve frozen snapshot")
            quotes=quote_export(local_data)
            quote_changed=not quote_path.exists() or quote_path.read_text(encoding="utf-8")!=quotes
            if quote_changed or updated is not None:
                with tempfile.TemporaryDirectory(prefix="private-nfl-metadata-",dir=str(dest)) as folder:
                    stage=Path(folder)
                    if quote_changed:
                        (stage/QUOTE_ONLY_FILENAME).write_text(quotes,encoding="utf-8")
                    if updated is not None:
                        (stage/existing.name).write_text(json.dumps(updated,indent=2)+"\n",encoding="utf-8")
                    if quote_changed:os.replace(stage/QUOTE_ONLY_FILENAME,quote_path)
                    if updated is not None:os.replace(stage/existing.name,existing)
                reason=("health_and_quote_refresh" if quote_changed else "health_metadata_refresh") if updated is not None else "quote_only_refresh"
                print("Refreshed verified NFL audit/quote metadata; frozen predictions unchanged")
                return {"changed":True,"rows":local.get("rows",0),"reason":reason}
        print("Published NFL odds are already as recent as the private snapshot; no overwrite")
        return {"changed":False,"rows":local.get("rows",0),"reason":"already_current"}
    blobs={name:fetch(name) for name in filenames}
    total=validate_payload(manifest,blobs)
    quotes=quote_export(blobs)
    dest=Path(dest)
    dest.mkdir(parents=True,exist_ok=True)
    # Archive the currently published snapshot before replacing any chunks.
    # The post-sync reconciliation alone cannot recover a rotated source.
    if existing.exists() and (dest/"schedule_2026.json").exists():
        from reconcile_nfl_picks import run as archive_snapshot
        archive_snapshot(dest)
    with tempfile.TemporaryDirectory(prefix="private-nfl-sync-",dir=str(dest)) as folder:
        stage=Path(folder)
        for name,raw in blobs.items():
            (stage/name).write_bytes(raw)
        (stage/f"latest_{YEAR}.json").write_text(
            json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
        (stage/QUOTE_ONLY_FILENAME).write_text(quotes,encoding="utf-8")
        for name in filenames:
            os.replace(stage/name,dest/name)
        os.replace(stage/QUOTE_ONLY_FILENAME,quote_path)
        # Write manifest last; the last good manifest remains intact on
        # download/validation failure.
        os.replace(stage/f"latest_{YEAR}.json",existing)
    print(f"Synced {total} validated, time-frozen NFL lines in {len(filenames)} chunks")
    return {"changed":True,"rows":total,"reason":"new_verified_snapshot"}

if __name__=="__main__":
    token=os.environ.get("NFL_PRIVATE_READ_TOKEN","")
    if not token:
        print("NFL_PRIVATE_READ_TOKEN secret not configured; preserve existing data.")
        raise SystemExit(78)
    try:
        source_commit=resolve_source_commit(token)
        print("Pinned private NFL source commit:",source_commit)
        result=sync(lambda name:request_bytes(name,token,source_commit),source_commit=source_commit)
        print("NFL relay result:",result["reason"],"rows:",result["rows"])
    except PrivateAccessRejected as exc:
        print(str(exc))
        raise SystemExit(78) from None
