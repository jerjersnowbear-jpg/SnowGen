"""Offline workspace snapshots. Stop every SnowGen process before use."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile

MANIFEST = "snapshot.json"

def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def inventory(root):
    result = {}
    for p in sorted(root.rglob("*")):
        if p.is_symlink() or not (p.is_dir() or p.is_file()):
            raise ValueError("Unsupported workspace entry: " + str(p))
        if p.is_file():
            result[p.relative_to(root).as_posix()] = digest(p)
    return result

def check_db(root):
    db = root / "studio.db"
    if not db.is_file():
        raise ValueError("Missing studio.db")
    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as conn:
        if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Database integrity check failed")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"projects", "jobs"} <= tables:
            raise ValueError("Not a SnowGen database")

def transfer(source, destination, restore=False):
    source, destination = Path(source).absolute(), Path(destination).absolute()
    if source.is_symlink() or destination.is_symlink():
        raise ValueError("Symlink roots are not supported")
    source, destination = source.resolve(), destination.resolve()
    if not source.is_dir() or destination.exists():
        raise ValueError("Source must exist and destination must not exist")
    if source in destination.parents or destination in source.parents:
        raise ValueError("Source and destination must be separate")
    if not destination.parent.is_dir():
        raise ValueError("Destination parent must exist")
    before = inventory(source)
    if restore:
        manifest = json.loads((source / MANIFEST).read_text(encoding="utf-8"))
        expected = {k[5:]: v for k, v in before.items() if k.startswith("data/")}
        if manifest != {"version": 1, "files": expected}:
            raise ValueError("Snapshot checksum mismatch")
        if set(before) != {MANIFEST} | {"data/" + k for k in expected}:
            raise ValueError("Unexpected snapshot entries")
        payload = source / "data"
    else:
        payload = source
    # A stopped workspace should not have an active WAL or rollback journal.
    if any((payload / ("studio.db" + suffix)).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("Database sidecars present; stop SnowGen cleanly first")
    check_db(payload)
    with tempfile.TemporaryDirectory(prefix=".snowgen-", dir=destination.parent) as temp:
        stage = Path(temp) / "snapshot"
        target = stage if restore else stage / "data"
        shutil.copytree(payload, target)
        copied = inventory(target)
        expected = expected if restore else before
        if copied != expected or inventory(source) != before:
            raise ValueError("Source changed during copy or checksum mismatch")
        check_db(target)
        if not restore:
            (stage / MANIFEST).write_text(json.dumps({"version": 1, "files": copied}, indent=2), encoding="utf-8")
        if destination.exists():
            raise ValueError("Destination already exists")
        # Reserve destination atomically; never replace an existing workspace.
        destination.mkdir(mode=0o700)
        try:
            for item in stage.iterdir():
                os.rename(item, destination / item.name)
        except BaseException:
            shutil.rmtree(destination)
            raise
    return destination

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["backup", "restore"])
    parser.add_argument("source")
    parser.add_argument("destination")
    args = parser.parse_args()
    try:
        print(transfer(args.source, args.destination, args.operation == "restore"))
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Recovery failed: {exc}\n")

if __name__ == "__main__":
    main()
