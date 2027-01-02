"""A teacher's note reaches parents once, only after the manager approves the exact text on screen."""
import asyncio
import os
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app import database
from backend.app.main import app
from backend.app.schemas.teacher_note import NoteVersion
from backend.app.services import finance_reminders, notification_service, teacher_notes
from backend.app.services.study_calendar import ISTANBUL, official_days
from backend.app.tests.test_attendance_accounts import scope
from backend.app.tests.test_calendar_portal import portal

pytestmark = pytest.mark.asyncio
BASE = "/teacher-notes"
BODY = "Son iki haftada derse katılımı belirgin biçimde azaldı."


@pytest.fixture
def pushes(monkeypatch):
    """Record what would leave the server. Firebase is never called."""
    sent = []

    async def record(tokens, title, body, data=None):
        sent.append((tokens, title, body, data))

    monkeypatch.setattr(notification_service, "send_push_notification", record)
    return sent


def as_user(login):
    async def switch(index):
        app.state.limiter.reset()
        await login(index)
    return switch


async def tenant_of(api):
    return (await api.get("/users/me")).json()["tenant_id"]


def draft(student, **changes):
    return dict(dict(student_id=student, tags=["Odaklanma", "Ödev Eksikliği"], body=BODY), **changes)


async def test_note_reaches_parent_only_after_approval(portal, pushes):
    api, login, ids, conn = portal
    switch = as_user(login)
    tenant = await tenant_of(api)
    await scope(conn, tenant)
    await conn.execute(text("INSERT INTO device_tokens (id, tenant_id, user_id, fcm_token) VALUES (:i, :t, :u, 'synthetic')"),
                       dict(i=uuid4(), t=tenant, u=ids[3]))
    await scope(conn, None)

    await switch(0)
    for bad in (dict(body=""), dict(body="   "), dict(body="x" * 501), dict(tags=[]), dict(tags=["Başka"]),
                dict(tags=["Odaklanma", "Odaklanma"]), dict(teacher_id=ids[4])):
        assert (await api.post(BASE + "/", json=draft(ids[2], **bad))).status_code == 422
    for stranger in (ids[5], ids[3], str(uuid4())):
        assert (await api.post(BASE + "/", json=draft(stranger))).status_code == 404
    created = await api.post(BASE + "/", json=draft(ids[2]))
    assert created.status_code == 201 and created.json()["status"] == "pending"
    path = f"{BASE}/{created.json()['id']}"

    # Onaydan önce velide not, bildirim veya alıcı kaydı yoktur.
    await switch(3)
    assert (await api.get(f"{BASE}/child/{ids[2]}")).json() == []
    assert (await api.get("/notifications/")).json() == []
    for action in ("read", "thank"):
        assert (await api.post(f"{path}/{action}")).status_code == 404
    await scope(conn, tenant)
    assert await conn.scalar(text("SELECT count(*) FROM teacher_note_recipients")) == 0
    await scope(conn, None)
    assert pushes == []

    await switch(1)
    assert (await api.get(BASE + "/pending-count")).json() == {"count": 1}
    note, = (await api.get(BASE + "/review")).json()
    assert note["student"] == "Account 2 Test" and note["teacher"] == "Account 0 Test"
    assert [r["name"] for r in note["recipients"]] == ["Account 3 Test"]
    edited = await api.put(path + "/text", json=dict(version=1, tags=["Odaklanma"], body="Düzenlenmiş metin"))
    assert edited.status_code == 200 and edited.json()["version"] == 2
    # Eski metni gören ikinci ekran onaylayamaz.
    assert (await api.post(path + "/approve", json={"version": 1})).status_code == 409
    approved = await api.post(path + "/approve", json={"version": 2})
    assert approved.status_code == 200 and approved.json()["decided_by"] == "Account 1 Test"
    for action, body in (("approve", {"version": 2}), ("return", {"version": 2, "reason": "Geç"})):
        assert (await api.post(f"{path}/{action}", json=body)).status_code == 409
    assert (await api.get(BASE + "/pending-count")).json() == {"count": 0}
    (tokens, title, message, data), = pushes
    assert tokens == ["synthetic"]
    assert not any(secret in f"{title}{message}{data}" for secret in ("Düzenlenmiş", "Account", "Odaklanma"))

    await switch(3)
    row, = (await api.get(f"{BASE}/child/{ids[2]}")).json()
    assert row["body"] == "Düzenlenmiş metin" and row["read_at"] is None
    assert not {"reason", "version", "recipients", "status"} & row.keys()
    assert len((await api.get("/notifications/?unread_only=true")).json()) == 1
    assert (await api.post(path + "/read")).json()["read_at"]
    assert (await api.get("/notifications/?unread_only=true")).json() == []
    first = (await api.post(path + "/thank")).json()
    assert first["thanked_at"] and (await api.post(path + "/thank")).json() == first
    assert (await api.get(f"{BASE}/child/{ids[6]}")).status_code == 403

    await switch(0)
    titles = [n["title"] for n in (await api.get("/notifications/")).json()]
    assert titles.count("Veliden teşekkür") == 1 and titles.count("Notunuz onaylandı") == 1
    await switch(1)
    history, = (await api.get(BASE + "/review?status=approved")).json()
    assert history["recipients"][0]["read_at"] and history["decided_at"]


async def test_thanking_without_reading_clears_only_own_inbox(portal, pushes):
    api, login, ids, _ = portal
    switch = as_user(login)
    other = dict(email=f"{uuid4()}@example.com", password=uuid4().hex, first_name="Diğer", last_name="Veli", role="VELI")
    second = (await api.post("/users/", json=other)).json()["id"]
    assert (await api.post("/users/link-parent", json=dict(student_id=ids[2], parent_id=second))).status_code == 201
    await switch(0)
    paths = [f"{BASE}/{(await api.post(BASE + '/', json=draft(ids[2]))).json()['id']}" for _ in range(2)]
    await switch(1)
    for path in paths:
        assert (await api.post(path + "/approve", json={"version": 1})).status_code == 200

    unread = "/notifications/?unread_only=true"
    await switch(3)
    assert len((await api.get(unread)).json()) == 2
    first = (await api.post(paths[0] + "/thank")).json()
    assert first["read_at"] and first["thanked_at"]
    # Yalnız teşekkür edilen notun bildirimi kapanır.
    left, = (await api.get(unread)).json()
    assert left["reference_id"] == paths[1].rsplit("/", 1)[1]
    assert (await api.post(paths[0] + "/thank")).json() == first

    app.state.limiter.reset()
    token = await api.post("/auth/login", json=dict(email=other["email"], password=other["password"]))
    api.headers["Authorization"] = "Bearer " + token.json()["access_token"]
    assert len((await api.get(unread)).json()) == 2
    assert all(row["read_at"] is None and row["thanked_at"] is None
               for row in (await api.get(f"{BASE}/child/{ids[2]}")).json())
    await switch(0)
    inbox = (await api.get(unread)).json()
    assert [n["title"] for n in inbox].count("Veliden teşekkür") == 1 and len(inbox) == 3


async def test_return_and_resubmit_cycle(portal, pushes):
    api, login, ids, _ = portal
    switch = as_user(login)
    await switch(0)
    path = f"{BASE}/{(await api.post(BASE + '/', json=draft(ids[2]))).json()['id']}"
    assert (await api.put(path, json=draft(ids[2]))).status_code == 409
    await switch(1)
    for reason in ({}, {"reason": "  "}):
        assert (await api.post(path + "/return", json=dict(version=1, **reason))).status_code == 422
    assert (await api.post(path + "/return", json=dict(version=1, reason="Daha yapıcı yazın."))).json()["status"] == "revision"
    assert (await api.post(path + "/approve", json={"version": 1})).status_code == 409
    await switch(4)
    assert (await api.get(BASE + "/mine")).json() == []
    assert (await api.put(path, json=draft(ids[2]))).status_code == 404
    await switch(3)
    assert (await api.get(f"{BASE}/child/{ids[2]}")).json() == [] and (await api.get("/notifications/")).json() == []
    await switch(0)
    assert (await api.get(BASE + "/mine")).json()[0]["reason"] == "Daha yapıcı yazın."
    again = await api.put(path, json=draft(ids[2], body="Yeni metin"))
    assert again.json()["status"] == "pending" and again.json()["version"] == 2 and again.json()["reason"] is None
    await switch(1)
    assert (await api.post(path + "/approve", json={"version": 2})).status_code == 200
    assert pushes == []  # Kayıtlı cihaz yoksa dış gönderim de yoktur.


async def test_roles_tenants_and_recipients(portal, pushes):
    api, login, ids, conn = portal
    switch = as_user(login)
    tenant = await tenant_of(api)
    await switch(0)
    path = f"{BASE}/{(await api.post(BASE + '/', json=draft(ids[2]))).json()['id']}"
    orphan = f"{BASE}/{(await api.post(BASE + '/', json=draft(ids[7]))).json()['id']}"
    manager_calls = [("GET", BASE + "/review", None), ("GET", BASE + "/pending-count", None),
                     ("POST", path + "/approve", {"version": 1}), ("POST", path + "/return", {"version": 1, "reason": "x"}),
                     ("PUT", path + "/text", {"version": 1, "tags": ["Odaklanma"], "body": "x"})]
    teacher_calls = [("GET", BASE + "/mine", None), ("POST", BASE + "/", draft(ids[2])), ("PUT", path, draft(ids[2]))]
    parent_calls = [("GET", f"{BASE}/child/{ids[2]}", None), ("POST", path + "/read", None), ("POST", path + "/thank", None),
                    ("GET", path + "/openings?day=2030-01-07", None),
                    ("POST", path + "/study-request", {"start_datetime": "2030-01-07T09:00:00+03:00"})]

    async def refused(calls):
        for method, url, body in calls:
            assert (await api.request(method, url, json=body)).status_code == 403, url

    await refused(manager_calls + parent_calls)
    await switch(2)
    await refused(manager_calls + teacher_calls + parent_calls)
    await switch(3)
    await refused(manager_calls + teacher_calls)
    await switch(1)
    await refused(teacher_calls + parent_calls)
    for role in ("REHBERLIKCI", "OGRENCI_KOCU"):
        await switch(1)
        assert (await api.patch(f"/users/{ids[4]}/role", json={"role": role})).status_code == 200
        await switch(4)
        await refused(manager_calls + teacher_calls + parent_calls)
    await switch(5)
    assert (await api.get(BASE + "/review")).json() == [] and (await api.get(BASE + "/pending-count")).json() == {"count": 0}
    assert (await api.post(path + "/approve", json={"version": 1})).status_code == 404

    await switch(1)
    missing = await api.post(orphan + "/approve", json={"version": 1})
    assert missing.status_code == 409 and "veli" in missing.json()["detail"]
    assert (await api.post(path + "/approve", json={"version": 1})).status_code == 200
    # Onaydan sonra bağlanan veli eski notu görmez.
    other = dict(email=f"{uuid4()}@example.com", password=uuid4().hex, first_name="Sonradan", last_name="Veli", role="VELI")
    late = (await api.post("/users/", json=other)).json()["id"]
    assert (await api.post("/users/link-parent", json=dict(student_id=ids[2], parent_id=late))).status_code == 201
    app.state.limiter.reset()
    token = await api.post("/auth/login", json=dict(email=other["email"], password=other["password"]))
    api.headers["Authorization"] = "Bearer " + token.json()["access_token"]
    assert (await api.get(f"{BASE}/child/{ids[2]}")).json() == []
    assert (await api.post(path + "/read")).status_code == 404
    # Bağı kaldırılan veli, daha önce aldığı nota da erişemez.
    await scope(conn, tenant)
    await conn.execute(text("UPDATE student_parents SET is_deleted=true WHERE parent_id=:p"), {"p": ids[3]})
    await scope(conn, None)
    await switch(3)
    assert (await api.get(f"{BASE}/child/{ids[2]}")).status_code == 403
    assert (await api.post(path + "/thank")).status_code == 404


async def test_study_request_uses_the_booking_flow(portal, pushes):
    api, login, ids, _ = portal
    switch = as_user(login)
    assert (await api.patch(f"/users/{ids[4]}/role", json={"role": "OGRENCI_KOCU"})).status_code == 200
    day = datetime.now(ISTANBUL).date() + timedelta(days=1)
    while day in official_days(day.year, "public"):
        day += timedelta(days=1)
    window = dict(teacher_id=ids[0], day_of_week=day.weekday(), start_time="09:00", end_time="11:00")
    assert (await api.post("/availability/", json=window)).status_code == 201
    await switch(0)
    path = f"{BASE}/{(await api.post(BASE + '/', json=draft(ids[2], tags=['Etüt Tavsiyesi']))).json()['id']}"
    await switch(1)
    assert (await api.post(path + "/approve", json={"version": 1})).status_code == 200
    await switch(3)
    offer = (await api.get(path + "/openings", params={"day": day.isoformat()})).json()
    assert offer["minutes"] == 45 and offer["slots"][0]["start"] == "09:00"
    request = path + "/study-request"
    start = {"start_datetime": f"{day}T09:00:00+03:00"}
    assert (await api.post(request, json={"start_datetime": f"{day}T12:00:00+03:00"})).status_code == 400
    assert (await api.post(request, json=dict(start, teacher_id=ids[4]))).status_code == 422
    made = await api.post(request, json=start)
    assert made.status_code == 201 and made.json()["study_status"] == "PENDING"
    assert (await api.post(request, json={"start_datetime": f"{day}T10:00:00+03:00"})).status_code == 409
    await switch(4)
    pending, = (await api.get("/study-sessions/requests")).json()
    assert pending["student"] == "Account 2 Test"
    assert (await api.patch(f"/study-sessions/{pending['id']}/approve")).status_code == 200
    await switch(3)
    assert (await api.get(f"{BASE}/child/{ids[2]}")).json()[0]["study_status"] == "CONFIRMED"


@pytest.mark.skipif(os.getenv("DERSHANE_ISOLATED_DB") != "1",
                    reason="Gerçek eşzamanlılık için sentetik satır commit eder. Yalnız atılabilir test veritabanında açın.")
async def test_two_connections_approve_and_remind_once(monkeypatch):
    """Two real transactions race. Committed synthetic rows are deleted afterwards."""
    engine = create_async_engine(database.engine.url, poolclass=NullPool, hide_parameters=True)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    keys = {name: uuid4() for name in ("t", "teacher", "manager", "student", "parent", "note", "contract", "item", "link")}

    async def run(*statements):
        async with engine.begin() as conn:
            await scope(conn, keys["t"])
            for sql, extra in statements:
                await conn.execute(text(sql), {**keys, **extra})

    def person(name, role):
        return ("""INSERT INTO users (id, tenant_id, first_name, last_name, email, password_hash, role, is_active)
            VALUES (:uid, :t, 'Eş', 'Zamanlı', :email, 'disabled', :role, true)""",
                dict(uid=keys[name], email=f"{keys[name]}@example.com", role=role))

    async def session(work):
        async with factory() as db:
            await database.bind_tenant(db, keys["t"])
            return await work(db)

    async def approve(db):
        actor = SimpleNamespace(id=keys["manager"], tenant_id=keys["t"])
        try:
            await teacher_notes.approve(db, actor, keys["note"], NoteVersion(version=1), BackgroundTasks())
            return 200
        except HTTPException as exc:
            await db.rollback()
            return exc.status_code

    async def remind(db):
        count = await finance_reminders.scan(db, keys["t"], date(2030, 1, 10))
        await db.commit()
        return count

    try:
        await run(("INSERT INTO tenants (id, name, subdomain) VALUES (:t, 'Fixture', :code)", {"code": keys["t"].hex}),
                  person("teacher", "OGRETMEN"), person("manager", "MUDUR"), person("student", "OGRENCI"), person("parent", "VELI"),
                  ("INSERT INTO student_parents (id, tenant_id, student_id, parent_id) VALUES (:link, :t, :student, :parent)", {}),
                  ("""INSERT INTO teacher_notes (id, tenant_id, teacher_id, student_id, tags, body)
                      VALUES (:note, :t, :teacher, :student, '["Odaklanma"]', 'Test')""", {}),
                  ("""INSERT INTO contracts (id, tenant_id, student_id, total_amount, installment_count)
                      VALUES (:contract, :t, :student, 1, 1)""", {}),
                  ("""INSERT INTO installments (id, tenant_id, contract_id, installment_number, amount, due_date, status)
                      VALUES (:item, :t, :contract, 1, 1, '2030-01-10', 'UNPAID')""", {}))
        assert sorted(await asyncio.gather(session(approve), session(approve))) == [200, 409]
        assert sum(await asyncio.gather(session(remind), session(remind))) == 2
        async with engine.connect() as conn:
            await scope(conn, keys["t"])
            assert await conn.scalar(text("SELECT count(*) FROM teacher_note_recipients")) == 1
            for kind in ("TEACHER_NOTE", "INSTALLMENT"):
                assert await conn.scalar(text(
                    "SELECT count(*) FROM notifications WHERE user_id=:u AND reference_type=:k"), dict(u=keys["parent"], k=kind)) == 1
    finally:
        await run(*((f"DELETE FROM {table} WHERE {'id' if table == 'tenants' else 'tenant_id'}=:t", {}) for table in (
            "notifications", "teacher_note_recipients", "teacher_notes", "installment_reminders", "installments", "contracts",
            "student_parents", "users", "tenants")))
        await engine.dispose()
