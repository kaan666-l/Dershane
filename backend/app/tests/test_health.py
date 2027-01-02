"""/health needs only the process. /ready follows the real PostgreSQL connection of the runtime role.

The engine reaches PostgreSQL through a local relay. Closing or freezing the relay is a real network failure for the
application, while the PostgreSQL server itself is never stopped.
"""
import asyncio
import json
import logging
import os
import re
import socket
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
import yaml
from sqlalchemy.ext.asyncio import create_async_engine

from backend.app import database, middleware
from backend.app.core.api_usage import measure
from backend.app.core.request_log import logger
from backend.app.main import READY_LIMIT, SECURITY_HEADERS, app

ROOT = Path(__file__).resolve().parents[3]
UNAVAILABLE = {"detail": "Hizmet şu anda hazır değil."}


class Relay:
    def __init__(self, host, port):
        self.target, self.port, self.tasks = (host, port), 0, set()
        self.flow = asyncio.Event()  # Cleared: connections stay open, but no byte passes.
        self.flow.set()

    async def open(self):
        self.server = await asyncio.start_server(self.forward, "127.0.0.1", self.port)
        self.port = self.server.sockets[0].getsockname()[1]

    async def close(self):
        self.flow.set()
        self.server.close()
        self.server.abort_clients()
        await asyncio.gather(*self.tasks)

    async def forward(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        server_reader, server_writer = await asyncio.open_connection(*self.target)
        await asyncio.gather(self.pump(reader, server_writer), self.pump(server_reader, writer))

    async def pump(self, reader, writer):
        try:
            while data := await reader.read(65536):
                await self.flow.wait()
                writer.write(data)
                await writer.drain()
        except OSError:
            pass  # One side closed the connection.
        finally:
            writer.close()


@pytest_asyncio.fixture
async def site(monkeypatch):
    """The real app. Its engine has the configured role, one connection and the relay in between."""
    url = database.engine.url
    relay = Relay(url.host, url.port or 5432)
    await relay.open()
    engine = create_async_engine(url.set(host="127.0.0.1", port=relay.port), pool_size=1, max_overflow=0,
                                 hide_parameters=True)
    monkeypatch.setattr(database, "engine", engine)
    lines = []
    handler = logging.Handler()
    handler.emit = lambda record: lines.append(record.getMessage())
    logger.addHandler(handler)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            yield SimpleNamespace(api=api, relay=relay, lines=lines, url=url)
    finally:
        logger.removeHandler(handler)
        relay.flow.set()
        await settled()
        await engine.dispose()
        await relay.close()


async def settled():
    """Wait until the last probe has also closed its connection."""
    if (probe := app.state.ready_probe) and not probe.done():
        await asyncio.wait({probe})


async def check(site, path, status, **options):
    """Send a request, check its headers and access record, and return the logged error class."""
    started = monotonic()
    response = await site.api.get(path, **options)
    assert monotonic() - started < READY_LIMIT + 1
    assert response.status_code == status, response.text
    assert response.headers.get_list("cache-control") == ["no-store"]
    for name, value in SECURITY_HEADERS.items():
        assert response.headers.get_list(name) == [value]
    entry, = [entry for entry in map(json.loads, site.lines)
              if entry["request_id"] == response.headers["x-request-id"]]
    assert (entry["method"], entry["route"], entry["status"]) == ("GET", path, status)
    if status == 503:
        assert response.json() == UNAVAILABLE and entry["error"].isidentifier()
    else:
        assert response.json()["status"] == "ok" and "error" not in entry
    return entry.get("error")


@pytest.mark.asyncio
async def test_checks_ignore_host_institution_and_session(site, monkeypatch):
    def forbidden():
        raise AssertionError("Kurum aranmamalı.")

    monkeypatch.setattr(middleware, "AsyncSessionLocal", forbidden)
    for path in ("/health", "/ready"):
        for headers in ({}, {"Host": "olmayan.example"}, {"X-Tenant-ID": "gecersiz"}, {"Authorization": "Bearer x"}):
            await check(site, path, 200, headers=headers)
        assert (await site.api.get(path + "/alt")).status_code == 403  # Only the exact address is open.
    kinds, old = measure(site.lines)
    assert not old and not kinds["current"]


@pytest.mark.asyncio
async def test_outage_and_return(site, caplog, capfd):
    await check(site, "/ready", 200)
    await site.relay.close()
    for _ in range(2):  # First the pooled connection is dead, then a new one is refused.
        assert await check(site, "/ready", 503)
        await settled()
    await check(site, "/health", 200)
    await site.relay.open()
    await check(site, "/ready", 200)

    captured = capfd.readouterr()
    output = caplog.text + captured.out + captured.err + "".join(site.lines)
    assert not [secret for secret in (site.url.username, site.url.password) if secret and secret in output]


@pytest.mark.asyncio
@pytest.mark.parametrize("connected", [True, False])
async def test_silent_database_is_reported_in_time(site, connected):
    """Neither a hanging query nor a hanging connection attempt delays the answer."""
    if connected:
        await check(site, "/ready", 200)
    site.relay.flow.clear()
    errors = await asyncio.gather(*(check(site, "/ready", 503) for _ in range(3)))
    assert errors == ["TimeoutError"] * 3
    await check(site, "/health", 200)
    site.relay.flow.set()
    await settled()
    await check(site, "/ready", 200)


@pytest.mark.asyncio
async def test_full_pool_is_reported_in_time(site):
    async with database.engine.connect():
        assert await check(site, "/ready", 503) == "TimeoutError"
        await check(site, "/health", 200)
    await settled()
    await check(site, "/ready", 200)


def test_proxy_forwards_only_the_exact_addresses():
    caddyfile = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    forwarded = re.compile(re.search(r"@api path_regexp (\S+)", caddyfile)[1])
    assert forwarded.search("/health") and forwarded.search("/ready")
    for path in ("/health/", "/health/alt", "/healthz", "/ready/", "/readyz"):
        assert not forwarded.search(path), path


def test_container_check_needs_no_database():
    """Run the command from compose.yaml against a real server whose database address is closed."""
    services = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))["services"]
    kind, python, option, script = services["api"]["healthcheck"]["test"]
    assert (kind, python, option) == ("CMD", "python", "-c") and script.count("8000") == 1
    with socket.socket() as probe, socket.socket() as closed:
        probe.bind(("127.0.0.1", 0))
        closed.bind(("127.0.0.1", 0))  # Bound without listening: connections are refused.
        port = probe.getsockname()[1]
        probe.close()
        address = f"postgresql+asyncpg://nobody@127.0.0.1:{closed.getsockname()[1]}/none"

        def healthy():
            command = [sys.executable, option, script.replace("8000", str(port))]
            return subprocess.run(command, stderr=subprocess.DEVNULL, timeout=30).returncode == 0

        assert not healthy()
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--port", str(port)], cwd=ROOT,
            env=os.environ | {"DATABASE_URL": address}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = monotonic() + 60
            while not healthy():
                assert process.poll() is None and monotonic() < deadline, "Uvicorn did not start."
                sleep(0.2)
            result = httpx.get(f"http://127.0.0.1:{port}/ready", trust_env=False, timeout=10)
            assert result.status_code == 503 and result.json() == UNAVAILABLE
        finally:
            process.terminate()
            process.wait(timeout=30)
