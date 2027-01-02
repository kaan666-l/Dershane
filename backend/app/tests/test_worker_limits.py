"""Real server processes count the same client together, on one host and across hosts."""
import asyncio
import os
import subprocess
import sys
from uuid import uuid4

import pytest
import pytest_asyncio
from limits import RateLimitItemPerMinute
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from backend.app import database
from backend.app.core import throttle
from backend.app.core.config import Settings

WORKER = """
import asyncio
import sys
import httpx
from backend.app.main import app

async def run():
    transport = httpx.ASGITransport(app=app, client=(sys.argv[1], 1))
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        for i in range(6):
            res = await client.get("/", headers={"X-Forwarded-For": f"192.0.2.{i}"})
            print(res.status_code)

asyncio.run(run())
"""
isolated = pytest.mark.skipif(
    os.getenv("DERSHANE_ISOLATED_DB") != "1" or database.engine.url.host not in ("localhost", "127.0.0.1"),
    reason="Sayaç satırı commit eder. Yalnız atılabilir yerel test veritabanında açın.")


def statuses(folders, storage, client):
    """Two processes send six requests each to an address that allows ten a minute."""
    workers = [subprocess.Popen(
        [sys.executable, "-c", WORKER, client], stdout=subprocess.PIPE, text=True,
        env=dict(os.environ, DERSHANE_LIMIT_DIR=str(folder), RATE_LIMIT_STORAGE=storage)) for folder in folders]
    results = []
    for process in workers:
        output, _ = process.communicate(timeout=45)
        assert process.returncode == 0
        results.extend(output.splitlines())
    return results.count("200"), results.count("429")


def test_workers_share_one_ip_limit(tmp_path):
    assert statuses([tmp_path, tmp_path], "file", "127.0.0.1") == (10, 2)


@isolated
def test_servers_share_one_ip_limit(tmp_path):
    """Each server has a disk of its own. Files alone would let every server grant the full limit again."""
    hosts = [tmp_path / "one", tmp_path / "two"]
    assert statuses(hosts, "file", "127.0.0.1") == (12, 0)
    assert statuses(hosts, "database", str(uuid4())) == (10, 2)


@pytest_asyncio.fixture
async def counters(monkeypatch):
    engine = create_async_engine(database.engine.url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    monkeypatch.setattr(throttle, "shared", engine)
    async with engine.connect() as conn:
        await conn.execute(text("DELETE FROM request_counters"))
        yield conn
        await conn.execute(text("DELETE FROM request_counters"))
    await engine.dispose()


@isolated
@pytest.mark.asyncio
async def test_simultaneous_requests_are_all_counted(counters):
    limit, client = RateLimitItemPerMinute(5), "198.51.100.7"
    allowed = await asyncio.gather(*(throttle.hit(limit, client, "/auth/login") for _ in range(12)))
    assert sum(allowed) == 5
    assert await throttle.hit(limit, client, "/auth/refresh") and await throttle.hit(limit, "198.51.100.8", "/auth/login")
    rows = (await counters.execute(text("SELECT id, hits, expires - now() <= interval '1 minute' FROM request_counters"))).all()
    assert sorted(hits for _, hits, _ in rows) == [1, 1, 12] and all(soon for *_, soon in rows)
    assert not any(client.encode() in key for key, *_ in rows)


@isolated
@pytest.mark.asyncio
async def test_window_restarts_and_old_counters_disappear(counters):
    limit = RateLimitItemPerMinute(1)
    assert await throttle.hit(limit, "first") and await throttle.hit(limit, "second")
    assert not await throttle.hit(limit, "first")
    await counters.execute(text("UPDATE request_counters SET expires = now() - interval '1 second'"))
    assert await throttle.hit(limit, "first") and not await throttle.hit(limit, "first")
    assert await counters.scalar(text("SELECT count(*) FROM request_counters")) == 1


def test_unknown_storage_stops_the_server():
    with pytest.raises(ValidationError):
        Settings(RATE_LIMIT_STORAGE="redis")
