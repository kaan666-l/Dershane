"""Teachers, counsellors and coaches reach only their own students, on every path and by direct address."""
import json
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from backend.app.main import app
from backend.app.services.study_calendar import ISTANBUL
from backend.app.tests.test_calendar_portal import interval, pdf_file, pdf_store, portal, reassign, scope
from backend.app.tests.test_exam_files import EXAMS, HEADER, csv_file

pytestmark = pytest.mark.asyncio
TOPIC = dict(topic="Fizik", correct=5, wrong=1, blank=2)


@pytest.fixture
def team(portal):
    """Student 2 is in 12-A, students 6 and 7 in 11-B. Nobody is responsible for anyone yet."""
    api, login, ids, conn = portal

    async def switch(index):
        app.state.limiter.reset()
        await login(index)

    async def start():
        tenant = (await api.get("/users/me")).json()["tenant_id"]
        await scope(conn, tenant)
        await conn.execute(text("DELETE FROM staff_scopes"))
        await conn.execute(text("INSERT INTO student_profiles(user_id, tenant_id, class_branch) VALUES (:u, :t, :c)"),
                           [dict(u=ids[2], t=tenant, c="12-A"), *(dict(u=ids[i], t=tenant, c="11-B") for i in (6, 7))])
        await scope(conn, None)
        return tenant

    async def give(index, **duty):
        response = await api.put(f"/users/{ids[index]}/scope", json=duty)
        assert response.status_code == 200, response.text
        return response.json()

    async def seen():
        response = await api.get("/users/")
        assert response.status_code == 200
        return {row["id"] for row in response.json()}

    return api, switch, ids, conn, start, give, seen


def upcoming(hour="10"):
    day = (datetime.now(ISTANBUL) + timedelta(days=3)).date()
    return interval(day, f"{hour}:00", f"{hour}:45")


async def test_two_teachers_do_not_cross(team, pdf_store):
    """Every read and write a teacher has is tried against the other teacher's student."""
    api, switch, ids, _, start, give, seen = team
    await start()
    assert (await give(0, class_branches=["12-A"]))["class_branches"] == ["12-A"]
    await give(4, student_ids=[ids[6]])
    exam = dict(exam_date="2024-05-01", title="Deneme", topics=[TOPIC])
    for student in (ids[2], ids[6]):
        assert (await api.post(EXAMS, json=dict(exam, student_id=student))).status_code == 201

    async def homework(student):
        body = dict(title="Ödev", description="Sayfa 4", due_date="2030-04-05T18:00:00+03:00", student_ids=[student])
        return await api.post("/homeworks/with-attachment", data=dict(payload=json.dumps(body)), files=pdf_file())

    await switch(4)
    theirs = (await homework(ids[6])).json()["id"]
    delivery = (await api.get(f"/homeworks/{theirs}/submissions")).json()[0]["submission_id"]
    await switch(6)
    assert (await api.put(f"/homeworks/submissions/{delivery}/file", files=pdf_file())).status_code == 200

    await switch(0)
    assert await seen() == {ids[2]}
    options = (await api.get("/study-sessions/assignment-options")).json()
    assert [row["id"] for row in options["students"]] == [ids[2]]
    assert (await homework(ids[2])).status_code == 201
    assert len((await api.get(f"{EXAMS}/{ids[2]}")).json()) == 1
    assert [row["teacher_id"] for row in (await api.get("/homeworks/")).json()] == [ids[0]]

    unknown, outside = str(uuid4()), ids[6]
    for student in (outside, unknown):
        attempts = {
            "exams": await api.get(f"{EXAMS}/{student}"),
            "save exam": await api.post(EXAMS, json=dict(exam, title="Yeni", student_id=student)),
            "read exam file": await api.post(EXAMS + "/preview", data=dict(student_id=student),
                                             files=dict(file=("a.csv", csv_file(HEADER, ["Fizik", "Optik", 4, 2, 1, 50])))),
            "homework": await homework(student),
            "homework list": await api.get(f"/homeworks/student/{student}"),
            "mixed homework": await api.post("/homeworks/", json=dict(
                title="Ödev", description="", due_date="2030-04-05T18:00:00+03:00", student_ids=[ids[2], student])),
            "note": await api.post("/teacher-notes/", json=dict(student_id=student, tags=["Odaklanma"], body="Derse katıldı")),
            "study": await api.post("/study-sessions/assign", json=dict(
                teacher_id=ids[0], student_id=student, subject="Fen", **upcoming())),
            "group": await api.post("/study-sessions/assign", json=dict(
                teacher_id=ids[0], student_ids=[ids[2], student], subject="Fen", **upcoming())),
        }
        # An outside student and an unknown one cannot be told apart.
        assert {name: answer.status_code for name, answer in attempts.items()} == dict.fromkeys(attempts, 404)
        assert len({answer.json()["detail"] for answer in attempts.values()}) == 1
    branch = dict(teacher_id=ids[0], class_branch="11-B", subject="Fen", **upcoming())
    assert (await api.post("/study-sessions/assign", json=branch)).status_code == 404
    for method, url, body in (("GET", f"/homeworks/{theirs}/attachment", None), ("GET", f"/homeworks/{theirs}/submissions", None),
                              ("GET", f"/homeworks/submissions/{delivery}/file", None),
                              ("PATCH", f"/homeworks/submissions/{delivery}", dict(status="MISSING"))):
        assert (await api.request(method, url, json=body)).status_code == 404, url
    for role in ("VELI", "MUDUR", "OGRETMEN"):
        assert (await api.get("/users/", params=dict(role=role))).status_code == 403
    for method, body in (("GET", None), ("PUT", dict(everyone=True))):
        assert (await api.request(method, f"/users/{ids[0]}/scope", json=body)).status_code == 403
    assert (await api.get("/users/students/export?extension=csv")).status_code == 403

    # The manager is not limited, and the owner keeps the homework after the student moves to someone else.
    await switch(1)
    assert await seen() >= {ids[2], ids[6], ids[7]} and len((await api.get("/homeworks/")).json()) == 2
    await give(4, student_ids=[ids[7]])
    await switch(4)
    assert await seen() == {ids[7]}
    assert (await api.get(f"/homeworks/{theirs}/submissions")).status_code == 200
    assert (await api.get(f"/homeworks/student/{ids[6]}")).status_code == 404


async def test_timetable_opens_a_class_and_teachers_cannot_open_one(team):
    api, switch, ids, conn, start, give, seen = team
    tenant = await start()
    rooms = {name: (await api.post("/classrooms/", json=dict(name=name, capacity=20))).json()["id"] for name in ("12-A", "Lab")}
    await scope(conn, tenant)
    await conn.execute(text("UPDATE student_profiles SET classroom_id=:r WHERE user_id=:u"), dict(r=rooms["Lab"], u=ids[7]))
    await scope(conn, None)

    def lesson(room, hour):
        return dict(classroom_id=rooms[room], teacher_id=ids[0], subject="Fizik", day_of_week=1,
                    start_time=f"{hour}:00", end_time=f"{hour}:40")

    await switch(0)
    assert await seen() == set()
    refused = await api.post("/class-schedules/", json=lesson("12-A", "09"))
    assert refused.status_code == 403 and "size atanmamış" in refused.json()["detail"]
    await switch(1)
    made = await api.post("/class-schedules/", json=lesson("12-A", "09"))
    assert made.status_code == 201
    assert (await api.get(f"/users/{ids[0]}/scope")).json()["lessons"] == ["12-A"]
    await switch(0)
    # A class label equal to the class name counts, other classes stay closed.
    assert await seen() == {ids[2]}
    assert (await api.post("/class-schedules/", json=lesson("12-A", "10"))).status_code == 201
    assert (await api.post("/class-schedules/", json=lesson("Lab", "11"))).status_code == 403
    await switch(1)
    await give(0, classroom_ids=[rooms["Lab"]])
    await switch(0)
    assert await seen() == {ids[2], ids[7]}
    assert (await api.post("/class-schedules/", json=lesson("Lab", "11"))).status_code == 201


async def test_study_session_opens_the_student_for_thirty_days(team):
    api, switch, ids, conn, start, _, seen = team
    tenant = await start()
    made = await api.post("/study-sessions/assign", json=dict(
        teacher_id=ids[0], student_ids=[ids[2], ids[6]], subject="Fen", **upcoming()))
    single = await api.post("/study-sessions/assign", json=dict(
        teacher_id=ids[0], student_id=ids[7], subject="Fen", **upcoming("12")))
    assert made.status_code == single.status_code == 201

    async def when(session, sql):
        await scope(conn, tenant)
        await conn.execute(text(f"UPDATE study_sessions SET {sql} WHERE id=:id"), dict(id=session.json()["id"]))
        await scope(conn, None)
        return await seen()

    shift = "start_datetime = now() - interval '{0} days 1 hour', end_datetime = now() - interval '{0} days'"
    await switch(0)
    assert await seen() == {ids[2], ids[6], ids[7]}
    assert await when(made, shift.format(29)) == {ids[2], ids[6], ids[7]}
    assert await when(made, shift.format(31)) == {ids[7]}
    assert await when(single, "status = 'PENDING'") == set()
    assert await when(single, "status = 'CANCELLED'") == set()


async def test_coach_handles_only_own_requests_and_managers_hear_about_orphans(team):
    api, switch, ids, _, start, give, _ = team
    await start()
    await reassign(api, ids[4], "OGRENCI_KOCU", student_ids=[ids[2]])
    booked = []
    for index, hour in ((2, "10"), (6, "12")):
        await switch(index)
        made = await api.post("/study-sessions/book", json=dict(teacher_id=ids[0], subject="Kimya", **upcoming(hour)))
        assert made.status_code == 201, made.text
        booked.append(made.json()["id"])

    async def titles():
        return [row["title"] for row in (await api.get("/notifications/")).json()]

    await switch(4)
    assert await titles() == ["Onay Bekleyen Yeni Etüt"]
    assert [row["id"] for row in (await api.get("/study-sessions/requests")).json()] == booked[:1]
    assert (await api.patch(f"/study-sessions/{booked[1]}/approve")).status_code == 404
    assert (await api.patch(f"/study-sessions/{booked[0]}/approve")).status_code == 200
    await switch(1)
    assert await titles() == ["Etüt talebi koç bekliyor"]
    await give(4, class_branches=["11-B"])
    await switch(4)
    assert (await api.patch(f"/study-sessions/{booked[1]}/approve")).status_code == 200


async def test_risks_and_their_notices_follow_the_counsellor(team):
    api, switch, ids, _, start, give, _ = team
    await start()
    await reassign(api, ids[4], "REHBERLIKCI", class_branches=["12-A"])
    for student in (ids[2], ids[6]):
        for day, correct in ((1, 8), (2, 8), (3, 1)):
            assert (await api.post(EXAMS, json=dict(student_id=student, title="TYT", exam_date=f"2024-01-0{day}", topics=[
                dict(topic="Fizik", correct=correct, wrong=0, blank=8 - correct)]))).status_code == 201
    risks = {row["student_id"]: row["id"] for row in (await api.get("/api/v1/guidance/risks")).json()}
    assert risks.keys() == {ids[2], ids[6]}
    await switch(4)
    assert [row["student_id"] for row in (await api.get("/api/v1/guidance/risks")).json()] == [ids[2]]
    assert len((await api.get("/notifications/")).json()) == 1
    resolve = "/api/v1/guidance/risks/{}/resolve"
    assert (await api.patch(resolve.format(risks[ids[6]]), json=dict(note="Görüşüldü"))).status_code == 404
    assert (await api.patch(resolve.format(risks[ids[2]]), json=dict(note="Görüşüldü"))).status_code == 200
    link = dict(parent_id=ids[3])
    assert (await api.post("/users/link-parent", json=dict(link, confirmed=True, student_id=ids[6]))).status_code == 404
    assert (await api.post("/users/link-parent", json=dict(link, confirmed=True, student_id=ids[2]))).status_code == 400  # Already linked.


async def test_bulk_exams_name_only_own_students(team):
    """A namesake outside the teacher's classes is not shown, but still keeps the result from being linked by itself."""
    api, switch, ids, conn, start, give, _ = team
    tenant = await start()
    await give(0, student_ids=[ids[2], ids[6]])
    await scope(conn, tenant)
    await conn.execute(text("UPDATE users SET first_name='Account 6' WHERE id=:u"), dict(u=ids[7]))
    await conn.execute(text("UPDATE student_profiles SET class_branch='10-C' WHERE user_id=:u"), dict(u=ids[7]))
    other = str(uuid4())
    await conn.execute(text("""INSERT INTO users(id, tenant_id, first_name, last_name, email, password_hash, role, is_active)
        VALUES (:u, :t, 'Dış', 'Öğrenci', :e, 'disabled', 'OGRENCI', true)"""), dict(u=other, t=tenant, e=other + "@example.com"))
    await scope(conn, None)
    data = csv_file(["Öğrenci Adı Soyadı", *HEADER],
                    *[[name, "Fizik", "Optik", 4, 2, 1, 50] for name in ("Account 2 Test", "Account 6 Test", "Dış Öğrenci")])
    upload = dict(files=dict(file=("a.csv", data)))
    await switch(0)
    read = (await api.post(EXAMS + "/bulk/preview", **upload)).json()
    assert [row["status"] for row in read["entries"]] == ["matched", "ambiguous", "missing"]
    assert [[c["id"] for c in row["candidates"]] for row in read["entries"]] == [[ids[2]], [ids[6]], []]
    assert ids[7] not in json.dumps(read) and other not in json.dumps(read)

    async def save(*students):
        form = dict(title="TYT", exam_date="2024-01-01", digest=read["digest"],
                    choices=[dict(key=key, student_id=student) for key, student in enumerate(students)])
        return await api.post(EXAMS + "/bulk", data=dict(payload=json.dumps(form)), **upload)

    assert (await save(ids[2], ids[7], None)).status_code == 422
    assert (await save(ids[2], ids[6], other)).status_code == 409
    assert (await save(ids[2], ids[6], None)).status_code == 201


async def test_manager_gives_and_takes_duties(team):
    api, switch, ids, _, start, give, seen = team
    await start()
    path = f"/users/{ids[0]}/scope"
    empty = dict(everyone=False, classroom_ids=[], class_branches=[], student_ids=[], lessons=[])
    assert (await api.get(path)).json() == empty

    async def summary():
        return {row["id"]: row["scope"] for row in (await api.get("/users/")).json()}

    assert (await summary())[ids[0]] == dict(everyone=False, students=0)
    await give(0, class_branches=[" 12-A ", "12-A"], student_ids=[ids[2], ids[6]])
    assert (await summary())[ids[0]] == dict(everyone=False, students=2)  # Student 2 is counted once.
    assert await give(0, everyone=True, student_ids=[ids[2]]) == dict(empty, everyone=True)
    counted = await summary()
    assert counted[ids[0]] == dict(everyone=True, students=3) and counted[ids[2]] is counted[ids[1]] is None
    for body, code in ((dict(student_ids=[ids[0]]), 404), (dict(student_ids=[ids[5]]), 404), (dict(classroom_ids=[str(uuid4())]), 404),
                       (dict(class_branches=[""]), 422), (dict(class_branches=["x" * 21]), 422)):
        assert (await api.put(path, json=body)).status_code == code, body
    assert (await api.get(path)).json()["everyone"]  # A refused save changes nothing.
    for index, code in ((1, 409), (2, 409), (3, 409), (5, 404)):
        assert (await api.put(f"/users/{ids[index]}/scope", json={})).status_code == code
        assert (await api.get(f"/users/{ids[index]}/scope")).status_code == code

    await switch(0)
    assert await seen() == {ids[2], ids[6], ids[7]}
    # The next request already follows the new duty, no new sign-in is needed.
    token = api.headers["Authorization"]
    await switch(1)
    await give(0)
    api.headers["Authorization"] = token
    assert await seen() == set()
    # A new role starts without the earlier duty.
    await switch(1)
    await give(0, everyone=True)
    assert (await api.patch(f"/users/{ids[0]}/role", json=dict(role="OGRETMEN", branch="Kimya"))).status_code == 200
    assert (await api.get(path)).json()["everyone"]
    assert (await api.patch(f"/users/{ids[0]}/role", json=dict(role="OGRENCI_KOCU"))).status_code == 200
    assert (await api.get(path)).json() == empty
    labels = [row["label"] for row in (await api.get("/users/audit")).json()]
    assert "Personel sorumluluğu" in labels

    await switch(5)
    assert (await api.get(path)).status_code == (await api.put(path, json=dict(everyone=True))).status_code == 404
