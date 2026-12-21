"""Exercise login, per-request tenant context, reports and attendance on PostgreSQL."""
import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app import database, middleware
from backend.app.portal import router as portal
from backend.app.routers import (
    auth, availability, classrooms, holidays, homework, notifications, parent, study_sessions, tenant as settings, users,
)
from backend.app.security import hash_password


@asynccontextmanager
async def account_fixture(monkeypatch):
    # Temporary copies disappear with this connection, including committed test data.
    engine = create_async_engine(database.engine.url, poolclass=NullPool, hide_parameters=True)
    async with engine.connect() as conn:
        for table in ("tenants", "users", "student_profiles", "teacher_profiles", "student_parents",
                      "study_sessions", "study_session_students", "classrooms", "teacher_leaves",
                      "tenant_holidays", "teacher_availabilities", "notifications", "device_tokens",
                      "contracts", "installments", "homeworks", "homework_submissions"):
            await conn.execute(text(
                f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING DEFAULTS INCLUDING CONSTRAINTS)"
            ))
        factory = async_sessionmaker(conn, expire_on_commit=False, autoflush=False)
        monkeypatch.setattr(database, "AsyncSessionLocal", factory)
        monkeypatch.setattr(middleware, "AsyncSessionLocal", factory)
        home, away = uuid4(), uuid4()
        for tenant in (home, away):
            await conn.execute(text("""
                INSERT INTO pg_temp.tenants(id, name, subdomain) VALUES (:id, 'Fixture', :name)
            """), dict(id=tenant, name=tenant.hex))
        roles = ["OGRETMEN", "MUDUR", "OGRENCI", "VELI", "OGRETMEN", "MUDUR", "OGRENCI", "OGRENCI"]
        ids = [uuid4() for _ in roles]
        password = uuid4().hex
        digest = hash_password(password)
        for index, role in enumerate(roles):
            await conn.execute(text("""
                INSERT INTO pg_temp.users
                    (id, tenant_id, first_name, last_name, email, password_hash, role, is_active)
                VALUES (:id, :tenant, :name, 'Test', :email, :digest, :role, true)
            """), dict(id=ids[index], tenant=away if index == 5 else home, name=f"Account {index}",
                       email=f"account{index}@example.com", digest=digest, role=role))
        await conn.execute(text("""
            INSERT INTO pg_temp.student_parents(id, tenant_id, student_id, parent_id)
            VALUES (:id, :tenant, :student, :parent)
        """), dict(id=uuid4(), tenant=home, student=ids[2], parent=ids[3]))
        await conn.commit()
        app = FastAPI()
        app.add_middleware(middleware.TenantResolutionMiddleware)
        for module in (auth, users, parent, study_sessions, availability, holidays, classrooms, notifications, settings, homework, portal):
            app.include_router(module.router)
        yield app, conn, [str(i) for i in ids], password, str(away)


def test_attendance_across_accounts(monkeypatch):
    asyncio.run(check_accounts(monkeypatch))


async def check_accounts(monkeypatch):
    async with account_fixture(monkeypatch) as (app, conn, ids, password, away):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            async def login(index):
                api.headers.pop("Authorization", None)
                login_result = await api.post("/auth/login", json={
                    "email": f"account{index}@example.com", "password": password,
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
                saved = (await conn.execute(text(
                    f"SELECT attendance_status, attendance_note FROM pg_temp.{table} "
                    f"WHERE {column}=:id AND student_id=:student"
                ), dict(id=sid, student=ids[2]))).one()
                assert tuple(saved) == (mark, f"Not {n}")
                assert not await conn.scalar(text("SELECT nullif(current_setting('app.current_tenant_id', true),'')"))
                await conn.commit()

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
