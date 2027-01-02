"""Second sign-in step: setup, signing in, recovery, the institution's rule and help from a colleague."""
from base64 import b32encode
from collections import Counter
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from backend.app.core.request_log import VERSION
from backend.app.services import second_step
from backend.app.tests.test_attendance_accounts import account_fixture, email_for, scope

BASE = "/auth/second-step"


@pytest.mark.parametrize("moment, code", [  # RFC 6238 appendix B, SHA-1. The last six of eight digits.
    (59, "287082"), (1111111109, "081804"), (1111111111, "050471"), (1234567890, "005924"), (20000000000, "353130")])
def test_codes_follow_the_standard(moment, code):
    assert second_step.code_at(b32encode(b"12345678901234567890").decode(), moment // 30) == code


class Site:
    """Several people, each with an own browser, and a clock that the test moves."""

    def __init__(self, app, conn, ids, password, home):
        self.app, self.conn, self.ids, self.password, self.home = app, conn, ids, password, home
        self.now, self.open = 1_800_000_000, []

    def browser(self):
        api = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://localhost")
        self.open.append(api)
        return api

    async def login(self, person, code=None, api=None, password=None):
        api = api or self.browser()
        api.headers.pop("Authorization", None)
        self.app.state.limiter.limiter.storage.clear("LIMITER/127.0.0.1//auth/login/10/1/minute")
        body = dict(email=email_for(self.ids[person]), password=password or self.password)
        response = await api.post("/auth/login", json=body | ({"second_code": code} if code else {}))
        if response.status_code == 200:
            api.headers["Authorization"] = "Bearer " + response.json()["access_token"]
        return api, response

    def code(self, key, ahead=0):
        return second_step.code_at(key.replace(" ", ""), int(self.now) // 30 + ahead)

    async def setup(self, api):
        """Returns the key and the recovery codes."""
        started = await api.post(BASE + "/start", json={"password": self.password})
        assert started.status_code == 200, started.text
        done = await api.post(BASE + "/confirm", json={"code": self.code(started.json()["key"])})
        assert done.status_code == 200, done.text
        self.now += 60
        return started.json()["key"], done.json()["recovery_codes"]

    async def stored(self):
        await scope(self.conn, self.home)
        row = (await self.conn.execute(text("SELECT * FROM second_factors"))).mappings().one_or_none()
        await scope(self.conn, None)
        return row

    async def events(self, person):
        await scope(self.conn, self.home)
        kinds = (await self.conn.execute(text("SELECT kind FROM security_events WHERE subject_id=:u"),
                                         {"u": self.ids[person]})).scalars().all()
        await scope(self.conn, None)
        return Counter(kinds)


@pytest_asyncio.fixture
async def site(monkeypatch):
    async with account_fixture(monkeypatch) as (app, conn, ids, password, _, home):
        app.state.limiter.reset()
        place = Site(app, conn, ids, password, home)
        monkeypatch.setattr(second_step, "time", lambda: place.now)
        try:
            yield place
        finally:
            for api in place.open:
                await api.aclose()
            app.state.limiter.reset()


@pytest.mark.asyncio
async def test_setup_sign_in_and_recovery(site):
    teacher, _ = await site.login(0)
    other, _ = await site.login(0)
    assert (await teacher.get(BASE)).json() == {"enabled": False, "since": None, "recovery_left": 0, "required": False}
    for person in (2, 3):  # Students and parents have no such setting.
        assert (await (await site.login(person))[0].post(BASE + "/start", json={"password": site.password})).status_code == 403
    assert (await teacher.post(BASE + "/confirm", json={"code": "123456"})).status_code == 409
    assert (await teacher.post(BASE + "/start", json={"password": "yanlis"})).status_code == 400
    assert await site.stored() is None

    started = await teacher.post(BASE + "/start", json={"password": site.password})
    first = started.json()
    assert started.headers["cache-control"] == "no-store" and first["address"].startswith("otpauth://totp/Fixture:")
    assert first["key"].replace(" ", "") in first["address"] and first["drawing"].startswith("M0 0h1v1h-1z")
    assert (await site.login(0))[1].status_code == 200  # An unfinished setup locks nobody out.
    key = (await teacher.post(BASE + "/start", json={"password": site.password})).json()["key"]
    assert key != first["key"]
    site.app.state.limiter.reset()
    for wrong in (site.code(first["key"]), site.code(key, ahead=5)):
        assert (await teacher.post(BASE + "/confirm", json={"code": wrong})).status_code == 400
    site.app.state.limiter.reset()
    done = await teacher.post(BASE + "/confirm", json={"code": site.code(key)})
    codes = done.json()["recovery_codes"]
    assert len(set(codes)) == 10 and all(len(code) == 11 for code in codes)
    row = await site.stored()
    assert key.replace(" ", "") not in row["secret"] and len(row["recovery"]) == 10
    assert not [code for code in codes if code.replace("-", "").encode() in b"".join(row["recovery"])]
    # The other browser had signed in with the password alone.
    assert (await teacher.get("/users/me")).status_code == 200 and (await other.get("/users/me")).status_code == 401
    assert (await teacher.post(BASE + "/start", json={"password": site.password})).status_code == 409

    site.app.state.limiter.reset()
    assert (await site.login(0, password="yanlis"))[1].status_code == 401  # The password comes first and says nothing more.
    asked = (await site.login(0))[1]
    assert asked.status_code == 428 and "set-cookie" not in asked.headers and "access_token" not in asked.json()
    assert (await site.login(0, site.code(key)))[1].status_code == 401  # Used for the setup.
    site.now += 60
    assert (await site.login(0, site.code(key)))[1].status_code == 200
    assert (await site.login(0, site.code(key)))[1].status_code == 401  # One code opens one session.
    assert (await site.login(0, site.code(key, ahead=-1)))[1].status_code == 401
    site.app.state.limiter.reset()
    site.now += 60
    assert (await site.login(0, f" {site.code(key)[:3]} {site.code(key)[3:]} "))[1].status_code == 200
    assert (await site.login(0, codes[3].lower().replace("-", " ")))[1].status_code == 200
    assert (await site.login(0, codes[3]))[1].status_code == 401
    assert (await teacher.get(BASE)).json()["recovery_left"] == 9

    site.app.state.limiter.reset()
    site.now += 60
    renewed = await teacher.post(BASE + "/recovery-codes", json={"password": site.password, "code": site.code(key)})
    fresh = renewed.json()["recovery_codes"]
    assert not set(fresh) & set(codes)
    assert (await site.login(0, codes[5]))[1].status_code == 401
    for body in ({"password": "yanlis", "code": fresh[0]}, {"password": site.password, "code": "000000"}):
        assert (await teacher.post(BASE + "/disable", json=body)).status_code == 400
    assert (await teacher.post(BASE + "/disable", json={"password": site.password, "code": fresh[0]})).status_code == 204
    assert await site.stored() is None and (await site.login(0))[1].status_code == 200
    assert await site.events(0) == dict(password_failed=3, code_failed=6, second_step_on=1, recovery_renewed=1, second_step_off=1,
                                        account_attacked=1, entered_after_failures=1)


@pytest.mark.asyncio
async def test_guessing_is_limited_for_each_account(site):
    teacher, _ = await site.login(0)
    key, codes = await site.setup(teacher)
    site.app.state.limiter.reset()
    answers = [(await site.login(0, "000000"))[1].status_code for _ in range(12)]
    assert answers == [401] * 10 + [429] * 2
    assert (await site.login(0, site.code(key)))[1].status_code == 429 and (await site.login(0, codes[0]))[1].status_code == 429
    assert (await site.login(0))[1].status_code == 428 and (await site.login(1))[1].status_code == 200
    assert (await teacher.get("/users/me")).status_code == 200


@pytest.mark.asyncio
async def test_institution_can_require_it_without_locking_managers_out(site):
    settings = "/tenants/me/settings"
    manager, _ = await site.login(1)
    required = {"security": {"second_step": True}}
    assert (await manager.patch(settings, json=required)).status_code == 409  # The own account must be ready first.
    key, _ = await site.setup(manager)
    saved = await manager.patch(settings, json=required)
    assert saved.status_code == 200 and saved.json()["security"] == {"second_step": True}
    assert (await manager.get(BASE)).json()["required"] is True
    refused = await manager.post(BASE + "/disable", json={"password": site.password, "code": site.code(key)})
    assert refused.status_code == 409 and (await site.stored())["confirmed_at"]

    teacher, _ = await site.login(4)
    assert (await teacher.get("/users/")).status_code == 200  # The rule is about managers.
    assert (await manager.patch(f"/users/{site.ids[4]}/role", json={"role": "MUDUR"})).status_code == 200
    for version in ("", VERSION):
        me = await teacher.get(version + "/users/me")
        assert me.status_code == 200 and me.json()["second_step_missing"] is True
        for method, path in (("GET", "/users/"), ("GET", settings), ("GET", "/dashboard/"), ("GET", "/users/audit"),
                             ("PATCH", settings), ("PATCH", f"/users/{site.ids[1]}/role"), ("DELETE", f"/users/{site.ids[1]}/second-step")):
            answer = await teacher.request(method, version + path, json=None if method == "GET" else {})
            assert answer.status_code == 403 and "iki adımlı doğrulama" in answer.json()["detail"], path
    assert (await teacher.get("/api/v1/finance/contracts")).status_code == 403
    await site.setup(teacher)
    assert (await teacher.get("/users/me")).json()["second_step_missing"] is False
    assert (await teacher.get("/users/")).status_code == 200
    stranger, _ = await site.login(5)
    assert (await stranger.get("/users/me")).json()["second_step_missing"] is False
    assert (await stranger.get(settings)).json()["security"] == {"second_step": False}


@pytest.mark.asyncio
async def test_manager_helps_a_colleague_who_lost_the_phone(site):
    teacher, _ = await site.login(0)
    await site.setup(teacher)
    site.app.state.limiter.reset()
    manager, _ = await site.login(1)
    stranger, _ = await site.login(5)
    colleague, _ = await site.login(4)
    path = f"/users/{site.ids[0]}/second-step"
    listed = {row["id"]: row["second_step"] for row in (await manager.get("/users/")).json()}
    assert listed[str(site.ids[0])] is True and listed[str(site.ids[4])] is False
    assert {row["second_step"] for row in (await colleague.get("/users/")).json()} == {None}
    assert (await colleague.delete(path)).status_code == 403
    for api, target, status in ((stranger, site.ids[0], 404), (manager, site.ids[4], 404), (manager, uuid4(), 404),
                                (manager, site.ids[1], 409)):
        assert (await api.delete(f"/users/{target}/second-step")).status_code == status
    assert await site.stored() and (await site.login(0))[1].status_code == 428
    assert (await manager.delete(path)).status_code == 204
    assert await site.stored() is None and (await teacher.get("/users/me")).status_code == 401
    assert (await site.login(0))[1].status_code == 200
    assert "İki adımlı doğrulama" in {row["label"] for row in (await manager.get("/users/audit")).json()}
    assert await site.events(0) == dict(second_step_on=1, second_step_removed=1)
