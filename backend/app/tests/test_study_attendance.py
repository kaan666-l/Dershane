"""Exercise the real router against connection-local PostgreSQL fixtures."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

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
        for table in ("users", "classrooms", "student_profiles", "study_sessions", "study_session_students",
                      "teacher_leaves", "tenant_holidays", "teacher_availabilities", "staff_scopes", "class_schedules",
                      "lesson_marks", "attendance_corrections"):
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

        # Real assignment and attendance paths, without touching tenant data.
        await conn.execute(text("""
            INSERT INTO pg_temp.users
            (id, tenant_id, first_name, last_name, email, password_hash, role, is_active)
            VALUES (:teacher, :tenant, 'Test', 'Öğretmen', 'teacher@example.invalid', '-', 'OGRETMEN', true)
        """), dict(teacher=actor.id, tenant=actor.tenant_id))
        await conn.execute(text("INSERT INTO pg_temp.staff_scopes (tenant_id, staff_id, everyone) VALUES (:tenant, :teacher, true)"),
                           dict(teacher=actor.id, tenant=actor.tenant_id))
        room_id = uuid4()
        await conn.execute(text("""
            INSERT INTO pg_temp.classrooms (id, tenant_id, name, capacity, grade_level)
            VALUES (:room, :tenant, 'Etüt 1', 3, 12)
        """), dict(room=room_id, tenant=actor.tenant_id))
        pair = [first["student_id"], second["student_id"]]
        await conn.execute(text("""
            UPDATE pg_temp.student_profiles SET classroom_id=:room, class_branch='11-B'
            WHERE tenant_id=:tenant AND user_id IN (:first, :second)
        """), dict(room=room_id, tenant=actor.tenant_id, first=pair[0], second=pair[1]))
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
            assert daily.json()[0]["class_branch"] == "11-B"
            assert [row["status"] for row in daily.json()] == [None, "present"]
            for invalid, code in [(other, 404), (foreign, 404), (future, 400), (first, 422),
                                  (dict(second, student_id=first["student_id"]), 404),
                                  (dict(second, status="invalid"), 422), (dict(second, note="x"*501), 422)]:
                assert (await client.put(path, json=[first, invalid])).status_code == code
                assert (await client.get(single)).json()[0]["status"] is None

            assert (await client.patch(single, json={"status": "COMPLETED"})).status_code == 200
            assert (await client.get(single)).json()[0]["status"] == "present"
            assert (await client.put(path, json=[first, dict(second, status="late")])).status_code == 422
            assert (await client.put(path, json=[first, dict(second, status="late", reason="Derse geç geldi")])).status_code == 200
            for mark in ("present", "late", "absent", "excused"):
                payload = dict(student_id=first["student_id"], status=mark, note="Örnek not", reason="Deneme")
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
            actor.role = UserRole.OGRETMEN
            assert (await client.patch(f"/study-sessions/{second['session_id']}/attendance",
                                       json={"status": "ABSENT"})).status_code == 400
            options = (await client.get("/study-sessions/assignment-options")).json()
            assert foreign["student_id"] not in {r["id"] for r in options["students"]}
            assert [t["id"] for t in options["teachers"]] == [str(actor.id)]
            assign = "/study-sessions/assign"
            base = dict(teacher_id=str(actor.id), subject="Fizik",
                        start_datetime="2024-03-01T09:00:00+03:00", end_datetime="2024-03-01T10:00:00+03:00")
            for invalid, code in [({}, 422), (dict(student_id=pair[0], student_ids=pair), 422),
                                  (dict(student_ids=pair[:1]*2), 422), (dict(class_branch="boş"), 422),
                                  (dict(student_ids=[pair[0], foreign["student_id"]]), 404),
                                  (dict(student_id=pair[0], teacher_id=str(uuid4())), 403)]:
                res = await client.post(assign, json={**base, **invalid})
                assert res.status_code == code, res.text
            for index, target in enumerate([dict(student_id=pair[0]), dict(student_ids=pair),
                                            dict(target_classroom_id=str(room_id)), dict(class_branch="11-B")]):
                if index == 2:
                    actor.role = UserRole.MUDUR
                payload = {**base, **target, "classroom_id": str(room_id),
                           "start_datetime": f"2024-03-0{index+1}T09:00:00+03:00",
                           "end_datetime": f"2024-03-0{index+1}T10:00:00+03:00"}
                res = await client.post(assign, json=payload)
                assert res.status_code == 201, res.text
                sid = res.json()["id"]
                endpoint = f"/study-sessions/{sid}/attendance"
                expected = pair if index else pair[:1]
                assert (await client.post(assign, json=payload)).status_code == 400
                roster = (await client.get(endpoint)).json()
                assert {r["student_id"] for r in roster} == set(expected)
                marks = [dict(session_id=sid, student_id=student, status=mark, note=str(n))
                         for n, (student, mark) in enumerate(zip(expected, ["late", "excused"]))]
                invalid = dict(marks[0], student_id=other["student_id"])
                assert (await client.put(path, json=marks + [invalid])).status_code == 404
                assert all(r["status"] is None for r in (await client.get(endpoint)).json())
                assert (await client.put(path, json=marks)).status_code == 200
                if index == 3:
                    await conn.execute(text("""
                        UPDATE pg_temp.student_profiles SET class_branch='10-A' WHERE tenant_id=:tenant
                    """), dict(tenant=actor.tenant_id))
                    await conn.commit()
                saved = (await client.get(endpoint)).json()
                assert {(r["student_id"], r["status"], r["note"]) for r in saved} == {
                    (r["student_id"], r["status"], r["note"]) for r in marks}
                if index:
                    assert (await client.put(endpoint, json=dict(
                        student_id=pair[0], status="absent", reason="Yanlış işaretlenmiş"))).status_code == 200
                    saved = {r["student_id"]: r for r in (await client.get(endpoint)).json()}
                    assert saved[pair[1]]["status"] == "excused" and saved[pair[0]]["note"] == "0"
            report = await client.get("/study-sessions/reports/attendance", params={"student_id": pair[1]})
            assert report.json()["total_past_sessions"] == 1
            assert sid in {s["id"] for s in (await client.get("/study-sessions/schedule")).json()}
            actor.role = UserRole.OGRENCI
            assert (await client.post(assign, json=payload)).status_code == 403
            assert (await client.get("/study-sessions/assignment-options")).status_code == 403
            actor.id = UUID(pair[0])
            assert sid in {s["id"] for s in (await client.get("/study-sessions/schedule")).json()}
            actor.id = UUID(other["student_id"])
            assert sid not in {s["id"] for s in (await client.get("/study-sessions/schedule")).json()}
