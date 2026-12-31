"""Consistent local DB snapshot using SQLite's online backup API; no upload or media copy."""
import argparse
import os
from pathlib import Path
import sqlite3

def backup(source, destination):
    src, dst = Path(source).resolve(), Path(destination).resolve()
    if not src.is_file() or src == dst or dst.exists():
        raise ValueError("Provide an existing DB and a new, separate destination")
    # Exclusive create with owner-only permissions before SQLite opens the file.
    fd = os.open(dst, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        with sqlite3.connect(src.as_uri() + "?mode=ro", uri=True) as conn, sqlite3.connect(dst) as out:
            conn.backup(out)
            if out.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Backup integrity check failed")
    except Exception:
        dst.unlink(missing_ok=True)
        raise
    return dst

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source"); parser.add_argument("destination")
    args = parser.parse_args()
    print(backup(args.source, args.destination))
