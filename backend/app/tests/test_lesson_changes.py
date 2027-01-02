"""One hour given by somebody else, at another time or not at all. The other weeks stay, and everyone sees the last version."""
from datetime import datetime

import pytest
from sqlalchemy import text

from backend.app.services import lesson_changes
from backend.app.services.study_calendar import ISTANBUL
from backend.app.tests.test_calendar_portal import interval, portal
from backend.app.tests.test_lesson_attendance import LATER, LESSONS, MISSING, MONDAY, add_lesson, clock, mark, read, school, study, told, write

pytestmark = pytest.mark.asyncio
WEEK, AFFECTED = "/class-schedules/week", "/class-schedules/affected"
TUESDAY, THURSDAY, AFTER = "2024-06-11", "2024-06-13", "2024-06-24"
CHANGED = "Ders programı değişti"


@pytest.fixture
def now(clock, monkeypatch):
    monkeypatch.setattr(lesson_changes, "datetime", clock)
    return clock


def at(day, hour):
    return f"{day}T{hour}:00+03:00"


async def change(api, lesson, day=LATER, code=204, **data):
    answer = await api.put(f"/class-schedules/{lesson}/days/{day}", json=dict(dict(action="change"), **data))
    assert answer.status_code == code, answer.text
    return answer.json()["detail"] if code >= 400 else None


async def restore(api, lesson, day=LATER, code=204):
    answer = await api.delete(f"/class-schedules/{lesson}/days/{day}")
    assert answer.status_code == code, answer.text
    return answer.json()["detail"] if code >= 400 else None


async def week(api, day=LATER, **query):
    rows = (await api.get(WEEK, params=dict(day=day, **query))).json()["hours"]
    return [(row["start_datetime"][:16], row["subject"], row["teacher"], row["state"], row["blocked"]) for row in rows]


async def teacher(api, name, branch):
    made = await api.post("/users/", json=dict(
        email=f"{name.lower()}@example.com", password="Uzun-Bir-Parola-41", first_name=name, last_name="Hoca", role="OGRETMEN", branch=branch))
    assert made.status_code == 201, made.text
    return made.json()["id"]


async def test_somebody_else_takes_the_lesson_of_an_absent_teacher(school, now):
    api, login, ids, conn, tenant, room, lesson = school
    lab = (await api.post("/classrooms/", json=dict(name="10-C", capacity=20))).json()["id"]
    await add_lesson(api, ids[4], lab, "Kimya", 0, "09:30", "10:30")
    zeki, asli, ali = [await teacher(api, *who) for who in (("Zeki", "Fizik"), ("Asli", "Tarih"), ("Ali", "Tarih"))]
    await add_lesson(api, asli, room, "Tarih", 4)
    meeting = await study(api, ids[0], ids[7], LATER)
    told_manager = await api.post("/holidays/teacher-leaves", json=dict(teacher_id=ids[0], **interval(LATER, "08:00", "18:00")))
    assert "karar bekleyen 1 dersi var" in told_manager.json()["message"]
    waiting = (await api.get(AFFECTED)).json()
    assert [(row["lesson_id"], row["origin"], row["blocked"]) for row in waiting["lessons"]] == [(lesson, LATER, "Öğretmen izinli.")]
    assert [row["id"] for row in waiting["studies"]] == [meeting]

    # The same subject first, then who knows the class. Nobody who is away or has a lesson at that time.
    offered = (await api.get(f"/class-schedules/{lesson}/days/{LATER}/options")).json()
    assert [(row["id"], row["same_subject"], row["knows_class"]) for row in offered["teachers"]] == [
        (zeki, True, False), (asli, False, True), (ali, False, False)]
    assert await change(api, lesson, teacher_id=ids[4], code=409) == "Account 4 Test bu saatte 10-C sınıfında Kimya dersinde."
    assert await change(api, lesson, teacher_id=ids[0], code=409) == "Öğretmen izinli."
    for wrong, code in ((dict(teacher_id=ids[2]), 404), (dict(teacher_id=ids[5]), 404), (dict(), 422), (dict(action="cancel", teacher_id=zeki), 422)):
        await change(api, lesson, code=code, **wrong)
    await change(api, lesson, TUESDAY, 404, teacher_id=zeki)
    await change(api, lesson, "2025-06-09", 400, teacher_id=zeki)
    for index in (0, 2, 3, 4):
        await login(index)
        await change(api, lesson, code=403, teacher_id=zeki)
        await restore(api, lesson, code=403)
        assert (await api.get(AFFECTED)).status_code == (await api.get(f"/class-schedules/{lesson}/days/{LATER}/options")).status_code == 403
    await login(5)
    await change(api, lesson, code=404, teacher_id=ids[5])
    await restore(api, lesson, code=404)
    assert (await api.get(AFFECTED)).json() == dict(lessons=[], studies=[]) and await week(api) == []
    assert not await read(conn, tenant, "SELECT 1 FROM lesson_changes")

    await login(1)
    await change(api, lesson, teacher_id=zeki)
    assert await change(api, lesson, teacher_id=zeki, code=409) == "Ders zaten bu durumda."
    assert (await api.get(AFFECTED)).json()["lessons"] == []
    last = [("2024-06-10T09:00", "Fizik", "Zeki Hoca", "teacher", None), ("2024-06-14T09:00", "Tarih", "Asli Hoca", "usual", None)]
    assert await week(api) == sorted([*last, ("2024-06-10T09:30", "Kimya", "Account 4 Test", "usual", None)])
    await login(2)
    assert await week(api) == last
    assert (await week(api, AFTER))[0] == ("2024-06-24T09:00", "Fizik", "Account 0 Test", "usual", None)  # Only this one hour changed.
    assert all(row["usual_teacher"] is None for row in (await api.get(WEEK, params=dict(day=LATER))).json()["hours"])
    await login(3)
    assert await week(api, student_id=ids[2]) == last
    assert (await api.get(WEEK, params=dict(day=LATER, student_id=ids[6]))).status_code == 403
    assert (await api.get(WEEK, params=dict(day=LATER))).status_code == 422
    await login(0)
    assert await week(api) == [] and len(await week(api, AFTER)) == 1
    expected = (CHANGED, "11-B sınıfının 10.06.2024 09:00 Fizik dersi yapılacak. Öğretmen: Zeki Hoca.")
    for index, count in ((0, 1), (2, 1), (3, 1), (6, 1), (4, 0), (7, 0)):
        assert (await told(api, login, index)).count(expected) == count, index

    # The roll is taken by who was there, and then the hour is history.
    now.moment = datetime(2024, 6, 10, 12, tzinfo=ISTANBUL)
    await login(1)
    gone = [row for row in (await api.get(MISSING)).json() if row["day"] == LATER]
    assert ("Fizik", "Zeki Hoca") in {(row["subject"], row["teacher"]) for row in gone}
    await login(0)
    assert (await api.get(LESSONS, params=dict(day=LATER))).json() == []
    await mark(api, lesson, ids[2], "present", 404, LATER)
    await login(1)
    assert (await mark(api, lesson, ids[2], "present", day=LATER))[0]["teacher"] == "Zeki Hoca"
    assert await read(conn, tenant, "SELECT teacher_id::text FROM lesson_marks") == [(zeki,)]
    assert "yoklaması alınmış" in await change(api, lesson, teacher_id=ali, code=409)
    assert "yoklaması alınmış" in await restore(api, lesson, code=409)


async def test_an_hour_moves_only_where_everybody_is_free(school, now):
    api, login, ids, conn, tenant, room, lesson = school
    lab = (await api.post("/classrooms/", json=dict(name="10-C", capacity=20))).json()["id"]
    await add_lesson(api, ids[0], lab, "Fizik", 1, "09:00", "10:00")
    await add_lesson(api, ids[4], room, "Kimya", 1, "10:00", "11:00")
    await study(api, ids[4], ids[2], TUESDAY, "11:00", "12:00")
    await study(api, ids[0], ids[7], TUESDAY, "12:00", "13:00")
    made = await api.post("/study-sessions/assign", json=dict(
        teacher_id=ids[4], student_id=ids[7], classroom_id=room, subject="Kimya", **interval(TUESDAY, "13:00", "14:00")))
    assert made.status_code == 201
    for start, reason in (("09:30", "Account 0 Test bu saatte 10-C sınıfında Fizik dersinde."), ("10:30", "Sınıfın bu saatte Kimya dersi var."),
                          ("11:00", "Sınıftan 1 öğrencinin bu saatte etüdü veya görüşmesi var."), ("12:30", "Öğretmenin bu saatte etüdü veya görüşmesi var."),
                          ("13:30", "Derslikte bu saatte etüt var."), ("23:30", "Ders aynı gün içinde başlayıp bitmeli.")):
        assert await change(api, lesson, start_datetime=at(TUESDAY, start), code=409) == reason
    settings = await api.patch("/tenants/me/settings", json=dict(hours=dict(days=[0, 1, 2, 3, 4], start="08:00", end="17:00")))
    assert settings.status_code == 200
    for day, start in ((TUESDAY, "17:00"), ("2024-06-15", "10:00")):
        assert await change(api, lesson, start_datetime=at(day, start), code=409) == "Kurumun açık olduğu gün ve saatleri seçin."
    await change(api, lesson, start_datetime=at("2025-02-03", "10:00"), code=400)

    slots = (await api.get(f"/class-schedules/{lesson}/days/{LATER}/options")).json()["slots"]
    assert [(slot["start_datetime"][:16], slot["with_class"]) for slot in slots[:4]] == [
        ("2024-06-10T08:00", False), ("2024-06-10T09:00", False), ("2024-06-11T08:00", True), ("2024-06-11T14:00", True)]
    await change(api, lesson, start_datetime=slots[3]["start_datetime"])
    moved = ("2024-06-11T14:00", "Fizik", "Account 0 Test", "moved", None)
    assert ("2024-06-10T09:00", "Fizik", "Account 0 Test", "left", None) in await week(api)  # The manager still finds where it was.
    await login(2)
    assert [row for row in await week(api) if row[1] == "Fizik"] == [moved]
    await login(0)
    assert moved in await week(api) and "2024-06-10T09:00" not in {row[0] for row in await week(api)}

    # Every other screen follows: the calendar, the free hours, new studies, new weekly lessons and the move of a student.
    await login(1)
    items = (await api.get("/study-sessions/calendar", params=dict(start=LATER, days=2))).json()["items"]
    assert [(row["day"], row["start"]) for row in items if row["subject"] == "Fizik"] == [(TUESDAY, "09:00"), (TUESDAY, "14:00")]
    free = (await api.get("/availability/openings", params=dict(teacher_id=ids[0], day=LATER, days=2))).json()
    assert [(row["day"], row["start"], row["end"]) for row in free] == [
        (LATER, "08:00", "17:00"), (TUESDAY, "08:00", "09:00"), (TUESDAY, "10:00", "12:00"), (TUESDAY, "13:00", "14:00"), (TUESDAY, "15:00", "17:00")]
    refused = await api.post("/study-sessions/assign", json=dict(teacher_id=ids[4], student_id=ids[2], subject="Kimya", **interval(TUESDAY, "14:00", "15:00")))
    assert refused.status_code == 400 and refused.json()["detail"] == "Ders programıyla çakışıyor."
    await study(api, ids[4], ids[2], LATER, "09:00", "10:00")  # The old hour is free again,
    assert "Sınıftan 1 öğrencinin" in await restore(api, lesson, code=409)  # so the lesson cannot simply come back.
    await write(conn, tenant, "UPDATE study_sessions SET is_deleted = true WHERE start_datetime < '2024-06-11'")

    # On its new day the hour has its own roll. The same weekday of another week is not touched.
    now.moment = datetime(2024, 6, 11, 16, tzinfo=ISTANBUL)
    rows = [row for row in (await api.get(LESSONS, params=dict(day=TUESDAY))).json() if row["start_datetime"].startswith("2024-06-11T14")]
    assert {row["student_id"] for row in rows} == {ids[2], ids[6]} and rows[0]["lesson_id"] != lesson
    assert (await api.get(LESSONS, params=dict(day=LATER))).json() == []
    missing = {(row["day"], row["subject"]) for row in (await api.get(MISSING)).json()}
    assert (TUESDAY, "Fizik") in missing and (LATER, "Fizik") not in missing
    await restore(api, lesson)
    assert [row["status"] for row in (await api.get(LESSONS, params=dict(day=LATER))).json()] == [None, None]
    await change(api, lesson, start_datetime=at(TUESDAY, "14:00"))
    rows = [row for row in (await api.get(LESSONS, params=dict(day=TUESDAY))).json() if row["start_datetime"].startswith("2024-06-11T14")]
    await mark(api, rows[0]["lesson_id"], ids[2], "absent", day=TUESDAY)
    assert "yoklaması alınmış" in await restore(api, lesson, code=409)
    assert (await api.delete(f"/class-schedules/{lesson}")).status_code == 204  # The timetable changes, the roll stays.
    kept = [row for row in (await api.get(LESSONS, params=dict(day=TUESDAY))).json() if row["status"]]
    assert [(row["subject"], row["status"]) for row in kept] == [("Fizik", "absent")]
    assert moved in await week(api)  # It was held on that day, so the calendar still tells it.


async def test_a_cancelled_hour_is_gone_for_one_week(school, now):
    api, login, ids, conn, tenant, room, lesson = school
    await change(api, lesson, action="cancel")
    assert await change(api, lesson, action="cancel", code=409) == "Ders zaten bu durumda."
    now.moment = datetime(2024, 6, 10, 12, tzinfo=ISTANBUL)
    assert (await api.get(LESSONS, params=dict(day=LATER))).json() == []
    assert {row["day"] for row in (await api.get(MISSING)).json()} == {MONDAY}  # Nobody is asked for a roll that cannot exist.
    items = (await api.get("/study-sessions/calendar", params=dict(start=LATER, days=1))).json()["items"]
    assert items == []
    now.moment = datetime(2024, 6, 5, 12, tzinfo=ISTANBUL)
    await login(2)
    assert await week(api) == [("2024-06-10T09:00", "Fizik", "Account 0 Test", "cancelled", None)]
    assert (await week(api, AFTER))[0][3] == "usual"
    assert (CHANGED, "11-B sınıfının 10.06.2024 09:00 Fizik dersi yapılmayacak.") in await told(api, login, 3)
    await login(1)
    await restore(api, lesson)
    assert await restore(api, lesson, code=409) == "Bu ders zaten programdaki gibi."
    assert (await week(api))[0][3] == "usual"
    assert (CHANGED, "11-B sınıfının 10.06.2024 09:00 Fizik dersi yapılacak. Öğretmen: Account 0 Test.") in await told(api, login, 3)

    # An hour of last week is written down without a word to anybody, and a switched off message is not sent.
    await login(1)
    before = await read(conn, tenant, "SELECT count(*) FROM notifications")
    await change(api, lesson, MONDAY, action="cancel")
    assert (await api.patch("/tenants/me/smtp-settings", json=dict(events=dict(schedule=False)))).status_code == 200
    await change(api, lesson, action="cancel")
    assert await read(conn, tenant, "SELECT count(*) FROM notifications") == before

    # A weekly lesson may not be added over an hour that moved there for one day.
    other = (await api.post("/classrooms/", json=dict(name="10-C", capacity=20))).json()["id"]
    await write(conn, tenant, """INSERT INTO lesson_changes (id, tenant_id, lesson_id, day, teacher_id, start_datetime, end_datetime, actor_id, changed_at)
        VALUES (gen_random_uuid(), :t, :l, '2031-03-03', :u, '2031-03-06 09:00+03', '2031-03-06 10:00+03', :u, now())""", t=tenant, l=lesson, u=ids[0])
    refused = await api.post("/class-schedules/", json=dict(
        teacher_id=ids[0], classroom_id=other, subject="Fizik", day_of_week=3, start_time="09:30", end_time="10:30"))
    assert refused.status_code == 409 and refused.json()["detail"] == "Tek günlük bir ders değişikliğiyle çakışıyor."


async def test_the_database_refuses_half_a_change(school):
    _, _, ids, conn, tenant, _, lesson = school
    for teacher_id, start, end in ((ids[0], None, None), (None, at(LATER, "09:00"), at(LATER, "10:00")), (ids[0], at(LATER, "10:00"), at(LATER, "09:00"))):
        with pytest.raises(Exception, match="ck_lesson_changes_hour"):
            async with conn.begin_nested():
                await write(conn, tenant, """INSERT INTO lesson_changes (id, tenant_id, lesson_id, day, teacher_id, start_datetime, end_datetime, actor_id, changed_at)
                    VALUES (gen_random_uuid(), :t, :l, '2024-06-10', :p, CAST(CAST(:s AS text) AS timestamptz), CAST(CAST(:e AS text) AS timestamptz), :u, now())""",
                            t=tenant, l=lesson, p=teacher_id, s=start, e=end, u=ids[1])
    assert (await conn.execute(text("SELECT 1"))).scalar() == 1
