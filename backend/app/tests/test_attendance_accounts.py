"""Exercise login, per-request tenant context, reports and attendance on PostgreSQL."""
import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app import database, middleware
from backend.app.main import app
from backend.app.security import hash_password


async def scope(conn, tenant):
    await conn.execute(text("SELECT set_config('app.current_tenant_id', :tenant, true)"),
                       {"tenant": str(tenant) if tenant else ""})


def email_for(user_id):
    return f"account-{user_id}@example.com"


async def open_push(conn, tenant):
    """The institution has settled the transfer abroad and uses mobile notifications. Closed is the default."""
    await scope(conn, tenant)
    await conn.execute(text("""UPDATE tenants SET preferences = preferences || '{"data": {"push": "contract"}}' WHERE id = :t"""), dict(t=tenant))
    await scope(conn, None)


@asynccontextmanager
async def account_fixture(monkeypatch):
    for key in ("MAIL_USERNAME", "MAIL_PASSWORD"):
        monkeypatch.delenv(key, raising=False)
    # Use the real policies, constraints and grants. Request commits release savepoints;
    # closing the connection rolls back the outer transaction and all synthetic data.
    engine = create_async_engine(database.engine.url, poolclass=NullPool, hide_parameters=True)
    async with engine.connect() as conn:
        await conn.begin()
        factory = async_sessionmaker(conn, expire_on_commit=False, autoflush=False,
                                     join_transaction_mode="create_savepoint")
        monkeypatch.setattr(database, "AsyncSessionLocal", factory)
        monkeypatch.setattr(middleware, "AsyncSessionLocal", factory)
        home, away = uuid4(), uuid4()
        for tenant in (home, away):
            await scope(conn, tenant)
            await conn.execute(text("""
                INSERT INTO public.tenants(id, name, subdomain) VALUES (:id, 'Fixture', :name)
            """), dict(id=tenant, name=tenant.hex))
        roles = ["OGRETMEN", "MUDUR", "OGRENCI", "VELI", "OGRETMEN", "MUDUR", "OGRENCI", "OGRENCI"]
        ids = [uuid4() for _ in roles]
        password = uuid4().hex
        digest = hash_password(password)
        for index, role in enumerate(roles):
            await scope(conn, away if index == 5 else home)
            await conn.execute(text("""
                INSERT INTO public.users
                    (id, tenant_id, first_name, last_name, email, password_hash, role, is_active)
                VALUES (:id, :tenant, :name, 'Test', :email, :digest, :role, true)
            """), dict(id=ids[index], tenant=away if index == 5 else home, name=f"Account {index}",
                       email=email_for(ids[index]), digest=digest, role=role))
        await conn.execute(text("""
            INSERT INTO public.student_parents(id, tenant_id, student_id, parent_id)
            VALUES (:id, :tenant, :student, :parent)
        """), dict(id=uuid4(), tenant=home, student=ids[2], parent=ids[3]))
        # The teachers here are responsible for the whole institution. test_staff_scope.py covers narrower duties.
        await conn.execute(text("INSERT INTO public.staff_scopes(tenant_id, staff_id, everyone) VALUES (:tenant, :staff, true)"),
                           [dict(tenant=home, staff=ids[index]) for index in (0, 4)])
        await scope(conn, None)
        app.state.limiter.reset()
        try:
            yield app, conn, [str(i) for i in ids], password, str(away), home
        finally:
            app.state.limiter.reset()


def test_attendance_across_accounts(monkeypatch):
    asyncio.run(check_accounts(monkeypatch))


async def check_accounts(monkeypatch):
    async with account_fixture(monkeypatch) as (app, conn, ids, password, away, home):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            async def login(index):
                api.headers.pop("Authorization", None)
                login_result = await api.post("/auth/login", json={
                    "email": email_for(ids[index]), "password": password,
                })
                assert login_result.status_code == 200
                api.headers["Authorization"] = "Bearer " + login_result.json()["access_token"]
                me = await api.get("/users/me")
                assert me.status_code == 200 and me.json()["id"] == ids[index]
                return me.json()["role"]

            assert await login(0) == "OGRETMEN"
            path = "/study-sessions"
            report = path + "/reports/attendance"
            created = []
            for n, mark in enumerate(["present", "late", "absent", "excused"]):
                target = {"student_id": ids[2]} if n < 2 else {"student_ids": [ids[2], ids[6]]}
                result = await api.post(path + "/assign", json={
                    **target, "subject": f"Etüt {n}", "teacher_id": ids[0],
                    "start_datetime": f"2024-06-0{n+1}T10:00:00+03:00",
                    "end_datetime": f"2024-06-0{n+1}T11:00:00+03:00",
                })
                assert result.status_code == 201
                sid = result.json()["id"]
                created.append(sid)
                payload = dict(student_id=ids[2], status=mark, note=f"Not {n}")
                assert (await api.put(f"{path}/{sid}/attendance", json=payload)).status_code == 200
                table, column = ("study_sessions", "id") if n < 2 else ("study_session_students", "session_id")
                await scope(conn, home)
                saved = (await conn.execute(text(
                    f"SELECT attendance_status, attendance_note FROM public.{table} "
                    f"WHERE {column}=:id AND student_id=:student"
                ), dict(id=sid, student=ids[2]))).one()
                assert tuple(saved) == (mark, f"Not {n}")
                await scope(conn, None)

            roster = f"{path}/{created[2]}/attendance"
            assert await login(1) == "MUDUR"
            rows = (await api.get(roster)).json()
            assert {row["student_id"]: row["note"] for row in rows} == {ids[2]: "Not 2", ids[6]: None}
            assert (await api.get(roster, headers={"X-Tenant-ID": away})).status_code == 403
            assert await login(4) == "OGRETMEN"
            assert (await api.get(roster)).status_code == 404
            assert await login(5) == "MUDUR"
            assert (await api.get(roster)).status_code == 404

            assert await login(2) == "OGRENCI"
            assert (await api.get(roster)).status_code == 403
            own = (await api.get(report)).json()
            assert own["attended_count"] == 2 and own["absent_count"] == 1
            assert own["total_past_sessions"] == 3
            assert [r["status"] for r in own["records"]] == ["excused", "absent", "late", "present"]
            assert all("note" not in r for r in own["records"])
            assert await login(3) == "VELI"
            assert [r["id"] for r in (await api.get("/parent/my-children")).json()] == [ids[2]]
            assert (await api.get(report, params={"student_id": ids[2]})).json() == own
            assert (await api.get(report, params={"student_id": ids[6]})).status_code == 403
            sessions = (await api.get("/parent/child-sessions/" + ids[2])).json()["sessions"]
            assert {row["session_id"] for row in sessions} == set(created)
            assert [row["attendance_status"] for row in sessions] == ["excused", "absent", "late", "present"]
            assert all("attendance_note" not in row for row in sessions)
            assert (await api.get("/parent/child-sessions/" + ids[7])).status_code == 403
            assert await login(1) == "MUDUR"
            changed = await api.patch(f"/users/{ids[4]}/role", json={"role": "OGRENCI_KOCU"})
            assert changed.status_code == 200
            assert await login(4) == "OGRENCI_KOCU"
            assert (await api.get(roster)).status_code == 403
            assert await login(0) == "OGRETMEN"
            assert (await api.get(roster)).json() == rows
            # The aggregate state of a group must never become a missing student's mark.
            assert await login(6) == "OGRENCI"
            assert (await api.get(report)).json()["records"] == []
