"""Lossless local storage for original Goblin evidence; legacy JSON is read-only."""
import gzip
import io
import json
import os
import tempfile
from pathlib import Path

LEGACY = Path("data/goblin/frozen_evidence.json")
PACKED = LEGACY.with_suffix(".json.gz")
SCHEMA = "DAME_GOBLIN_FROZEN_EVIDENCE_V1"
COLLECTIONS = ("observations", "predictions", "display_versions", "settlements", "outcome_history")
MAX_GIT_BYTES = 85 * 1024**2


def validate(value):
    if (not isinstance(value, dict) or value.get("schema") != SCHEMA
            or any(not isinstance(value.get(key), list) for key in COLLECTIONS)):
        raise ValueError("Invalid Goblin evidence schema")
    return value


def load(root):
    packed = root / PACKED
    legacy = root / LEGACY
    if packed.exists():
        with gzip.open(packed, "rt", encoding="utf-8") as stream:
            return validate(json.load(stream))
    if legacy.exists():
        with legacy.open(encoding="utf-8") as stream:
            return validate(json.load(stream))
    raise FileNotFoundError("No Goblin evidence store")


def save(root, value, max_bytes=MAX_GIT_BYTES):
    validate(value)
    path = root / PACKED
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".goblin-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as raw:
            with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as packed:
                with io.TextIOWrapper(packed, encoding="utf-8", newline="\n") as stream:
                    json.dump(value, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                    stream.write("\n")
        if os.stat(tmp).st_size >= max_bytes:
            raise ValueError("Packed Goblin evidence exceeds the safe repository size")
        with gzip.open(tmp, "rt", encoding="utf-8") as stream:
            if validate(json.load(stream)) != value:
                raise ValueError("Goblin evidence failed the lossless round trip")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
