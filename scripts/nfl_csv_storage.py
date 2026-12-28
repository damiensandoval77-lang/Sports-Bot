"Lossless NFL CSV storage. Logical hashes address decompressed bytes."
from pathlib import Path
import gzip
import hashlib

COMPRESSIBLE = frozenset({'frozen_pick_history_2026.csv','pp_graded_2026.csv'})

def stored_csv(path):
    path = Path(path)
    zipped = path.with_suffix(path.suffix + '.gz')
    if path.name in COMPRESSIBLE and zipped.is_file():
        if path.exists():
            raise ValueError('Ambiguous NFL archive: both plain and gzip exist' if path.name == 'frozen_pick_history_2026.csv' else 'Ambiguous NFL CSV: both plain and gzip exist')
        return zipped
    return path

def open_csv(path, binary=False):
    actual = stored_csv(path)
    if binary:
        return gzip.open(actual, 'rb') if actual.suffix == '.gz' else actual.open('rb')
    return gzip.open(actual, 'rt', encoding='utf-8', newline='') if actual.suffix == '.gz' else actual.open('r', encoding='utf-8', newline='')

def logical_sha256(path):
    with open_csv(path, binary=True) as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()
