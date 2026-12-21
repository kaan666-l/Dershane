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
