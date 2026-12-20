"""Check isolation in disposable PostgreSQL tables without relying on RLS."""
import asyncio
from contextlib import aclosing
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select, text, update

from backend.app import database
from backend.app.models import StudentProfile, User
from backend.app.tests.test_attendance_accounts import account_fixture


def test_tenant_guards(monkeypatch):
    asyncio.run(check_tenant_guards(monkeypatch))


async def check_tenant_guards(monkeypatch):
    async with account_fixture(monkeypatch) as (app, conn, ids, password, away):
        home = await conn.scalar(text("SELECT tenant_id FROM pg_temp.users WHERE id=:id"), {"id": ids[0]})
        await conn.execute(text("""
            INSERT INTO pg_temp.student_profiles (user_id, tenant_id)
            SELECT id, tenant_id FROM pg_temp.users WHERE id IN (:a, :b)
        """), {"a": ids[2], "b": ids[5]})
        await conn.commit()
        for tenant, member, other in [(home, ids[2], ids[5]), (UUID(away), ids[5], ids[2])]:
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

        await conn.execute(text("UPDATE pg_temp.users SET email=:email WHERE id=:id"),
                           {"email": "account1@example.com", "id": ids[5]})
        await conn.commit()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            form = dict(email="account1@example.com", password=password)
            assert (await api.post("/auth/login", json=form)).status_code == 400
            for tenant, expected in [(home, ids[1]), (UUID(away), ids[5])]:
                login = await api.post("/auth/login", json=dict(form, subdomain=tenant.hex))
                assert login.status_code == 200
                headers = {"Authorization": "Bearer " + login.json()["access_token"]}
                assert (await api.get("/users/me", headers=headers)).json()["id"] == expected
