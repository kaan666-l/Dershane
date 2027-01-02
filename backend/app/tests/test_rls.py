"""Raw SQL against migrated public tables, using only the runtime URL."""
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from backend.app.database import engine
from backend.app.tests.test_attendance_accounts import scope

pytestmark = pytest.mark.asyncio

# Each INSERT is first exercised with its own tenant; reuse it to verify
# SQLSTATE 42501, rather than accepting NOT NULL, FK or duplicate-key errors.
ROWS = {
    "tenants": "(id, name, subdomain) VALUES (:t, 'RLS', :name)",
    "users": """(id, tenant_id, first_name, last_name, email, password_hash, role, is_active)
        VALUES (:u, :t, 'RLS', 'Fixture', :email, 'disabled', 'OGRENCI', true)""",
    "audit_logs": """(id,tenant_id,user_id,action,path) VALUES (:id,:t,:u,'POST','/test')""",
    "security_events": "(tenant_id,kind,actor_id) VALUES (:t,'test',:u)",
    "deliveries": "(id,tenant_id,user_id,channel,title) VALUES (:id,:t,:u,'mail',:name)",
    "enrolment_files": "(id,tenant_id,student_id,kind,on_date,steps,created_by) VALUES (:id,:t,:u,'join',current_date,'[{}]',:u)",
    "candidates": "(id,tenant_id,first_name,last_name,source,created_by) VALUES (:id,:t,'RLS','Aday','web',:u)",
    "candidate_events": "(id,tenant_id,candidate_id,kind,text,actor_id) VALUES (:id,:t,:id,'note','Test',:u)",
    "student_papers": "(id,tenant_id,student_id,kind,title,term,state,actor_id,decided_at) VALUES (:id,:t,:u,'0a1b2c3d','Test','','received',:u,now())",
    "class_stays": """(id,tenant_id,student_id,started_at,ended_at,outcome,actor_id)
        VALUES (:id,:t,:u,now() - interval '1 day',now(),'moved',:u)""",
    "data_requests": "(id,tenant_id,person_id,kind,received_on) VALUES (:id,:t,:u,'access',current_date)",
    "account_grants": """(tenant_id, user_id, digest, purpose, expires_at, version)
        VALUES (:t, :u, decode('ff','hex'), 'reset', now(), 0)""",
    "second_factors": "(tenant_id, user_id, secret) VALUES (:t, :u, 'RLS')",
    "classrooms": "(id, tenant_id, name, capacity, grade_level) VALUES (:room, :t, 'A', 10, 12)",
    "staff_scopes": "(tenant_id, staff_id, student_id) VALUES (:t, :teacher, :u)",
    "class_schedules": """(id, tenant_id, classroom_id, teacher_id, subject, day_of_week, start_time, end_time)
        VALUES (:id, :t, :room, :teacher, 'Test', 1, '09:00', '10:00')""",
    "lesson_changes": "(id, tenant_id, lesson_id, day, actor_id, changed_at) VALUES (:id, :t, :id, current_date, :u, now())",
    "exam_uploads": "(id, tenant_id, title, exam_date, students, actor_id) VALUES (:id, :t, 'Test', current_date, 1, :u)",
    "study_plans": """(id, tenant_id, student_id, topic, topic_key, kind, actor_id)
        VALUES (:id, :t, :u, 'Test', 'test', 'study', :teacher)""",
    "exam_layouts": "(id, tenant_id, name, header, plan, actor_id) VALUES (:id, :t, 'Test', 'x', '{}', :u)",
    "call_tasks": """(id, tenant_id, student_id, kind, events, state, due_on, opened_at)
        VALUES (:id, :t, :u, 'absence', '[]', 'open', current_date, now())""",
    "call_notes": "(id, tenant_id, task_id, actor_id, result) VALUES (:id, :t, :id, :u, 'missed')",
    "study_waits": """(id, tenant_id, student_id, teacher_id, subject, start_datetime, end_datetime)
        VALUES (:id, :t, :u, :teacher, 'Test', now(), now() + interval '1 hour')""",
    "timetable_drafts": "(id, tenant_id, lessons, actor_id, updated_at) VALUES (:id, :t, '[]', :u, now())",
    "student_profiles": "(user_id, tenant_id, classroom_id) VALUES (:u, :t, :room)",
    "teacher_profiles": "(user_id, tenant_id, branch) VALUES (:teacher, :t, 'Test')",
    "student_parents": "(id, tenant_id, student_id, parent_id) VALUES (:id, :t, :u, :parent)",
    "practice_exams": """(id, tenant_id, student_id, title, exam_date, topics)
        VALUES (:id, :t, :u, 'RLS', current_date, '[]')""",
    "student_risk_logs": """(id, tenant_id, student_id, risk_level, reason)
        VALUES (:id, :t, :u, 'HIGH', 'Test')""",
    "contracts": """(id, tenant_id, student_id, total_amount, installment_count)
        VALUES (:contract, :t, :u, 1, 1)""",
    "installments": """(id, tenant_id, contract_id, installment_number, amount, due_date, status)
        VALUES (:id, :t, :contract, 1, 1, current_date, 'UNPAID')""",
    "installment_reminders": "(tenant_id, installment_id, user_id, stage) VALUES (:t, :id, :parent, 'due')",
    "payments": "(id, tenant_id, installment_id, amount, method, paid_on) VALUES (:id, :t, :id, 1, 'CASH', current_date)",
    "cash_counts": """(tenant_id, number, through, opening, cash_in, cash_out, counted, handed_over, transfers, notes, actor_id)
        VALUES (:t, 1, 0, 1, 0, 0, 1, 0, 0, 0, :u)""",
    "personal_exams": """(id, tenant_id, student_id, title, exam_date, topics)
        VALUES (:id, :t, :u, 'RLS', current_date, '[]')""",
    "teacher_notes": """(id, tenant_id, teacher_id, student_id, tags, body)
        VALUES (:id, :t, :teacher, :u, '[]', 'Test')""",
    "teacher_note_recipients": "(tenant_id, note_id, parent_id) VALUES (:t, :id, :parent)",
    "device_tokens": "(id, tenant_id, user_id, fcm_token) VALUES (:id, :t, :u, :name)",
    "homeworks": """(id, tenant_id, teacher_id, title, description, due_date)
        VALUES (:hw, :t, :teacher, 'Test', 'Test', now())""",
    "homework_submissions": """(id, tenant_id, homework_id, student_id, status)
        VALUES (:id, :t, :hw, :u, 'PENDING')""",
    "notifications": """(id, tenant_id, user_id, title, message, type, is_read)
        VALUES (:id, :t, :u, 'Test', 'Test', 'SYSTEM', false)""",
    "study_sessions": """(id, tenant_id, teacher_id, group_member_id, subject, start_datetime, end_datetime, status)
        VALUES (:study, :t, :teacher, :u, 'Test', now(), now() + interval '1 hour', 'CONFIRMED')""",
    "study_session_students": """(tenant_id, session_id, student_id, attendance_status)
        VALUES (:t, :study, :u, 'absent')""",
    "lesson_marks": """(id, tenant_id, student_id, lesson_id, teacher_id, classroom_id, subject, start_datetime, end_datetime, status)
        VALUES (:id, :t, :u, :id, :teacher, :room, 'Test', now(), now() + interval '1 hour', 'absent')""",
    "attendance_corrections": """(id, tenant_id, student_id, kind, event_id, subject, start_datetime, old_status, new_status, actor_id)
        VALUES (:id, :t, :u, 'lesson', :id, 'Test', now(), 'absent', 'present', :teacher)""",
    "teacher_availabilities": """(id, tenant_id, teacher_id, day_of_week, start_time, end_time)
        VALUES (:id, :t, :teacher, 2, '09:00', '11:00')""",
    "teacher_leaves": """(id, tenant_id, teacher_id, start_datetime, end_datetime)
        VALUES (:id, :t, :teacher, now(), now() + interval '1 hour')""",
    "tenant_holidays": """(id, tenant_id, name, start_datetime, end_datetime)
        VALUES (:id, :t, 'Test', now(), now() + interval '1 day')""",
}

# Rows that the application may add and, with the data of a person, remove. It may never change them.
FIXED = {"attendance_corrections", "payments", "candidate_events", "class_stays", "call_notes"}


@pytest_asyncio.fixture
async def runtime():
    pool = create_async_engine(engine.url, pool_size=1, max_overflow=0, hide_parameters=True)
    try:
        async with pool.connect() as conn:
            role = (await conn.execute(text("""
                SELECT current_user, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolreplication
                FROM pg_roles WHERE rolname=current_user
            """))).one()
            assert tuple(role) == ("dershane_app", False, False, False, False, False)
        yield pool
    finally:
        await pool.dispose()


async def denied(conn, sql, params=None):
    with pytest.raises(DBAPIError) as error:
        async with conn.begin_nested():
            await conn.execute(text(sql), params or {})
    assert error.value.orig.sqlstate == "42501", sql


async def seed(conn):
    values = {key: uuid4() for key in ("t", "u", "teacher", "parent", "room", "contract", "hw", "study", "id")}
    values.update(name=values["t"].hex, email=f"{values['u']}@example.com")
    await scope(conn, values["t"])
    for table, row in ROWS.items():
        await conn.execute(text(f"INSERT INTO public.{table} {row}"), values)
        if table == "users":
            for key, role in (("teacher", "OGRETMEN"), ("parent", "VELI")):
                await conn.execute(text("""
                    INSERT INTO public.users (id, tenant_id, first_name, last_name, email, password_hash, role, is_active)
                    VALUES (:uid, :t, 'RLS', 'Fixture', :address, 'disabled', :role, true)
                """), dict(t=values["t"], uid=values[key], role=role, address=f"{values[key]}@example.com"))
    return values


async def test_tenant_matrix(runtime):
    async with runtime.connect() as conn:
        # No commit: the outer transaction is always rolled back on close.
        tables = (await conn.execute(text("""
            SELECT c.relname, c.relrowsecurity AND c.relforcerowsecurity AND c.relowner <> current_user::regrole
            FROM pg_class c WHERE c.relnamespace='public'::regnamespace AND c.relkind IN ('r','p')
              AND (c.relname='tenants' OR EXISTS (SELECT FROM pg_attribute a WHERE a.attrelid=c.oid
                   AND a.attname='tenant_id' AND NOT a.attisdropped))
        """))).all()
        assert dict(tables) == dict.fromkeys(ROWS, True)
        a, b = await seed(conn), await seed(conn)
        await conn.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        for table, row in ROWS.items():
            key = "id" if table == "tenants" else "tenant_id"
            where = f"public.{table} WHERE {key}=:t"
            count = text(f"SELECT count(*) FROM {where}")
            await scope(conn, b["t"])
            assert await conn.scalar(count, b) > 0, table
            for tenant in (a["t"], None):
                await scope(conn, tenant)
                assert await conn.scalar(count, b) == 0, table
                change = f"UPDATE public.{table} SET {key}={key} WHERE {key}=:t"
                if table in FIXED:
                    await denied(conn, change, b)
                else:
                    assert (await conn.execute(text(change), b)).rowcount == 0, table
                assert (await conn.execute(text(f"DELETE FROM {where}"), b)).rowcount == 0, table
                await denied(conn, f"INSERT INTO public.{table} {row}", b)
            await scope(conn, a["t"])
            assert await conn.scalar(count, a) > 0, table
            await denied(conn, f"UPDATE public.{table} SET {key}=:other WHERE {key}=:t",
                         {"t": a["t"], "other": b["t"]})
        assert not await conn.scalar(text("SELECT * FROM public.login_tenants(:email, NULL)"), b)
        await conn.rollback()


async def test_runtime_privileges_and_pool(runtime):
    async with runtime.connect() as conn:
        assert not await conn.scalar(text("SELECT has_schema_privilege('public', 'CREATE')"))
        assert not await conn.scalar(text("SELECT pg_has_role('dershane_lookup', 'MEMBER')"))
        for table in ROWS:
            assert not await conn.scalar(text(
                "SELECT has_table_privilege(:table, 'TRUNCATE,TRIGGER,REFERENCES')"
            ), {"table": "public." + table})
        await denied(conn, "CREATE TABLE public.dershane_rls_ddl_probe (id integer)")
        await denied(conn, "SET LOCAL session_replication_role = origin")
        await denied(conn, "SELECT * FROM public.alembic_version")
        pid = await conn.scalar(text("SELECT pg_backend_pid()"))
    for action in ("commit", "rollback"):
        async with runtime.connect() as conn:
            await scope(conn, uuid4())
            await getattr(conn, action)()
        async with runtime.connect() as conn:
            assert await conn.scalar(text("SELECT pg_backend_pid()")) == pid
            assert await conn.scalar(text("SELECT nullif(current_setting('app.current_tenant_id', true), '')")) is None
            for table in ROWS:
                assert not await conn.scalar(text(f"SELECT EXISTS(SELECT FROM public.{table})")), table
