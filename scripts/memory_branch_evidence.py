"""Read-only proof for the dedicated orphaned intelligence memory branch."""
import re

ROOT_SHA="f198889a939b8bb4aedc1bea517b1b67aa737302"
LEGACY_REPORTS=frozenset({"latest.json","memory.json"})
CURRENT_REPORTS=LEGACY_REPORTS|{"orca_fleet.json"}

def verify_memory_branch(get,sha):
    if not isinstance(sha,str) or not re.fullmatch(r"[a-f0-9]{40}",sha):
        raise ValueError("Invalid memory branch commit")
    root=get("/git/commits/"+ROOT_SHA)
    if root.get("sha")!=ROOT_SHA or root.get("parents")!=[]:
        raise ValueError("Pinned orphan root unverified")
    commit=get("/git/commits/"+sha)
    if commit.get("sha")!=sha:
        raise ValueError("Memory commit mismatch")
    history=get("/compare/"+ROOT_SHA+"..."+sha,timeout=32)
    if (history.get("status") not in ("ahead","identical") or history.get("behind_by")!=0
            or history.get("merge_base_commit",{}).get("sha")!=ROOT_SHA):
        raise ValueError("Memory root ancestry unverified")
    tree_sha=commit["tree"]["sha"]
    if not re.fullmatch(r"[a-f0-9]{40}",tree_sha):
        raise ValueError("Invalid tree identity")
    tree=get("/git/trees/"+tree_sha)
    entries=tree.get("tree")
    if (tree.get("sha")!=tree_sha or tree.get("truncated") is not False
            or not isinstance(entries,list) or len(entries) not in (2,3)
            or frozenset(entry.get("path") for entry in entries) not in (LEGACY_REPORTS,CURRENT_REPORTS)
            or len({entry.get("path") for entry in entries})!=len(entries)
            or any(entry.get("mode")!="100644" or entry.get("type")!="blob"
                   or not re.fullmatch(r"[a-f0-9]{40}",entry.get("sha",""))
                   for entry in entries)):
        raise ValueError("Unexpected memory branch content")
    return {"divergence":"VERIFIED_ISOLATED_DATA_BRANCH","memory_root":ROOT_SHA,
            "memory_tree":tree_sha,"scope":"Pinned orphan root and exact allowed JSON report tree; no main divergence count"}
