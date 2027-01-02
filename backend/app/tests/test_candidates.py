"""A candidate is followed until the registration, nothing known is asked twice, and permission to contact stays as it was given."""
import json
from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from backend.app import database
from backend.app.finance.services import month_later
from backend.app.main import app
from backend.app.services import candidates, erasure
from backend.app.tests.test_attendance_accounts import email_for, scope
from backend.app.tests.test_calendar_portal import portal

pytestmark = pytest.mark.asyncio
PATH = "/candidates/"
PERSON = dict(first_name="Ece", last_name="Yıldız", level="8. sınıf", school="Atatürk Ortaokulu", contact_first="Selin",
              contact_last="Yıldız", relation="anne", phone="0555 000 11 22", email="Selin@Example.com", source="advice")


async def students(api):
    answer = await api.get("/users/", params=dict(role="OGRENCI"))
    assert answer.status_code == 200
    return {row["id"]: row for row in answer.json()}


def soon(days=3):
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


@pytest_asyncio.fixture
async def desk(portal):
    api, login, ids, conn = portal

    async def enter(index):
        app.state.limiter.reset()  # These tests change person more often than anyone signs in.
        await login(index)

    async def add(**more):
        made = await api.post(PATH, json=dict(PERSON, **more))
        assert made.status_code == 201, made.text
        return made.json()["id"]

    async def step(key, kind, words="Konuşuldu", **more):
        return await api.post(f"{PATH}{key}/steps", json=dict(kind=kind, text=words, **more))
    return api, enter, ids, conn, add, step


async def test_every_talk_is_kept_and_the_next_one_is_planned(desk):
    api, _, ids, _, add, step = desk
    key = await add()
    when = soon()
    assert (await step(key, "call", "Anne arandı", next_kind="meeting", next_at=when)).json()["state"] == "meeting"
    row, = (await api.get(PATH)).json()
    assert (row["next_kind"], datetime.fromisoformat(row["next_at"])) == ("meeting", datetime.fromisoformat(when))
    assert (await step(key, "meeting", "Kurum gezildi", next_kind="scholarship", next_at=soon(5))).json()["state"] == "scholarship"
    offer = dict(amount="90000.00", count=9, until="2030-01-01")
    offered = (await step(key, "offer", "Yüzde 25 burs", offer=offer)).json()
    assert (offered["state"], offered["offer_amount"], offered["next_kind"]) == ("offer", "90000.00", None)
    again = (await step(key, "call", "Düşünecekler", next_kind="call", next_at=soon(1))).json()
    assert again["state"] == "offer"  # A later call does not hide the offer.
    assert [event["kind"] for event in again["events"]] == ["call", "offer", "meeting", "call"]
    assert "90.000,00 TL, 9 taksit" in again["events"][1]["text"] and again["events"][0]["actor"] == "Account 1 Test"

    for wrong, status in ((dict(next_kind="call"), 422), (dict(next_kind="call", next_at=soon(-1)), 400), (dict(offer=offer), 422)):
        assert (await step(key, "call", **wrong)).status_code == status, wrong
    assert (await step(key, "offer")).status_code == 422
    for missing in (dict(phone=None, email=None), dict(contact_last=None), dict(source="radio"), dict(phone="numara")):
        assert (await api.post(PATH, json=dict(PERSON, **missing))).status_code == 422, missing


async def test_registration_says_what_is_missing(desk):
    api, _, ids, _, add, step = desk
    key = await add()
    before = await students(api)
    form = dict(email="ece@example.com", parent=True, confirmed=True)
    for wrong, status, words in (
            (dict(confirmed=False), 400, "kimliğini"), (dict(first_due_date="2030-01-31"), 400, "teklif"),
            (dict(email="selin@example.com"), 400, "ayrı e-posta"), (dict(email=email_for(ids[2])), 409, "zaten mevcut"),
            (dict(classroom_id=ids[2]), 404, "Derslik"), (dict(student_number="a b"), 422, "")):
        answer = await api.post(f"{PATH}{key}/register", json=form | wrong)
        assert answer.status_code == status and words in answer.text, (wrong, answer.text)
    alone = await add(first_name="Can", contact_first=None, contact_last=None)
    assert (await api.post(f"{PATH}{alone}/register", json=form | dict(email="can@example.com"))).status_code == 400  # Nobody to open it for.
    assert before and await students(api) == before
    # Without a parent the phone is the student's own.
    done = await api.post(f"{PATH}{alone}/register", json=dict(email="can@example.com"))
    assert done.status_code == 201 and done.json()["parent_id"] is None
    student = (await students(api))[done.json()["student_id"]]
    assert (student["phone"], student["class_branch"]) == ("0555 000 11 22", "8. sınıf")


async def test_registration_opens_everything_at_once(desk):
    api, enter, ids, conn, add, step = desk
    key = await add()
    room = (await api.post("/classrooms/", json=dict(name="9-A", capacity=20))).json()["id"]
    assert (await api.patch("/tenants/me/settings", json=dict(enrolment=dict(join=[dict(title="Sözleşme imzalandı")])))).status_code == 200
    await api.put(f"{PATH}{key}/permissions", json=dict(call=True, message=False, email=False, how="verbal"))
    await step(key, "offer", "Liste fiyatı", offer=dict(amount="900.00", count=4))
    form = dict(email="Ece@Example.com", student_number="101", classroom_id=room, parent=True, confirmed=True, first_due_date="2030-01-31")
    done = await api.post(f"{PATH}{key}/register", json=form)
    assert done.status_code == 201, done.text
    student, parent = done.json()["student_id"], done.json()["parent_id"]

    people = await students(api)
    assert (people[student]["first_name"], people[student]["last_name"], people[student]["email"]) == ("Ece", "Yıldız", "ece@example.com")
    assert people[student]["class_branch"] == "9-A"
    known = (await api.get(f"/users/{student}/parents")).json()
    linked, = known["parents"]
    assert (linked["id"], linked["name"], linked["email"], linked["phone"], linked["relation"], linked["payer"]) == (
        parent, "Selin Yıldız", "selin@example.com", "0555 000 11 22", "anne", True)
    assert linked["verified_at"] and known["student_number"] == "101"
    assert {field: known["outreach"][field] for field in ("call", "message", "email", "how")} == dict(
        call=True, message=False, email=False, how="verbal")
    contract, = (await api.get("/api/v1/finance/contracts")).json()
    assert (contract["student_id"], [item["due_date"] for item in contract["installments"]]) == (
        student, ["2030-01-31", "2030-02-28", "2030-03-31", "2030-04-30"])
    assert (await api.get(f"/enrolments/students/{student}")).json()[0]["kind"] == "join"

    closed = (await api.get(PATH + key)).json()
    assert (closed["state"], closed["student_id"], closed["allow_call"], closed["next_kind"]) == ("won", student, True, None)
    assert (await api.post(f"{PATH}{key}/register", json=dict(form, email="b@example.com", student_number="102"))).status_code == 409
    for call in (api.put(PATH + key, json=PERSON), step(key, "call"), api.post(f"{PATH}{key}/lost", json=dict(reason="Vazgeçti")),
                 api.post(f"{PATH}{key}/reopen"), api.delete(PATH + key)):
        assert (await call).status_code == 409
    # Permission can be taken back after the registration.
    await api.put(f"{PATH}{key}/permissions", json=dict(call=False, message=False, email=False, how="verbal"))
    assert (await api.get(f"/users/{student}/parents")).json()["outreach"]["call"] is False


async def test_failed_registration_leaves_nothing(desk):
    api, _, ids, conn, add, step = desk
    key = await add()
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    await scope(conn, tenant)
    await conn.execute(text("UPDATE users SET email = 'selin@example.com' WHERE id = :u"), dict(u=ids[0]))
    await scope(conn, None)
    before = await students(api)
    refused = await api.post(f"{PATH}{key}/register", json=dict(email="ece@example.com", parent=True, confirmed=True))
    assert refused.status_code == 409 and "başka bir hesapta" in refused.json()["detail"]  # It belongs to a teacher.
    assert before and await students(api) == before
    assert (await api.get(PATH + key)).json()["state"] == "new"


async def test_same_name_is_asked_once(desk):
    api, _, ids, _, add, _ = desk
    await add()
    again = await api.post(PATH, json=dict(PERSON, first_name="ECE", phone="0555 999 99 99"))
    assert again.status_code == 409 and "aday" in again.json()["detail"]
    student = await api.post(PATH, json=dict(PERSON, first_name="account 2", last_name="test"))
    assert student.status_code == 409 and "öğrenci" in student.json()["detail"]
    await add(separate=True)
    assert len((await api.get(PATH)).json()) == 2


async def test_only_the_manager_of_the_institution(desk):
    api, enter, ids, _, add, step = desk
    key = await add()
    for index, status in ((0, 403), (2, 403), (3, 403), (4, 403), (5, 404)):
        await enter(index)
        assert (await api.get(PATH + key)).status_code == status
        assert (await step(key, "note")).status_code == status
        assert (await api.delete(PATH + key)).status_code == status
        rows = await api.get(PATH)
        assert rows.status_code == 403 if status == 403 else rows.json() == []


async def test_who_does_not_register_is_erased_in_time(desk, monkeypatch):
    api, enter, ids, conn, add, step = desk
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    old, fresh, asked = await add(), await add(first_name="Can"), await add(first_name="Naz")
    for key in (old, fresh):
        assert (await api.post(f"{PATH}{key}/lost", json=dict(reason="Başka kuruma yazıldı"))).json()["state"] == "lost"
    await scope(conn, tenant)
    await conn.execute(text("UPDATE candidates SET closed_at = now() - interval '2 years' WHERE id = :c"), dict(c=old))
    await scope(conn, None)
    assert not any(row["expired"] for row in (await api.get(PATH)).json())  # The institution has not decided yet.
    assert (await api.delete(PATH + "expired")).json() == dict(removed=0)
    rules = dict(data=dict(rules=dict(candidates=dict(basis="contract", years=1))))
    assert (await api.patch("/tenants/me/settings", json=rules)).status_code == 200
    assert [row["id"] for row in (await api.get(PATH)).json() if row["expired"]] == [old]
    assert (await api.delete(PATH + "expired")).json() == dict(removed=1)
    assert (await api.delete(PATH + asked)).status_code == 204  # Asked to be forgotten.
    assert [row["id"] for row in (await api.get(PATH)).json()] == [fresh]
    assert (await api.post(f"{PATH}{fresh}/reopen")).json()["state"] == "new"

    events = (await api.get("/users/security-events", params=dict(group="data"))).json()
    assert [(event["title"], event["detail"]) for event in events] == [("Kişinin verileri silindi", "Aday öğrenci kaydı")] * 2
    await scope(conn, tenant)
    left = json.dumps([tuple(map(str, row)) for row in await conn.execute(text("SELECT * FROM candidates c FULL JOIN candidate_events e ON e.candidate_id = c.id"))])
    assert "Naz" not in left and old not in left

    event = (await conn.execute(text("""SELECT id, tenant_id AS tenant, subject_id AS person, actor_id AS actor, detail AS parts, created_at AS at
        FROM security_events WHERE detail = :d"""), dict(d=candidates.ERASED + asked))).mappings().one()
    await scope(conn, None)

    # An older backup brings a candidate back. The list next to the backups takes them away again, once.
    async def reapply(**more):
        entry = {key: value and str(value) for key, value in event.items()} | more
        async with database.AsyncSessionLocal() as db:
            await database.bind_tenant(db, UUID(tenant))
            return await erasure.reapply(db, entry)

    assert await reapply() is False  # Still known here.
    again = dict(id=str(uuid4()), parts=candidates.ERASED + fresh)
    assert await reapply(**again) is True and await reapply(**again) is False
    assert (await api.get(PATH)).json() == []


async def test_a_registered_candidate_leaves_with_the_student(desk):
    api, _, ids, conn, add, _ = desk
    me = (await api.get("/users/me")).json()
    key = await add()
    room = (await api.post("/classrooms/", json=dict(name="Hafta sonu hızlandırma 12-A", capacity=20))).json()["id"]
    done = await api.post(f"{PATH}{key}/register", json=dict(email="ece@example.com", classroom_id=room))
    assert done.status_code == 201, done.text  # The short class label holds 20 characters, the name of a room 100.
    student = done.json()["student_id"]
    assert (await students(api))[student]["class_branch"] == "Hafta sonu hızlandır"
    known = (await api.get(f"/users/{student}/parents")).json()
    assert (known["parents"], known["emergency_name"], known["emergency_phone"]) == ([], "Selin Yıldız", "0555 000 11 22")
    entry = dict(id=str(uuid4()), tenant=me["tenant_id"], person=student, actor=me["id"], parts="family", at="2026-12-01T10:00:00+00:00")
    async with database.AsyncSessionLocal() as db:
        await database.bind_tenant(db, UUID(me["tenant_id"]))
        assert await erasure.reapply(db, entry) is True
    assert (await api.get(PATH)).json() == []


async def test_due_days_return_after_a_short_month():
    assert [month_later(date(2030, 1, 31), n) for n in (0, 1, 2, 11, 12, 13)] == [
        date(2030, 1, 31), date(2030, 2, 28), date(2030, 3, 31), date(2030, 12, 31), date(2031, 1, 31), date(2031, 2, 28)]
    assert month_later(date(2027, 11, 30), 3) == date(2028, 2, 29)
