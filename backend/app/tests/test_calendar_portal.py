"""Exercise calendar and portal workflows against connection-local PostgreSQL tables."""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from openpyxl import Workbook
from pypdfium2 import PdfDocument
from sqlalchemy import text

from backend.app.academics.payroll_service import PayrollService
from backend.app.services import homework_files
from backend.app.services.study_calendar import ISTANBUL, official_days
from backend.app.tests.test_attendance_accounts import account_fixture, email_for, scope

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def portal(monkeypatch):
    async with account_fixture(monkeypatch) as (app, conn, ids, password, _, _):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            async def login(index, code=None):
                api.headers.pop("Authorization", None)
                response = await api.post("/auth/login", json={
                    "email": email_for(ids[index]), "password": password, "subdomain": code,
                })
                assert response.status_code == 200
                api.headers["Authorization"] = "Bearer " + response.json()["access_token"]
            await login(1)
            yield api, login, ids, conn


async def reassign(api, person, role, **duty):
    """Change a role, then give the new duty. A role change drops the earlier one."""
    assert (await api.patch(f"/users/{person}/role", json=dict(role=role))).status_code == 200
    assert (await api.put(f"/users/{person}/scope", json=duty or dict(everyone=True))).status_code == 200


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
    free = await api.get("/availability/openings", params=dict(**teacher, day="2024-06-03"))
    assert free.json() == [dict(day="2024-06-03", start="09:00", end="10:00")]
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
        book.active.append(["day_of_week", "start_time", "end_time"] if hour == 9 else ["Gün", "Başlangıç", "Bitiş"])
        book.active.append([0, f"{hour:02}:00", "11:00"])
        contents = io.BytesIO()
        book.save(contents)
        assert (await api.post(target, files={"file": ("program.xlsx", contents.getvalue())})).status_code == 201
    assert (await api.post(target, files={"file": ("invalid.xlsx", b"invalid")})).status_code == 400
    rows = (await api.get("/availability/", params={"teacher_id": ids[0]})).json()
    assert len(rows) == 8 and rows[0]["end_time"] == "10:00:00"
    assert (await api.delete("/availability/" + rows[0]["id"])).status_code == 204


async def test_inbox_settings_and_children(portal, monkeypatch):
    import asyncio

    async def public_host(*args, **kwargs):
        return [(2, 1, 6, "", ("8.8.8.8", 587))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", public_host)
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
    link = dict(student_id=ids[6], parent_id=ids[3], confirmed=True)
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
    assert (await api.post("/users/link-parent", json=dict(confirmed=True, student_id=ids[6], parent_id=ids[3]))).status_code == 201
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
        expected = {2: ["HOMEWORK_ASSIGNED", "HOMEWORK_MISSING"], 3: ["HOMEWORK_MISSING"], 6: []}
        assert sorted(row["type"] for row in inbox) == expected[index]


@pytest.fixture
def pdf_store(monkeypatch):
    with TemporaryDirectory() as folder:
        path = Path(folder)
        monkeypatch.setattr(homework_files, "ROOT", path)
        yield path


def pdf_file(name="Sınav.pdf", pages=1):
    data = io.BytesIO()
    doc = PdfDocument.new()
    try:
        for _ in range(pages):
            doc.new_page(width=400, height=600).close()
        doc.save(data)
    finally:
        doc.close()
    return {"file": (name, data.getvalue(), "application/pdf")}


async def test_homework_files(portal, pdf_store):
    api, login, ids, conn = portal
    assert (await conn.execute(text(
        "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname=current_user"
    ))).one() == ("dershane_app", False, False)
    await login(0)
    payload = dict(title="Matematik", description="Test", due_date="2030-04-05T18:00:00+03:00",
                   student_ids=[ids[2], ids[6]])
    sheet, answer = pdf_file(), pdf_file("Çözüm.pdf", 2)
    result = await api.post("/homeworks/with-attachment", data={"payload": json.dumps(payload)}, files=sheet)
    assert result.status_code == 201
    hw = result.json()
    assert hw["attachment"] == {"name": "Sınav.pdf", "size": len(sheet["file"][1])}
    base = "/homeworks/" + hw["id"]
    attachment, roster = base + "/attachment", base + "/submissions"
    rows = (await api.get(roster)).json()
    assert len(rows) == 2 and all(r["status"] == "PENDING" and not r["delivery"] for r in rows)
    sid = next(r["submission_id"] for r in rows if r["student_id"] == ids[2])
    submission = "/homeworks/submissions/" + sid
    delivery = submission + "/file"
    await login(2)
    assert (await api.get(roster)).status_code == 403
    assert (await api.put(attachment, files=answer)).status_code == 403
    downloaded = await api.get(attachment)
    assert downloaded.content == sheet["file"][1]
    assert "no-store" in downloaded.headers["cache-control"]
    assert downloaded.headers["content-type"] == "application/pdf"
    assert (await api.put(delivery, files=sheet)).status_code == 200
    saved = (await api.put(delivery, files=answer)).json()
    invalid = {"file": ("a.pdf", b"not a PDF", "application/pdf")}
    assert (await api.put(delivery, files=invalid)).status_code == 415
    assert saved["status"] == "PENDING" and saved["submitted_at"]
    assert (await api.get(delivery)).content == answer["file"][1]
    assert (await api.get("/homeworks/student/" + ids[2])).json()[0]["delivery"] == saved["delivery"]
    await login(6)
    assert (await api.get(delivery)).status_code == 404
    assert (await api.put(delivery, files=sheet)).status_code == 404
    await login(7)
    assert (await api.get(attachment)).status_code == 404
    await login(3)
    assert (await api.get(attachment)).content == sheet["file"][1]
    assert (await api.get(delivery)).content == answer["file"][1]
    assert (await api.put(delivery, files=sheet)).status_code == 403
    other = next(r["submission_id"] for r in rows if r["student_id"] == ids[6])
    assert (await api.get("/homeworks/submissions/" + other + "/file")).status_code == 403
    await login(5)
    for url in (roster, attachment, delivery):
        assert (await api.get(url)).status_code == 404
    assert (await api.delete(attachment)).status_code == 404
    await login(4)
    assert (await api.put(attachment, files=answer)).status_code == 404
    await login(0)
    rows = (await api.get(roster)).json()
    assert [r["student_id"] for r in rows if r["submitted_at"]] == [ids[2]]
    assert (await api.get(delivery)).content == answer["file"][1]
    assert next(r for r in rows if r["student_id"] == ids[2])["status"] == "PENDING"
    assert (await api.patch(submission, json={"status": "COMPLETED"})).status_code == 200
    reviewed = (await api.get(roster)).json()
    assert next(r for r in reviewed if r["student_id"] == ids[2])["status"] == "COMPLETED"
    assert (await api.put(attachment, files=invalid)).status_code == 415
    assert (await api.get(attachment)).content == sheet["file"][1]
    assert (await api.put(attachment, files=answer)).status_code == 200
    assert (await api.get(attachment)).content == answer["file"][1]
    await login(1)
    assert (await api.get(delivery)).content == answer["file"][1]
    assert (await api.delete(attachment)).json()["attachment"] is None
    assert (await api.get(attachment)).status_code == 404
    files = list(pdf_store.glob("*/*"))
    assert len(files) == 1 and UUID(files[0].name).version == 4
    api.headers.clear()
    assert (await api.get(delivery)).status_code in (401, 403)


async def test_invalid_pdf_never_creates_homework(portal, pdf_store):
    api, _, ids, _ = portal
    form = {"payload": json.dumps(dict(title="Test", description="", due_date="2030-04-05T18:00:00Z",
                                       student_ids=[ids[2]]))}
    _, data, mime = pdf_file()["file"]
    for name, content, kind, code in [
        ("../a.pdf", data, mime, 400), ("..\\a.pdf", data, mime, 400),
        ("a.exe", data, mime, 400), ("a.pdf", data, "text/plain", 415),
        ("a.pdf", b"not a PDF", mime, 415), ("a.pdf", data * (10485760 // len(data) + 1), mime, 413),
    ]:
        response = await api.post("/homeworks/with-attachment", data=form, files={"file": (name, content, kind)})
        assert response.status_code == code
    assert (await api.get("/homeworks/")).json() == []
    assert not list(pdf_store.iterdir())


async def test_finance_roles_and_payment_persistence(portal):
    api, login, ids, conn = portal
    assert (await conn.execute(text(
        "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname=current_user"
    ))).one() == ("dershane_app", False, False)
    base = "/api/v1/finance"
    contracts = base + "/contracts"
    payload = dict(student_id=ids[2], total_amount="99.00", installment_count=2, first_due_date="2030-01-12")
    assert (await api.post(contracts, json=dict(payload, student_id=ids[5]))).status_code == 404
    created = await api.post(contracts, json=payload)
    assert created.status_code == 201
    item = created.json()["installments"][0]["id"]
    manual = base + "/installments/" + item + "/manual-pay"
    online = base + "/pay-installment/" + item
    cash = {"payment_method": "CASH"}
    for index in (0, 2, 3, 6):
        await login(index)
        assert (await api.post(contracts, json=payload)).status_code == 403
        assert (await api.get(contracts)).status_code == 403
        assert (await api.post(manual, json=cash)).status_code == 403
        assert (await api.post(online)).status_code == (503 if index in (2, 3) else 403)
    await login(5)
    assert (await api.get(contracts)).json() == []
    assert (await api.post(manual, json=cash)).status_code == 404
    api.headers.clear()
    callback = dict(installment_id=item, status="SUCCESS", provider_ref="test")
    assert (await api.post(base + "/webhook/payment-callback", json=callback)).status_code == 503
    await login(1)
    assert all(i["status"] == "UNPAID" for i in (await api.get(contracts)).json()[0]["installments"])
    assert (await api.post(manual, json=cash)).status_code == 200
    assert (await api.post(manual, json=cash)).status_code == 409
    await login(1)
    saved = (await api.get(contracts)).json()[0]["installments"]
    assert [i["id"] for i in saved if i["status"] == "PAID" and i["paid_at"]] == [item]
    # PostgreSQL moves a changed row, so without an explicit order the paid instalment would come last.
    await login(2)
    for plan in (saved, (await api.get("/api/v1/portal/my-contracts")).json()[0]["installments"]):
        assert [i["installment_number"] for i in plan] == [1, 2]
    await scope(conn, (await api.get("/users/me")).json()["tenant_id"])
    assert await conn.scalar(text("""
        SELECT count(*) FROM installments WHERE id=:i AND approved_by_id=:u
        AND payment_method='CASH' AND status='PAID'
    """), {"i": item, "u": ids[1]}) == 1


async def test_guidance_role_access(portal):
    api, login, ids, conn = portal
    path = "/api/v1/guidance/risks"
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    await scope(conn, tenant)
    risk = uuid4()
    await conn.execute(text("""
        INSERT INTO student_risk_logs (id, tenant_id, student_id, risk_level, reason)
        VALUES (:id, :tenant, :student, 'HIGH', 'Test')
    """), dict(id=risk, tenant=tenant, student=ids[2]))
    expected = [dict(id=str(risk), student_id=ids[2], risk_level="HIGH", reason="Test", is_resolved=False)]
    assert (await api.get(path)).json() == expected
    for index in (2, 3, 0):
        await login(index)
        assert (await api.get(path)).status_code == 403
    await login(5)
    assert (await api.get(path)).json() == []
    for role in ("REHBERLIKCI", "OGRENCI_KOCU"):
        await login(1)
        await reassign(api, ids[4], role)
        await login(4)
        assert (await api.get(path)).json() == expected


async def test_lesson_conflicts_by_teacher_and_classroom(portal):
    api, _, ids, _ = portal
    path = "/class-schedules/"
    rooms = []
    for name in ("12-A", "12-B"):
        room = await api.post("/classrooms/", json={"name": name, "capacity": 20})
        assert room.status_code == 201
        rooms.append(room.json()["id"])
    lesson = dict(teacher_id=ids[0], classroom_id=rooms[0], subject="Fen",
                  day_of_week=2, start_time="09:00", end_time="10:00")
    assert (await api.post(path, json=lesson)).status_code == 201
    overlap = dict(lesson, start_time="09:45", end_time="10:30")
    assert (await api.post(path, json=dict(overlap, teacher_id=ids[4]))).status_code == 409
    assert (await api.post(path, json=dict(overlap, classroom_id=rooms[1]))).status_code == 409
    assert (await api.post(path, json=dict(overlap, teacher_id=ids[4], classroom_id=rooms[1]))).status_code == 201
    assert (await api.post(path, json=dict(overlap, start_time="10:00"))).status_code == 201


async def test_weekly_lessons_and_linked_children(portal):
    api, login, ids, conn = portal
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    room = (await api.post("/classrooms/", json={"name": "12-A", "capacity": 18})).json()["id"]
    await scope(conn, tenant)
    await conn.execute(text("INSERT INTO student_profiles (user_id,tenant_id,classroom_id) VALUES (:u,:t,:r)"),
                       dict(u=ids[2], t=tenant, r=room))
    await conn.execute(text("INSERT INTO student_parents(id,tenant_id,student_id,parent_id) VALUES (:i,:t,:u,:p)"),
                       dict(i=uuid4(), u=ids[6], p=ids[3], t=tenant))
    await scope(conn, None)
    path = "/class-schedules/"
    lesson = dict(teacher_id=ids[0], classroom_id=room, day_of_week=0, start_time="09:30",
                  end_time="10:30", subject="Fen")
    window = dict(teacher_id=ids[0], day_of_week=0, start_time="09:00", end_time="12:00")
    assert (await api.post("/availability/", json=window)).status_code == 201
    day = "2024-06-03"
    leave = dict(teacher_id=ids[0], **interval(day, "11:00", "11:30"))
    assert (await api.post("/holidays/teacher-leaves", json=leave)).status_code == 201
    assert (await api.post("/holidays/", json=dict(name="Kurum", **interval(day, "11:30", "12:00")))).status_code == 201
    await login(0)
    assert (await api.post(path, json=dict(lesson, teacher_id=ids[4]))).status_code == 403
    created = await api.post(path, json=lesson)
    assert created.status_code == 201
    detail = path + created.json()["id"]
    assert (await api.post(path, json=lesson)).status_code == 409
    assert (await api.get(path)).json()[0]["subject"] == "Fen"
    study = dict(teacher_id=ids[0], student_id=ids[2], subject="Fizik", **interval(day))
    assert (await api.post("/study-sessions/assign", json=study)).status_code == 400
    study.update(interval(day, "10:30", "10:45"))
    assert (await api.post("/study-sessions/assign", json=study)).status_code == 201
    params = dict(day=day, teacher_id=ids[0])
    slots = (await api.get("/availability/openings", params=params)).json()
    assert [(s["start"], s["end"]) for s in slots] == [("09:00", "09:30"), ("10:45", "11:00")]
    assert (await api.get("/availability/openings", params=dict(params, day="2024-04-23"))).json() == []
    await login(4)
    assert (await api.delete(detail)).status_code == 404
    await login(2)
    assert (await api.get("/users/me")).json()["classroom_name"] == "12-A"
    assert (await api.get(path)).json()[0]["classroom_id"] == room
    assert (await api.get(path, params={"classroom_id": str(uuid4())})).status_code == 403
    assert (await api.post(path, json=lesson)).status_code == 403
    assert ids[0] in [r["id"] for r in (await api.get("/availability/teachers")).json()]
    await login(3)
    for child, count in ((2, 1), (6, 0), (2, 1)):
        assert len((await api.get(path, params={"student_id": ids[child]})).json()) == count
    assert (await api.get(path, params={"student_id": ids[7]})).status_code == 403
    await login(5)
    assert (await api.get(path)).json() == []
    assert (await api.delete(detail)).status_code == 404
    assert (await api.post(path, json=lesson)).status_code == 404
    await login(1)
    assert (await api.delete(detail)).status_code == 204


async def test_guidance_read_only_student_list(portal):
    api, login, ids, _ = portal
    await reassign(api, ids[4], "REHBERLIKCI")
    await login(4)
    assert (await api.get("/users/me")).json()["tenant_name"] == "Fixture"
    assert {u["id"] for u in (await api.get("/users/")).json()} == {ids[2], ids[6], ids[7]}
    assert (await api.get("/users/?role=MUDUR")).status_code == 403
    assert (await api.delete(f"/users/{ids[2]}")).status_code == 403
    assert (await api.patch(f"/users/{ids[2]}/role", json={"role": "MUDUR"})).status_code == 403
    assert (await api.post(f"/api/v1/finance/installments/{uuid4()}/manual-pay")).status_code == 403


async def test_coach_meeting_and_attendance(portal):
    api, login, ids, conn = portal
    await reassign(api, ids[4], "OGRENCI_KOCU")
    window = dict(teacher_id=ids[4], day_of_week=0, start_time="09:00", end_time="12:00")
    assert (await api.post("/availability/", json=window)).status_code == 201
    await login(4)
    base = "/study-sessions"
    options = (await api.get(base + "/assignment-options")).json()
    assert [t["id"] for t in options["teachers"]] == [ids[4]]
    day = "2024-06-03"
    meeting = dict(teacher_id=ids[4], student_id=ids[2], subject="Koçluk", **interval(day))
    for change, code in [({"teacher_id": ids[0]}, 403), ({"student_id": ids[5]}, 404),
                         (interval(day, "08:00", "09:00"), 400)]:
        assert (await api.post(base + "/assign", json={**meeting, **change})).status_code == code
    created = await api.post(base + "/assign", json=meeting)
    assert created.status_code == 201
    assert (await api.post(base + "/assign", json=meeting)).status_code == 400
    slots = await api.get("/availability/openings", params=dict(day=day, teacher_id=ids[4]))
    assert slots.json() == [dict(day=day, start="10:00", end="12:00")]
    roster = base + "/" + created.json()["id"] + "/attendance"
    mark = dict(student_id=ids[2], status="absent", note="Görüşme")
    assert (await api.put(roster, json=mark)).status_code == 200
    assert (await api.get(roster)).json()[0]["note"] == "Görüşme"
    await login(0)
    assert (await api.get(roster)).status_code == 404
    await login(2)
    assert (await api.get(base + "/schedule")).json()[0]["is_coaching"]
    history = (await api.get(base + "/reports/attendance")).json()
    assert history["absent_count"] == 1 and history["records"][0]["subject"] == "Koçluk"
    await login(4)
    assert (await api.put(roster, json=dict(mark, status="present"))).status_code == 422
    assert (await api.put(roster, json=dict(mark, status="present", reason="Görüşmeye geldi"))).status_code == 200
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    await scope(conn, tenant)
    payroll = await PayrollService.calculate_teacher_payroll(conn, tenant, ids[4], 1)
    assert payroll["completed_lessons_count"] == 0


@pytest.mark.parametrize("ext", ["csv", "xlsx"])
async def test_student_file_roundtrip(portal, ext):
    from backend.app.services.student_files import export_students
    from backend.app.services.student_import import parse_students

    api, login, ids, _ = portal
    url = "/users/students/"
    download = url + "export?extension=" + ext
    address = email_for(uuid4())
    row = ["Deniz", "Örnek", address, "11-B", "0042"]
    good = export_students([row], ext).body

    async def send(content):
        return await api.post(url + "import", files={"file": ("liste." + ext, content)})

    assert (await send(b"")).status_code in (400, 422)
    assert (await send(b"x" * 1048577)).status_code == 413
    assert (await send(export_students([row, row], ext).body)).status_code == 422
    assert (await send(export_students([row, ["Ali", "Test", email_for(ids[2]), "12", ""]], ext).body)).status_code == 409
    assert (await send(good)).json() == {"created": 1}
    assert (await send(good)).status_code == 409
    result = await api.get(download)
    assert result.headers["cache-control"] == "no-store"
    found, = (row for row in parse_students("out." + ext, result.content) if row["email"] == address)
    assert [found[key] for key in ("first", "last", "grade", "number")] == ["Deniz", "Örnek", "11-B", "0042"]
    assert (await api.get(download + "&template=true")).status_code == 200
    await login(5)
    assert (await api.get(download)).status_code == 200
    assert not (await api.get("/users/?role=OGRENCI")).json()
    for index in (0, 2, 3):
        await login(index)
        assert (await send(good)).status_code == 403
        assert (await api.get(download)).status_code == 403


async def test_student_file_rejects_formula(portal):
    api, _, _, _ = portal
    book = Workbook()
    book.active.append(["Ad", "Soyad", "E-posta", "Sınıf"])
    book.active.append(["=1+1", "Test", email_for(uuid4()), "12"])
    buf = io.BytesIO()
    book.save(buf)
    response = await api.post("/users/students/import", files={"file": ("liste.xlsx", buf.getvalue())})
    assert response.status_code == 422


async def test_practice_exam_risk_and_resolution(portal):
    api, login, ids, _ = portal
    exams = "/api/v1/guidance/exams"
    risks = "/api/v1/guidance/risks"
    payload = dict(student_id=ids[2], title="Fen", exam_date="2024-01-01",
                   topics=[dict(topic="Optik", correct=8, wrong=2, blank=0)])
    assert (await api.post(exams, json=dict(payload, topics=payload["topics"] * 2))).status_code == 422
    await login(0)
    for day, right in [(1, 8), (2, 8), (3, 5)]:
        payload["exam_date"] = f"2024-01-0{day}"
        payload["topics"][0].update(correct=right, blank=8-right)
        result = await api.post(exams, json=payload)
        assert result.status_code == 201 and result.json()["net"] == right - 0.5
    assert (await api.post(exams, json=payload)).status_code == 409
    assert (await api.get(risks)).status_code == 403
    await login(1)
    risk, = (await api.get(risks)).json()
    assert risk["risk_level"] == "CRITICAL"
    path = risks + "/" + risk["id"] + "/resolve"
    note = {"note": "Konu tekrar edildi."}
    await login(5)
    assert (await api.post(exams, json=payload)).status_code == 404
    assert (await api.patch(path, json=note)).status_code == 404
    for index in (2, 3):
        await login(index)
        assert (await api.get(exams + "/" + ids[2])).json()[0]["percent"] == 45
        assert (await api.get(exams + "/" + ids[6])).status_code in (403, 404)
        assert (await api.post(exams, json=payload)).status_code == 403
        assert (await api.patch(path, json=note)).status_code == 403
    await login(1)
    assert (await api.patch(path, json=note)).json()["resolved_by"] == ids[1]
    assert (await api.patch(path, json=note)).status_code == 409
    assert not (await api.get(risks)).json()
    assert (await api.get(risks + "?resolved=true")).json()[0]["resolution"] == note["note"]


async def test_privacy_history_is_append_only_and_scoped(portal):
    api, login, ids, conn = portal
    await login(2)
    path = "/users/me/privacy"
    original = (await api.get(path)).json()
    assert not original["accepted"]
    assert (await api.post(path, json=dict(version="obsolete", accepted=True))).status_code == 409
    for _ in range(2):
        res = await api.post(path, json=dict(accepted=True, version=original["version"]))
        assert res.json()["accepted"]
    assert (await api.get("/users/audit")).status_code == 403
    await login(1)
    history = (await api.get("/users/audit")).json()
    assert [r["action"] for r in history if r["path"] == path] == ["ACCEPT"]
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    await scope(conn, tenant)
    assert (await conn.execute(text("DELETE FROM audit_logs WHERE tenant_id=:t"), {"t": tenant})).rowcount == 0
    await login(5)
    assert not any(r["path"] == path for r in (await api.get("/users/audit")).json())


async def test_hidden_institution_still_accepts_code(portal):
    api, login, _, _ = portal
    url = "/tenants/me/visibility"
    code = UUID((await api.get("/users/me")).json()["tenant_id"]).hex

    async def visible():
        rows = (await api.get("/auth/institutions?q=Fixture")).json()
        return any(r["code"] == code for r in rows)

    assert await visible()
    assert (await api.patch(url, json={"search_visible": False})).status_code == 200
    assert not await visible()
    await login(1, code)
    assert (await api.get(url)).json() == {"search_visible": False}
    await login(5)
    assert (await api.get(url)).json() == {"search_visible": True}
    await login(0)
    assert (await api.patch(url, json={"search_visible": True})).status_code == 403
    assert not await visible()
    await login(1)
    assert (await api.patch(url, json={"search_visible": True})).status_code == 200
    assert await visible()


async def test_public_institution_prefix_and_permissions(portal):
    api, _, _, conn = portal
    api.headers.clear()
    for name in ["Kar", "Kir", "Kar kapalı", "K%_"]:
        tenant = uuid4()
        await scope(conn, tenant)
        await conn.execute(text("INSERT INTO tenants (id,name,subdomain,is_active) VALUES (:id,:name,:code,:active)"),
                           dict(id=tenant, name=name, code=tenant.hex, active="kapalı" not in name))
    await scope(conn, None)
    check = await conn.execute(text("""
        SELECT r.rolname, r.rolcanlogin, r.rolsuper, r.rolbypassrls, p.prosecdef, p.proconfig,
               has_function_privilege(current_user,p.oid,'EXECUTE'),
               EXISTS (SELECT FROM aclexplode(p.proacl) a WHERE a.grantee=0)
        FROM pg_proc p JOIN pg_roles r ON p.proowner=r.oid
        WHERE p.oid='public.search_institutions(text)'::regprocedure
    """))
    assert tuple(check.one()) == ("dershane_lookup", False, False, False, True,
                                  ["search_path=pg_catalog, pg_temp"], True, False)
    for i in range(30):
        prefix = ["k", "KA", "k%_", "k_"][i % 4]
        rows = (await api.get("/auth/institutions", params={"q": prefix})).json()
        assert len(rows) <= 10 and all(set(r) == {"code", "name"} for r in rows)
        names = {r["name"] for r in rows}
        assert "Kar kapalı" not in names
        assert ({"Kar", "Kir", "K%_"} & names) == [{"Kar", "Kir", "K%_"}, {"Kar"}, {"K%_"}, set()][i % 4]
    assert (await api.get("/auth/institutions?q=k")).status_code == 429


async def test_booking_uses_real_slots_and_coach_approval(portal):
    api, login, ids, _ = portal
    await reassign(api, ids[4], "OGRENCI_KOCU")
    day = datetime.now(ISTANBUL).date() + timedelta(days=1)
    while day in official_days(day.year, "public"):
        day += timedelta(days=1)
    teacher = dict(teacher_id=ids[0])
    window = dict(**teacher, day_of_week=day.weekday(), start_time="09:00", end_time="10:00")
    assert (await api.post("/availability/", json=window)).status_code == 201
    await login(2)
    path = "/study-sessions"
    params = dict(**teacher, day=day.isoformat())
    assert (await api.get("/availability/openings", params=params)).json()[0]["start"] == "09:00"
    result = await api.post(path + "/book", json=dict(**teacher, subject="Fizik", **interval(day)))
    assert result.status_code == 201 and result.json()["status"] == "PENDING"
    assert (await api.get("/availability/openings", params=params)).json() == []
    assert (await api.get(path + "/requests")).status_code == 403
    await login(4)
    pending = (await api.get(path + "/requests")).json()
    assert [r["id"] for r in pending] == [result.json()["id"]]
    response = await api.patch(path + "/" + pending[0]["id"] + "/approve")
    assert response.status_code == 200 and response.json()["status"] == "CONFIRMED"
    assert (await api.get(path + "/requests")).json() == []
    await login(2)
    assert (await api.get(path + "/schedule")).json()[0]["id"] == pending[0]["id"]
