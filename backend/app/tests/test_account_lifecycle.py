from uuid import uuid4

from argon2 import extract_parameters
import httpx
import pytest

from backend.app import security
from backend.app.services import notification_service
from backend.app.tests.test_attendance_accounts import account_fixture, email_for


def test_argon2_parameters_and_invalid_passwords():
    password = uuid4().hex
    digest = security.hash_password(password)
    params = extract_parameters(digest)
    assert params == extract_parameters(security._dummy)
    assert (params.time_cost, params.memory_cost, params.parallelism) == (3, 65536, 4)
    assert security.verify_password(digest, password)
    assert not security.password_needs_rehash(digest)
    for wrong in (digest, "malformed", None):
        assert not security.verify_password(wrong, uuid4().hex)


@pytest.mark.asyncio
async def test_single_use_account_actions(monkeypatch):
    messages = []

    async def capture(message, **kwargs):
        messages.append(message.get_content().strip().splitlines()[-1])

    async with account_fixture(monkeypatch) as (app, _, ids, password, _, tenant):
        monkeypatch.setattr(notification_service.aiosmtplib, "send", capture)
        monkeypatch.setenv("MAIL_USERNAME", email_for(ids[1]))
        monkeypatch.setenv("MAIL_PASSWORD", uuid4().hex)
        monkeypatch.setenv("MAIL_FROM", email_for(ids[1]))
        monkeypatch.setenv("MAIL_PORT", "587")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            account = dict(email=email_for(ids[2]), subdomain=tenant.hex)
            login = dict(account, password=password)
            signed = await api.post("/auth/login", json=login)
            assert signed.status_code == 200
            assert "httponly" in signed.headers["set-cookie"].lower()
            original = api.cookies["dershane_refresh"]
            auth = {"Authorization": "Bearer " + signed.json()["access_token"]}
            assert (await api.post("/auth/request-verification", headers=auth)).status_code == 202
            verification = dict(code=messages.pop())
            assert (await api.post("/auth/verify-email", json=verification, headers=auth)).status_code == 204
            assert (await api.get("/users/me", headers=auth)).json()["email_verified"] is True
            assert (await api.post("/auth/verify-email", json=verification, headers=auth)).status_code == 400
            renewed = await api.post("/auth/refresh", headers=auth)
            assert renewed.status_code == 200
            replay = dict(auth, Cookie="dershane_refresh=" + original)
            assert (await api.post("/auth/refresh", headers=replay)).status_code == 401
            fresh = {"Authorization": "Bearer " + renewed.json()["access_token"]}
            unknown = await api.post("/auth/forgot-password", json=dict(email=email_for(uuid4())))
            recovery = await api.post("/auth/forgot-password", json=account)
            assert unknown.status_code == recovery.status_code == 202
            assert unknown.json() == recovery.json() and len(messages) == 1
            reset = dict(code=messages.pop(), password=uuid4().hex)
            assert (await api.post("/auth/verify-email", json=reset, headers=fresh)).status_code == 400
            assert (await api.post("/auth/reset-password", json=reset)).status_code == 204
            assert (await api.post("/auth/reset-password", json=reset)).status_code == 400
            assert (await api.post("/auth/refresh", headers=fresh)).status_code == 401
            assert (await api.get("/users/me", headers=auth)).status_code == 401
            assert (await api.post("/auth/login", json=login)).status_code == 401
            relogin = await api.post("/auth/login", json=dict(account, password=reset["password"]))
            assert relogin.status_code == 200
            auth = {"Authorization": "Bearer " + relogin.json()["access_token"]}
            assert (await api.post("/auth/logout", headers=auth)).status_code == 204
            assert (await api.get("/users/me", headers=auth)).status_code == 401
            assert (await api.post("/auth/refresh", headers=auth)).status_code == 401
