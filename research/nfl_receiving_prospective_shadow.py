#!/usr/bin/env python3
"""NFL pre-kickoff receiving shadow, consuming existing archives; no network."""
import argparse
from collections import Counter
import csv
import gzip
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import io
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess

import nfl_receiving_opportunity_chain as chain

REPO_FILES = {
    "schedule_2026.json": "docs/nfl/data/schedule_2026.json",
    "frozen_pick_history_2026.csv.gz": "docs/nfl/data/frozen_pick_history_2026.csv.gz",
}
SOURCE_FILES = ("players.csv", "snap_counts_2026.csv", "stats_player_week_2026.csv",
                "stats_team_week_2026.csv")
ALL_FILES = tuple(REPO_FILES) + SOURCE_FILES
SCOPE = "NFL_RECEIVING_SHADOW_RECEIPT_V1"
TICKET_AGE = timedelta(hours=2)
SCHEDULE_AGE = timedelta(hours=48)
HORIZON = timedelta(hours=36)
MIN_KICKOFF_BUFFER = timedelta(minutes=5)
MAX_BYTES = 30 * 1024 * 1024
LOCKED_ARMS = {"long_chain": (),
               "recent_pass_volume_only": ("pass_volume",),
               "recent_target_share_only": ("target_share",),
               "recent_catch_rate_only": ("catch_rate",),
               "recent_yards_per_catch_only": ("yards_per_catch",),
               "recent_all": chain.STAGES}


class ShadowBlocked(Exception):
    """A non-sensitive fixed reason for refusing shadow evidence."""


def now_utc():
    return datetime.now(timezone.utc)


def instant(s):
    try:
        return chain.pinned.utc(s).astimezone(timezone.utc)
    except (AttributeError, TypeError, ValueError, OverflowError):
        raise ShadowBlocked("invalid_zoned_timestamp") from None


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def sha(data):
    return sha256(data).hexdigest()


def bounded_read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ShadowBlocked("missing_or_unsafe_input")
    with path.open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    return bounded_value(raw)


def bounded_value(raw):
    if not 0 < len(raw) <= MAX_BYTES:
        raise ShadowBlocked("missing_or_oversized_input")
    return raw


def git_archive(repo, ref="HEAD"):
    commit = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "--verify", ref + "^{commit}"],
                                     stderr=subprocess.DEVNULL, text=True).strip()
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ShadowBlocked("invalid_repo_commit")
    values = {n: bounded_value(subprocess.check_output(["git", "-C", str(repo), "show", f"{commit}:{p}"],
                                  stderr=subprocess.DEVNULL)) for n,p in REPO_FILES.items()}
    return commit, values


def private(path, repo):
    # Reject every possible Git checkout, not just the supplied repo.
    if path.is_symlink():
        raise ShadowBlocked("not_private_owner_directory")
    path = path.resolve(strict=True)
    if path == repo.resolve() or repo.resolve() in path.parents:
        raise ShadowBlocked("private_output_inside_git_checkout")
    if any((parent / ".git").is_file() or (parent / ".git" / "HEAD").is_file()
           for parent in (path, *path.parents)):
        raise ShadowBlocked("private_output_inside_git_checkout")
    st = path.stat()
    if not stat.S_ISDIR(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o700 or st.st_uid != os.getuid():
        raise ShadowBlocked("not_private_owner_directory")
    return path


def write_once(path, data):
    # A partial write is not a valid capture; link the completed inode only once.
    tmp = path.parent / (".shadow-" + secrets.token_hex(12))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(tmp, path, follow_symlinks=False)
    except FileExistsError:
        raise ShadowBlocked("capture_exists_no_overwrite") from None
    finally:
        tmp.unlink(missing_ok=True)


def rows(raw):
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))


def schedule(raw, at):
    obj = json.loads(raw)
    issued = instant(obj.get("generated_at"))
    if obj.get("season") != 2026 or issued > at or at-issued > SCHEDULE_AGE:
        raise ShadowBlocked("stale_or_invalid_schedule")
    games = {g["game_id"]: g for g in obj["games"]}
    if len(games) != len(obj["games"]):
        raise ShadowBlocked("ambiguous_schedule")
    desired = {gid:g for gid,g in games.items() if g.get("status")=="scheduled"
               and at + MIN_KICKOFF_BUFFER < instant(g["kickoff_utc"]) <= at + HORIZON}
    return games, desired


def exact_quotes(raw, desired, archive_cutoff):
    chosen = {}
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as archive, io.TextIOWrapper(archive,encoding="utf-8-sig") as text:
        for i,row in enumerate(csv.DictReader(text)):
            if i>=1_500_000:
                raise ShadowBlocked("frozen_archive_row_limit")
            gid, metric = row.get("game_id"), row.get("target")
            if gid not in desired or metric not in chain.MARKETS or row.get("odds_type") != "standard":
                continue
            game = desired[gid]
            when = instant(row.get("captured_at"))
            kick = instant(game["kickoff_utc"])
            who, club, opponent = row.get("player_id"), chain.pinned.team(row.get("team")), chain.pinned.team(row.get("opponent"))
            try:
                line = Decimal(row.get("line", ""))
                projection = float(row.get("proj", ""))
            except (InvalidOperation, TypeError, ValueError, OverflowError):
                raise ShadowBlocked("invalid_exact_frozen_quote") from None
            if (row.get("season") != "2026" or row.get("week") != str(game.get("week")) or
                    not isinstance(who,str) or not who.strip() or not club or not opponent or club==opponent or
                    {club,opponent}!={chain.pinned.team(game.get("home")),chain.pinned.team(game.get("away"))} or
                    when > archive_cutoff or when >= kick or not line.is_finite() or not math.isfinite(float(line)) or
                    float(line) < 0 or not math.isfinite(projection) or row.get("pick") not in ("More","Less")):
                raise ShadowBlocked("invalid_exact_frozen_quote")
            ident = gid, who, metric
            item = dict(game_id=gid,player_id=who,target=metric,odds_type="standard",team=club,opponent=opponent,
                        kickoff=kick.isoformat(),captured_at=when.isoformat(),line=str(line),
                        baseline_proj=projection,baseline_pick=row["pick"],quote_sha256=sha(canonical(row)))
            old = chosen.get(ident)
            if old and when == old[0] and item != old[1]:
                raise ShadowBlocked("conflicting_exact_frozen_quote")
            if not old or when > old[0]:
                chosen[ident] = when,item
    return [v[1] for _,v in sorted(chosen.items())]


def age_bounds(quotes, at):
    ages = [(at-instant(x["captured_at"])).total_seconds() for x in quotes]
    return dict(oldest_quote_age_hours=round(max(ages)/3600,2) if ages else None,
                newest_quote_age_hours=round(min(ages)/3600,2) if ages else None)


def preflight(repo_values, at):
    _, desired = schedule(repo_values["schedule_2026.json"], at)
    quotes = exact_quotes(repo_values["frozen_pick_history_2026.csv.gz"], desired, at)
    return dict(scope="NFL_RECEIVING_SHADOW_PREFLIGHT_ONLY", scheduled_games=len(desired),
                games_with_exact_quotes=len({x["game_id"] for x in quotes}),
                exact_standard_receiving_quotes=len(quotes), captured_forecasts=0, **age_bounds(quotes,at))


def receipt_for(commit, inputs, received):
    if set(inputs) != set(ALL_FILES) or not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ShadowBlocked("receipt_input_set_mismatch")
    return dict(scope=SCOPE, archive_data_commit=commit, received_at=received.isoformat(),
                sources={name:{"sha256":sha(data),"size":len(data)} for name,data in sorted(inputs.items())})


def verify_receipt(receipt, inputs, at):
    sealed = instant(receipt.get("received_at"))
    if receipt.get("scope") != SCOPE or not timedelta(0) <= at-sealed <= TICKET_AGE:
        raise ShadowBlocked("stale_or_future_receipt")
    if receipt != receipt_for(receipt.get("archive_data_commit",""),inputs,sealed):
        raise ShadowBlocked("receipt_hash_or_size_mismatch")
    return sealed


def capture_payload(receipt, inputs, at, bundle):
    received = verify_receipt(receipt, inputs, at)
    if not re.fullmatch(r"[a-f0-9]{64}", bundle):
        raise ShadowBlocked("invalid_model_bundle_digest")
    games, desired = schedule(inputs["schedule_2026.json"], at)
    quotes = exact_quotes(inputs["frozen_pick_history_2026.csv.gz"], desired, received)
    forecasts, blocked = [], Counter()
    if quotes:
        panels, team, _ = chain.coverage_rows(games, *(rows(inputs[n]) for n in SOURCE_FILES))
        for quote in quotes:
            # Input bytes arrived by 'received'; all finalized prior games have an extra eight-hour lag.
            # Use the actual shadow capture time, never pretend the shadow existed at the older line capture.
            feature, reason = chain.features(at, quote["game_id"],team.get(quote["team"],[]),
                                panels.get((quote["team"],quote["player_id"]),[]))
            if reason:
                blocked[reason] += 1
                continue
            long, short, a0, ar, yards = feature
            picks={}
            line=float(quote["line"])
            market=quote["target"]
            ix=chain.MARKETS.index(market)
            key=(quote["game_id"],quote["player_id"],quote["team"],at.isoformat())
            seed=int.from_bytes(sha256(repr(key).encode()).digest()[:8],"big")
            for arm, stages in LOCKED_ARMS.items():
                params={s:(short if s in stages else long)[s] for s in chain.STAGES}
                point=chain.expected(params)[market]
                simulations=chain.simulated(params, ar if "pass_volume" in stages else a0, yards, seed)
                values=[x[ix] for x in simulations]
                picks[arm]=dict(projected=point,
                    side="More" if point>line else "Less" if point<line else quote["baseline_pick"],
                    more_count=sum(v>line for v in values),push_count=sum(v==line for v in values),
                    less_count=sum(v<line for v in values))
            forecasts.append({**quote,"arms":picks})
    return dict(scope="NFL_RECEIVING_SHADOW_RESEARCH_ONLY", captured_at=at.isoformat(),model_bundle_sha256=bundle,
                archive_data_commit=receipt["archive_data_commit"], quote_scope="ARCHIVED_STANDARD_NOT_CURRENT_ODDS",
                source_receipt_sha256=sha(canonical(receipt)), forecast_draws=chain.DRAW_COUNT,
                aggregate=dict(scheduled_games=len(desired), exact_standard_receiving_quotes=len(quotes),
                               captured_forecasts=len(forecasts),gated=dict(blocked),
                               quoted_at_or_before_receipt=len(quotes), **age_bounds(quotes,at)),forecasts=forecasts)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo",type=Path,default=Path("."))
    roles=p.add_subparsers(dest="command",required=True)
    roles.add_parser("preflight")
    seal=roles.add_parser("seal")
    seal.add_argument("--source-dir",type=Path,required=True)
    seal.add_argument("--private-dir",type=Path,required=True)
    capture=roles.add_parser("capture")
    capture.add_argument("--receipt-dir",type=Path,required=True)
    args=p.parse_args(argv)
    try:
        if args.command=="preflight":
            code, values=git_archive(args.repo)
            print(canonical(preflight(values,now_utc())).decode().strip())
        elif args.command=="seal":
            inbox=private(args.source_dir,args.repo)
            root=private(args.private_dir,args.repo)
            stamp=now_utc()
            commit, values=git_archive(args.repo)
            meta=preflight(values,stamp)
            if not meta["exact_standard_receiving_quotes"]:
                print(canonical({**meta,"status":"NO_EXACT_LINES_NOT_SEALED"}).decode().strip())
                return 0
            values.update({n:bounded_read(inbox/n) for n in SOURCE_FILES})
            received=now_utc()
            data=receipt_for(commit,values,received)
            package=root/("nfl-receipt-"+received.strftime("%Y%m%dT%H%M%S.%fZ"))
            package.mkdir(mode=0o700)
            for name,raw in values.items():
                write_once(package/name,raw)
            write_once(package/"receipt.json",canonical(data))
            print(canonical({"status":"SEALED_PRIVATE","receipt":package.name,
                             "receipt_sha256":sha(canonical(data))}).decode().strip())
        else:
            folder=private(args.receipt_dir,args.repo)
            code_dir=Path(__file__).resolve().parent
            bundle=sha(canonical({name:sha(bounded_read(code_dir/name)) for name in
                       ("nfl_receiving_prospective_shadow.py","nfl_receiving_opportunity_chain.py",
                        "nfl_workload_challenger.py")}))
            raw={n:bounded_read(folder/n) for n in ALL_FILES}
            receipt=json.loads(bounded_read(folder/"receipt.json"))
            payload=capture_payload(receipt,raw,now_utc(),bundle)
            publish_at=now_utc()
            if any(instant(x["kickoff"]) <= publish_at + MIN_KICKOFF_BUFFER for x in payload["forecasts"]):
                raise ShadowBlocked("kickoff_safety_budget_elapsed")
            if payload["forecasts"]:
                data=canonical(payload)
                write_once(folder/"shadow_capture.json",data)
                print(canonical(dict(status="CAPTURED_PRIVATE",capture_sha256=sha(data),**payload["aggregate"])).decode().strip())
            else:
                print(canonical(dict(status="NO_ELIGIBLE_CANDIDATES_NOT_WRITTEN",**payload["aggregate"])).decode().strip())
    except ShadowBlocked as e:
        print(canonical({"status":"BLOCKED","reason":str(e)}).decode().strip())
        return 2
    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError, OverflowError):
        print('{"status":"BLOCKED","reason":"missing_invalid_or_unsafe_input"}')
        return 2
    return 0


if __name__=="__main__":
    raise SystemExit(main())
