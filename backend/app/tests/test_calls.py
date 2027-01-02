"""Calls to the parents of students whose absences repeat: one task, its corrections, its results, and who may see it."""
import pytest

from backend.app.services import calls
from backend.app.tests.test_calendar_portal import portal, reassign
from backend.app.tests.test_lesson_attendance import MONDAY, STUDIES, clock, mark, read, school, study, told, write

pytestmark = pytest.mark.asyncio
CALLS, LIMIT = "/calls/", "Devamsızlık sınırına ulaşıldı"


@pytest.fixture
def now(clock, monkeypatch):
    monkeypatch.setattr(calls, "datetime", clock)
    return clock


async def waiting(api, closed=False):
    answer = await api.get(CALLS, params=dict(closed=closed))
    assert answer.status_code == 200, answer.text
    return answer.json()


async def absent(api, ids, *hours, student=2, status="absent", reason=None):
    """Sessions of one Monday, each marked absent. Returns their keys."""
    made = [await study(api, ids[0], ids[student], MONDAY, f"{hour}:00", f"{hour + 1}:00") for hour in hours]
    await change(api, ids[student], made, status, reason)
    return made


async def change(api, student, sessions, status, reason=None):
    answer = await api.put(STUDIES, json=[dict(session_id=key, student_id=student, status=status, reason=reason) for key in sessions])
    assert answer.status_code == 200, answer.text


async def write_result(api, key, code=200, **body):
    answer = await api.post(f"{CALLS}{key}/results", json=body)
    assert answer.status_code == code, answer.text
    return answer.json() if code == 200 else answer.json()["detail"]


async def test_repeated_absence_makes_one_call(school, now):
    api, login, ids, conn, tenant, room, lesson = school
    assert (await api.patch("/tenants/me/settings", json=dict(rules=dict(absences=2, weekly=10)))).status_code == 200
    await write(conn, tenant, "UPDATE users SET phone = NULL WHERE id = :u", u=ids[3])
    await mark(api, lesson, ids[2], "absent")
    assert await waiting(api) == []
    first, = await absent(api, ids, 14)
    task, = await waiting(api)
    assert (task["student"], task["class_branch"], task["state"], task["due_on"], task["assignee"]) == ("Account 2 Test", None, "open", "2024-06-06", None)
    assert [(row["kind"], row["subject"], row["start"]) for row in task["events"]] == [
        ("lesson", "Fizik", "2024-06-03T06:00:00+00:00"), ("study", "Kimya", "2024-06-03T11:00:00+00:00")]
    assert task["contacts"] == [dict(name="Account 3 Test", relation=None, phone=None)] and task["notes"] == []
    assert [title for title, _ in await told(api, login, 1)].count(LIMIT) == 1

    # Another absence joins the same call. So does one that was saved twice.
    second, = await absent(api, ids, 16)
    await change(api, ids[2], [second], "absent")
    again, = await waiting(api)
    assert again["id"] == task["id"] and len(again["events"]) == 3
    assert [title for title, _ in await told(api, login, 1)].count(LIMIT) == 1

    # A corrected mark leaves the list at once, and the call with it when too few are left. Made again, it is the same call.
    await login(1)
    await change(api, ids[2], [second], "excused", "Raporlu")
    assert [len(row["events"]) for row in await waiting(api)] == [2]
    await change(api, ids[2], [first], "present", "Yanlış öğrenci")
    assert await waiting(api) == []
    gone, = await waiting(api, True)
    assert (gone["id"], gone["state"]) == (task["id"], "withdrawn")
    assert "kapanmış" in await write_result(api, task["id"], 409, result="reached", text="Konuşuldu")
    await change(api, ids[2], [first], "absent", "Düzeltme yanlıştı")
    back, = await waiting(api)
    assert (back["id"], back["closed_at"], len(back["events"])) == (task["id"], None, 2) and await waiting(api, True) == []


async def test_a_call_is_followed_until_it_is_done(school, now):
    api, login, ids, conn, tenant, room, lesson = school
    assert (await api.patch("/tenants/me/settings", json=dict(rules=dict(absences=2, weekly=10)))).status_code == 200
    old = await absent(api, ids, 14, 15)
    key = (await waiting(api))[0]["id"]
    for wrong, code in ((dict(result="reached"), 422), (dict(result="missed"), 422), (dict(result="busy", text="Meşgul"), 422),
                        (dict(result="reached", text="  a "), 422), (dict(result="missed", next_on="2024-06-04"), 400),
                        (dict(result="missed", next_on="2025-06-07"), 400), (dict(result="missed", next_on="2024-06-06", done=True), 422)):
        await write_result(api, key, code, **wrong)
    assert await read(conn, tenant, "SELECT 1 FROM call_notes") == []
    later = await write_result(api, key, result="missed", next_on="2024-06-07")
    assert (later["state"], later["due_on"], later["notes"][0]["actor"], later["notes"][0]["text"]) == ("open", "2024-06-07", "Account 1 Test", None)
    done = await write_result(api, key, result="reached", text=" Hastaydı, rapor getirecek ")
    assert (done["state"], [row["result"] for row in done["notes"]], done["notes"][0]["text"]) == ("done", ["reached", "missed"], "Hastaydı, rapor getirecek")
    assert await waiting(api) == [] and [row["id"] for row in await waiting(api, True)] == [key]
    assert "kapanmış" in await write_result(api, key, 409, result="reached", text="İkinci kez")

    # The absences of a finished call never open another one. Two new ones do.
    await change(api, ids[2], old, "late", "Geç geldi")
    await change(api, ids[2], old, "absent", "Gelmemiş")
    await absent(api, ids, 16)
    assert await waiting(api) == []
    await mark(api, lesson, ids[2], "absent")
    new, = await waiting(api)
    assert new["id"] != key and [row["start"][11:13] for row in new["events"]] == ["06", "13"] and len((await waiting(api, True))[0]["events"]) == 2
    assert sorted(message for title, message in await told(api, login, 1) if title == LIMIT) == [f"Account 2 için {count} yok kaydı var." for count in (2, 4)]


async def test_a_raised_limit_keeps_the_open_call(school, now):
    api, login, ids, *_ = school
    settings = "/tenants/me/settings"
    assert (await api.patch(settings, json=dict(rules=dict(absences=2, weekly=10)))).status_code == 200
    made = await absent(api, ids, 14, 15)
    assert (await api.patch(settings, json=dict(rules=dict(absences=5, weekly=10)))).status_code == 200
    made += await absent(api, ids, 16)
    assert [len(row["events"]) for row in await waiting(api)] == [3]
    assert (await api.patch("/tenants/me/smtp-settings", json=dict(events=dict(absence=False)))).status_code == 200
    await change(api, ids[2], made[:1], "present", "Derste varmış")
    assert await waiting(api) == []
    assert (await api.patch(settings, json=dict(rules=dict(absences=2, weekly=10)))).status_code == 200
    await change(api, ids[2], made[:1], "absent", "Yokmuş")
    assert len(await waiting(api)) == 1  # The task does not depend on whether notifications are sent.
    assert [title for title, _ in await told(api, login, 1)].count(LIMIT) == 1


async def test_who_sees_a_call_and_who_makes_it(school, now):
    api, login, ids, conn, tenant, room, lesson = school
    assert (await api.patch("/tenants/me/settings", json=dict(rules=dict(absences=1, weekly=10)))).status_code == 200
    await reassign(api, ids[4], "REHBERLIKCI")
    await reassign(api, ids[7], "OGRENCI_KOCU", everyone=False, student_ids=[])
    assert (await api.put(f"/users/{ids[4]}/scope", json=dict(everyone=False, student_ids=[ids[2]]))).status_code == 200
    await absent(api, ids, 14)
    await absent(api, ids, 15, student=6)
    rows = {row["student_id"]: row for row in await waiting(api)}
    staff = {key: [person["name"] for person in row["staff"]] for key, row in rows.items()}
    assert staff == {ids[2]: ["Account 4 Test", "Account 1 Test"], ids[6]: ["Account 1 Test"]}
    mine, other = rows[ids[2]]["id"], rows[ids[6]]["id"]
    assert rows[ids[6]]["contacts"] == []

    for body, code in ((dict(staff_id=ids[7]), 404), (dict(staff_id=ids[5]), 404), (dict(staff_id=ids[3]), 404), (dict(), 422)):
        assert (await api.put(f"{CALLS}{mine}/assignee", json=body)).status_code == code
    given = await api.put(f"{CALLS}{mine}/assignee", json=dict(staff_id=ids[4]))
    assert given.status_code == 200 and given.json()["assignee"] == dict(id=ids[4], name="Account 4 Test")
    assert dict(await told(api, login, 4))["Size bir veli araması verildi"] == "Account 2 için 1 yok kaydı var. Son gün 06.06.2024."

    await login(4)
    row, = await waiting(api)
    assert row["id"] == mine and row["staff"] == [] and row["contacts"][0]["name"] == "Account 3 Test"
    await write_result(api, other, 404, result="reached", text="Başkasının öğrencisi")
    assert (await api.put(f"{CALLS}{mine}/assignee", json=dict(staff_id=None))).status_code == 403
    assert (await write_result(api, mine, result="reached", text="Konuşuldu"))["state"] == "done"
    await login(7)
    assert await waiting(api) == []
    for index in (0, 2, 3):
        await login(index)
        assert (await api.get(CALLS)).status_code == 403
        await write_result(api, other, 403, result="reached", text="Yetkisiz")
    await login(5)
    assert await waiting(api) == []
    await write_result(api, other, 404, result="reached", text="Başka kurum")
    await login(1)
    assert (await api.put(f"{CALLS}{other}/assignee", json=dict(staff_id=ids[1]))).status_code == 200
    assert (await api.put(f"{CALLS}{other}/assignee", json=dict(staff_id=None))).json()["assignee"] is None

    # A parent without the right to see the attendance is not called about it. A student who left is not waited for.
    await absent(api, ids, 16)
    await write(conn, tenant, "UPDATE student_parents SET guardian = false, payer = true WHERE student_id = :u", u=ids[2])
    assert {row["student_id"]: row["contacts"] for row in await waiting(api)} == {ids[2]: [], ids[6]: []}
    await write(conn, tenant, "UPDATE users SET is_active = false WHERE id = :u", u=ids[6])
    assert [row["student_id"] for row in await waiting(api)] == [ids[2]]
