"""Exercise calendar and portal workflows against connection-local PostgreSQL tables."""
import io
from datetime import datetime, timedelta
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from openpyxl import Workbook
from sqlalchemy import text

from backend.app.services.study_calendar import ISTANBUL
from backend.app.tests.test_attendance_accounts import account_fixture, email_for, scope

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def portal(monkeypatch):
    async with account_fixture(monkeypatch) as (app, conn, ids, password, _, _):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            async def login(index):
                api.headers.pop("Authorization", None)
                response = await api.post("/auth/login", json={
                    "email": email_for(ids[index]), "password": password,
                })
                assert response.status_code == 200
                api.headers["Authorization"] = "Bearer " + response.json()["access_token"]
            await login(1)
            yield api, login, ids, conn


def interval(day, start="09:00", end="10:00"):
    return dict(start_datetime=f"{day}T{start}:00+03:00", end_datetime=f"{day}T{end}:00+03:00")


async def test_calendar_and_attendance(portal):
    api, login, ids, _ = portal
    teacher = dict(teacher_id=ids[0])
    window = dict(**teacher, day_of_week=0, start_time="09:00", end_time="09:30")
    assert (await api.post("/availability/", json=window)).status_code == 201
    assert (await api.post("/availability/", json=window)).status_code == 409
    assert (await api.post("/availability/", json=dict(window, day_of_week=7))).status_code == 422
    assign = "/study-sessions/assign"
    slot = dict(**teacher, **interval("2024-06-03"))
    request = dict(**slot, student_ids=[ids[2], ids[6]], subject="Fen")
    assert (await api.post(assign, json=request)).status_code == 400
    adjacent = dict(window, start_time="09:30", end_time="10:00")
    assert (await api.post("/availability/", json=adjacent)).status_code == 201
    assert (await api.get("/availability/check", params=slot)).json()["blocked_reason"] is None
    result = await api.post(assign, json=request)
    assert result.status_code == 201
    roster = "/study-sessions/" + result.json()["id"] + "/attendance"
    mark = dict(student_id=ids[2], status="late", note="Test")
    assert (await api.put(roster, json=mark)).status_code == 200
    holiday = dict(name="Kurum", **interval("2024-06-03", "09:59", "12:00"))
    await login(5)
    assert (await api.post("/holidays/", json=holiday)).status_code == 201
    assert (await api.post("/holidays/teacher-leaves", json=slot)).status_code == 404
    assert (await api.get("/availability/", params=teacher)).json() == []
    await login(1)
    assert (await api.get(roster)).json()[0]["editable"]
    assert (await api.post("/holidays/", json=holiday)).status_code == 201
    hid = (await api.get("/holidays/")).json()["holidays"][0]["id"]
    assert (await api.post(assign, json=request)).json()["detail"].startswith("Kurum tatili")
    await login(0)
    assert (await api.post("/availability/", json=window)).status_code == 403
    assert (await api.get("/availability/check", params=dict(slot, teacher_id=ids[4]))).status_code == 403
    assert (await api.delete("/holidays/" + hid)).status_code == 403
    rows = (await api.get(roster)).json()
    assert all(not r["editable"] and r["blocked_reason"] for r in rows)
    assert (await api.put(roster, json=dict(mark, status="absent"))).status_code == 400
    assert (await api.get(roster)).json() == rows
    await login(1)
    assert (await api.delete("/holidays/" + hid)).status_code == 204
    assert (await api.post("/holidays/teacher-leaves", json=slot)).status_code == 201
    assert (await api.get(roster)).json()[0]["blocked_reason"] == "Öğretmen izinli."
    lid = (await api.get("/holidays/")).json()["leaves"][0]["id"]
    assert (await api.delete("/holidays/teacher-leaves/" + lid)).status_code == 204
    assert (await api.put(roster, json=mark)).status_code == 200


async def test_public_holidays_and_booking(portal):
    api, login, ids, _ = portal
    teacher = dict(teacher_id=ids[0])
    for day in ["2024-10-29", "2026-03-20"]:
        booking = dict(**teacher, student_id=ids[2], subject="Fen", **interval(day))
        assert "Resmî tatil" in (await api.post("/study-sessions/assign", json=booking)).json()["detail"]
    for end, blocked in [("13:00", False), ("13:01", True)]:
        params = dict(**teacher, **interval("2024-10-28", "12:30", end))
        assert bool((await api.get("/availability/check", params=params)).json()["blocked_reason"]) == blocked
    day = (datetime.now(ISTANBUL).date() + timedelta(days=2)).isoformat()
    assert (await api.post("/holidays/", json=dict(name="Kapalı", **interval(day)))).status_code == 201
    await login(2)
    result = await api.post("/study-sessions/book", json=dict(**teacher, subject="Fen", **interval(day)))
    assert result.status_code == 400 and "tatil" in result.json()["detail"]


async def test_reimport_program(portal):
    api, _, ids, _ = portal
    target = "/availability/upload-document/" + ids[0]
    for hour in (9, 10):
        book = Workbook()
        book.active.append(["day_of_week", "start_time", "end_time"])
        book.active.append([0, f"{hour:02}:00", "11:00"])
        contents = io.BytesIO()
        book.save(contents)
        assert (await api.post(target, files={"file": ("program.xlsx", contents.getvalue())})).status_code == 201
    assert (await api.post(target, files={"file": ("invalid.xlsx", b"invalid")})).status_code == 400
    rows = (await api.get("/availability/", params={"teacher_id": ids[0]})).json()
    assert len(rows) == 8 and rows[0]["end_time"] == "10:00:00"
    assert (await api.delete("/availability/" + rows[0]["id"])).status_code == 204


async def test_inbox_settings_and_children(portal):
    api, login, ids, conn = portal
    classroom = dict(name="A", capacity=20, grade_level=12)
    assert (await api.post("/classrooms/", json=classroom)).status_code == 201
    assert (await api.get("/classrooms/")).json()[0]["capacity"] == 20
    url = "/tenants/me/smtp-settings"
    settings = dict(smtp_server="mail.example.com", smtp_username="test", smtp_port=587, smtp_password=uuid4().hex)
    result = await api.patch(url, json=settings)
    assert result.status_code == 200 and "smtp_password" not in result.json()
    assert (await api.get(url)).json()["smtp_server"] == settings["smtp_server"]
    assert (await api.patch(url, json={"smtp_server": "example.org"})).status_code == 422
    link = dict(student_id=ids[6], parent_id=ids[3])
    assert (await api.post("/users/link-parent", json=link)).status_code == 201
    assert (await api.post("/users/link-parent", json=link)).status_code == 400
    await login(3)
    assert {c["id"] for c in (await api.get("/parent/my-children")).json()} == {ids[2], ids[6]}
    assert (await api.get(url)).status_code == 403
    assert (await api.post("/classrooms/", json=classroom)).status_code == 403
    await scope(conn, (await api.get("/users/me")).json()["tenant_id"])
    for index in [3, 3, 1]:
        await conn.execute(text("""
            INSERT INTO public.notifications (id, tenant_id, user_id, title, message, type, is_read)
            SELECT :nid, tenant_id, id, 'Test', 'Test', 'SYSTEM', false FROM public.users WHERE id=:uid
        """), {"nid": uuid4(), "uid": ids[index]})
    inbox = "/notifications/"
    rows = (await api.get(inbox)).json()
    assert len(rows) == 2
    assert (await api.patch(inbox + rows[0]["id"] + "/read")).status_code == 200
    assert len((await api.get(inbox + "?unread_only=true")).json()) == 1
    assert (await api.patch(inbox + "read-all")).status_code == 200
    assert (await api.get(inbox + "?unread_only=true")).json() == []
    await login(1)
    assert len((await api.get(inbox + "?unread_only=true")).json()) == 1
    assert (await api.patch(inbox + rows[0]["id"] + "/read")).status_code == 404


async def test_parent_switches_students(portal):
    api, login, ids, conn = portal
    assert (await api.post("/users/link-parent", json=dict(student_id=ids[6], parent_id=ids[3]))).status_code == 201
    await scope(conn, (await api.get("/users/me")).json()["tenant_id"])
    await conn.execute(text("""
        INSERT INTO public.contracts (id, tenant_id, student_id, total_amount, installment_count)
        SELECT :id, tenant_id, id, 100, 1 FROM public.users WHERE id=:student
    """), {"id": uuid4(), "student": ids[6]})
    hw = dict(title="Test", description="Test", due_date="2026-09-01T10:00:00+03:00")
    assert (await api.post("/homeworks/", json=dict(hw, student_ids=[ids[6]]))).status_code == 201
    assert (await api.post("/homeworks/", json=dict(hw, student_ids=[ids[5]]))).status_code == 404
    await login(3)
    for path in ["/homeworks/student/", "/api/v1/portal/my-contracts?student_id="]:
        assert (await api.get(path + ids[2])).json() == []
        assert len((await api.get(path + ids[6])).json()) == 1
        assert (await api.get(path + ids[7])).status_code == 403
    await login(2)
    assert (await api.get("/homeworks/student/" + ids[6])).status_code == 403
    assert (await api.get("/api/v1/portal/my-contracts?student_id=" + ids[6])).status_code == 403


async def test_classroom_assignment_and_in_app_delivery(portal, monkeypatch):
    api, login, ids, _ = portal
    monkeypatch.delenv("MAIL_USERNAME", raising=False)
    monkeypatch.delenv("MAIL_PASSWORD", raising=False)
    room = (await api.post("/classrooms/", json=dict(name="B", capacity=10))).json()
    student = dict(email="enrolled@example.com", password=uuid4().hex, first_name="Room",
                   last_name="Student", class_branch="12-B", classroom_id=room["id"])
    await login(5)
    assert (await api.post("/users/", json=student)).status_code == 404
    await login(1)
    enrolled = await api.post("/users/", json=student)
    assert enrolled.status_code == 201
    assert enrolled.json()["class_branch"] == "12-B"
    study = dict(teacher_id=ids[0], target_classroom_id=room["id"], subject="Fen", **interval("2024-04-03"))
    result = await api.post("/study-sessions/assign", json=study)
    assert result.status_code == 201 and result.json()["student_count"] == 1
    task = dict(title="Test", description="Test", student_ids=[ids[2]], due_date="2026-12-01T12:00:00+03:00")
    assert (await api.post("/homeworks/", json=task)).status_code == 201
    submission = (await api.get("/homeworks/student/" + ids[2])).json()[0]["submission_id"]
    response = await api.patch("/homeworks/submissions/" + submission, json={"status": "MISSING"})
    assert response.status_code == 200
    for index in (2, 3, 6):
        await login(index)
        inbox = (await api.get("/notifications/")).json()
        assert [row["type"] for row in inbox] == ([] if index == 6 else ["HOMEWORK_MISSING"])
