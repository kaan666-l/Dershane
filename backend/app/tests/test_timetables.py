"""The next weekly timetable: prepared out of sight, looked at first, and in force from its day on. What was held before stays."""
import pytest

from backend.app.services import lesson_changes, staff_scope, timetables
from backend.app.tests.test_calendar_portal import portal
from backend.app.tests.test_lesson_attendance import LATER, LESSONS, MISSING, MONDAY, add_lesson, clock, mark, read, school, study, told, write
from backend.app.tests.test_lesson_changes import change, teacher, week

pytestmark = pytest.mark.asyncio
DRAFT, PLAN = "/class-schedules/draft", "/class-schedules/"
NEXT = "2024-06-24"  # A Monday after the holiday in between. Today is Wednesday the 5th.
NEWS = "Yeni ders programı"


@pytest.fixture
def now(clock, monkeypatch):
    for module in (lesson_changes, staff_scope, timetables):
        monkeypatch.setattr(module, "datetime", clock)
    return clock


def entry(teacher_id, room, subject, weekday, start="09:00", end="10:00", lesson=None):
    return dict(lesson_id=lesson, teacher_id=teacher_id, classroom_id=room, subject=subject, day_of_week=weekday, start_time=start, end_time=end)


async def begin(api, day=LATER, code=201):
    answer = await api.post(DRAFT, json=dict(copy_of=day))
    assert answer.status_code == code, answer.text
    return answer.json()["draft"] if code == 201 else answer.json()["detail"]


async def put(api, lessons, version=1, code=200):
    answer = await api.put(DRAFT, json=dict(version=version, lessons=lessons))
    assert answer.status_code == code, answer.text
    return answer.json()["draft"] if code == 200 else answer.json()["detail"]


async def look(api, day=NEXT, code=200):
    answer = await api.get(DRAFT + "/preview", params=dict(starts_on=day))
    assert answer.status_code == code, answer.text
    return answer.json() if code == 200 else answer.json()["detail"]


async def publish(api, version=2, day=NEXT, code=200):
    answer = await api.post(DRAFT + "/publish", json=dict(version=version, starts_on=day))
    assert answer.status_code == code, answer.text
    return answer.json() if code == 200 else answer.json()["detail"]


def brief(rows):
    return [(row["classroom"], row["subject"], row["teacher"], row["day_of_week"], row["start_time"][:5]) for row in rows]


async def hours(api, day, **query):
    return [row[:3] for row in await week(api, day, **query)]


async def test_a_draft_is_prepared_out_of_sight(school, now):
    api, login, ids, conn, tenant, room, lesson = school
    before = await week(api), (await api.get(PLAN)).json()
    assert (await api.get(DRAFT)).json() == dict(draft=None)
    draft = await begin(api)
    assert brief(draft["lessons"]) == [("11-B", "Fizik", "Account 0 Test", 0, "09:00")] and draft["lessons"][0]["lesson_id"] == lesson
    assert "Zaten bir taslak var" in await begin(api, code=409)

    mine = entry(ids[0], room, "Gizli Ders", 1, lesson=lesson)
    for wrong, code in (
            (entry(ids[2], room, "Fizik", 0), 404), (entry(ids[5], room, "Fizik", 0), 404), (entry(ids[0], ids[0], "Fizik", 0), 404),
            (dict(mine, lesson_id=ids[0]), 404), (entry(ids[0], room, "Fizik", 0, "10:00", "09:00"), 422), (entry(ids[0], room, " ", 0), 422)):
        await put(api, [wrong], code=code)
    saved = await put(api, [mine])
    assert saved["version"] == 2 and saved["updated_by"] == "Account 1 Test"
    assert "bu arada değişti" in await put(api, [], code=409)

    # Nothing of it reaches the timetable, and nobody but the manager of this institution reaches the draft.
    assert (await week(api), (await api.get(PLAN)).json()) == before
    for index in (0, 2, 3, 4):
        await login(index)
        answers = [await api.get(DRAFT), await api.post(DRAFT, json={}), await api.put(DRAFT, json=dict(version=2, lessons=[])), await api.delete(DRAFT),
                   await api.get(DRAFT + "/preview", params=dict(starts_on=NEXT)), await api.post(DRAFT + "/publish", json=dict(version=2, starts_on=NEXT))]
        assert {answer.status_code for answer in answers} == {403}
        query = dict(student_id=ids[2]) if index == 3 else {}
        seen = (await api.get(PLAN, params=query)).text + (await api.get("/class-schedules/week", params=dict(day=NEXT, **query))).text
        assert "Gizli" not in seen
    await login(5)
    assert (await api.get(DRAFT)).json() == dict(draft=None)
    assert (await api.delete(DRAFT)).status_code == 404
    await put(api, [], 2, 404)
    await publish(api, code=404)
    assert "ders yok" in await begin(api, code=404)

    await login(1)
    assert (await api.get(DRAFT)).json()["draft"]["version"] == 2
    assert (await api.delete(DRAFT)).status_code == 204
    assert await look(api, code=404) == "Taslak bulunamadı. Sayfayı yenileyin."
    assert (await api.post(DRAFT, json={})).json()["draft"]["lessons"] == []
    assert await read(conn, tenant, f"SELECT 1 FROM notifications WHERE title = '{NEWS}'") == []


async def test_a_new_timetable_begins_on_its_day(school, now):
    api, login, ids, conn, tenant, room, lesson = school
    other = (await api.post("/classrooms/", json=dict(name="10-C", capacity=20))).json()["id"]
    await write(conn, tenant, "INSERT INTO student_profiles (user_id, tenant_id, classroom_id) VALUES (:u, :t, :r)", u=ids[7], t=tenant, r=other)
    await add_lesson(api, ids[4], other, "Kimya", 1)
    await add_lesson(api, ids[4], room, "Tarih", 3)
    await write(conn, tenant, "UPDATE class_schedules SET created_at = '2024-06-01'")
    zeki = await teacher(api, "Zeki", "Biyoloji")
    await mark(api, lesson, ids[2], "absent")
    missing = (await api.get(MISSING)).json()
    assert missing

    physics, chemistry, history = (await begin(api))["lessons"]
    assert [row["subject"] for row in (physics, chemistry, history)] == ["Fizik", "Kimya", "Tarih"]
    moved = entry(ids[0], room, "Fizik", 0, "11:00", "12:00", lesson)
    saved = await put(api, [moved, entry(zeki, room, "Biyoloji", 4), {key: chemistry[key] for key in moved}])
    assert [row["subject"] for row in saved["lessons"]] == ["Fizik", "Kimya", "Biyoloji"]
    plan = await look(api)
    assert (plan["same"], plan["dropped"], plan["problems"], plan["students"], plan["teachers"]) == (1, 0, [], 2, 3)
    assert brief(plan["added"]) == [("11-B", "Biyoloji", "Zeki Hoca", 4, "09:00")]
    assert brief(plan["removed"]) == [("11-B", "Tarih", "Account 4 Test", 3, "09:00")]
    change_, = plan["changed"]
    assert brief([change_["before"], change_["after"]]) == [("11-B", "Fizik", "Account 0 Test", 0, hour) for hour in ("09:00", "11:00")]
    for day in ("2024-06-05", "2024-06-04", "2025-06-06"):
        assert "en erken yarın" in await look(api, day, 400) and "en erken yarın" in await publish(api, day=day, code=400)
    assert await publish(api, 1, code=409) and await publish(api) == dict(starts_on=NEXT, students=2, teachers=3)
    assert (await api.get(DRAFT)).json() == dict(draft=None)

    # The weeks before it stay, the weeks after it are new, for everyone who opens them.
    old = [("2024-06-10T09:00", "Fizik", "Account 0 Test"), ("2024-06-13T09:00", "Tarih", "Account 4 Test")]
    new = [("2024-06-24T11:00", "Fizik", "Account 0 Test"), ("2024-06-28T09:00", "Biyoloji", "Zeki Hoca")]
    assert sorted(await hours(api, LATER)) == sorted([*old, ("2024-06-11T09:00", "Kimya", "Account 4 Test")])
    assert sorted(await hours(api, NEXT)) == sorted([*new, ("2024-06-25T09:00", "Kimya", "Account 4 Test")])
    listed = {(row["subject"], row["start_time"][:5]): (row["starts_on"], row["ends_on"]) for row in (await api.get(PLAN)).json()}
    assert listed == {("Fizik", "09:00"): (None, NEXT), ("Tarih", "09:00"): (None, NEXT), ("Kimya", "09:00"): (None, None),
                      ("Fizik", "11:00"): (NEXT, None), ("Biyoloji", "09:00"): (NEXT, None)}
    assert (await api.get(MISSING)).json() == missing
    for index, query in ((2, {}), (3, dict(student_id=ids[2]))):
        await login(index)
        assert await hours(api, LATER, **query) == old and await hours(api, NEXT, **query) == new
        assert {(row["subject"], row["start_time"][:5]) for row in (await api.get(PLAN, params=query)).json()} == {("Fizik", "09:00"), ("Tarih", "09:00")}
    text_, = [body for title, body in await told(api, login, 3) if title == NEWS]
    assert text_.startswith("Yeni ders programı 24.06.2024 tarihinde başlıyor.")
    people = {str(row[0]) for row in await read(conn, tenant, f"SELECT user_id FROM notifications WHERE title = '{NEWS}'")}
    assert people == {*(ids[index] for index in (0, 2, 3, 4, 6)), zeki}  # Nobody in the class whose lessons stay.

    # A new teacher has the class from the first day on, not before. The roll of a past day is still complete.
    await login(1)
    assert (await api.get(f"/users/{zeki}/scope")).json()["lessons"] == []
    now.moment = now.moment.replace(day=24)
    assert (await api.get(f"/users/{zeki}/scope")).json()["lessons"] == ["11-B"]
    assert [(row["student_id"], row["status"]) for row in (await api.get(LESSONS, params=dict(day=MONDAY))).json()] == [(ids[2], "absent"), (ids[6], None)]
    await mark(api, lesson, ids[6], "present")
    await login(2)
    assert {row["subject"] for row in (await api.get(PLAN)).json()} == {"Fizik", "Biyoloji"}


async def test_what_is_already_planned_is_not_run_over(school, now):
    api, login, ids, conn, tenant, room, lesson = school
    other = (await api.post("/classrooms/", json=dict(name="10-C", capacity=20))).json()["id"]
    chemistry = await add_lesson(api, ids[4], other, "Kimya", 1)
    await write(conn, tenant, "UPDATE class_schedules SET created_at = '2024-06-01'")
    await study(api, ids[4], ids[2], NEXT, "11:00", "12:00")
    await change(api, chemistry, "2024-06-25", teacher_id=ids[0])
    await change(api, lesson, NEXT, action="cancel")
    await change(api, lesson, LATER, start_datetime="2024-06-27T15:00:00+03:00")
    before = (await api.get(PLAN)).json()
    await begin(api)
    assert await publish(api, 1, code=409) == "Taslak şimdiki programla aynı. Yayınlanacak bir değişiklik yok."

    stays = entry(ids[4], other, "Kimya", 1, lesson=chemistry)
    cases = (
        ([stays, entry(ids[0], room, "Fizik", 0, "11:00", "12:00", lesson)],
         "24.06.2024 11:00 Kimya etüdü veya görüşmesi, 11-B sınıfının Fizik dersiyle çakışıyor."),
        ([stays, entry(ids[0], room, "Fizik", 1, "09:30", "10:30")], "25.06.2024 09:30 11-B Fizik: o gün için değiştirilen 10-C Kimya dersiyle çakışıyor."),
        ([stays, entry(ids[0], room, "Fizik", 3, "14:30", "15:30")], "27.06.2024 14:30 11-B Fizik: o gün için değiştirilen 11-B Fizik dersiyle çakışıyor."),
        ([stays, entry(ids[4], room, "Tarih", 1, "09:30", "10:30")], "Salı 09:30 Account 4 Test aynı saatte iki sınıfta: 10-C ve 11-B."),
        ([stays, entry(ids[0], other, "Tarih", 1, "09:30", "10:30")], "Salı 09:30 10-C sınıfının aynı saatte iki dersi var: Kimya ve Tarih."))
    for version, (lessons, problem) in enumerate(cases, 1):
        await put(api, lessons, version)
        assert problem in (await look(api))["problems"]
        assert (await publish(api, version + 1, code=409)).startswith(problem[:10])
    assert (await api.get(PLAN)).json() == before and (await api.get(DRAFT)).json()["draft"]["version"] == 6
    assert len(await read(conn, tenant, "SELECT id FROM lesson_changes")) == 3

    # Without the lesson its cancelled hour means nothing. The hour that is made up for an earlier week is still given.
    await put(api, [stays], 6)
    plan = await look(api)
    assert (plan["same"], plan["dropped"], plan["problems"], brief(plan["removed"])) == (1, 1, [], [("11-B", "Fizik", "Account 0 Test", 0, "09:00")])
    await publish(api, 7)
    assert sorted(await hours(api, NEXT)) == [("2024-06-25T09:00", "Kimya", "Account 0 Test"), ("2024-06-27T15:00", "Fizik", "Account 0 Test")]
    assert len(await read(conn, tenant, "SELECT id FROM lesson_changes")) == 2


async def test_a_teacher_who_left_is_found_before_the_first_day(school, now):
    api, login, ids, conn, tenant, room, lesson = school
    zeki = await teacher(api, "Zeki", "Fizik")
    await begin(api)
    lessons = [entry(ids[0], room, "Fizik", 0, lesson=lesson), entry(zeki, room, "Biyoloji", 4)]
    await put(api, lessons)
    await write(conn, tenant, "UPDATE users SET is_active = false WHERE id = :u", u=zeki)
    assert (await look(api))["problems"] == ["Cuma 09:00 11-B Biyoloji: dersin öğretmeni artık görevde değil."]
    await publish(api, code=409)
    await put(api, [lessons[0], dict(lessons[1], teacher_id=ids[4])], 2)
    assert (await look(api))["problems"] == []
    await publish(api, 3)


async def test_an_announced_timetable_is_replaced(school, now):
    """Until its day it can be taken back or changed. Nothing of the first announcement is left over."""
    api, login, ids, conn, tenant, room, lesson = school
    rows = "SELECT subject, starts_on::text, ends_on::text FROM class_schedules ORDER BY subject"
    await begin(api)
    await put(api, [entry(ids[4], room, "Tarih", 3)])
    await publish(api)
    assert await read(conn, tenant, rows) == [("Fizik", None, NEXT), ("Tarih", NEXT, None)]
    assert await hours(api, NEXT) == [("2024-06-27T09:00", "Tarih", "Account 4 Test")]

    # Copied from a week before it, for the same day: everything stays as it was.
    assert [row["subject"] for row in (await begin(api))["lessons"]] == ["Fizik"]
    plan = await look(api)
    assert (plan["same"], brief(plan["added"])[0][1], brief(plan["removed"])[0][1]) == (0, "Fizik", "Tarih")
    assert plan["problems"] == []
    await publish(api, 1)
    assert await read(conn, tenant, rows) == [("Fizik", None, None)]
    assert await hours(api, NEXT) == [("2024-06-24T09:00", "Fizik", "Account 0 Test")]

    # The lesson would come back to an hour that was given away meanwhile.
    await begin(api)
    await put(api, [entry(ids[4], room, "Tarih", 3)])
    await publish(api)
    await study(api, ids[0], ids[7], NEXT, "09:00", "10:00")
    await begin(api)
    assert (await look(api))["problems"] == ["24.06.2024 09:00 Kimya etüdü veya görüşmesi, 11-B sınıfının Fizik dersiyle çakışıyor."]
    await publish(api, 1, code=409)


async def test_a_removed_lesson_keeps_its_past(school, now):
    api, login, ids, conn, tenant, room, lesson = school
    mistake = await add_lesson(api, ids[4], room, "Yanlış", 3)
    tuesday = await add_lesson(api, ids[4], room, "Tarih", 1)
    await write(conn, tenant, "UPDATE class_schedules SET created_at = '2024-06-01' WHERE id <> :l", l=mistake)
    missing, past = (await api.get(MISSING)).json(), await hours(api, MONDAY)
    await change(api, lesson, LATER, action="cancel")
    await login(0)
    assert (await api.post("/data-requests/mine", json=dict(person_id=ids[0], kind="erase"))).status_code == 201
    await login(1)
    plan = f"/data-requests/{(await api.get('/data-requests/')).json()[0]['id']}/plan"
    assert any("ders programında" in reason for reason in (await api.get(plan)).json()["obstacles"])
    for key in (lesson, mistake):
        assert (await api.delete(PLAN + key)).status_code == 204
        assert (await api.delete(PLAN + key)).status_code == 404
    # What was held stays with its roll. A lesson that was added by mistake was never held and leaves nothing.
    assert [row["subject"] for row in (await api.get(PLAN)).json()] == ["Tarih"]
    assert await hours(api, MONDAY) == [row for row in past if row[1] != "Yanlış"]
    assert await hours(api, LATER) == [("2024-06-11T09:00", "Tarih", "Account 4 Test")]
    assert (await api.get(MISSING)).json() == missing and len((await api.get(LESSONS, params=dict(day=MONDAY))).json()) == 2
    assert await read(conn, tenant, "SELECT subject, ends_on::text FROM class_schedules ORDER BY subject") == [("Fizik", "2024-06-05"), ("Tarih", None)]
    assert await read(conn, tenant, "SELECT id FROM lesson_changes") == []
    await change(api, lesson, LATER, 404, action="cancel")
    assert not any("ders programında" in reason for reason in (await api.get(plan)).json()["obstacles"])
    await add_lesson(api, ids[0], room, "Yeni Fizik", 0)  # The hour is free again.

    # The hour of today has begun, so it is the last one.
    now.moment = now.moment.replace(day=11)
    assert (await api.delete(PLAN + tuesday)).status_code == 204
    assert ("2024-06-11T09:00", "Tarih", "Account 4 Test") in await hours(api, LATER)
    assert await read(conn, tenant, "SELECT ends_on::text FROM class_schedules WHERE subject = 'Tarih'") == [("2024-06-12",)]
