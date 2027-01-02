"""Repeated gaps become suggestions, approved ones become work, and the next exams show the change without guessing."""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from backend.app.main import app
from backend.app.services.study_plans import FINISHED, answers, repeated, sat
from backend.app.tests.test_attendance_accounts import scope
from backend.app.tests.test_calendar_portal import portal, reassign
from backend.app.tests.test_exam_files import EXAMS

OPTIK, KUVVET, ATOM, WHOLE = "Fizik · Optik", "Fizik · Kuvvet", "Kimya · Atom", "Türkçe · Dersin tamamı"
LAST = date(2024, 5, 1)


def topic(name, correct, wrong=0, blank=0):
    return dict(topic=name, correct=correct, wrong=wrong, blank=blank)


def history(*exams):
    """Newest first, one day apart."""
    return [sat(LAST - timedelta(days=index), rows) for index, rows in enumerate(exams)]


def test_only_repeated_gaps_that_are_still_open_are_suggested():
    exams = history(
        [topic(OPTIK, 1, 3), topic(ATOM, 4), topic(WHOLE, 10, 20, 10), topic("Fizik · Enerji", 1, 0, 3)],
        [topic("FİZİK · OPTİK", 2, 2), topic(ATOM, 0, 4), topic(KUVVET, 1, 3), topic(WHOLE, 10, 20, 10)],
        [topic(ATOM, 0, 4), topic(KUVVET, 4), topic("Fizik · Enerji", 0, 1, 3)])
    found = repeated(exams)
    # Kuvvet bir kez yanlış, Atom son denemede düzelmiş. Dersin tamamı konu göstermez.
    assert [row["topic"] for row in found.values()] == ["Fizik · Enerji", OPTIK]
    enerji, optik = found.values()
    assert (optik["missed"], optik["exams"], optik["questions"], optik["wrong"], optik["kind"]) == (2, 2, 8, 5, "homework")
    assert enerji["kind"] == "study"  # Mostly blank.
    assert repeated([]) == repeated(exams[:1]) == {} and answers(exams, "yok") is None


def test_one_exam_counts_once_and_old_exams_do_not_count():
    twice = [topic(OPTIK, 0, 2), topic("FİZİK · OPTİK", 1, 1)]
    assert repeated(history(twice)) == {}
    found, = repeated(history(twice, [topic(OPTIK, 1, 1)])).values()
    assert (found["exams"], found["missed"], found["questions"], found["wrong"]) == (2, 2, 6, 4)
    missed = [topic(KUVVET, 1, 1)]
    assert repeated(history(missed, *[[topic(OPTIK, 1)]] * 4, missed)) == {}  # The sixth exam is not looked at.
    assert repeated([sat(LAST, missed), sat(LAST - timedelta(days=366), missed)]) == {}
    assert repeated([sat(LAST, missed), sat(LAST - timedelta(days=365), missed)])


@pytest.fixture
def desk(portal):
    api, login, ids, conn = portal
    address = f"{EXAMS}/{ids[2]}/plan"

    async def switch(index):
        app.state.limiter.reset()
        await login(index)

    async def sit(day, *topics):
        saved = await api.post(EXAMS, json=dict(student_id=ids[2], title=f"Deneme {day}", exam_date=f"2024-02-{day:02}", topics=list(topics)))
        assert saved.status_code == 201, saved.text

    async def view():
        found = await api.get(address)
        assert found.status_code == 200, found.text
        return found.json()

    async def began(key, moment):
        """Exams cannot lie in the future, so the approval is moved into the past."""
        await scope(conn, (await api.get("/users/me")).json()["tenant_id"])
        moved = await conn.execute(text("UPDATE study_plans SET created_at = :m WHERE id = :k"), dict(m=moment, k=key))
        assert moved.rowcount == 1
        await scope(conn, None)

    return api, switch, ids, address, sit, view, began


@pytest.mark.asyncio
async def test_an_approved_suggestion_shows_what_changed_later(desk):
    api, switch, ids, address, sit, view, began = desk
    await switch(0)
    await sit(1, topic(OPTIK, 1, 3, 1), topic(KUVVET, 1, 1, 3))
    seen = await view()
    assert (seen["suggestions"], seen["compared"]) == ([], 1)
    await sit(2, topic(OPTIK, 1, 3, 1), topic(KUVVET, 1, 1, 3))
    seen = await view()
    assert {row["topic"]: row["kind"] for row in seen["suggestions"]} == {OPTIK: "homework", KUVVET: "study"}
    assert (seen["plans"], seen["compared"], seen["manage"]) == ([], 2, True)
    for index in (2, 3):  # Onaydan önce öğrenci ve veli öneriyi görmez, kendileri de onaylayamaz.
        await switch(index)
        assert await view() == dict(suggestions=[], plans=[], compared=2, manage=False)
        assert (await api.post(address, json=dict(topic=KUVVET, kind="study"))).status_code == 403
    await switch(0)
    for body, code in ((dict(topic=ATOM, kind="study"), 409), (dict(topic=OPTIK, kind="homework", due_on="2999-01-01"), 422),
                       (dict(topic=OPTIK, kind="homework", note="20 soru", due_on="2024-01-01"), 422), (dict(topic=OPTIK, kind="study", due_on="2999-01-01"), 422)):
        assert (await api.post(address, json=body)).status_code == code, body
    made = await api.post(address, json=dict(topic=KUVVET, kind="study", note="Önce konu anlatımı"))
    assert made.status_code == 201, made.text
    plan = made.json()
    assert (plan["before"]["questions"], plan["before"]["correct"], plan["later"], plan["after"], plan["homework"]) == (10, 2, 0, None, None)
    assert (await api.post(address, json=dict(topic=KUVVET.upper(), kind="study"))).status_code == 409
    assert [row["topic"] for row in (await view())["suggestions"]] == [OPTIK]
    for index in (3, 2):
        await switch(index)
        seen = await view()
        assert [row["note"] for row in seen["plans"]] == ["Önce konu anlatımı"] and seen["suggestions"] == []
    assert "Yeni çalışma önerisi" in {row["title"] for row in (await api.get("/notifications/")).json()}

    async def change():
        row, = (await view())["plans"]
        return row["later"], row["after"] and row["after"]["correct"], row["before"]["questions"]

    await switch(0)
    await sit(3, topic(OPTIK, 5))
    assert await change() == (0, None, 10)  # Held before the approval and entered after it.
    await began(plan["id"], datetime(2024, 2, 2, 22, 30, tzinfo=timezone.utc))
    assert await change() == (0, None, 10)  # Already the third of February in Türkiye.
    await sit(4, topic(OPTIK, 5))
    assert await change() == (1, None, 10)  # Sorulmayan konu ilerleme sayılmaz.
    await sit(5, topic(KUVVET, 4, 1))
    assert await change() == (2, 4, 10)
    # A result that is taken back takes its change along, the corrected one brings its own.
    newest = (await api.get(EXAMS + "/uploads")).json()[0]
    assert (await api.post(f"{EXAMS}/uploads/{newest['id']}/take-back", json=dict(reason="Yanlış sonuç"))).status_code == 200
    assert await change() == (1, None, 10)
    await sit(5, topic(KUVVET, 1, 4))
    assert await change() == (2, 1, 10)
    end = f"{EXAMS}/plans/{plan['id']}/close"
    assert (await api.post(end, json=dict(outcome="won"))).status_code == 422
    closed = await api.post(end, json=dict(outcome="done"))
    assert closed.status_code == 200 and closed.json()["outcome"] == "done" and closed.json()["after"]["correct"] == 1
    assert (await api.post(end, json=dict(outcome="done"))).status_code == 409
    assert [row["topic"] for row in (await view())["suggestions"]] == [KUVVET]  # Still wrong in a new exam.


@pytest.mark.asyncio
async def test_finished_work_waits_for_a_new_exam(desk):
    api, switch, ids, address, sit, view, began = desk
    await switch(0)
    for day in (1, 2):
        await sit(day, topic(OPTIK, 1, 4))
    body = dict(topic=OPTIK, kind="study")
    first = (await api.post(address, json=body)).json()["id"]
    assert (await api.post(f"{EXAMS}/plans/{first}/close", json=dict(outcome="done"))).status_code == 200
    assert (await view())["suggestions"] == [] and (await api.post(address, json=body)).status_code == 409
    await began(first, datetime(2024, 2, 2, 9, tzinfo=timezone.utc))
    await sit(3, topic(OPTIK, 2, 3))
    second = await api.post(address, json=body)
    assert second.status_code == 201, second.text
    await began(second.json()["id"], datetime(2024, 2, 3, 9, tzinfo=timezone.utc))
    await sit(4, topic(OPTIK, 5))
    # Each plan is judged by the exams until the next plan for the same topic.
    newer, older = (await view())["plans"]
    assert (newer["id"], newer["later"], newer["after"]["correct"]) == (second.json()["id"], 1, 5)
    assert (older["id"], older["later"], older["after"]["correct"]) == (first, 1, 2)


@pytest.mark.asyncio
async def test_finished_work_is_not_suggested_again_by_an_unrelated_exam(desk):
    api, switch, ids, address, sit, view, began = desk
    await switch(0)
    for day in (1, 2):
        await sit(day, topic(OPTIK, 1, 4))
    body = dict(topic=OPTIK, kind="study")
    first = (await api.post(address, json=body)).json()["id"]
    assert (await api.post(f"{EXAMS}/plans/{first}/close", json=dict(outcome="done"))).status_code == 200
    await began(first, datetime(2024, 2, 2, 9, tzinfo=timezone.utc))
    await sit(3, topic(ATOM, 1, 4))  # Later, but it did not ask the topic.
    seen = await view()
    assert seen["suggestions"] == [] and (seen["plans"][0]["later"], seen["plans"][0]["after"]) == (1, None)
    again = await api.post(address, json=body)
    assert again.status_code == 409 and FINISHED in again.text
    await sit(4, topic(OPTIK, 2, 3))
    assert [row["topic"] for row in (await view())["suggestions"]] == [OPTIK]
    again = await api.post(address, json=body)
    assert again.status_code == 201, again.text


@pytest.mark.asyncio
async def test_approved_homework_is_real_homework(desk):
    api, switch, ids, address, sit, view, _ = desk
    await reassign(api, ids[4], "REHBERLIKCI")
    await switch(0)
    for day in (1, 2):
        await sit(day, topic(OPTIK, 1, 4))
    body = dict(topic=OPTIK, kind="homework", note="Sayfa 20, ilk 10 soru", due_on="2999-01-01")
    await switch(4)  # A counsellor sees the suggestions. A coach or teacher approves them.
    seen = await view()
    assert [row["topic"] for row in seen["suggestions"]] == [OPTIK] and not seen["manage"]
    assert (await api.post(address, json=body)).status_code == 403
    await switch(0)
    made = await api.post(address, json=body)
    assert made.status_code == 201 and made.json()["homework"] == "PENDING"
    assert (await api.post(address, json=body)).status_code == 409
    await switch(2)
    given, = (await api.get(f"/homeworks/student/{ids[2]}")).json()
    assert (given["homework_title"], given["homework_description"]) == (OPTIK, "Sayfa 20, ilk 10 soru") and given["due_date"].startswith("2999-01-01")
    assert [row["title"] for row in (await api.get("/notifications/")).json()] == ["Yeni ödev"]
    await switch(0)
    assert (await api.patch(f"/homeworks/submissions/{given['submission_id']}", json=dict(status="MISSING"))).status_code == 200
    assert (await view())["plans"][0]["homework"] == "MISSING"


@pytest.mark.asyncio
async def test_plans_stay_with_the_people_of_the_student(desk):
    api, switch, ids, address, sit, view, _ = desk
    await reassign(api, ids[4], "OGRENCI_KOCU", student_ids=[ids[6]])
    await switch(0)
    for day in (1, 2):
        await sit(day, topic(OPTIK, 1, 4))
    body = dict(topic=OPTIK, kind="study")
    key = (await api.post(address, json=body)).json()["id"]
    end = f"{EXAMS}/plans/{key}/close"
    for index in (4, 5):  # A coach of other students and another institution.
        await switch(index)
        assert (await api.post(end, json=dict(outcome="dropped"))).status_code == 404
        assert (await api.post(address, json=body)).status_code == 404
    assert await view() == dict(suggestions=[], plans=[], compared=0, manage=True)
    await switch(4)
    assert (await api.get(address)).status_code == 404
    for index in (6, 3):
        await switch(index)
        assert (await api.get(address if index == 6 else f"{EXAMS}/{ids[6]}/plan")).status_code == 403
        assert (await api.post(end, json=dict(outcome="dropped"))).status_code == 403
    await switch(1)
    assert (await api.put(f"/users/{ids[4]}/scope", json=dict(student_ids=[ids[2]]))).status_code == 200
    await switch(4)  # The coach of this student now.
    assert (await api.post(end, json=dict(outcome="dropped"))).status_code == 200
    assert [row["topic"] for row in (await view())["suggestions"]] == [OPTIK]
    assert (await api.post(address, json=body)).status_code == 201
