"""The steps of a registration and a departure: which are asked, who did them, and what still waits for the official system."""
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from backend.app.core.config import APP_TZ
from backend.app.tests.test_attendance_accounts import scope
from backend.app.tests.test_calendar_portal import portal
from backend.app.tests.test_guardians import bearer
from backend.app.tests.test_student_import import look, send, sheet

pytestmark = pytest.mark.asyncio
SETTINGS, FILES = "/tenants/me/settings", "/enrolments/"
TODAY = datetime.now(APP_TZ).date()
JOIN = [dict(title="Sözleşme imzalandı", source="Yönetmelik 53/1", official=False), dict(title="Sisteme kaydedildi", source="", official=True)]
LEAVE = [dict(title="Ayrılış sisteme işlendi", source="", official=True), dict(title="İade ödendi", source="Yönetmelik 56/4", official=False)]


async def write_lists(api, status=200, **more):
    answer = await api.patch(SETTINGS, json=dict(enrolment=dict(kind="course", join=JOIN, leave=LEAVE) | more))
    assert answer.status_code == status, answer.text
    return answer.json().get("enrolment", answer.json())


async def files_of(api, student):
    answer = await api.get(f"{FILES}students/{student}")
    assert answer.status_code == 200, answer.text
    return answer.json()


async def mark(api, file, number, state="done", status=200):
    answer = await api.put(f"{FILES}{file}/steps/{number}", json=dict(state=state))
    assert answer.status_code == status, answer.text
    return answer.json()


async def new_student(api, email="yeni@example.com"):
    made = await api.post("/users/", json=dict(email=email, password="Uzun-Parola-1", first_name="Yeni", last_name="Kişi", role="OGRENCI"))
    assert made.status_code == 201, made.text
    return made.json()["id"]


async def waiting(api):
    return [(row["student_id"], row["kind"], row["title"], row["official"]) for row in (await api.get(FILES + "waiting")).json()]


async def test_registration_and_departure_open_their_files(portal):
    api, _, ids, _ = portal
    early = await new_student(api, "erken@example.com")
    assert await files_of(api, early) == [] and await waiting(api) == []  # No list yet, so nothing is asked.
    await write_lists(api)

    student = await new_student(api)
    teacher = await api.post("/users/", json=dict(email="ogretmen@example.com", password="Uzun-Parola-1", first_name="Yeni", last_name="Öğretmen",
                                                  role="OGRETMEN", branch="Fizik"))
    assert teacher.status_code == 201 and (await api.get(f"{FILES}students/{teacher.json()['id']}")).status_code == 404
    joined, = await files_of(api, student)
    assert (joined["kind"], joined["on_date"], joined["finished_at"]) == ("join", TODAY.isoformat(), None)
    assert joined["steps"] == [dict(step, state="waiting", at=None, by=None) for step in JOIN]
    assert await waiting(api) == [(student, "join", "Sözleşme imzalandı", False), (student, "join", "Sisteme kaydedildi", True)]

    done, = await mark(api, joined["id"], 1)
    assert done["steps"][1]["state"] == "done" and done["steps"][1]["by"] == "Account 1 Test" and done["steps"][1]["at"]
    assert done["finished_at"] is None and len(await waiting(api)) == 1
    done, = await mark(api, joined["id"], 0, "skipped")
    assert done["finished_at"] and await waiting(api) == []
    back, = await mark(api, joined["id"], 1, "waiting")
    assert back["finished_at"] is None and back["steps"][1] == joined["steps"][1]
    await mark(api, joined["id"], 1)

    # Closing the account opens the departure once, even when it is asked twice.
    for _ in range(2):
        assert (await api.delete(f"/users/{student}")).status_code == 204
    left, same = await files_of(api, student)
    assert left["kind"] == "leave" and [step["title"] for step in left["steps"]] == [step["title"] for step in LEAVE] and same["id"] == joined["id"]
    # A mistake leaves nothing behind. A departure that was worked on stays, and the student registers again.
    assert (await api.patch(f"/users/{student}/reactivate")).status_code == 204
    assert [file["kind"] for file in await files_of(api, student)] == ["join"]
    assert (await api.delete(f"/users/{student}")).status_code == 204
    await mark(api, (await files_of(api, student))[0]["id"], 0)
    assert (await api.patch(f"/users/{student}/reactivate")).status_code == 204
    assert [file["kind"] for file in await files_of(api, student)] == ["join", "leave", "join"]
    assert "Kayıt ve ayrılma dosyası" in (await api.get("/users/audit")).text


async def test_the_imported_students_have_files_too(portal):
    api, _, _, conn = portal
    await write_lists(api)
    files = sheet("1;Ali;Bir;ali@example.com;12-A;Anne;Bir;anne@example.com;", "2;Ece;İki;ece@example.com;12-A;;;;")
    assert (await send(api, files, await look(api, files), parents=True)).json() == {"created": 2}
    rows = (await conn.execute(text("SELECT u.first_name, f.kind FROM enrolment_files f JOIN users u ON u.id = f.student_id ORDER BY 1"))).all()
    assert [tuple(row) for row in rows] == [("Ali", "join"), ("Ece", "join")]


async def test_an_open_file_keeps_the_list_of_its_day(portal):
    api, _, ids, _ = portal
    nothing = await api.post(f"{FILES}students/{ids[2]}", json=dict(kind="join", on_date=TODAY.isoformat()))
    assert nothing.status_code == 409 and "Kayıt ve ayrılma bölümünde" in nothing.json()["detail"]
    await write_lists(api)
    assert (await api.delete(f"/users/{ids[2]}")).status_code == 204
    left, = await files_of(api, ids[2])
    await write_lists(api, leave=[dict(title="Yeni kural")], kind="school")
    assert (await files_of(api, ids[2]))[0]["steps"] == left["steps"]

    day = (TODAY - timedelta(days=5)).isoformat()
    moved = await api.put(f"{FILES}{left['id']}/date", json=dict(on_date=day))
    assert moved.status_code == 200 and moved.json()[0]["on_date"] == day
    for wrong in ("2020-01-01", "2200-01-01"):
        refused = await api.put(f"{FILES}{left['id']}/date", json=dict(on_date=wrong))
        assert refused.status_code == 422 and "bir yıl" in str(refused.json())

    # By hand: a second unfinished file of the same kind is refused, one with work in it is never deleted.
    twice = await api.post(f"{FILES}students/{ids[2]}", json=dict(kind="leave", on_date=day))
    assert twice.status_code == 409 and "ayrılma dosyası zaten var" in twice.json()["detail"]
    await mark(api, left["id"], 0)
    kept = await api.delete(FILES + left["id"])
    assert kept.status_code == 409 and len(await files_of(api, ids[2])) == 1
    await mark(api, left["id"], 1)
    again = await api.post(f"{FILES}students/{ids[2]}", json=dict(kind="leave", on_date=day))
    assert again.status_code == 201 and [step["title"] for step in again.json()[0]["steps"]] == ["Yeni kural"]
    clash = await mark(api, left["id"], 1, "waiting", 409)
    assert "yeni bir ayrılma dosyası açık" in clash["detail"]
    assert (await api.delete(FILES + again.json()[0]["id"])).status_code == 204
    await mark(api, left["id"], 1, "waiting")
    await mark(api, left["id"], 2, status=404)
    await mark(api, str(uuid4()), 0, status=404)
    await mark(api, left["id"], 0, "maybe", 422)


async def test_a_changed_list_has_to_be_reviewed_again(portal):
    api, _, _, _ = portal
    review = dict(reviewed_by="Ayşe Demir", reviewed_on=TODAY.isoformat())
    await write_lists(api)
    saved = await write_lists(api, **review)
    assert (saved["reviewed_by"], saved["reviewed_on"]) == ("Ayşe Demir", TODAY.isoformat())
    assert (await write_lists(api, **review))["reviewed_by"] == "Ayşe Demir"
    changed = await write_lists(api, **review, join=JOIN[:1])
    assert (changed["reviewed_by"], changed["reviewed_on"], len(changed["join"])) == ("", None, 1)
    # Another section keeps the lists.
    assert (await api.patch(SETTINGS, json=dict(rules={}))).json()["enrolment"] == changed
    for wrong, reason in ((dict(reviewed_by="Ayşe Demir"), "birlikte"), (review | dict(reviewed_on=(TODAY + timedelta(days=1)).isoformat()), "sonra olamaz"),
                          (dict(join=[dict(title=" ")]), "Başlık"), (dict(join=JOIN * 16), ""), (dict(kind="dershane"), "")):
        assert reason in str(await write_lists(api, 422, **wrong))


async def test_only_the_manager_sees_the_files(portal):
    api, login, ids, _ = portal
    await write_lists(api)
    assert (await api.delete(f"/users/{ids[6]}")).status_code == 204
    file, = await files_of(api, ids[6])
    for index in (0, 2, 3, 4):
        who = await bearer(api, login, index)
        for method, path, body in (("GET", "waiting", None), ("GET", f"students/{ids[2]}", None), ("DELETE", file["id"], None),
                                   ("POST", f"students/{ids[2]}", dict(kind="join", on_date=TODAY.isoformat())),
                                   ("PUT", file["id"] + "/date", dict(on_date=TODAY.isoformat())), ("PUT", file["id"] + "/steps/0", dict(state="done"))):
            assert (await api.request(method, FILES + path, headers=who, json=body)).status_code == 403, (index, method, path)
    # The manager of another institution: the same answer as for a file that does not exist.
    other = await bearer(api, login, 5)
    assert (await api.get(FILES + "waiting", headers=other)).json() == []
    assert (await api.get(f"{FILES}students/{ids[6]}", headers=other)).status_code == 404
    assert (await api.put(f"{FILES}{file['id']}/steps/0", headers=other, json=dict(state="done"))).status_code == 404
    assert (await api.delete(FILES + file["id"], headers=other)).status_code == 404


async def test_the_files_go_with_the_contract_records(portal):
    """They are in the copy for the person, and are erased when the period of the contracts is over."""
    api, _, ids, conn = portal
    await write_lists(api)
    assert (await api.delete(f"/users/{ids[2]}")).status_code == 204
    await mark(api, (await files_of(api, ids[2]))[0]["id"], 0)
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    rules = dict(data=dict(rules=dict(money=dict(basis="law", years=1))))
    assert (await api.patch(SETTINGS, json=rules)).status_code == 200
    assert (await api.get("/data-requests/expired")).json() == []
    await scope(conn, tenant)
    await conn.execute(text("UPDATE users SET left_at = now() - interval '3 years' WHERE id = :u"), dict(u=ids[2]))
    await scope(conn, None)
    due, = (await api.get("/data-requests/expired")).json()
    assert [part["part"] for part in due["parts"]] == ["money"]
    assert (await api.delete(f"/data-requests/expired/{ids[2]}")).status_code == 204
    assert await files_of(api, ids[2]) == []
