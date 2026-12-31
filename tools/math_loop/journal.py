"""Checksummed project journal. One committed append is the unit of recovery."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import time
from threading import local
from contextlib import contextmanager

from tools.claim_ledger import routes


def require(condition, why):
    if not condition:
        raise ValueError(why)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def decode(text):
    def invalid(value):
        raise ValueError(f"invalid JSON number: {value}")
    return json.loads(text, object_pairs_hook=routes.unique_keys, parse_constant=invalid)


def digest(value):
    return hashlib.sha256(encode(value).encode("utf-8")).hexdigest()


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[\w.-]{1,100}", value)
            and value not in (".", ".."), "invalid run ID")
    return value


def atomic(path: Path, text: str):
    data = text.encode("utf-8")
    if path.is_file() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class Journal:
    """Use SQLite's writer lock across processes, including on Windows.

    Retain a separate length and digest per run, so deleting the last event
    cannot silently grant a fresh budget. No caller-supplied state is cached.
    """
    def __init__(self, root, run_id):
        self.root = Path(root).resolve()
        self.run_id = identifier(run_id)
        self.path = self.root / ".aris" / "runs" / "math-loop.sqlite3"
        self.cache = local()  # separate connections and private reductions per thread

    @contextmanager
    def batch(self, *, write=True, create=False):
        """Reuse a connection, never a lock, while waiting for an executor."""
        if getattr(self.cache, "db", None) is not None:
            yield self.cache.db
            return
        if create:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        else:
            require(self.path.is_file(), "no math journal at this project")
        mode = "rwc" if create else "rw" if write else "ro"
        db = sqlite3.connect(self.path.as_uri() + "?mode=" + mode, uri=True, timeout=15,
                             isolation_level=None)
        try:
            if write:
                db.execute("PRAGMA synchronous=FULL")
            self.cache.db = db
            self.cache.version = None
            yield db
        finally:
            self.cache.db = None
            db.close()

    @contextmanager
    def transaction(self, *, write=False, create=False):
        with self.batch(write=write, create=create) as db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if create:
                db.execute("""CREATE TABLE IF NOT EXISTS journal(
                    run TEXT NOT NULL, seq INTEGER NOT NULL, eid TEXT NOT NULL,
                    body TEXT NOT NULL, checksum TEXT NOT NULL,
                    PRIMARY KEY(run,seq), UNIQUE(run,eid))""")
                db.execute("""CREATE TABLE IF NOT EXISTS heads(
                    run TEXT PRIMARY KEY, seq INTEGER NOT NULL, checksum TEXT NOT NULL)""")
            try:
                yield db
                db.commit()
            except BaseException:
                self.cache.prefix = []
                self.cache.state = None
                self.cache.version = None
                db.rollback()
                raise

    def tail(self, db, run=None, *, incremental=False):
        """Validate a cold chain or return just the checked suffix of a warm one.

        data_version is meaningful only on the same connection. Across opens
        or foreign commits compare the stored prefix byte for byte. Checking
        only the head would miss a changed or deleted earlier row.
        """
        run = run or self.run_id
        head = db.execute("SELECT seq,checksum FROM heads WHERE run=?", (run,)).fetchone()
        prefix = getattr(self.cache, "prefix", []) if incremental else []
        version = db.execute("PRAGMA data_version").fetchone()[0]
        warm = incremental and version == self.cache.version
        skip = len(prefix) if warm else 0
        rows = db.execute("SELECT seq,eid,body,checksum FROM journal WHERE run=? AND seq>? ORDER BY seq",
                          (run, skip))
        if not warm:
            for old in prefix:
                require(next(rows, None) == old, f"corrupt or replaced journal prefix: {run}")
        new = []
        prev = prefix[-1][-1] if prefix else ""
        for row in rows:
            seq, eid, body, checksum = row
            require(seq == len(prefix)+1 and checksum == digest([prev, run, seq, eid, body]),
                    f"corrupt event in {run} at position {seq}")
            entry = decode(body)
            require(entry["event_id"] == eid, "event identity mismatch")
            new.append(entry)
            prefix.append(row)
            prev = checksum
        require(prefix and head == (len(prefix), prev), "missing run or corrupt journal head: " + run)
        if incremental:
            self.cache.prefix = prefix
            self.cache.version = version
        return new

    def read(self, db, run=None):
        return self.tail(db, run)

    def starts(self, db):
        rows = db.execute("""SELECT h.run,j.eid,j.body,j.checksum FROM heads h
                             LEFT JOIN journal j ON j.run=h.run AND j.seq=1 ORDER BY h.run""")
        for run, eid, body, checksum in rows:
            valid = eid == "$start" and checksum == digest(["", run, 1, eid, body])
            yield run, decode(body) if valid else None

    def lookup(self, db, eid):
        """Call after validation in the same transaction. Uses UNIQUE(run,eid)."""
        row = db.execute("SELECT body FROM journal WHERE run=? AND eid=?", (self.run_id, eid)).fetchone()
        return decode(row[0]) if row else None

    def append(self, db, event):
        head = db.execute("SELECT seq,checksum FROM heads WHERE run=?", (self.run_id,)).fetchone()
        seq, prev = (head[0]+1, head[1]) if head else (1, "")
        entry = dict(event, ts=time.time())
        body = encode(entry)
        checksum = digest([prev, self.run_id, seq, entry["event_id"], body])
        db.execute("INSERT INTO journal VALUES(?,?,?,?,?)",
                   (self.run_id, seq, entry["event_id"], body, checksum))
        db.execute("INSERT OR REPLACE INTO heads VALUES(?,?,?)", (self.run_id, seq, checksum))
        return entry
