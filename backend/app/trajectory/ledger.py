import json
import sqlite3
from contextlib import closing
from pathlib import Path

from backend.app.trajectory.tasks import canonical, digest


class Ledger:
    """Single local-project, per-pair journal. Requests are committed before dispatch."""

    def __init__(self, folder: Path, create: bool = False):
        self.folder = folder
        self.path = folder / "trajectory.sqlite"
        if create:
            folder.mkdir(mode=0o700, parents=True, exist_ok=False)
            with closing(sqlite3.connect(self.path)) as db:
                db.execute("CREATE TABLE events(seq INTEGER PRIMARY KEY, kind TEXT, payload TEXT, hash TEXT)")
        if not self.path.is_file():
            raise ValueError("unknown pair")

    def append(self, kind: str, **payload) -> dict:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            prev = db.execute("SELECT seq,hash FROM events ORDER BY seq DESC LIMIT 1").fetchone() or (0, "")
            seq = prev[0] + 1
            checksum = digest([seq, prev[1], kind, payload])
            db.execute("INSERT INTO events VALUES(?,?,?,?)", (seq, kind, canonical(payload), checksum))
        return dict(seq=seq, kind=kind, **payload)

    def events(self) -> list:
        out, prev = [], ""
        with closing(sqlite3.connect(self.path)) as db:
            for seq, kind, raw, checksum in db.execute("SELECT * FROM events ORDER BY seq"):
                payload = json.loads(raw)
                if checksum != digest([seq, prev, kind, payload]) or seq != len(out) + 1:
                    raise ValueError("invalid audit chain")
                out.append(dict(seq=seq, kind=kind, **payload))
                prev = checksum
        return out
