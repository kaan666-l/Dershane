from uuid import uuid4

from argon2 import extract_parameters
import httpx
import pytest
from sqlalchemy import text

from backend.app import security
from backend.app.services import notification_service
from backend.app.services.device_name import device_name
from backend.app.tests.test_attendance_accounts import account_fixture, email_for, open_push, scope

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


@pytest.mark.parametrize("agent, name", [
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/160.0 Safari/537.36", "Chrome · Windows"),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/160.0 Safari/537.36 Edg/160.0", "Edge · Windows"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 20_0 like Mac OS X) AppleWebKit/605.1 (KHTML, like Gecko) Version/20.0 Mobile/15E148 Safari/604.1", "Safari · iPhone"),
    ("Mozilla/5.0 (Linux; Android 16; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/160.0 Mobile Safari/537.36", "Chrome · Android"),
    ("Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0", "Firefox · Linux"),
    ("Dart/3.9 (dart:io)", "Mobil uygulama"), ("<script>alert(1)</script>" * 40, "Bilinmeyen cihaz"), ("", "Bilinmeyen cihaz"),
])
def test_device_names(agent, name):
    assert device_name(agent) == name


@pytest.mark.asyncio
async def test_people_manage_only_their_own_devices(monkeypatch):
    async with account_fixture(monkeypatch) as (app, conn, ids, password, away, home):
        devices = {}
        await open_push(conn, home)

        async def sign_in(name, person, agent="Chrome/160.0 Windows"):
            api = devices[name] = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost",
                                                    headers={"User-Agent": agent})
            signed = await api.post("/auth/login", json=dict(email=email_for(ids[person]), password=password))
            assert signed.status_code == 200
            api.headers["Authorization"] = "Bearer " + signed.json()["access_token"]
            return api

        async def works(api):
            """Both the access token in hand and the cookie that renews it."""
            access = (await api.get("/users/me")).status_code
            renewed = await api.post("/auth/refresh")
            if renewed.status_code == 200:
                api.headers["Authorization"] = "Bearer " + renewed.json()["access_token"]
            assert (access, renewed.status_code) in ((200, 200), (401, 401))
            return access == 200

        async def push_tokens():
            await scope(conn, home)
            found = set((await conn.scalars(text("SELECT fcm_token FROM device_tokens"))).all())
            await scope(conn, None)
            return found

        try:
            laptop, phone = await sign_in("laptop", 2), await sign_in("phone", 2, "Mozilla/5.0 (Linux; Android 16) Chrome/160.0")
            tablet, classmate = await sign_in("tablet", 2, "iPad Safari/604.1"), await sign_in("classmate", 6)
            manager, stranger = await sign_in("manager", 1), await sign_in("stranger", 5)
            for name in ("laptop", "phone", "tablet", "classmate"):
                saved = await devices[name].post("/notifications/device-token", json={"fcm_token": name})
                assert saved.status_code == 201
            assert (await laptop.get("/auth/sessions", headers={"Authorization": "Bearer yanlis"})).status_code == 401

            listed = await laptop.get("/auth/sessions")
            assert listed.headers["cache-control"] == "no-store"
            rows = listed.json()
            assert [row["current"] for row in rows] == [True, False, False]
            assert {row["device"] for row in rows} == {"Chrome · Windows", "Chrome · Android", "Safari · iPad"}
            assert all(set(row) == {"id", "device", "started_at", "last_used_at", "current"} for row in rows)
            known = {row["device"]: row["id"] for row in rows}
            # A sign-in from before the device list is shown after its next renewal.
            await scope(conn, home)
            await conn.execute(text("UPDATE account_grants SET device=NULL WHERE device LIKE '%Android'"))
            await scope(conn, None)
            assert len((await laptop.get("/auth/sessions")).json()) == 2
            # A renewal keeps the device in the list instead of adding one.
            assert await works(phone)
            again = {row["device"]: row for row in (await laptop.get("/auth/sessions")).json()}
            assert {name: row["id"] for name, row in again.items()} == known
            assert again["Chrome · Android"]["last_used_at"] > again["Chrome · Android"]["started_at"]

            # Nobody else can see or close it, not even the manager or another institution.
            for other in (classmate, manager, stranger):
                assert known["Chrome · Android"] not in {row["id"] for row in (await other.get("/auth/sessions")).json()}
                assert (await other.delete("/auth/sessions/" + known["Chrome · Android"])).status_code == 404
            assert (await laptop.delete("/auth/sessions/" + str(uuid4()))).status_code == 404
            assert await works(phone) and await push_tokens() == {"laptop", "phone", "tablet", "classmate"}

            assert (await laptop.delete("/auth/sessions/" + known["Chrome · Android"])).status_code == 204
            assert not await works(phone)
            assert (await laptop.delete("/auth/sessions/" + known["Chrome · Android"])).status_code == 404
            assert await works(laptop) and await works(tablet)
            assert await push_tokens() == {"laptop", "tablet", "classmate"}

            await sign_in("phone", 2)
            assert (await laptop.delete("/auth/sessions")).status_code == 204
            assert await works(laptop) and not await works(tablet) and not await works(devices["phone"])
            assert [row["current"] for row in (await laptop.get("/auth/sessions")).json()] == [True]
            assert await works(classmate) and await works(manager) and await works(stranger)
            assert await push_tokens() == {"laptop", "classmate"}

            tablet = await sign_in("tablet", 2)
            assert (await laptop.post("/auth/logout")).status_code == 204  # Every device, as the button says.
            assert not await works(laptop) and not await works(tablet)
            assert await push_tokens() == {"classmate"}
            assert (await manager.delete(f"/users/{ids[6]}")).status_code == 204
            assert not await works(classmate) and await push_tokens() == set()
        finally:
            for api in devices.values():
                await api.aclose()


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
            # Without a mail account nobody gets a code, and the answer still does not tell who has an account.
            app.state.limiter.reset()
            known, unknown = [await api.post(FORGOT, json=dict(email=email_for(key))) for key in (ids[2], uuid4())]
            assert known.status_code == unknown.status_code == 503 and known.json() == unknown.json()
            assert not messages
