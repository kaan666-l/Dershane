"""Manager calendar, rescheduling rules and daily figures on transaction-scoped PostgreSQL."""
from datetime import datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import event, text

from backend.app.services import planning, study_assignment
from backend.app.services.study_calendar import ISTANBUL, official_days
from backend.app.tests.test_calendar_portal import interval, portal, scope

pytestmark = pytest.mark.asyncio
ASSIGN = "/study-sessions/assign"
CALENDAR = "/study-sessions/calendar"


def closed(day):
    return any(day in official_days(day.year, kind) for kind in ("public", "half_day"))


def open_day(repeat=1):
    """First upcoming day without a public holiday, also free one week later when repeat is 2."""
    day = datetime.now(ISTANBUL).date() + timedelta(days=2)
    while any(closed(day + timedelta(weeks=week)) for week in range(repeat)):
        day += timedelta(days=1)
    return day


def stamp(day, hour):
    return f"{day}T{hour}:00+03:00"


def move_to(day, start, end=None, expected="09:00", expected_day=None):
    body = dict(expected_start=stamp(expected_day or day, expected), start_datetime=stamp(day, start))
    return dict(body, end_datetime=stamp(day, end)) if end else body


async def assign(api, **fields):
    result = await api.post(ASSIGN, json=dict(subject="Fen", **fields))
    assert result.status_code == 201, result.text
    return "/study-sessions/" + result.json()["id"] + "/move"


async def add_room(api, name, capacity=20):
    return (await api.post("/classrooms/", json=dict(name=name, capacity=capacity))).json()["id"]


async def test_move_checks_every_conflict_and_persists(portal):
    api, login, ids, _ = portal
    day = open_day()
    room, other = await add_room(api, "A"), await add_room(api, "B")
    url = await assign(api, teacher_id=ids[0], student_id=ids[2], classroom_id=room, **interval(day))
    await assign(api, teacher_id=ids[4], student_id=ids[6], classroom_id=room, **interval(day, "11:00", "12:00"))
    await assign(api, teacher_id=ids[0], student_id=ids[7], **interval(day, "13:00", "14:00"))
    await assign(api, teacher_id=ids[4], student_id=ids[2], **interval(day, "15:00", "16:00"))
    lesson = dict(teacher_id=ids[0], classroom_id=other, subject="Fen", day_of_week=day.weekday(),
                  start_time="17:00", end_time="18:00")
    assert (await api.post("/class-schedules/", json=lesson)).status_code == 201
    assert (await api.post("/holidays/", json=dict(name="Kapalı", **interval(day, "20:00", "21:00")))).status_code == 201
    for start, reason in [("11:30", "derslik"), ("13:30", "Öğretmen"), ("15:30", "öğrenci"),
                          ("17:30", "Ders programı"), ("20:00", "Kurum tatili")]:
        result = await api.patch(url, json=move_to(day, start))
        assert result.status_code == 400 and reason in result.json()["detail"]
    # Kendi eski saatiyle örtüşen taşıma çakışma sayılmaz ve süre korunur.
    moved = await api.patch(url, json=move_to(day, "09:30"))
    assert moved.status_code == 200
    rows = (await api.get(CALENDAR, params=dict(start=day.isoformat(), days=1))).json()["items"]
    saved = next(r for r in rows if r["id"] == moved.json()["id"])
    assert (saved["start"], saved["end"], saved["movable"], saved["state"]) == ("09:30", "10:30", True, "confirmed")
    assert [s["id"] for s in saved["students"]] == [ids[2]]
    assert (await api.patch(url, json=move_to(day, "10:00"))).status_code == 409
    current = dict(expected="09:30")
    assert (await api.patch(url, json=move_to(day, "09:30", **current))).status_code == 400
    assert (await api.patch(url, json=move_to(day, "10:00", "09:45", **current))).status_code == 422
    past = move_to("2024-06-03", "09:00", **current, expected_day=day)
    assert "geçmiş" in (await api.patch(url, json=past)).json()["detail"]
    window = dict(teacher_id=ids[0], day_of_week=day.weekday(), start_time="09:00", end_time="12:00")
    assert (await api.post("/availability/", json=window)).status_code == 201
    assert "müsait" in (await api.patch(url, json=move_to(day, "18:30", **current))).json()["detail"]
    await login(5)
    assert (await api.patch(url, json=move_to(day, "10:00", **current))).status_code == 404
    assert (await api.get(CALENDAR, params=dict(start=day.isoformat()))).json()["items"] == []
    for index in (0, 2, 3):
        await login(index)
        assert (await api.patch(url, json=move_to(day, "10:00", **current))).status_code == 403
        assert (await api.get(CALENDAR, params=dict(start=day.isoformat()))).status_code == 403
        inbox = [n["title"] for n in (await api.get("/notifications/")).json()]
        assert inbox.count("Etüt saati değişti") == int(index != 3)


async def test_move_quota_group_and_pending_request(portal):
    api, login, ids, _ = portal
    assert (await api.patch("/tenants/me/settings", json=dict(rules=dict(weekly=1)))).status_code == 200
    day = open_day(2)
    later = day + timedelta(weeks=1)
    url = await assign(api, teacher_id=ids[0], student_ids=[ids[2], ids[6]], **interval(day))
    await assign(api, teacher_id=ids[4], student_id=ids[6], **interval(later))
    assert (await api.patch(url, json=move_to(day, "10:00", "10:45"))).status_code == 200
    moved = move_to(later, "14:00", expected="10:00", expected_day=day)
    assert "kota" in (await api.patch(url, json=moved)).json()["detail"]
    await login(7)
    request = dict(teacher_id=ids[0], subject="Fizik", **interval(day, "15:00", "16:00"))
    booked = await api.post("/study-sessions/book", json=request)
    assert booked.status_code == 201
    await login(1)
    url = "/study-sessions/" + booked.json()["id"] + "/move"
    result = await api.patch(url, json=move_to(day, "16:00", expected="15:00"))
    assert result.status_code == 200 and result.json()["status"] == "PENDING"


async def test_move_protects_past_marked_and_cancelled(portal):
    api, _, ids, conn = portal
    day = open_day()
    past = await assign(api, teacher_id=ids[0], student_id=ids[2], **interval("2024-06-03"))
    assert (await api.patch(past, json=move_to(day, "10:00", expected_day="2024-06-03"))).status_code == 409
    url = await assign(api, teacher_id=ids[0], student_id=ids[2], **interval(day))
    group = await assign(api, teacher_id=ids[4], student_ids=[ids[6], ids[7]], **interval(day))
    await scope(conn, (await api.get("/users/me")).json()["tenant_id"])
    for table, column, target in (("study_sessions", "id", url), ("study_session_students", "session_id", group)):
        await conn.execute(text(f"UPDATE {table} SET attendance_status='present' WHERE {column}=:id"),
                           {"id": UUID(target.split("/")[2])})
    await scope(conn, None)
    for target in (url, group):
        assert "Yoklaması" in (await api.patch(target, json=move_to(day, "10:00"))).json()["detail"]
    rows = (await api.get(CALENDAR, params=dict(start=day.isoformat(), days=1))).json()["items"]
    assert len(rows) == 2 and not any(r["movable"] for r in rows)
    third = await assign(api, teacher_id=ids[0], student_id=ids[7], **interval(day, "12:00", "13:00"))
    assert (await api.delete(third.replace("/move", "/cancel"))).status_code == 200
    assert (await api.patch(third, json=move_to(day, "10:00", expected="12:00"))).status_code == 409


async def test_move_preview_shares_rules_without_side_effects(portal):
    api, login, ids, conn = portal
    day = open_day()
    room = await add_room(api, "A")
    url = await assign(api, teacher_id=ids[0], student_id=ids[2], classroom_id=room, **interval(day))
    await assign(api, teacher_id=ids[4], student_id=ids[6], classroom_id=room, **interval(day, "11:00", "12:00"))
    await assign(api, teacher_id=ids[0], student_id=ids[7], **interval(day, "13:00", "14:00"))
    await assign(api, teacher_id=ids[4], student_id=ids[2], **interval(day, "15:00", "16:00"))
    assert (await api.post("/holidays/", json=dict(name="Kapalı", **interval(day, "20:00", "21:00")))).status_code == 201
    check = url + "-check"
    statements = []

    def record(connection, cursor, statement, *_):
        statements.append(statement.upper())

    event.listen(conn.sync_connection, "before_cursor_execute", record)
    try:
        answers = {start: (await api.get(check, params=move_to(day, start)))
                   for start in ("09:00", "09:30", "11:30", "13:30", "15:30", "20:00")}
        stale = await api.get(check, params=move_to(day, "10:00", expected="08:00"))
    finally:
        event.remove(conn.sync_connection, "before_cursor_execute", record)
    assert statements and not any(
        word in s for s in statements for word in (
            "FOR UPDATE", "FOR NO KEY UPDATE", "FOR SHARE", "FOR KEY SHARE", "INSERT ", "UPDATE ", "DELETE "))
    assert all(r.status_code == 200 and set(r.json()) == {"available", "reason"} for r in answers.values())
    assert answers["09:30"].json() == dict(available=True, reason=None)
    assert "siz ekrandayken" in stale.json()["reason"]
    # Önizleme ile gerçek taşıma aynı nedeni verir, nedende kişi adı geçmez.
    for start in ("09:00", "11:30", "13:30", "15:30", "20:00"):
        body = answers[start].json()
        refused = await api.patch(url, json=move_to(day, start))
        assert refused.status_code == 400 and not body["available"]
        assert body["reason"] == refused.json()["detail"] and "Account" not in body["reason"]
    rows = (await api.get(CALENDAR, params=dict(start=day.isoformat(), days=1))).json()["items"]
    assert [r["start"] for r in rows] == ["09:00", "11:00", "13:00", "15:00"]
    for params in ({}, dict(move_to(day, "10:00"), start_datetime=f"{day}T10:00:00"), move_to(day, "10:00", "09:00")):
        assert (await api.get(check, params=params)).status_code == 422
    await login(5)
    assert (await api.get(check, params=move_to(day, "09:30"))).status_code == 404
    for index in (0, 2, 3):
        await login(index)
        assert (await api.get(check, params=move_to(day, "09:30"))).status_code == 403
        titles = [n["title"] for n in (await api.get("/notifications/")).json()]
        assert "Etüt saati değişti" not in titles


async def test_database_constraint_stops_a_racing_move(portal, monkeypatch):
    """The exclusion constraint is the last guard when another transaction fills the slot after the checks."""
    api, _, ids, _ = portal
    day = open_day()
    url = await assign(api, teacher_id=ids[0], student_id=ids[2], **interval(day))
    await assign(api, teacher_id=ids[0], student_id=ids[6], **interval(day, "11:00", "12:00"))

    async def passed(*args, **kwargs):
        return None

    monkeypatch.setattr(study_assignment, "validate_slot", passed)
    assert (await api.patch(url, json=move_to(day, "11:30"))).status_code == 409
    rows = (await api.get(CALENDAR, params=dict(start=day.isoformat(), days=1))).json()["items"]
    assert [r["start"] for r in rows] == ["09:00", "11:00"]


class Frozen(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2024, 6, 5, 10, 30, tzinfo=tz)


async def test_calendar_expands_lessons_and_marks_closures(portal):
    api, _, ids, _ = portal
    empty = (await api.get(CALENDAR, params=dict(start="2024-06-03"))).json()
    assert empty["items"] == [] and not empty["has_lessons"] and empty["hours"] is None
    room = await add_room(api, "12-A")
    lesson = dict(teacher_id=ids[0], classroom_id=room, subject="Fizik", day_of_week=2, start_time="09:00", end_time="10:00")
    assert (await api.post("/class-schedules/", json=lesson)).status_code == 201
    assert (await api.post("/holidays/", json=dict(name="Gezi", **interval("2024-06-12")))).status_code == 201
    window = dict(teacher_id=ids[0], day_of_week=2, start_time="09:00", end_time="12:00")
    assert (await api.post("/availability/", json=window)).status_code == 201
    data = (await api.get(CALENDAR, params=dict(start="2024-06-03", days=10))).json()
    assert data["has_lessons"]
    assert [(r["day"], r["blocked"]) for r in data["items"]] == [
        ("2024-06-05", None), ("2024-06-12", "Kurum tatili · Gezi")]
    assert data["notes"] == [dict(day="2024-06-12", text="Kurum tatili · Gezi")]
    assert {t["id"]: t["has_hours"] for t in data["teachers"]} == {ids[0]: True, ids[4]: False}
    for days in (0, 43):
        assert (await api.get(CALENDAR, params=dict(start="2024-06-03", days=days))).status_code == 422


async def test_teacher_sees_only_own_lessons_of_today(portal, monkeypatch):
    api, login, ids, _ = portal
    monkeypatch.setattr(planning, "datetime", Frozen)  # Wednesday 2024-06-05
    url = "/class-schedules/today"
    room, other = await add_room(api, "A"), await add_room(api, "B")
    for teacher, place, subject, day, start, end in (
            (ids[0], room, "Kimya", 2, "14:00", "15:00"), (ids[0], room, "Fizik", 2, "09:00", "10:00"),
            (ids[0], room, "Yarın", 3, "09:00", "10:00"), (ids[4], other, "Başkası", 2, "09:00", "10:00")):
        lesson = dict(teacher_id=teacher, classroom_id=place, subject=subject, day_of_week=day, start_time=start, end_time=end)
        assert (await api.post("/class-schedules/", json=lesson)).status_code == 201
    assert (await api.post("/holidays/", json=dict(name="Gezi", **interval("2024-06-05", "13:00", "18:00")))).status_code == 201
    await login(0)
    rows = (await api.get(url)).json()
    assert [(r["subject"], r["classroom"], r["blocked"]) for r in rows] == [
        ("Fizik", "A", None), ("Kimya", "A", "Kurum tatili · Gezi")]
    assert datetime.fromisoformat(rows[0]["start_datetime"]) == datetime(2024, 6, 5, 9, tzinfo=ISTANBUL)
    for index in (1, 2, 3, 5):
        await login(index)
        assert (await api.get(url)).status_code == 403


async def test_dashboard_counts_only_stored_rows(portal, monkeypatch):
    api, login, ids, conn = portal
    monkeypatch.setattr(planning, "datetime", Frozen)
    today = "2024-06-05"  # Wednesday
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    room, lesson_room = await add_room(api, "A", 2), await add_room(api, "B", 10)
    await scope(conn, tenant)
    await conn.execute(text("INSERT INTO student_profiles (user_id,tenant_id,classroom_id) VALUES (:u,:t,:r)"),
                       dict(u=ids[7], t=tenant, r=lesson_room))
    await scope(conn, None)
    lesson = dict(teacher_id=ids[4], classroom_id=lesson_room, subject="Kimya", day_of_week=2,
                  start_time="10:00", end_time="11:00")
    assert (await api.post("/class-schedules/", json=lesson)).status_code == 201
    first = await assign(api, teacher_id=ids[0], student_id=ids[2], classroom_id=room, **interval(today, "10:00", "11:00"))
    await assign(api, teacher_id=ids[4], student_id=ids[6], **interval(today, "12:00", "13:00"))
    mark = dict(student_id=ids[2], status="present")
    assert (await api.put(first.replace("/move", "/attendance"), json=mark)).status_code == 200
    await scope(conn, tenant)
    await conn.execute(text("UPDATE study_sessions SET created_at='2024-06-05T09:00:00+03:00' WHERE id=:id"),
                       {"id": UUID(first.split("/")[2])})
    await scope(conn, None)
    for due in ("2024-06-01", "2030-06-01"):
        task = dict(title="Test", description="Test", due_date=due + "T10:00:00+03:00", student_ids=[ids[2]])
        assert (await api.post("/homeworks/", json=task)).status_code == 201
    await login(2)
    booking = dict(teacher_id=ids[0], subject="Biyoloji", **interval(open_day()))
    assert (await api.post("/study-sessions/book", json=booking)).status_code == 201
    assert (await api.get("/dashboard/")).status_code == 403
    await login(1)
    data = (await api.get("/dashboard/")).json()
    assert data["day"] == today and len(data["trend"]) == 7
    attendance = data["attendance"]
    assert (attendance["rate"], attendance["attended"], attendance["total"], attendance["unmarked"]) == (100, 1, 2, 1)
    assert data["sessions"] == dict(planned=2, active=1, people=1, capacity=2, added_today=1)
    assert data["live"] == dict(lessons=1, sessions=1) == (await api.get("/dashboard/live")).json()
    assert [(r["name"], r["busy"], r["people"]) for r in data["rooms"]] == [("A", True, 1), ("B", True, 1)]
    assert [r["start"] for r in data["flow"]] == ["10:00", "10:00", "12:00"]
    assert data["homework"] == dict(overdue=1, submitted_today=0)
    assert data["pending"]["count"] == 1
    assert data["pending"]["latest"][0]["student"] == "Account 2 Test"
    assert {t["id"] for t in data["teachers"]} == {ids[0], ids[4]}
    assert (await api.post("/holidays/", json=dict(name="Kapalı", **interval(today, "09:00", "18:00")))).status_code == 201
    assert (await api.get("/dashboard/live")).json() == dict(lessons=0, sessions=0)
    await login(5)
    away = (await api.get("/dashboard/")).json()
    assert away["flow"] == away["rooms"] == away["teachers"] == [] and away["pending"]["count"] == 0
    assert away["attendance"]["rate"] is None and away["homework"] == dict(overdue=0, submitted_today=0)
    for index in (0, 3):
        await login(index)
        assert (await api.get("/dashboard/")).status_code == 403
        assert (await api.get("/dashboard/live")).status_code == 403


async def test_dashboard_counts_each_student_once(portal, monkeypatch):
    api, login, ids, _ = portal
    monkeypatch.setattr(planning, "datetime", Frozen)
    today = "2024-06-05"

    async def record(day, start, end, marks, **who):
        url = await assign(api, teacher_id=ids[0], **who, **interval(day, start, end))
        for student, status in marks.items():
            body = dict(student_id=student, status=status)
            assert (await api.put(url.replace("/move", "/attendance"), json=body)).status_code == 200

    def figures(row):
        return tuple(row[key] for key in ("students_attended", "students", "attended", "total", "rate"))

    # Aynı öğrenci bir birebir ve iki grup etüdünde: iki kez geldi, bir kez gelmedi.
    await record(today, "09:00", "10:00", {ids[2]: "present"}, student_id=ids[2])
    await record(today, "10:00", "11:00", {ids[2]: "absent", ids[6]: "absent"}, student_ids=[ids[2], ids[6]])
    await record(today, "11:00", "12:00", {ids[2]: "late", ids[7]: "excused"}, student_ids=[ids[2], ids[7]])
    await record(today, "12:00", "13:00", {}, student_id=ids[6])
    # Dünkü katılım bugünün öğrenci sayısına karışmaz.
    await record("2024-06-04", "09:00", "10:00", {ids[7]: "present"}, student_id=ids[7])
    data = (await api.get("/dashboard/")).json()
    assert figures(data["attendance"]) == (1, 3, 2, 6, 50)
    assert figures(data["trend"][-2]) == (1, 1, 1, 1, 100)
    # Geç kalan öğrenci grup etüdünde de gelen sayılır.
    await record(today, "13:00", "14:00", {ids[6]: "late"}, student_ids=[ids[6], ids[7]])
    assert figures((await api.get("/dashboard/")).json()["attendance"]) == (2, 3, 3, 8, 60)
    await login(5)
    assert figures((await api.get("/dashboard/")).json()["attendance"]) == (0, 0, 0, 0, None)
