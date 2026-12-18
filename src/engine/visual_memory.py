# Created by Atharv Hatwar
"""Local visual history. No narration, filenames, names or raw frames in SQLite."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from utils.app_paths import get_app_data_dir


def token(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.blake2s(data.encode(), digest_size=8).hexdigest()


class VisualMemory:
    def __init__(self, path=None, limit=3000):
        self.path = Path(path) if path else get_app_data_dir() / "visual-memory.sqlite3"
        self.limit = max(1, min(int(limit), 10000))

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=1)
        db.execute("""CREATE TABLE IF NOT EXISTS visuals(
            id INTEGER PRIMARY KEY, project TEXT, mode TEXT, shared INTEGER,
            dna TEXT, pixels TEXT, attempts INTEGER, created INTEGER DEFAULT (unixepoch()))""")
        return db

    def recent(self, project, mode, shared=False):
        with closing(self.connect()) as db:
            rows = db.execute("""SELECT dna,pixels FROM visuals
                WHERE mode=? AND (project=? OR (shared=1 AND ?))
                ORDER BY id DESC LIMIT 256""", (mode, token(project), int(shared)))
            result = []
            for dna, bits in rows:
                if not (isinstance(dna, str) and len(dna) <= 1024 and isinstance(bits, str) and 0 < len(bits) <= 512):
                    raise ValueError("Invalid visual memory record")
                fields = json.loads(dna)
                if (not isinstance(fields, list) or len(fields) != 11 or
                        not all(isinstance(v, str) and len(v) == 16 for v in fields)
                        or any(c not in "0123456789abcdef" for c in bits)):
                    raise ValueError("Incompatible visual memory fingerprint")
                result.append((tuple(fields), int(bits, 16)))
            return result[::-1]

    def record(self, project, mode, shared, accepted):
        with closing(self.connect()) as db, db:
            db.executemany("""INSERT INTO visuals(project,mode,shared,dna,pixels,attempts)
                VALUES (?,?,?,?,?,?)""", (
                (token(project), mode, int(shared), json.dumps(dna), format(bits, "x"), attempts)
                for dna, bits, attempts in accepted))
            db.execute("DELETE FROM visuals WHERE id <= (SELECT id FROM visuals ORDER BY id DESC LIMIT 1 OFFSET ?)",
                       (self.limit,))

    def reset(self, project=None):
        if not self.path.exists():
            return
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA secure_delete=ON")
            if project is None:
                db.execute("DELETE FROM visuals")
            else:
                db.execute("DELETE FROM visuals WHERE project=?", (token(project),))
