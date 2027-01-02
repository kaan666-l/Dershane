"""Fixed-window request counters.

Workers on one host share a small file. Several servers share a table instead, with RATE_LIMIT_STORAGE=database.
Limits are counted per client address, which Uvicorn takes from a header only when the trusted proxy sent it.
"""
import hmac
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
from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import create_async_engine
from starlette.concurrency import run_in_threadpool

from ..models.request_counter import RequestCounter as Counter
from .config import settings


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


# A pool of its own: a request that already holds a connection never waits here for a second one from the same pool.
# Every statement commits at once, so a request that fails later still counts.
shared = create_async_engine(
    settings.DATABASE_URL, isolation_level="AUTOCOMMIT", pool_size=2, max_overflow=3, pool_timeout=5,
    hide_parameters=True, connect_args={"timeout": 5, "command_timeout": 5},
) if settings.RATE_LIMIT_STORAGE == "database" else None


async def add_request(key, seconds):
    """Add one request to the shared counter and return the total. The database clock decides, not the server's."""
    # Addresses and account numbers must not reach the database or its backups in a readable form.
    digest = hmac.digest(settings.HMAC_INDEX_KEY.encode(), ("request:" + key).encode(), "sha256")
    expires, over = func.now() + func.make_interval(0, 0, 0, 0, 0, 0, seconds), Counter.expires <= func.now()
    row = insert(Counter).values(id=digest, hits=1, expires=expires)
    async with shared.connect() as conn:
        hits = await conn.scalar(row.on_conflict_do_update(index_elements=[Counter.id], set_=dict(
            hits=case((over, 1), else_=Counter.hits + 1), expires=case((over, expires), else_=Counter.expires),
        )).returning(Counter.hits))
        if hits == 1:
            old = select(Counter.id).where(over).limit(100).with_for_update(skip_locked=True)
            await conn.execute(delete(Counter).where(Counter.id.in_(old)).execution_options(synchronize_session=False))
    return hits


async def hit(limit, *keys):
    """Count one request and tell whether it is still within the limit."""
    if shared:
        return await add_request(limit.key_for(*keys), limit.get_expiry()) <= limit.amount
    return await run_in_threadpool(limiter.limiter.hit, limit, *keys)


def per_minute(count):
    """Use SlowAPI's strategy without its legacy asyncio decorator."""
    limit = RateLimitItemPerMinute(count)

    async def enforce(request: Request):
        route = request.scope["route"].path
        if not await hit(limit, get_remote_address(request), route):
            raise HTTPException(429, "Çok fazla istek. Lütfen daha sonra tekrar deneyin.")

    return Depends(enforce)
