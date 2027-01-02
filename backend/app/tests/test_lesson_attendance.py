"""Attendance of the weekly lessons, the marks nobody gave yet, and corrections that reach the parents and the figures."""
from datetime import datetime, timedelta
from uuid import UUID

import pytest
import pytest_asyncio
from sqlalchemy import text

from backend.app import database
from backend.app.main import app
from backend.app.models import User
from backend.app.services import attendance, attendance_changes, lesson_attendance
from backend.app.services.study_calendar import ISTANBUL
from backend.app.tests.test_attendance_accounts import scope
from backend.app.tests.test_calendar_portal import interval, portal, reassign

pytestmark = pytest.mark.asyncio
LESSONS = "/class-schedules/attendance"
STUDIES = "/study-sessions/attendance"
MISSING = "/study-sessions/attendance/missing"
REPORT = "/study-sessions/reports/attendance"
SHEETS = LESSONS + "/sheets"
MONDAY, LATER = "2024-06-03", "2024-06-10"
WEDNESDAY_NOON = datetime(2024, 6, 5, 12, tzinfo=ISTANBUL)


class Clock(datetime):
    """Wednesday, 5 June 2024, or the moment a test sets."""
    moment = WEDNESDAY_NOON

    @classmethod
    def now(cls, tz=None):
        return cls.moment.astimezone(tz)


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setattr(Clock, "moment", WEDNESDAY_NOON)
    monkeypatch.setattr(lesson_attendance, "datetime", Clock)
    return Clock


@pytest_asyncio.fixture
async def school(portal):
    """Class 11-B with a Monday lesson. One student is registered in the class, one only carries its name."""
    api, login, ids, conn = portal
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    room = (await api.post("/classrooms/", json=dict(name="11-B", capacity=20))).json()["id"]
    lesson = await add_lesson(api, ids[0], room, "Fizik", 0)
    await write(conn, tenant, "INSERT INTO student_profiles (user_id, tenant_id, classroom_id) VALUES (:u, :t, :r)", u=ids[2], t=tenant, r=room)
    await write(conn, tenant, "INSERT INTO student_profiles (user_id, tenant_id, class_branch) VALUES (:u, :t, '11-B')", u=ids[6], t=tenant)
    await write(conn, tenant, "UPDATE users SET created_at = '2024-01-01'")
    await write(conn, tenant, "UPDATE class_schedules SET created_at = '2024-06-01'")

    async def enter(index):
        app.state.limiter.reset()  # These tests change person more often than anyone signs in.
        await login(index)
    return api, enter, ids, conn, tenant, room, lesson


async def write(conn, tenant, sql, **values):
    await scope(conn, tenant)
    await conn.execute(text(sql), values)
    await scope(conn, None)


async def read(conn, tenant, sql):
    await scope(conn, tenant)
    rows = [tuple(row) for row in await conn.execute(text(sql))]
    await scope(conn, None)
    return rows


async def add_lesson(api, teacher, room, subject, weekday, start="09:00", end="10:00"):
    made = await api.post("/class-schedules/", json=dict(
        teacher_id=teacher, classroom_id=room, subject=subject, day_of_week=weekday, start_time=start, end_time=end))
    assert made.status_code == 201, made.text
    return made.json()["id"]


async def study(api, teacher, student, day=MONDAY, start="14:00", end="15:00"):
    made = await api.post("/study-sessions/assign", json=dict(
        teacher_id=teacher, student_id=student, subject="Kimya", **interval(day, start, end)))
    assert made.status_code == 201, made.text
    return made.json()["id"]


async def mark(api, lesson, student, status, code=200, day=MONDAY, **more):
    answer = await api.put(LESSONS, json=[dict(lesson_id=lesson, day=day, student_id=student, status=status, **more)])
    assert answer.status_code == code, answer.text
    return answer.json() if code == 200 else answer.json()["detail"]


async def told(api, login, index):
    await login(index)
    return [(row["title"], row["message"]) for row in (await api.get("/notifications/")).json()]


async def test_who_marks_which_lesson(school):
    api, login, ids, conn, tenant, room, lesson = school
    rows = (await api.get(LESSONS, params=dict(day=MONDAY))).json()
    assert [(row["student_id"], row["status"], row["editable"]) for row in rows] == [(ids[2], None, True), (ids[6], None, True)]
    assert {(row["subject"], row["teacher"], row["classroom"]) for row in rows} == {("Fizik", "Account 0 Test", "11-B")}
    assert (await api.get(LESSONS, params=dict(day="2024-06-04"))).json() == []
    good = dict(lesson_id=lesson, day=MONDAY, student_id=ids[2], status="present")
    future = (datetime.now(ISTANBUL).date() + timedelta(days=14))
    future -= timedelta(days=future.weekday())
    for change, code in ((dict(student_id=ids[7]), 404), (dict(day="2024-06-04"), 404), (dict(lesson_id=ids[2]), 404),
                         (dict(day=str(future)), 400), (dict(status="unmarked"), 422), (dict(note="x" * 501), 422),
                         (dict(reason="x" * 301), 422)):
        answer = await api.put(LESSONS, json=[good, {**good, "student_id": ids[6], **change}])
        assert answer.status_code == code, (change, answer.text)
    assert (await api.put(LESSONS, json=[good, good])).status_code == 422
    assert not await read(conn, tenant, "SELECT 1 FROM lesson_marks")  # One bad row saves none of them.

    await login(0)
    assert len((await api.get(LESSONS, params=dict(day=MONDAY))).json()) == 2
    assert (await api.put(LESSONS, json=[good, dict(good, student_id=ids[6], status="late", note=" Servis ")])).status_code == 200
    saved = (await api.get(LESSONS, params=dict(day=MONDAY))).json()
    assert [(row["status"], row["note"]) for row in saved] == [("present", None), ("late", "Servis")]
    await login(4)
    assert (await api.get(LESSONS, params=dict(day=MONDAY))).json() == []
    await mark(api, lesson, ids[2], "absent", 404, reason="Başka öğretmen")
    await login(5)
    assert (await api.get(LESSONS, params=dict(day=MONDAY))).json() == []
    await mark(api, lesson, ids[2], "absent", 404, reason="Başka kurum")
    for index in (2, 3):
        await login(index)
        assert (await api.get(LESSONS, params=dict(day=MONDAY))).status_code == 403
        assert (await api.get(MISSING)).status_code == 403
        await mark(api, lesson, ids[2], "present", 403)
    await login(1)
    await reassign(api, ids[4], "OGRENCI_KOCU")
    await login(4)
    assert (await api.get(LESSONS, params=dict(day=MONDAY))).status_code == 403
    await mark(api, lesson, ids[2], "present", 403)
    assert {row["status"] for row in saved} == {"present", "late"} == {
        status for status, in await read(conn, tenant, "SELECT status FROM lesson_marks")}


async def test_a_closed_day_has_no_lesson(school):
    api, _, ids, _, _, _, lesson = school
    assert (await api.post("/holidays/", json=dict(name="Kar tatili", **interval(MONDAY, "08:00", "18:00")))).status_code == 201
    row = (await api.get(LESSONS, params=dict(day=MONDAY))).json()[0]
    assert not row["editable"] and "Kar tatili" in row["blocked_reason"]
    assert "Kar tatili" in await mark(api, lesson, ids[2], "present", 400)


@pytest.mark.parametrize("kind", ["lesson", "study"])
async def test_a_wrong_absence_is_corrected_for_everyone(school, kind):
    api, login, ids, conn, tenant, _, lesson = school
    event = lesson if kind == "lesson" else await study(api, ids[0], ids[2])
    url, key = (LESSONS, "lesson_id") if kind == "lesson" else (STUDIES, "session_id")
    place = "03.06.2024 09:00 Fizik dersinde" if kind == "lesson" else "03.06.2024 14:00 Kimya etüdünde"
    title = "Ders yoklaması" if kind == "lesson" else "Etüt yoklaması"
    await login(0)
    await api.get("/notifications/")

    async def put(status, code=200, **more):
        item = {key: event, "student_id": ids[2], "status": status, **more, **(dict(day=MONDAY) if kind == "lesson" else {})}
        answer = await api.put(url, json=[item])
        assert answer.status_code == code, answer.text
        return answer.json()

    async def report(index):
        await login(index)
        data = (await api.get(REPORT, params=dict(student_id=ids[2]) if index == 3 else {})).json()
        return [row["status"] for row in data["lessons" if kind == "lesson" else "records"]], data

    first, = await put("absent")
    assert first["correction"] is None  # The first mark is not a correction.
    assert await told(api, login, 3) == [(title, f"Account 2, {place} yok olarak işaretlendi.")]
    assert (await report(3))[0] == (await report(2))[0] == ["absent"]

    await login(0)
    for reason in (None, "   "):
        assert "düzeltme nedenini yazın" in (await put("present", 422, reason=reason))["detail"]
    assert (await put("absent", note="Aradım"))[0]["note"] == "Aradım"  # A note alone is not a correction.
    fixed, = await put("present", reason="  Listeye   yanlış bakılmış ")
    told_by = fixed["correction"]
    assert (told_by["old"], told_by["new"], told_by["reason"], told_by["by"]) == (
        "absent", "present", "Listeye yanlış bakılmış", "Account 0 Test")
    marks, data = await report(3)
    assert marks == ["present"]
    if kind == "study":
        assert (data["absent_count"], data["attended_count"], data["attendance_rate_percent"]) == (0, 1, 100)
    assert set(await told(api, login, 3)) == {(title, f"Account 2, {place} yok olarak işaretlendi."), (
        title, f"Account 2 için düzeltme: {place} “Yok” kaydı “Var” olarak değiştirildi.")}

    await login(1)
    again, = await put("late", reason="Kapı kaydına göre geç geldi")
    assert again["correction"]["old"] == "present" and again["correction"]["by"] == "Account 1 Test"
    assert len(await told(api, login, 3)) == 2  # Present to late is no news about an absence.
    assert await read(conn, tenant, "SELECT kind, old_status, new_status FROM attendance_corrections ORDER BY created_at") == [
        (kind, "absent", "present"), (kind, "present", "late")]
    await login(1)
    shown, = [row for row in (await api.get(url, params=dict(day=MONDAY))).json() if row["student_id"] == ids[2]]
    assert shown["correction"]["reason"] == "Kapı kaydına göre geç geldi"
    await login(5)
    assert (await api.get(url, params=dict(day=MONDAY))).json() == []


async def test_a_slip_during_the_lesson_needs_no_reason(school, clock):
    api, login, ids, conn, tenant, _, lesson = school
    clock.moment = datetime(2024, 6, 3, 9, 30, tzinfo=ISTANBUL)
    await login(0)
    await mark(api, lesson, ids[2], "absent")
    await mark(api, lesson, ids[2], "late")
    assert await read(conn, tenant, "SELECT old_status, new_status, reason FROM attendance_corrections") == [("absent", "late", None)]
    assert len(await told(api, login, 3)) == 2
    clock.moment = datetime(2024, 6, 3, 10, tzinfo=ISTANBUL)
    await login(0)
    await mark(api, lesson, ids[2], "present", 422)
    clock.moment = datetime(2024, 6, 3, 8, 59, tzinfo=ISTANBUL)
    assert "Başlamamış" in await mark(api, lesson, ids[6], "present", 400)


async def test_lessons_and_sessions_reach_the_limit_together(school):
    api, login, ids, _, _, _, lesson = school
    assert (await api.patch("/tenants/me/settings", json=dict(rules=dict(absences=2)))).status_code == 200
    session = await study(api, ids[0], ids[2])
    await mark(api, lesson, ids[2], "absent")
    limit = "Devamsızlık sınırına ulaşıldı"
    assert limit not in dict(await told(api, login, 1))
    assert (await api.put(STUDIES, json=[dict(session_id=session, student_id=ids[2], status="absent")])).status_code == 200
    assert dict(await told(api, login, 1))[limit] == "Account 2 için 2 yok kaydı var."
    # A mistake that is taken back and made again reaches the limit again. Nothing is announced on the way down.
    await mark(api, lesson, ids[2], "excused", reason="Raporlu")
    assert [title for title, _ in await told(api, login, 1)].count(limit) == 1
    await mark(api, lesson, ids[2], "absent", reason="Rapor başka güne ait")
    assert [title for title, _ in await told(api, login, 1)].count(limit) == 2


async def test_parents_without_the_right_or_the_setting_hear_nothing(school):
    api, login, ids, conn, tenant, _, lesson = school
    await mark(api, lesson, ids[6], "absent")  # Has no parent here.
    assert await told(api, login, 3) == []
    await login(1)
    assert (await api.patch("/tenants/me/smtp-settings", json=dict(events=dict(absence=False)))).status_code == 200
    await mark(api, lesson, ids[2], "absent")
    await mark(api, lesson, ids[2], "present", reason="Yanlış kişi")
    assert await told(api, login, 3) == []


async def test_what_is_still_unmarked(school, clock):
    api, login, ids, conn, tenant, room, lesson = school
    session = await study(api, ids[0], ids[2])
    other = await add_lesson(api, ids[4], room, "Tarih", 1)
    await add_lesson(api, ids[0], room, "Geometri", 2, "15:00", "16:00")  # Later today.
    await write(conn, tenant, "UPDATE class_schedules SET created_at = '2024-06-01'")

    async def missing(index):
        await login(index)
        return {(row["kind"], row["id"], row["day"]): (row["unmarked"], row["students"]) for row in (await api.get(MISSING)).json()}

    fizik, kimya, tarih = ("lesson", lesson, MONDAY), ("study", session, MONDAY), ("lesson", other, "2024-06-04")
    assert await missing(1) == {fizik: (2, 2), kimya: (1, 1), tarih: (2, 2)}
    assert await missing(0) == {fizik: (2, 2), kimya: (1, 1)}
    assert await missing(4) == {tarih: (2, 2)}
    assert await missing(5) == {}
    await login(1)
    rows = (await api.get(MISSING)).json()
    assert [row["start_datetime"] for row in rows] == sorted((row["start_datetime"] for row in rows), reverse=True)
    await mark(api, lesson, ids[2], "absent")
    assert (await missing(1))[fizik] == (1, 2)
    await login(1)
    await mark(api, lesson, ids[6], "excused")
    assert (await api.put(STUDIES, json=[dict(session_id=session, student_id=ids[2], status="present")])).status_code == 200
    assert await missing(1) == {tarih: (2, 2)}
    # Someone who registered after the hour did not miss it. Nobody is expected on a closed day.
    await write(conn, tenant, "UPDATE users SET created_at = '2024-06-05' WHERE id = :u", u=ids[6])
    assert await missing(1) == {tarih: (1, 1)}
    await login(1)
    assert (await api.post("/holidays/", json=dict(name="Kapalı", **interval("2024-06-04", "08:00", "18:00")))).status_code == 201
    assert await missing(1) == {}
    clock.moment += timedelta(days=5)  # The same lesson comes back every week, not before it was added.
    assert set(await missing(0)) == {fizik[:2] + (LATER,), ("lesson", *[key[1] for key in await missing(0) if key[2] == "2024-06-05"], "2024-06-05")}


async def test_new_free_hours_do_not_hide_a_past_session(school, clock):
    api, login, ids, *_ = school
    session = await study(api, ids[0], ids[2])
    window = dict(teacher_id=ids[0], day_of_week=3, start_time="09:00", end_time="10:00")
    assert (await api.post("/availability/", json=window)).status_code == 201
    await login(0)
    assert session in {row["id"] for row in (await api.get(MISSING)).json()}
    item = dict(session_id=session, student_id=ids[2], status="present")
    assert (await api.put(STUDIES, json=[item])).status_code == 200
    # Planning still keeps to the free hours.
    refused = await api.post("/study-sessions/assign", json=dict(
        teacher_id=ids[0], student_id=ids[2], subject="Kimya", **interval(MONDAY, "16:00", "17:00")))
    assert refused.status_code == 400 and "müsait" in refused.json()["detail"]


async def test_the_coach_sees_only_unmarked_meetings(school):
    api, login, ids, conn, tenant, _, _ = school
    await write(conn, tenant, "UPDATE class_schedules SET created_at = now() - interval '20 days'")
    await reassign(api, ids[4], "OGRENCI_KOCU")
    await login(4)
    yesterday = datetime.now(ISTANBUL).date() - timedelta(days=1)
    meeting = await api.post("/study-sessions/assign", json=dict(
        teacher_id=ids[4], student_id=ids[2], subject="Koçluk", **interval(yesterday, "10:00", "10:30")))
    if meeting.status_code == 400:  # Yesterday was a public holiday.
        assert (await api.get(MISSING)).json() == []
        return
    assert [(row["kind"], row["id"]) for row in (await api.get(MISSING)).json()] == [("study", meeting.json()["id"])]


async def test_daily_figures_of_the_lessons(school, clock):
    api, login, ids, conn, tenant, room, lesson = school
    wednesday = await add_lesson(api, ids[4], room, "Tarih", 2)
    await add_lesson(api, ids[4], room, "Tarih", 2, "15:00", "16:00")  # Has not started at noon.
    await write(conn, tenant, "UPDATE class_schedules SET created_at = '2024-06-01'")
    await mark(api, lesson, ids[2], "absent")
    await mark(api, lesson, ids[6], "late")
    await mark(api, wednesday, ids[2], "present", day="2024-06-05")

    async def figures(day):
        async with database.AsyncSessionLocal() as db:
            await database.bind_tenant(db, UUID(tenant))
            rows = await lesson_attendance.trend(db, await db.get(User, UUID(ids[1])), clock.moment.date())
            await db.rollback()
        row, = [row for row in rows if str(row["day"]) == day]
        return tuple(row[key] for key in ("attended", "absent", "unmarked", "total", "students_attended", "rate"))

    assert await figures(MONDAY) == (1, 1, 0, 2, 1, 50)
    assert await figures("2024-06-05") == (1, 0, 1, 2, 1, 100)
    await mark(api, lesson, ids[2], "present", reason="Yanlış işaretlenmiş")
    assert await figures(MONDAY) == (2, 0, 0, 2, 2, 100)
    data = (await api.get("/dashboard/")).json()
    assert len(data["lessons"]) == 7 and data["lessons"][-1]["day"] == data["day"]


async def test_a_mark_outlives_the_timetable_and_the_class(school):
    api, login, ids, conn, tenant, room, lesson = school
    await mark(api, lesson, ids[2], "absent")
    await write(conn, tenant, "UPDATE student_profiles SET classroom_id = NULL WHERE user_id = :u", u=ids[2])
    assert {row["student_id"] for row in (await api.get(LESSONS, params=dict(day=MONDAY))).json()} == {ids[2], ids[6]}
    assert (await api.delete("/class-schedules/" + lesson)).status_code == 204
    rows = {row["student_id"]: row for row in (await api.get(LESSONS, params=dict(day=MONDAY))).json()}
    assert rows.keys() == {ids[2], ids[6]}  # The lesson was held that day, so the roll is still complete.
    row = rows[ids[2]]
    assert (row["subject"], row["status"], row["classroom"]) == ("Fizik", "absent", "11-B")
    await mark(api, lesson, ids[2], "excused", reason="Rapor getirdi")
    # Without the lesson the mark still tells what it was about.
    await write(conn, tenant, "DELETE FROM class_schedules WHERE id = :l", l=lesson)
    row, = (await api.get(LESSONS, params=dict(day=MONDAY))).json()
    assert (row["student_id"], row["subject"], row["status"], row["classroom"]) == (ids[2], "Fizik", "excused", "11-B")
    await mark(api, lesson, ids[6], "present", 404)
    await mark(api, lesson, ids[2], "excused", reason="Rapor getirdi, kontrol edildi")
    await login(2)
    assert [(item["subject"], item["status"]) for item in (await api.get(REPORT)).json()["lessons"]] == [("Fizik", "excused")]


async def test_a_teacher_reads_only_own_lessons_in_the_report(school):
    api, login, ids, conn, tenant, room, lesson = school
    other = await add_lesson(api, ids[4], room, "Tarih", 1)
    await mark(api, lesson, ids[2], "absent")
    await mark(api, other, ids[2], "late", day="2024-06-04")

    async def subjects(index):
        await login(index)
        return [row["subject"] for row in (await api.get(REPORT, params=dict(student_id=ids[2]))).json()["lessons"]]

    assert await subjects(1) == ["Tarih", "Fizik"] and await subjects(0) == ["Fizik"] and await subjects(4) == ["Tarih"]
    await login(1)
    await reassign(api, ids[4], "OGRENCI_KOCU")
    assert await subjects(4) == []
    await login(5)
    foreign = (await api.get(REPORT, params=dict(student_id=ids[2]))).json()
    assert foreign["lessons"] == foreign["records"] == []


async def test_the_reason_rule_is_shared():
    """Both kinds of attendance go through the same function, so neither can forget the reason."""
    assert attendance.correct is attendance_changes.correct is lesson_attendance.correct
    assert attendance.announce is attendance_changes.announce is lesson_attendance.announce


async def test_blank_lists_are_ready_for_an_outage(school):
    """Every class and day that has lessons, with the students of today. Closed hours and the lessons of others are left out."""
    api, enter, ids, conn, tenant, room, _ = school
    await add_lesson(api, ids[4], room, "Kimya", 0, "08:00", "08:40")
    await add_lesson(api, ids[4], room, "Kimya", 2, "08:00", "08:40")
    await write(conn, tenant, "UPDATE users SET last_name = 'Çelik' WHERE id = :u", u=ids[2])
    assert (await api.put(f"/users/{ids[6]}/student-number", json=dict(number="42"))).status_code == 204
    found = (await api.get(SHEETS, params=dict(day=MONDAY))).json()
    assert [(sheet["day"], sheet["classroom"], [hour["subject"] for hour in sheet["hours"]]) for sheet in found] == [
        (MONDAY, "11-B", ["Kimya", "Fizik"]), ("2024-06-05", "11-B", ["Kimya"])]
    assert sorted((student["name"], student["number"]) for student in found[0]["students"]) == [("Account 2 Çelik", None), ("Account 6 Test", "42")]
    assert ids[2] not in str(found)
    assert [sheet["day"] for sheet in (await api.get(SHEETS, params=dict(day=MONDAY, days=1))).json()] == [MONDAY]
    assert (await api.get(SHEETS, params=dict(day=MONDAY, days=31))).status_code == 422

    assert (await api.post("/holidays/teacher-leaves", json=dict(teacher_id=ids[4], **interval(MONDAY, "08:00", "09:00")))).status_code == 201
    await enter(1)
    assert [hour["subject"] for hour in (await api.get(SHEETS, params=dict(day=MONDAY))).json()[0]["hours"]] == ["Fizik"]
    await enter(0)
    own = (await api.get(SHEETS, params=dict(day=MONDAY))).json()
    assert [(sheet["day"], [hour["subject"] for hour in sheet["hours"]]) for sheet in own] == [(MONDAY, ["Fizik"])]
    await enter(5)
    assert (await api.get(SHEETS, params=dict(day=MONDAY))).json() == []
    for index in (2, 3):
        await enter(index)
        assert (await api.get(SHEETS, params=dict(day=MONDAY))).status_code == 403


async def test_staff_know_whom_to_call(portal):
    api, login, ids, _ = portal
    identity = dict(name="Kurum", search_visible=True)
    alone = await api.patch("/tenants/me/settings", json=dict(identity=dict(identity, support="Ayşe Demir")))
    assert alone.status_code == 422 and "birlikte" in str(alone.json())
    saved = await api.patch("/tenants/me/settings", json=dict(identity=dict(identity, support="Ayşe Demir", support_phone="0555 000 00 00")))
    assert saved.status_code == 200, saved.text
    for index, shown in ((0, "Ayşe Demir"), (1, "Ayşe Demir"), (2, ""), (3, "")):
        app.state.limiter.reset()
        await login(index)
        me = (await api.get("/users/me")).json()
        assert (me["support"], bool(me["support_phone"])) == (shown, bool(shown)), index
