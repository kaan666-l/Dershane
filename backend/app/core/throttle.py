"""SlowAPI fixed-window counters shared by workers on one host."""
import os
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from time import time

from fastapi import Depends, HTTPException, Request
from limits import RateLimitItemPerMinute
from limits.storage import Storage
from slowapi import Limiter
from slowapi.util import get_remote_address


class WorkerStorage(Storage):
    STORAGE_SCHEME = ["worker"]
    base_exceptions = sqlite3.Error

    def __init__(self, uri, **options):
        super().__init__(uri, **options)
        base = Path(os.getenv("LOCALAPPDATA") or Path.home() / ".local" / "state")
        self.path = Path(os.getenv("DERSHANE_LIMIT_DIR") or base / "Dershane") / "limits.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS counters (id BLOB PRIMARY KEY, hits INTEGER, expires REAL)")
            db.execute("CREATE INDEX IF NOT EXISTS expiry ON counters(expires)")

    def incr(self, key, expiry, amount=1):
        with closing(sqlite3.connect(self.path)) as db, db:
            now = time()
            db.execute("DELETE FROM counters WHERE expires <= ?", (now,))
            return db.execute("""
                INSERT INTO counters VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET hits=hits+excluded.hits RETURNING hits
            """, (sha256(key.encode()).digest(), amount, now + expiry)).fetchone()[0]

    def _read(self, key):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT hits, expires FROM counters WHERE id=? AND expires>?",
                              (sha256(key.encode()).digest(), time())).fetchone() or (0, time())

    def get(self, key):
        return self._read(key)[0]

    def get_expiry(self, key):
        return self._read(key)[1]

    def check(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT count(*) FROM counters").fetchone() is not None

    def clear(self, key):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM counters WHERE id=?", (sha256(key.encode()).digest(),))

    def reset(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute("DELETE FROM counters").rowcount


limiter = Limiter(key_func=get_remote_address, storage_uri="worker://", strategy="fixed-window")


def per_minute(count):
    """Use SlowAPI's strategy without its legacy asyncio decorator."""
    limit = RateLimitItemPerMinute(count)

    def enforce(request: Request):
        route = request.scope["route"].path
        if not limiter.limiter.hit(limit, get_remote_address(request), route):
            raise HTTPException(429, "Çok fazla istek. Lütfen daha sonra tekrar deneyin.")

    return Depends(enforce)
