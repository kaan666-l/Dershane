"""What a linked parent sees, and that ending the link closes all of it at once, also in a session that is already open."""
import json
from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from backend.app.tests.test_attendance_accounts import scope
from backend.app.tests.test_calendar_portal import pdf_file, pdf_store, portal, reassign
from backend.app.tests.test_finance_reminders import add_installment, scan

pytestmark = pytest.mark.asyncio
GUIDANCE = "/api/v1/guidance"
REFUSED = "Bu öğrencinin kayıtlarını görme yetkiniz yok."


async def bearer(api, login, index):
    await login(index)
    return {"Authorization": api.headers["Authorization"]}


async def records(api, login, ids, conn):
    """One approved note, a homework with a file, an exam, an attendance mark and an instalment of the same student."""
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    due = date(2030, 1, 10)
    await add_installment(conn, tenant, ids[2], due)
    assert await scan(tenant, due - timedelta(days=3)) == 2
    window = dict(teacher_id=ids[0], day_of_week=0, start_time="09:00", end_time="17:00")
    assert (await api.post("/availability/", json=window)).status_code == 201
    exam = dict(student_id=ids[2], title="Deneme", exam_date="2024-05-01", topics=[dict(topic="Fizik", correct=5, wrong=1, blank=0)])
    assert (await api.post(GUIDANCE + "/exams", json=exam)).status_code == 201
    teacher = await bearer(api, login, 0)
    note = (await api.post("/teacher-notes/", json=dict(student_id=ids[2], tags=["Odaklanma"], body="Metin"))).json()["id"]
    form = json.dumps(dict(title="Ödev", description="Oku", due_date="2030-04-05T18:00:00+03:00", student_ids=[ids[2]]))
    homework = await api.post("/homeworks/with-attachment", data=dict(payload=form), files=pdf_file())
    assert homework.status_code == 201, homework.text
    homework = homework.json()["id"]
    given, = (await api.get(f"/homeworks/{homework}/submissions")).json()
    missing = await api.patch(f"/homeworks/submissions/{given['submission_id']}", json=dict(status="MISSING"))
    assert missing.status_code == 200, missing.text
    manager = await bearer(api, login, 1)
    assert (await api.post(f"/teacher-notes/{note}/approve", json=dict(version=1))).status_code == 200
    await absence(api, ids, manager, 3)
    return tenant, note, homework, teacher, manager


async def absence(api, ids, manager, day):
    study = await api.post("/study-sessions/assign", headers=manager, json=dict(
        teacher_id=ids[0], student_id=ids[2], subject="Fen",
        start_datetime=f"2024-06-{day:02}T09:00:00+03:00", end_datetime=f"2024-06-{day:02}T10:00:00+03:00"))
    assert study.status_code == 201, study.text
    mark = dict(student_id=ids[2], status="absent")
    marked = await api.put(f"/study-sessions/{study.json()['id']}/attendance", headers=manager, json=mark)
    assert marked.status_code == 200, marked.text


def education(ids, note, homework):
    child = ids[2]
    return (f"/parent/child-sessions/{child}", f"/homeworks/student/{child}", f"{GUIDANCE}/exams/{child}",
            f"/teacher-notes/child/{child}", f"/class-schedules/?student_id={child}",
            f"/study-sessions/reports/attendance?student_id={child}", f"/homeworks/{homework}/attachment")


def money(ids):
    return f"/api/v1/portal/my-contracts?student_id={ids[2]}"


async def inbox(api, parent):
    return sorted((row["title"], row["type"]) for row in (await api.get("/notifications/?limit=100", headers=parent)).json())


async def test_ending_the_link_closes_an_open_session(portal, pdf_store):
    api, login, ids, conn = portal
    tenant, note, homework, teacher, manager = await records(api, login, ids, conn)
    parent = await bearer(api, login, 3)
    for path in (*education(ids, note, homework), money(ids)):
        assert (await api.get(path, headers=parent)).status_code == 200, path
    before = await inbox(api, parent)
    assert len([row for row in before if row[1] == "REMINDER"]) == 1 and len(before) == 4, before
    hidden = [row["id"] for row in (await api.get("/notifications/", headers=parent)).json()]
    await scope(conn, tenant)
    await conn.execute(text("""INSERT INTO notifications (id, tenant_id, user_id, title, message, type, is_read)
        VALUES (:i, :t, :u, 'Genel', 'Kurum duyurusu', 'SYSTEM', false)"""), dict(i=uuid4(), t=tenant, u=ids[3]))
    await scope(conn, None)

    link = f"/users/{ids[2]}/parents/{ids[3]}"
    for index in (0, 2, 3):  # Teacher, student and the parent cannot end or change a link.
        other = await bearer(api, login, index)
        assert (await api.delete(link, headers=other)).status_code == 403
        assert (await api.patch(link, headers=other, json={})).status_code == 403
    assert (await api.delete(link, headers=await bearer(api, login, 5))).status_code == 404  # Another institution.
    assert (await api.delete(link, headers=manager)).status_code == 204
    assert (await api.delete(link, headers=manager)).status_code == 404

    # The same session as before, without signing in again.
    assert (await api.get("/parent/my-children", headers=parent)).json() == []
    for path in (*education(ids, note, homework), money(ids)):
        answer = await api.get(path, headers=parent)
        assert answer.status_code in (403, 404), path
    for action in ("read", "thank"):
        assert (await api.post(f"/teacher-notes/{note}/{action}", headers=parent)).status_code == 404
    assert (await api.get(f"/teacher-notes/{note}/openings?day=2030-01-07", headers=parent)).status_code == 404
    assert await inbox(api, parent) == [("Genel", "SYSTEM")]
    for row in hidden:
        assert (await api.patch(f"/notifications/{row}/read", headers=parent)).status_code == 404

    # Nothing new is written for the parent either, so nothing can reach a phone.
    await scope(conn, tenant)
    count = text("SELECT count(*) FROM notifications WHERE user_id = :u")
    stored = await conn.scalar(count, dict(u=ids[3]))
    await scope(conn, None)
    await absence(api, ids, manager, 10)
    assert await scan(tenant, date(2030, 1, 10)) == 1  # Only the manager.
    given, = (await api.get(f"/homeworks/{homework}/submissions", headers=teacher)).json()
    for status in ("PENDING", "MISSING"):
        assert (await api.patch(f"/homeworks/submissions/{given['submission_id']}", headers=teacher, json=dict(status=status))).status_code == 200
    second = (await api.post("/teacher-notes/", headers=teacher, json=dict(student_id=ids[2], tags=["Odaklanma"], body="Yeni"))).json()["id"]
    assert (await api.post(f"/teacher-notes/{second}/approve", headers=manager, json=dict(version=1))).status_code == 409
    await scope(conn, tenant)
    assert await conn.scalar(count, dict(u=ids[3])) == stored
    await scope(conn, None)

    kinds = [(row["title"], row["related"]) for row in (await api.get("/users/security-events?group=authority", headers=manager)).json()]
    assert kinds == [("Veli bağı kaldırıldı", "Account 2 Test")]


async def test_lessons_and_money_are_separate_rights(portal, pdf_store):
    api, login, ids, conn = portal
    tenant, note, homework, teacher, manager = await records(api, login, ids, conn)
    parent = await bearer(api, login, 3)
    link = f"/users/{ids[2]}/parents/{ids[3]}"

    async def give(**rights):
        answer = await api.patch(link, headers=manager, json=dict(relation="baba", **rights))
        assert answer.status_code == 204, answer.text

    await give(guardian=False, payer=True)
    child, = (await api.get("/parent/my-children", headers=parent)).json()
    assert child["first_name"] == "Account 2" and child["payer"] and not child["guardian"]
    assert all(child[key] is None for key in ("phone", "class_branch", "classroom_name", "target_university", "target_department"))
    for path in education(ids, note, homework):
        assert (await api.get(path, headers=parent)).status_code in (403, 404), path
    assert (await api.get(money(ids), headers=parent)).status_code == 200
    assert {kind for _, kind in await inbox(api, parent)} == {"REMINDER"}

    await give(guardian=True, payer=False)
    child, = (await api.get("/parent/my-children", headers=parent)).json()
    assert child["guardian"] and not child["payer"]
    for path in education(ids, note, homework):
        assert (await api.get(path, headers=parent)).status_code == 200, path
    answer = await api.get(money(ids), headers=parent)
    assert answer.status_code == 403 and answer.json()["detail"] == REFUSED
    assert len(await inbox(api, parent)) == 3 and "REMINDER" not in {kind for _, kind in await inbox(api, parent)}
    assert await scan(tenant, date(2030, 1, 10)) == 1  # Only the manager.

    nobody = await api.patch(link, headers=manager, json=dict(guardian=False, payer=False))
    assert nobody.status_code == 422 and "bağı kaldırın" in str(nobody.json())
    assert (await api.patch(link, headers=manager, json=dict(relation="amca"))).status_code == 422
    row = (await api.get("/users/security-events?group=authority", headers=manager)).json()[0]
    assert (row["title"], row["detail"]) == ("Velinin yetkileri değişti", "Görür: ders ve notlar")


async def test_who_checked_the_link_and_who_decides_about_money(portal):
    api, login, ids, conn = portal
    listing = f"/users/{ids[2]}/parents"
    old, = (await api.get(listing)).json()["parents"]
    assert old["id"] == ids[3] and old["guardian"] and old["payer"]
    assert old["verified_at"] is old["verified_by"] is old["relation"] is None  # Linked before anyone had to check.
    assert (await api.patch(f"{listing}/{ids[3]}", json=dict(relation="anne", confirmed=True))).status_code == 204
    checked, = (await api.get(listing)).json()["parents"]
    assert checked["verified_by"] == "Account 1 Test" and checked["verified_at"] and checked["relation"] == "anne"
    assert checked["payer"]  # Leaving the field out keeps it.

    await reassign(api, ids[4], "REHBERLIKCI", student_ids=[ids[2], ids[6]], everyone=False, classroom_ids=[], class_branches=[])
    await login(4)
    assert (await api.patch(f"{listing}/{ids[3]}", json=dict(payer=False))).status_code == 403
    assert (await api.patch(f"{listing}/{ids[3]}", json=dict(relation="vasi"))).status_code == 204
    request = dict(student_id=ids[6], parent_id=ids[3], relation="vasi")
    refused = await api.post("/users/link-parent", json=request)
    assert refused.status_code == 400 and "kimliğini" in refused.json()["detail"]
    assert (await api.post("/users/link-parent", json=dict(request, confirmed=True, payer=True))).status_code == 403
    assert (await api.post("/users/link-parent", json=dict(request, confirmed=True))).status_code == 201
    new, = (await api.get(f"/users/{ids[6]}/parents")).json()["parents"]
    assert new["guardian"] and not new["payer"] and new["verified_by"] == "Account 4 Test"
    assert (await api.get(f"/users/{ids[7]}/parents")).status_code == 404  # Outside the counsellor's responsibility.

    # Linking again after the end asks for a new check and does not bring the right to see money back on its own.
    await login(1)
    assert (await api.delete(f"/users/{ids[6]}/parents/{ids[3]}")).status_code == 204
    assert (await api.get(f"/users/{ids[6]}/parents")).json()["parents"] == []
    assert (await api.post("/users/link-parent", json=request)).status_code == 400
    await login(4)
    assert (await api.post("/users/link-parent", json=dict(request, confirmed=True))).status_code == 201
    again, = (await api.get(f"/users/{ids[6]}/parents")).json()["parents"]
    assert not again["payer"]


async def test_emergency_contact_has_no_account_and_is_stored_encrypted(portal):
    api, login, ids, conn = portal
    path, listing = f"/users/{ids[2]}/emergency-contact", f"/users/{ids[2]}/parents"
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    for bad in (dict(name="Ayşe Örnek"), dict(phone="0555 000 00 00"), dict(name=" ", phone="0555 000 00 00"),
                dict(name="Ayşe Örnek", phone="telefon")):
        assert (await api.put(path, json=bad)).status_code == 422, bad
    assert (await api.put(path, json=dict(name="  Ayşe   Örnek ", phone="0555 000 00 00"))).status_code == 204
    found = (await api.get(listing)).json()
    assert (found["emergency_name"], found["emergency_phone"]) == ("Ayşe Örnek", "0555 000 00 00")
    await scope(conn, tenant)
    stored = await conn.scalar(text("SELECT emergency_phone FROM student_profiles WHERE user_id = :u"), dict(u=ids[2]))
    users = await conn.scalar(text("SELECT count(*) FROM users WHERE first_name = 'Ayşe'"))
    await scope(conn, None)
    assert "555" not in stored and users == 0
    for index, status in ((0, 403), (2, 403), (3, 403), (5, 404)):
        await login(index)
        assert (await api.put(path, json=dict(name="Başka", phone="0555 000 00 01"))).status_code == status
        assert (await api.get(listing)).status_code == status
    await login(1)
    assert (await api.put(path, json={})).status_code == 204
    found = (await api.get(listing)).json()
    assert found["emergency_name"] is None and found["emergency_phone"] is None


async def test_database_refuses_a_link_that_opens_nothing_or_crosses_institutions(portal):
    api, login, ids, conn = portal
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    await scope(conn, tenant)
    for change in ("guardian = false, payer = false", "relation = 'amca'", f"verified_by = '{ids[5]}'"):
        point = await conn.begin_nested()
        with pytest.raises(Exception, match="ck_sp_rights|ck_sp_relation|fk_sp_verifier_same_tenant"):
            await conn.execute(text(f"UPDATE student_parents SET {change} WHERE parent_id = :p"), dict(p=ids[3]))
        await point.rollback()
    point = await conn.begin_nested()
    with pytest.raises(Exception, match="fk_notifications_student_same_tenant"):
        await conn.execute(text("""INSERT INTO notifications (id, tenant_id, user_id, title, message, type, is_read, student_id)
            VALUES (:i, :t, :u, 'Test', 'Test', 'SYSTEM', false, :s)"""), dict(i=uuid4(), t=tenant, u=ids[3], s=ids[5]))
    await point.rollback()
    await scope(conn, None)
