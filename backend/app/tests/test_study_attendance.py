"""Exercise the real router against connection-local PostgreSQL fixtures."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app.database import engine, get_db_session
from backend.app.dependencies import get_current_user
from backend.app.models import UserRole
from backend.app.routers.study_sessions import router


def test_study_attendance():
    asyncio.run(exercise_attendance())


async def exercise_attendance():
    # One physical connection; each request gets a fresh ORM session.
    test_engine = create_async_engine(engine.url, poolclass=NullPool)
    async with test_engine.connect() as conn:
        for table in ("users", "classrooms", "student_profiles", "study_sessions"):
            await conn.execute(text(
                f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING DEFAULTS INCLUDING CONSTRAINTS)"
            ))
        actor = SimpleNamespace(id=uuid4(), tenant_id=uuid4(), role=UserRole.OGRETMEN, is_deleted=False)
        day = datetime(2024, 1, 10, 10, tzinfo=timezone.utc)

        async def seed(tenant, teacher, start, status="CONFIRMED"):
            sid, student = uuid4(), uuid4()
            await conn.execute(text("""
                INSERT INTO pg_temp.users
                (id, tenant_id, first_name, last_name, email, password_hash, role, is_active)
                VALUES (:student, :tenant, 'Test', 'Öğrenci', 'test@example.invalid', '-', 'OGRENCI', true)
            """), dict(student=student, tenant=tenant))
            await conn.execute(text("""
                INSERT INTO pg_temp.study_sessions
                (id, tenant_id, teacher_id, student_id, subject, start_datetime, end_datetime, status)
                VALUES (:sid, :tenant, :teacher, :student, 'Matematik', :start, :end, :status)
            """), dict(sid=sid, tenant=tenant, teacher=teacher, student=student,
                       start=start, end=start + timedelta(minutes=30), status=status))
            await conn.execute(text("""
                INSERT INTO pg_temp.student_profiles (user_id, tenant_id, class_branch)
                VALUES (:student, :tenant, '12-A')
            """), dict(student=student, tenant=tenant))
            return dict(session_id=str(sid), student_id=str(student), status="present")

        first = await seed(actor.tenant_id, actor.id, day)
        second = await seed(actor.tenant_id, actor.id, day + timedelta(hours=1), "COMPLETED")
        other = await seed(actor.tenant_id, uuid4(), day)
        foreign = await seed(uuid4(), uuid4(), day)
        future = await seed(actor.tenant_id, actor.id, datetime.now(timezone.utc) + timedelta(days=1))
        await seed(actor.tenant_id, actor.id, day, "CANCELLED")
        await seed(actor.tenant_id, actor.id, day, "PENDING")
        await seed(actor.tenant_id, actor.id, day.replace(hour=21))
        await conn.commit()

        async def session():
            async with AsyncSession(bind=conn, expire_on_commit=False) as db:
                yield db

        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db_session] = session
        app.dependency_overrides[get_current_user] = lambda: actor
        path = "/study-sessions/attendance"
        single = f"/study-sessions/{first['session_id']}/attendance"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            daily = await client.get(path, params={"day": "2024-01-10"})
            assert daily.json()[0]["class_branch"] == "12-A"
            assert [row["status"] for row in daily.json()] == [None, "present"]
            for invalid, code in [(other, 404), (foreign, 404), (future, 400), (first, 422),
                                  (dict(second, student_id=first["student_id"]), 404),
                                  (dict(second, status="invalid"), 422), (dict(second, note="x"*501), 422)]:
                assert (await client.put(path, json=[first, invalid])).status_code == code
                assert (await client.get(single)).json()[0]["status"] is None

            assert (await client.put(path, json=[first, dict(second, status="late")])).status_code == 200
            for mark in ("present", "late", "absent", "excused"):
                payload = dict(student_id=first["student_id"], status=mark, note="Örnek not")
                assert (await client.put(single, json=payload)).status_code == 200
                row = (await client.get(single)).json()[0]
                assert (row["status"], row["note"]) == (mark, "Örnek not")
            report = await client.get("/study-sessions/reports/attendance",
                                      params={"student_id": first["student_id"]})
            assert report.json()["total_past_sessions"] == 0
            actor.role = UserRole.OGRENCI
            assert (await client.get(single)).status_code == 403
            assert (await client.put(path, json=[first])).status_code == 403
            actor.role = UserRole.MUDUR
            assert (await client.put(path, json=[other])).status_code == 200
            assert (await client.put(path, json=[foreign])).status_code == 404
            assert (await client.get(f"/study-sessions/{foreign['session_id']}/attendance")).status_code == 404
