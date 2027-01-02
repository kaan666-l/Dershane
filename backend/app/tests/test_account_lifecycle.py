from uuid import uuid4

from argon2 import extract_parameters
import httpx
import pytest
from sqlalchemy import text

from backend.app import security
from backend.app.services import notification_service
from backend.app.tests.test_attendance_accounts import account_fixture, email_for, scope

FORGOT = "/auth/forgot-password"
VERIFY = "/auth/password-reset/verify"
RESET = "/auth/reset-password"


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


def capture_codes(monkeypatch, sender):
    messages = []

    async def capture(message, **kwargs):
        messages.append(message.get_content().strip().splitlines()[-1])

    monkeypatch.setattr(notification_service.aiosmtplib, "send", capture)
    monkeypatch.setenv("MAIL_USERNAME", email_for(sender))
    monkeypatch.setenv("MAIL_PASSWORD", uuid4().hex)
    monkeypatch.setenv("MAIL_FROM", email_for(sender))
    monkeypatch.setenv("MAIL_PORT", "587")
    return messages


@pytest.mark.asyncio
async def test_single_use_account_actions(monkeypatch):
    async with account_fixture(monkeypatch) as (app, conn, ids, password, _, tenant):
        messages = capture_codes(monkeypatch, ids[1])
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
            code = messages.pop()
            assert len(code) == 6 and code.isdigit()
            assert (await api.post("/auth/verify-email", json={"code": code}, headers=fresh)).status_code == 400
            new_password = uuid4().hex
            legacy = dict(code=code, password=new_password)
            assert (await api.post(RESET, json=legacy)).status_code == 400
            assert (await api.post(RESET, json=dict(reset_token=code, password=new_password))).status_code == 400
            data = dict(account, code=code)
            verified = await api.post(VERIFY, json=data)
            assert verified.status_code == 200 and verified.headers["cache-control"] == "no-store"
            assert (await api.post(VERIFY, json=data)).status_code == 400
            reset = dict(reset_token=verified.json()["reset_token"], password=new_password)
            await scope(conn, tenant)
            grant = (await conn.execute(text("""
                SELECT octet_length(digest), reset_failures, extract(epoch FROM expires_at-clock_timestamp())
                FROM account_grants WHERE tenant_id=:t AND user_id=:u AND purpose='reset'
            """), dict(t=tenant, u=ids[2]))).one()
            assert grant[0] == 32 and grant[1] is None and 0 < grant[2] <= 300
            await scope(conn, None)
            assert (await api.post(RESET, json=dict(reset, password="short"))).status_code == 422
            old = api.cookies["dershane_refresh"]
            assert (await api.post(RESET, json=reset)).status_code == 204
            assert "dershane_refresh" not in api.cookies
            assert (await api.post(RESET, json=reset)).status_code == 400
            replay = dict(fresh, Cookie="dershane_refresh=" + old)
            assert (await api.post("/auth/refresh", headers=replay)).status_code == 401
            assert (await api.get("/users/me", headers=auth)).status_code == 401
            assert (await api.post("/auth/login", json=login)).status_code == 401
            relogin = await api.post("/auth/login", json=dict(account, password=reset["password"]))
            assert relogin.status_code == 200
            auth = {"Authorization": "Bearer " + relogin.json()["access_token"]}
            assert (await api.post("/auth/logout", headers=auth)).status_code == 204
            assert (await api.get("/users/me", headers=auth)).status_code == 401
            assert (await api.post("/auth/refresh", headers=auth)).status_code == 401


@pytest.mark.asyncio
async def test_page_reload_renews_with_the_cookie_alone(monkeypatch):
    """The page forgets its access token on reload. Another site's page may not use the cookie the browser adds."""
    async with account_fixture(monkeypatch) as (app, _, ids, password, _, _):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            login = dict(email=email_for(ids[2]), password=password)
            signed = await api.post("/auth/login", json=login)
            first = api.cookies["dershane_refresh"]
            for origin in ("https://baska.example", "http://localhost.baska.example", "http://localhost:9999", "null"):
                refused = await api.post("/auth/refresh", headers={"Origin": origin})
                assert refused.status_code == 403 and "access-control-allow-origin" not in refused.headers
                preflight = await api.options("/auth/refresh", headers={
                    "Origin": origin, "Access-Control-Request-Method": "POST"})
                assert preflight.status_code == 400 and "access-control-allow-origin" not in preflight.headers
            assert api.cookies["dershane_refresh"] == first  # A refused page does not use up the session.
            for origin in ("http://localhost", "http://localhost:5173", None):
                previous = api.cookies["dershane_refresh"]
                renewed = await api.post("/auth/refresh", headers={"Origin": origin} if origin else {})
                assert renewed.status_code == 200 and renewed.headers["cache-control"] == "no-store"
                assert api.cookies["dershane_refresh"] != previous
                token = renewed.json()["access_token"]
                assert (await api.get("/users/me", headers={"Authorization": "Bearer " + token})).json()["id"] == ids[2]
            assert token != signed.json()["access_token"]
            replay = await httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost").post(
                "/auth/refresh", headers={"Cookie": "dershane_refresh=" + first})
            assert replay.status_code == 401


@pytest.mark.asyncio
async def test_reset_lockout_expiry_and_rate_limits(monkeypatch):
    async with account_fixture(monkeypatch) as (app, conn, ids, _, _, tenant):
        messages = capture_codes(monkeypatch, ids[1])
        account = dict(email=email_for(ids[2]), subdomain=tenant.hex)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            assert (await api.post(FORGOT, json=account)).status_code == 202
            code = messages.pop()
            wrong = dict(account, code="999999" if code != "999999" else "000000")
            for _ in range(5):
                assert (await api.post(VERIFY, json=wrong)).status_code == 400
            blocked = await api.post(VERIFY, json=dict(account, code=code))
            assert blocked.status_code == 400
            await scope(conn, tenant)
            assert await conn.scalar(text("""
                SELECT reset_failures FROM account_grants
                WHERE tenant_id=:t AND user_id=:u AND purpose='reset'
            """), {"t": tenant, "u": ids[2]}) == 5
            await scope(conn, None)
            for _ in range(2):
                assert (await api.post(VERIFY, json=wrong)).json() == blocked.json()
            assert (await api.post(VERIFY, json=dict(wrong, email=account["email"].upper()))).status_code == 429
            for _ in range(6):
                assert (await api.post(VERIFY, json=dict(wrong, email=email_for(uuid4())))).json() == blocked.json()
            assert (await api.post(VERIFY, json=dict(wrong, email=email_for(uuid4())))).status_code == 429
            app.state.limiter.reset()
            assert (await api.post(VERIFY, json=dict(account, code=code))).status_code == 400
            for phase in ("code", "token"):
                assert (await api.post(FORGOT, json=account)).status_code == 202
                data = dict(account, code=messages.pop())
                if phase == "token":
                    token = (await api.post(VERIFY, json=data)).json()["reset_token"]
                await scope(conn, tenant)
                assert (await conn.execute(text("""
                    UPDATE account_grants SET expires_at=clock_timestamp()-interval '1 minute'
                    WHERE tenant_id=:t AND user_id=:u AND purpose='reset'
                """), dict(t=tenant, u=ids[2]))).rowcount == 1
                await scope(conn, None)
                if phase == "code":
                    expired = await api.post(VERIFY, json=data)
                    assert expired.status_code == 400 and expired.json() == blocked.json()
                else:
                    expired = await api.post(RESET, json=dict(reset_token=token, password=uuid4().hex))
                    assert expired.status_code == 400


@pytest.mark.asyncio
async def test_ambiguous_recovery_and_tenant_binding(monkeypatch):
    async with account_fixture(monkeypatch) as (app, conn, ids, _, away, home):
        messages = capture_codes(monkeypatch, ids[1])
        account = dict(email=email_for(ids[1]))
        await scope(conn, away)
        await conn.execute(text("UPDATE users SET email=:email WHERE tenant_id=:t AND id=:u"),
                           dict(email=account["email"], t=away, u=ids[5]))
        await scope(conn, None)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            expected = await api.post(FORGOT, json=dict(email=email_for(uuid4())))
            for payload in (account, dict(account, subdomain="wrong")):
                result = await api.post(FORGOT, json=payload)
                assert result.status_code == expected.status_code == 202
                assert result.json() == expected.json() and not messages
            selected = dict(account, subdomain=home.hex)
            assert (await api.post(FORGOT, json=selected)).json() == expected.json()
            code = messages.pop()
            invalid = await api.post(VERIFY, json=dict(account, code=code))
            assert invalid.status_code == 400
            for payload in (dict(email=email_for(uuid4())), dict(account, subdomain=away.replace("-", "")),
                            dict(account, subdomain="wrong"), dict(email=email_for(ids[2]))):
                denied = await api.post(VERIFY, json=dict(payload, code=code))
                assert denied.status_code == 400 and denied.json() == invalid.json()
            assert (await api.post(VERIFY, json=dict(selected, code=code))).status_code == 200
            monkeypatch.delenv("MAIL_PASSWORD")
            assert (await api.post(FORGOT, json=dict(email=email_for(ids[2])))).json() == expected.json()
            assert not messages
