"""Request ids, safe error bodies and access records on the real application stack."""
import asyncio
import json
import logging
import re
import socket
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from backend.app import database
from backend.app.core.request_log import RULES, logger
from backend.app.main import app
from backend.app.schemas.institution import SettingsChange
from backend.app.services import finance_reminders
from backend.app.tests.test_attendance_accounts import account_fixture

SECRET = "gizli-deger-7391"
ORIGIN = "http://localhost:5173"  # One of the default WEB_ORIGINS.
LOG_KEYS = {"request_id", "method", "route", "status", "ms"}


async def ping(request: Request):
    await asyncio.sleep(0.01)
    return {"id": request.state.request_id}


async def empty():
    return Response(status_code=204)


async def stream():
    async def parts():
        yield b"bir,"
        yield b"iki"
    return StreamingResponse(parts(), media_type="text/csv")


async def crash(value: str):
    raise RuntimeError(f"SELECT * FROM users WHERE email='{value}'")


async def settings(data: SettingsChange):
    return data


@pytest_asyncio.fixture
async def site():
    """The real app with temporary routes, which are removed again after the test."""
    routes = app.router.routes
    before = list(routes)
    lines = []

    class Lines(logging.Handler):
        def emit(self, record):
            assert record.exc_info is None
            lines.append(record.getMessage())

    handler = Lines()
    logger.addHandler(handler)
    app.state.limiter.reset()
    try:
        for name, endpoint in (("ping", ping), ("empty", empty), ("stream", stream), ("crash/{value}", crash)):
            app.add_api_route("/request-log-test/" + name, endpoint)
        app.add_api_route("/request-log-test/settings", settings, methods=["POST"])
        # raise_app_exceptions stays on: an exception that reached the server would fail the test.
        headers = {"X-Tenant-ID": str(uuid4()), "Origin": ORIGIN, "X-Request-ID": SECRET}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost",
                                     headers=headers) as api:
            yield api, lines
    finally:
        routes[:] = before
        logger.removeHandler(handler)
        app.state.limiter.reset()


def check(response, lines, status, route, method="GET", error=None):
    """Headers of the response and its access record, which must be the newest one."""
    assert response.status_code == status
    request_id = response.headers["x-request-id"]
    assert re.fullmatch("[0-9a-f]{32}", request_id)
    assert response.headers.get_list("x-request-id") == [request_id]
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert response.headers["access-control-expose-headers"] == "X-Request-ID"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    entry = json.loads(lines[-1])
    assert set(entry) == LOG_KEYS | ({"error"} if error else set())
    assert (entry["request_id"], entry["method"], entry["route"], entry["status"], entry.get("error")) == (
        request_id, method, route, status, error)
    assert entry["ms"] >= 0
    assert SECRET not in "".join(lines) and SECRET not in response.text


@pytest.mark.asyncio
async def test_success_empty_and_stream(site):
    api, lines = site
    base = "/request-log-test/"
    result = await api.get(base + "ping", params={"token": SECRET})
    check(result, lines, 200, base + "ping")
    assert result.json() == {"id": result.headers["x-request-id"]}
    result = await api.get(base + "empty")
    check(result, lines, 204, base + "empty")
    assert result.content == b""
    result = await api.get(base + "stream")
    check(result, lines, 200, base + "stream")
    assert result.content == b"bir,iki" and "content-length" not in result.headers


@pytest.mark.asyncio
async def test_known_errors_keep_their_contract(site):
    api, lines = site
    early = await api.get("/users/me", headers={"X-Tenant-ID": SECRET})
    check(early, lines, 403, "unmatched")
    assert early.json() == {"detail": "Geçersiz kurum kimliği."}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost",
                                 headers={"Origin": ORIGIN}) as plain:
        unknown = await plain.get("/users/me")
    check(unknown, lines, 403, "unmatched")
    assert unknown.json() == {"detail": "Kurum bilgisi bulunamadı. Lütfen yeniden giriş yapın."}

    denied = await api.get("/users/me")
    check(denied, lines, 401, "/users/me")
    assert denied.json() == {"detail": "Kimlik bilgileri doğrulanamadı."}
    assert denied.headers["www-authenticate"] == "Bearer"

    missing = await api.get("/" + SECRET, params={"email": SECRET})
    check(missing, lines, 404, "unmatched")
    assert missing.json() == {"detail": "Aradığınız sayfa veya kayıt bulunamadı."}
    wrong = await api.delete("/auth/login")
    check(wrong, lines, 405, "/auth/login", "DELETE")
    assert wrong.json() == {"detail": "Bu işlem burada kullanılamaz."} and wrong.headers["allow"] == "POST"
    odd = await api.request("GIZLI", "/" + SECRET)
    check(odd, lines, 404, "unmatched", "OTHER")

    for _ in range(10):
        assert (await api.get("/")).status_code == 200
    limited = await api.get("/")
    check(limited, lines, 429, "/")
    assert limited.json() == {"detail": "Çok fazla istek. Lütfen daha sonra tekrar deneyin."}


@pytest.mark.asyncio
async def test_preflight_has_an_id(site):
    api, lines = site
    result = await api.options("/users/me", headers={"Access-Control-Request-Method": "GET"})
    assert result.status_code == 200 and result.headers["access-control-allow-origin"] == ORIGIN
    entry = json.loads(lines[-1])
    assert entry["request_id"] == result.headers["x-request-id"] and entry["method"] == "OPTIONS"


@pytest.mark.asyncio
async def test_validation_never_returns_the_input(site):
    api, lines = site
    result = await api.post("/auth/login", json={"email": SECRET, "password": {SECRET: SECRET}})
    check(result, lines, 422, "/auth/login", "POST")
    assert result.json() == {"detail": [
        {"type": "value_error", "loc": ["body", "email"], "msg": "E-posta alanı geçersiz."},
        {"type": "string_type", "loc": ["body", "password"], "msg": "Parola alanı geçersiz."},
    ]}
    result = await api.post("/auth/login", json={"email": "a@example.com"})
    assert result.json()["detail"] == [{"type": "missing", "loc": ["body", "password"], "msg": "Parola alanı zorunlu."}]
    result = await api.post("/auth/login", content='{"email": "' + SECRET, headers={"Content-Type": "application/json"})
    check(result, lines, 422, "/auth/login", "POST")
    assert result.json()["detail"][0]["msg"] == "Gönderilen bilgiler okunamadı."

    path = "/request-log-test/settings"
    for body, loc, kind, message in (
        # A name chosen by the sender is not repeated in loc.
        ({"finance": {SECRET: 1}}, ["body", "finance"], "extra_forbidden", "Beklenmeyen bir bilgi gönderildi."),
        ({"finance": {"reminder_days": 99}}, ["body", "finance", "reminder_days"], "less_than_equal",
         "Hatırlatma günü alanı izin verilen aralıkta değil."),
        ({"rules": {"high": 50, "critical": 10}}, ["body", "rules"], "value_error",
         "Kritik oran yüksek uyarı oranından küçük olamaz."),
        # The standard library puts the value into this error text.
        ({"hours": {"start": SECRET, "end": "z"}}, ["body", "hours"], "value_error", "Bu alan geçersiz."),
    ):
        result = await api.post(path, json=body)
        check(result, lines, 422, path, "POST")
        assert result.json() == {"detail": [{"type": kind, "loc": loc, "msg": message}]}


def test_shown_rules_are_plain():
    assert not [text for text in RULES.values() if re.search("timezone|COMPLETED|ABSENT", text)]


@pytest.mark.asyncio
async def test_unexpected_error_is_private(site, caplog, capfd):
    api, lines = site
    caplog.set_level("WARNING", logger="httpx")  # The test client itself reports request URLs at INFO.
    result = await api.get("/request-log-test/crash/" + SECRET)
    check(result, lines, 500, "/request-log-test/crash/{value}", error="RuntimeError")
    assert result.json() == {"detail": "Beklenmeyen bir sorun oluştu. Lütfen daha sonra tekrar deneyin."}
    captured = capfd.readouterr()
    output = caplog.text + captured.out + captured.err
    assert SECRET not in output and "Traceback" not in output


@pytest.mark.asyncio
async def test_parallel_ids_are_unique(site):
    api, lines = site
    results = await asyncio.gather(*(api.get("/request-log-test/ping") for _ in range(25)))
    ids = [result.headers["x-request-id"] for result in results]
    assert len(set(ids)) == 25 and [result.json()["id"] for result in results] == ids
    assert {json.loads(line)["request_id"] for line in lines} == set(ids)


def test_default_uvicorn_writes_only_safe_records():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--port", str(port)],
        cwd=Path(__file__).resolve().parents[3], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=10) as api:
            deadline = monotonic() + 60
            while True:
                try:
                    result = api.get("/" + SECRET, params={"token": SECRET})
                    break
                except httpx.ConnectError:
                    assert process.poll() is None and monotonic() < deadline, "Uvicorn did not start."
                    sleep(0.2)
            assert result.status_code == 403
            upgrade = {"Connection": "Upgrade", "Upgrade": "websocket", "Sec-WebSocket-Version": "13",
                       "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="}
            assert api.get("/" + SECRET, params={"token": SECRET}, headers=upgrade).status_code == 403
    finally:
        process.terminate()
        output = process.communicate(timeout=30)[0].decode("utf-8", "replace")
    entries = [json.loads(line) for line in output.splitlines() if line.startswith("{")]
    assert [(e["request_id"], e["route"], e["status"]) for e in entries] == [
        (result.headers["x-request-id"], "unmatched", 403)]
    assert SECRET not in output and '"WebSocket -" 403' in output
    assert all("running on" in line for line in output.splitlines() if "127.0.0.1" in line)


@pytest.mark.asyncio
async def test_reminder_failures_are_logged_without_details(monkeypatch, caplog):
    async def broken_scan(*_):
        raise SQLAlchemyError(SECRET)

    async def broken_refresh(*_):
        raise RuntimeError(SECRET)

    waits = iter((None, asyncio.CancelledError()))

    async def tick(_):
        if stop := next(waits):
            raise stop

    async with account_fixture(monkeypatch) as (_, _, _, _, _, tenant):
        monkeypatch.setattr(finance_reminders, "last_scan", {})
        monkeypatch.setattr(finance_reminders, "scan", broken_scan)
        async with database.AsyncSessionLocal() as db:
            await database.bind_tenant(db, tenant)
            await finance_reminders.refresh(db, tenant)
        monkeypatch.setattr(finance_reminders, "last_scan", {tenant: float("-inf")})
        monkeypatch.setattr(finance_reminders, "refresh", broken_refresh)
        monkeypatch.setattr(finance_reminders, "asyncio", SimpleNamespace(sleep=tick))
        with pytest.raises(asyncio.CancelledError):
            await finance_reminders.run_periodically()
    records = [record for record in caplog.records if record.name == finance_reminders.__name__]
    assert [record.getMessage().rsplit(" ", 1)[1] for record in records] == ["SQLAlchemyError", "RuntimeError"]
    assert all(record.exc_info is None for record in records)
    assert SECRET not in caplog.text and str(tenant) not in caplog.text
