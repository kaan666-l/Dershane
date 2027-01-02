"""A new term changes the class. Last year's marks, exams and debts stay as they were."""
from datetime import datetime, timedelta

import pytest

from backend.app.services import terms
from backend.app.services.study_calendar import ISTANBUL
from backend.app.tests.test_attendance_accounts import scope
from backend.app.tests.test_calendar_portal import interval, portal
from backend.app.tests.test_lesson_attendance import LATER, LESSONS, MISSING, MONDAY, REPORT, add_lesson, clock, mark, read, school, write

pytestmark = pytest.mark.asyncio
TERM = "/users/students/term"
CONTRACTS = "/api/v1/finance/contracts"
EXAMS = "/api/v1/guidance/exams"


def change(ids, action="continue", room=None):
    return dict(student_ids=ids, action=action, classroom_id=room)


async def directory(api):
    answer = await api.get("/users/", params=dict(role="OGRENCI"))
    assert answer.status_code == 200
    return {row["id"]: row for row in answer.json()}


async def test_last_year_stays_as_it_was(school, clock, monkeypatch):
    api, login, ids, conn, tenant, room, lesson = school
    monkeypatch.setattr(terms, "datetime", clock)
    new = (await api.post("/classrooms/", json=dict(name="12-B", capacity=20))).json()["id"]
    later = await add_lesson(api, ids[4], new, "Kimya", 0)
    await write(conn, tenant, "UPDATE class_schedules SET created_at = '2024-06-01'")
    await mark(api, lesson, ids[2], "absent")
    topic = dict(topic="Fizik", correct=5, wrong=1, blank=0)
    assert (await api.post(EXAMS, json=dict(student_id=ids[2], title="Deneme", exam_date="2024-05-01", topics=[topic]))).status_code == 201
    assert (await api.post(CONTRACTS, json=dict(student_id=ids[2], total_amount=900, installment_count=3, first_due_date="2024-07-01"))).status_code == 201

    async def year():
        answers = [await api.get(url, params=params) for url, params in (
            (LESSONS, dict(day=MONDAY)), (MISSING, {}), (REPORT, dict(student_id=ids[2])), (CONTRACTS, {}), (f"{EXAMS}/{ids[2]}", {}))]
        assert [answer.status_code for answer in answers] == [200] * 5, [answer.text for answer in answers]
        return [answer.json() for answer in answers]

    before = await year()
    assert [(row["student_id"], row["status"], row["class_branch"]) for row in before[0]] == [(ids[2], "absent", None), (ids[6], None, "11-B")]
    assert [(row["subject"], row["students"], row["unmarked"]) for row in before[1]] == [("Fizik", 2, 1)]
    assert (await api.post(TERM, json=change([ids[2], ids[6]], room=new))).json() == dict(changed=2)
    people = await directory(api)
    assert {people[ids[index]]["class_branch"] for index in (2, 6)} == {"12-B"} and people[ids[2]]["classroom_id"] == new
    after = await year()
    assert after[1:] == before[1:]
    assert [(row["student_id"], row["status"], row["classroom"]) for row in after[0]] == [(ids[2], "absent", "11-B"), (ids[6], None, "11-B")]

    # The old hour can still be completed for those who were there. The new class did not have them on that day.
    await mark(api, lesson, ids[6], "present")
    await mark(api, later, ids[6], "present", 404)
    assert (await api.get(MISSING)).json() == []

    clock.moment = datetime(2024, 6, 11, 12, tzinfo=ISTANBUL)
    assert [(row["subject"], row["students"], row["unmarked"]) for row in (await api.get(MISSING)).json()] == [("Kimya", 2, 2)]
    assert {row["subject"] for row in (await api.get(LESSONS, params=dict(day=LATER))).json()} == {"Kimya"}
    now, past = (await api.get(f"/users/{ids[2]}/classes")).json()
    assert (now["class_name"], now["ended_at"], past["class_name"], past["outcome"]) == ("12-B", None, "11-B", "moved")
    assert now["started_at"] == past["ended_at"]


async def test_debts_and_plans_are_shown_first(school):
    api, _, ids, conn, tenant, room, _ = school
    small = (await api.post("/classrooms/", json=dict(name="Hafta sonu hızlandırma 12-A", capacity=1))).json()["id"]
    day = datetime.now(ISTANBUL).date() + timedelta(days=7)
    day += timedelta(days=(2 - day.weekday()) % 7)  # A Wednesday.
    while (planned := await api.post("/study-sessions/assign", json=dict(
            teacher_id=ids[0], student_id=ids[2], subject="Kimya", **interval(str(day), "14:00", "15:00")))).status_code != 201:
        assert "tatil" in planned.text.lower(), planned.text
        day += timedelta(days=7)
    assert (await api.post(CONTRACTS, json=dict(student_id=ids[2], total_amount=900, installment_count=3, first_due_date="2030-07-01"))).status_code == 201
    seen = (await api.post(TERM + "/preview", json=change([ids[2], ids[6]], room=small))).json()
    assert (seen["capacity"], seen["members"]) == (1, 2)
    assert [(row["student_id"], row["remaining"], row["planned"], row["problem"]) for row in seen["rows"]] == [
        (ids[2], "900.00", 1, None), (ids[6], "0", 0, None)]
    await add_lesson(api, ids[4], small, "Kimya", 2, "14:30", "15:30")
    seen = (await api.post(TERM + "/preview", json=change([ids[2], ids[6]], room=small))).json()
    assert "çakışıyor" in seen["rows"][0]["problem"] and seen["members"] == 1
    refused = await api.post(TERM, json=change([ids[2], ids[6]], room=small))
    assert refused.status_code == 409 and refused.json()["detail"].startswith("Account 2 Test: ")
    assert not await read(conn, tenant, "SELECT 1 FROM class_stays")  # Nobody was moved.
    assert (await api.post(TERM, json=change([ids[6]], room=small))).status_code == 200
    assert (await directory(api))[ids[6]]["class_branch"] == "Hafta sonu hızlandır"
    for body, status in ((change([ids[6]], room=small), 409), (change([ids[6]]), 422), (change([ids[6]], "left", small), 422), (change([], room=small), 422),
                         (change([ids[6]], room=ids[0]), 404), (change([ids[0]], "left"), 404), (change([ids[7], ids[0]], "left"), 404)):
        assert (await api.post(TERM, json=body)).status_code == status, body


async def test_who_graduates_leaves_or_pauses(school):
    api, login, ids, conn, tenant, room, _ = school
    assert (await api.patch("/tenants/me/settings", json=dict(
        enrolment=dict(leave=[dict(title="Ayrılış işlendi")]), data=dict(rules=dict(identity=dict(basis="contract", years=1)))))).status_code == 200
    await login(2)
    assert (await api.get("/users/me")).status_code == 200
    student = dict(api.headers)
    await login(1)
    for index, action in ((2, "graduated"), (6, "paused"), (7, "left")):
        assert (await api.post(TERM, json=change([ids[index]], action))).status_code == 200
        assert (await api.post(TERM, json=change([ids[index]], action))).status_code == 409
    assert (await api.get("/users/me", headers=student)).status_code == 401
    people = await directory(api)
    assert [(people[ids[index]]["standing"], people[ids[index]]["is_active"]) for index in (2, 6, 7)] == [
        ("graduated", False), ("paused", False), ("left", False)]
    # Only who left gets the list of a departure, and a pause does not start the period after which data is erased.
    assert [row["student_id"] for row in (await api.get("/enrolments/waiting")).json()] == [ids[7]]
    assert {str(row[0]) for row in await read(conn, tenant, "SELECT id FROM users WHERE left_at IS NOT NULL")} == {ids[2], ids[7]}

    assert (await api.post(TERM, json=change([ids[6]], room=room))).status_code == 200  # Comes back after the pause.
    back = (await directory(api))[ids[6]]
    assert (back["is_active"], back["standing"], back["class_branch"]) == (True, None, "11-B")
    assert [row["outcome"] for row in (await api.get(f"/users/{ids[6]}/classes")).json()] == [None, "paused"]
    # The button for one student does the same.
    assert (await api.patch(f"/users/{ids[7]}/reactivate")).status_code == 204
    assert (await directory(api))[ids[7]]["standing"] is None and (await api.get("/enrolments/waiting")).json() == []
    assert (await api.delete(f"/users/{ids[6]}")).status_code == 204
    assert (await directory(api))[ids[6]]["standing"] == "left"


async def test_only_the_manager_of_the_institution(school):
    api, login, ids, _, _, room, _ = school
    for index, status in ((0, 403), (2, 403), (3, 403), (4, 403), (5, 404)):
        await login(index)
        for call in (api.post(TERM, json=change([ids[2]], "left")), api.post(TERM + "/preview", json=change([ids[2]], "left")),
                     api.get(f"/users/{ids[2]}/classes")):
            assert (await call).status_code == status, index
    await login(1)
    assert (await directory(api))[ids[2]]["is_active"]
