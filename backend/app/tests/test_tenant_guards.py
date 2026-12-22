"""Exercise ORM guards and the real tenant policies in one rollback-only transaction."""
import asyncio
from contextlib import aclosing
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import select, text, update

from backend.app import database
from backend.app.models import StudentProfile, User
from backend.app.tests.test_attendance_accounts import account_fixture, email_for, scope


def test_tenant_guards(monkeypatch):
    asyncio.run(check_tenant_guards(monkeypatch))


async def check_tenant_guards(monkeypatch):
    async with account_fixture(monkeypatch) as (app, conn, ids, password, away, home):
        for tenant, member, other in [(home, ids[2], ids[5]), (UUID(away), ids[5], ids[2])]:
            await scope(conn, tenant)
            await conn.execute(text("""
                INSERT INTO public.student_profiles (user_id, tenant_id) VALUES (:member, :tenant)
            """), {"member": member, "tenant": tenant})
            token = database.current_tenant_id_ctx.set(tenant)
            try:
                async with aclosing(database.get_db_session()) as stream:
                    db = await anext(stream)
                    assert set(await db.scalars(select(User.tenant_id))) == {tenant}
                    assert list(await db.scalars(select(StudentProfile.user_id))) == [UUID(member)]
                    assert await db.get(User, UUID(other)) is None
                    await db.commit()
                    assert await db.scalar(text("SELECT current_setting('app.current_tenant_id')")) == str(tenant)
                    result = await db.execute(update(User).where(User.id == UUID(other)).values(first_name="Other"))
                    assert result.rowcount == 0
                    db.add(StudentProfile(tenant_id=UUID(away) if tenant == home else home, user_id=UUID(other)))
                    with pytest.raises(ValueError, match="Kurum"):
                        await db.flush()
                    await db.rollback()
            finally:
                database.current_tenant_id_ctx.reset(token)

        await conn.execute(text("UPDATE public.users SET email=:email WHERE id=:id"),
                           {"email": email_for(ids[1]), "id": ids[5]})
        await scope(conn, None)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            form = dict(email=email_for(ids[1]), password=password)
            lookup = text("SELECT * FROM public.login_tenants(:email, :code)")
            matches = await conn.scalars(lookup, {"email": form["email"], "code": None})
            assert set(matches) == {home, UUID(away)}
            missing = await api.post("/auth/login", json=dict(form, email=email_for(uuid4())))
            wrong = await api.post("/auth/login", json=dict(form, email=email_for(ids[0]), password=uuid4().hex))
            ambiguous = await api.post("/auth/login", json=form)
            assert missing.status_code == wrong.status_code == ambiguous.status_code == 401
            assert missing.json() == wrong.json() == ambiguous.json()
            assert set(missing.json()) == {"detail"}
            for tenant, expected in [(home, ids[1]), (UUID(away), ids[5])]:
                await scope(conn, None)
                matches = await conn.scalars(lookup, {"email": form["email"], "code": tenant.hex})
                assert matches.all() == [tenant]
                login = await api.post("/auth/login", json=dict(form, subdomain=tenant.hex))
                assert login.status_code == 200
                headers = {"Authorization": "Bearer " + login.json()["access_token"]}
                assert (await api.get("/users/me", headers=headers)).json()["id"] == expected


@pytest.mark.asyncio
async def test_registration_and_scoped_lookup(monkeypatch):
    async with account_fixture(monkeypatch) as (app, conn, ids, password, _, home):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            code = uuid4().hex
            form = dict(email=email_for(uuid4()), password=password, subdomain=code)
            signup = dict(form, tenant_name="Test", first_name="New", last_name="Account")
            created = await api.post("/auth/register", json=signup)
            assert created.status_code == 201
            tenant = created.json()["tenant_id"]
            assert (await api.post("/auth/register", json=signup)).status_code == 400
            assert (await api.post("/auth/login", json=dict(form, subdomain=home.hex))).status_code == 401
            assert (await api.post("/auth/login", json=dict(form, password=uuid4().hex))).status_code == 401
            logged = await api.post("/auth/login", json=form)
            assert logged.status_code == 200
            api.headers["Authorization"] = "Bearer " + logged.json()["access_token"]
            me = await api.get("/users/me", headers={"Host": code + ".example.test"})
            assert me.status_code == 200
            assert (me.json()["tenant_id"], me.json()["role"]) == (tenant, "MUDUR")
            assert (await api.get("/users/me", headers={"Host": home.hex + ".example.test"})).status_code == 403
            assert (await api.get("/users/me", headers={"X-Tenant-ID": str(home)})).status_code == 403
            await scope(conn, tenant)
            await conn.execute(text("UPDATE public.tenants SET is_active=false WHERE id=:id"), {"id": tenant})
            assert (await api.get("/users/me")).status_code == 401
            assert (await api.post("/auth/login", json=form)).status_code == 401


@pytest.mark.asyncio
async def test_deactivate_student_preserves_history(monkeypatch):
    async with account_fixture(monkeypatch) as (app, conn, ids, password, _, tenant):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            async def sign_in(index):
                return await api.post("/auth/login", json={"email": email_for(ids[index]), "password": password})

            async def headers(index):
                result = await sign_in(index)
                assert result.status_code == 200
                return {"Authorization": "Bearer " + result.json()["access_token"]}

            manager, student = await headers(1), await headers(2)
            path = "/users/" + ids[2]
            for actor in (student, await headers(0), await headers(3)):
                assert (await api.delete(path, headers=actor)).status_code == 403
            assert (await api.delete(path, headers=await headers(5))).status_code == 404
            assert (await api.delete("/users/" + ids[1], headers=manager)).status_code == 409
            assert (await api.delete("/users/" + ids[0], headers=manager)).status_code == 409
            assert (await api.get("/users/me", headers=student)).status_code == 200
            assert (await api.delete(path, headers=manager)).status_code == 204
            assert (await api.get("/users/me", headers=student)).status_code in (401, 403)
            assert (await sign_in(2)).status_code in (401, 403)
            users = (await api.get("/users/", headers=manager)).json()
            assert not next(u for u in users if u["id"] == ids[2])["is_active"]
            options = await api.get("/study-sessions/assignment-options", headers=manager)
            assert options.status_code == 200
            assert {s["id"] for s in options.json()["students"]} == {ids[6], ids[7]}
            task = dict(title="Fen", description="Test", student_ids=[ids[2]], due_date="2030-01-01T12:00:00+03:00")
            assert (await api.post("/homeworks/", headers=manager, json=task)).status_code == 404
            await scope(conn, tenant)
            assert await conn.scalar(text("""
                SELECT count(*) FROM student_parents WHERE student_id=:id AND tenant_id=:tenant
            """), {"id": ids[2], "tenant": tenant}) == 1
            assert await conn.scalar(text("""
                SELECT count(*) FROM users WHERE tenant_id=:tenant AND role='MUDUR' AND is_active
            """), {"tenant": tenant}) == 1

            restore = path + "/reactivate"
            assert (await api.patch(restore, headers=await headers(0))).status_code == 403
            assert (await api.patch(restore, headers=await headers(5))).status_code == 404
            assert (await api.patch("/users/" + ids[0] + "/reactivate", headers=manager)).status_code == 409
            assert (await api.patch(restore, headers=manager)).status_code == 204
            assert (await api.get("/users/me", headers=student)).status_code == 401
            fresh = await headers(2)
            assert (await api.patch(restore, headers=manager)).status_code == 204
            assert (await api.get("/users/me", headers=fresh)).json()["id"] == ids[2]
            await scope(conn, tenant)
            assert await conn.scalar(text("""
                SELECT count(*) FROM student_parents WHERE student_id=:id AND tenant_id=:tenant
            """), {"id": ids[2], "tenant": tenant}) == 1


@pytest.mark.asyncio
async def test_auth_rate_limits(monkeypatch):
    async with account_fixture(monkeypatch) as (app, _, ids, password, _, _):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            login = {"email": email_for(ids[1]), "password": password}
            for _ in range(10):
                assert (await api.post("/auth/login", json=login)).status_code == 200
            limited = await api.post("/auth/login", json=dict(login, email=email_for(uuid4())),
                                     headers={"X-Forwarded-For": "192.0.2.10"})
            assert limited.status_code == 429
            assert limited.json() == {"detail": "Çok fazla istek. Lütfen daha sonra tekrar deneyin."}
            assert (await api.post("/auth/login", json=login)).status_code == 429
            for _ in range(5):
                signup = dict(login, email=email_for(uuid4()), tenant_name="Test", first_name="New", last_name="Account",
                              subdomain=uuid4().hex)
                assert (await api.post("/auth/register", json=signup)).status_code == 201
            result = await api.post("/auth/register", json=signup)
            assert result.status_code == 429 and result.json() == limited.json()
        transport = httpx.ASGITransport(app=app, client=("192.0.2.20", 443))
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as other:
            assert (await other.post("/auth/login", json=login)).status_code == 200
