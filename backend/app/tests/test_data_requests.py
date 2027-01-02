"""Requests about personal data: who may ask, what erasing leaves behind, retention periods and a restored backup."""
import json
import runpy
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from openpyxl import load_workbook
from sqlalchemy import text

from backend.app import database
from backend.app.core.config import APP_TZ
from backend.app.services import erasure
from backend.app.tests.test_attendance_accounts import email_for, scope
from backend.app.tests.test_calendar_portal import interval, pdf_file, pdf_store, portal
from backend.app.tests.test_finance_reminders import add_installment
from backend.app.tests.test_guardians import bearer, records
from backend.app.tests.test_rls import ROWS

pytestmark = pytest.mark.asyncio
REQUESTS = "/data-requests/"
NAME, PARENT = ("Nilüfer", "Karagöz-Ünlü"), ("Şermin", "Karagöz-Ünlü")
LAW = dict(basis="law", years=10)


async def rename(conn, tenant, person, name, **more):
    await scope(conn, tenant)
    await conn.execute(text("UPDATE users SET first_name=:f, last_name=:l WHERE id=:u"), dict(f=name[0], l=name[1], u=person))
    await scope(conn, None)


async def rows_of(conn, tenant):
    """Everything the institution keeps, as text."""
    await scope(conn, tenant)
    found = {table: list(await conn.scalars(text(f"SELECT t::text FROM public.{table} t WHERE {'id' if table == 'tenants' else 'tenant_id'}=:t"),
                                            dict(t=tenant))) for table in ROWS}
    await scope(conn, None)
    return found


async def rules(api, manager, **chosen):
    saved = await api.patch("/tenants/me/settings", headers=manager, json=dict(data=dict(rules=chosen)))
    assert saved.status_code == 200, saved.text


async def ask(api, who, person, kind="erase", **more):
    sent = await api.post(REQUESTS + "mine", headers=who, json=dict(person_id=person, kind=kind, **more))
    assert sent.status_code == 201, sent.text
    return next(row["id"] for row in sent.json()["items"] if row["kind"] == kind and row["state"] == "open")


async def conclude(api, key, manager, **data):
    return await api.put(f"{REQUESTS}{key}/conclusion", headers=manager, json=dict(accepted=True) | data)


async def lesson_marks(api, conn, tenant, ids, manager):
    """A lesson absence of the student that was a mistake, so both the mark and its correction are kept."""
    room = (await api.post("/classrooms/", headers=manager, json=dict(name="11-Z", capacity=9))).json()["id"]
    lesson = (await api.post("/class-schedules/", headers=manager, json=dict(
        teacher_id=ids[0], classroom_id=room, subject="Geometri", day_of_week=4, start_time="07:00", end_time="07:30"))).json()["id"]
    await scope(conn, tenant)
    await conn.execute(text("""INSERT INTO student_profiles (user_id, tenant_id, classroom_id) VALUES (:u, :t, :r)
        ON CONFLICT (user_id) DO UPDATE SET classroom_id = :r"""), dict(u=ids[2], t=tenant, r=room))
    await scope(conn, None)
    for more in (dict(status="absent", note="Aranacak"), dict(status="excused", reason="Rapor getirdi")):
        mark = dict(more, lesson_id=lesson, day="2024-06-07", student_id=ids[2])
        assert (await api.put("/class-schedules/attendance", headers=manager, json=[mark])).status_code == 200


async def test_a_request_is_followed_to_the_end_and_leaves_no_name(portal, pdf_store):
    """The student leaves, asks, and nothing in any table or folder tells who it was. Other people keep their records."""
    api, login, ids, conn = portal
    tenant, note, homework, teacher, manager = await records(api, login, ids, conn)
    await rename(conn, tenant, ids[2], NAME)
    await rename(conn, tenant, ids[3], PARENT)
    contact = dict(name="Nilüfer Yakını", phone="0555 000 11 22")
    assert (await api.put(f"/users/{ids[2]}/emergency-contact", headers=manager, json=contact)).status_code == 204
    student = await bearer(api, login, 2)
    given, = (await api.get(f"/homeworks/student/{ids[2]}", headers=student)).json()
    assert (await api.put(f"/homeworks/submissions/{given['submission_id']}/file", headers=student, files=pdf_file("Karagöz.pdf"))).status_code == 200
    group = await api.post("/study-sessions/assign", headers=manager, json=dict(
        teacher_id=ids[0], student_ids=[ids[2], ids[6]], subject="Grup", **interval("2024-06-10")))
    assert group.status_code == 201, group.text
    await lesson_marks(api, conn, tenant, ids, manager)
    stored = {path for path in pdf_store.rglob("*") if path.is_file()}
    assert len(stored) == 2
    assert "Karagöz-Ünlü ödevini yükledi" in str(await rows_of(conn, tenant))

    await scope(conn, tenant)
    await conn.execute(text("""INSERT INTO notifications (id, tenant_id, user_id, title, message, type, is_read)
        VALUES (gen_random_uuid(), :t, :u, 'Ödev', 'Nilüfer Karagöz-Ünlüer ödevini yükledi.', 'SYSTEM', false)"""), dict(t=tenant, u=ids[0]))
    await conn.execute(text("""INSERT INTO study_plans (id, tenant_id, student_id, topic, topic_key, kind, homework_id, actor_id)
        VALUES (gen_random_uuid(), :t, :s, 'Fizik', 'fizik', 'homework', :h, :o)"""), dict(t=tenant, s=ids[2], h=homework, o=ids[0]))
    await scope(conn, None)
    key = await ask(api, student, ids[2], detail="Ayrılıyorum, Karagöz-Ünlü ailesi olarak verilerimizi silin.")
    told, = [row for row in (await api.get("/notifications/", headers=manager)).json() if row["title"] == "Yeni kişisel veri başvurusu"]
    assert "silme" in told["message"] and "Karagöz" not in told["message"]
    row, = (await api.get(REQUESTS, headers=manager)).json()
    today = datetime.now(APP_TZ).date()
    assert (row["person"], row["verified_how"], row["requester"], row["from_account"]) == (" ".join(NAME), "account", None, True)
    assert row["due_on"] == (today + timedelta(days=30)).isoformat()

    plan = (await api.get(f"{REQUESTS}{key}/plan", headers=manager)).json()
    assert len(plan["obstacles"]) == 3, plan  # Still enrolled, an unpaid instalment, no decision about contracts.
    for reason in plan["obstacles"]:
        refused = await conclude(api, key, manager)
        assert refused.status_code == 409 and refused.json()["detail"] == reason
        if "pasifleştirin" in reason:
            assert (await api.delete(f"/users/{ids[2]}", headers=manager)).status_code == 204
        elif "Ödenmemiş" in reason:
            await scope(conn, tenant)
            await conn.execute(text("UPDATE installments SET status='PAID', paid_at=current_date - 1"))
            await scope(conn, None)
        else:
            await rules(api, manager, money=dict(basis="contract", years=0))
    plan = (await api.get(f"{REQUESTS}{key}/plan", headers=manager)).json()
    assert not plan["obstacles"] and not plan["keeps_name"] and plan["parents"] == [" ".join(PARENT)]
    assert plan["reach"] == [email_for(ids[2])]
    assert {step["part"] for step in plan["steps"] if step["rows"]} == {"education", "lessons", "money", "messages"}  # Money holds the paying parent's link.
    before = await rows_of(conn, tenant)
    done = await conclude(api, key, manager, parents=True)
    assert done.status_code == 200, done.text
    row, = done.json()
    assert (row["state"], row["person"], row["detail"], row["answer"]) == ("answered", "Silinen kişi", None, "Kişisel verileriniz silindi.")

    after = await rows_of(conn, tenant)
    left = json.dumps(after, ensure_ascii=False)
    assert "Nilüfer Karagöz-Ünlüer ödevini" in left  # Somebody else, whose name only begins the same way.
    left = left.replace("Nilüfer Karagöz-Ünlüer", "")
    for word in ("Nilüfer", "Karagöz", "Şermin", ids[2] + "@", ids[3] + "@", "0555 000 11 22"):
        assert word in json.dumps(before, ensure_ascii=False) or word in ("0555 000 11 22", ids[2] + "@", ids[3] + "@")
        assert word not in left, word
    assert "Silinen kişi ödevini yükledi" in left
    assert {path for path in pdf_store.rglob("*") if path.is_file()} < stored  # The teacher's own attachment stays.
    assert not {table for table, rows in after.items() if ids[2] in str(rows)} - {"users", "audit_logs", "security_events", "data_requests"}
    members = (await api.get(f"/study-sessions/{group.json()['id']}/attendance", headers=manager)).json()
    assert ids[6] in json.dumps(members) and ids[2] not in json.dumps(members)
    assert (await api.get("/users/me", headers=student)).status_code == 401
    assert ids[2] not in (await api.get("/users/", headers=manager)).text
    assert (await api.patch(f"/users/{ids[2]}/reactivate", headers=manager)).status_code == 404
    again = await conclude(api, key, manager)
    assert again.status_code == 409 and "daha önce" in again.json()["detail"]
    events = (await api.get("/users/security-events", headers=manager)).text
    assert events.count("Kişinin verileri silindi") >= 2 and "Adıyla birlikte bütün kayıtları" in events and "Karagöz" not in events


async def test_records_kept_by_law_go_when_their_period_ends(portal):
    api, login, ids, conn = portal
    tenant, *_, manager = await records(api, login, ids, conn)
    await rename(conn, tenant, ids[2], NAME)
    await rename(conn, tenant, ids[3], PARENT)
    await rules(api, manager, money=LAW, identity=dict(basis="contract", years=1))
    student = await bearer(api, login, 2)
    key = await ask(api, student, ids[2])
    assert (await api.delete(f"/users/{ids[2]}", headers=manager)).status_code == 204
    await scope(conn, tenant)
    await conn.execute(text("UPDATE installments SET status='PAID', paid_at='2030-02-01'"))
    await scope(conn, None)
    plan = (await api.get(f"{REQUESTS}{key}/plan", headers=manager)).json()
    # Paid in 2030, so the ten years start with 2031. The paying parent belongs to the contract and stays as well.
    assert plan["keeps_name"] and not plan["parents"]
    assert {step["part"]: step["keep_until"] for step in plan["steps"] if step["keep_until"]} == {"money": "2041-01-01"}
    row, = (await conclude(api, key, manager, parents=True)).json()
    assert row["answer"].endswith("Sözleşme ve taksitler (01.01.2041 tarihine kadar).") and row["person"] == " ".join(NAME)
    kept = await rows_of(conn, tenant)
    assert {table for table, rows in kept.items() if ids[2] in str(rows)} == {
        "users", "contracts", "student_parents", "audit_logs", "security_events", "data_requests"}
    assert "İletişim bilgileri, Ödev, deneme" in (await api.get("/users/security-events", headers=manager)).text
    listed = next(user for user in (await api.get("/users/", headers=manager)).json() if user["id"] == ids[2])
    assert listed["erased"] and not listed["is_active"] and listed["email"].endswith("@silindi.invalid")
    opened = await api.patch(f"/users/{ids[2]}/reactivate", headers=manager)
    assert opened.status_code == 409 and "yeni hesap" in opened.json()["detail"]
    assert (await api.get(REQUESTS + "expired", headers=manager)).json() == []
    early = await api.delete(f"{REQUESTS}expired/{ids[2]}", headers=manager)
    assert early.status_code == 409

    async def years_pass(years):
        await scope(conn, tenant)
        move = f"- interval '{years} years'"
        await conn.execute(text(f"UPDATE users SET left_at = left_at {move} WHERE left_at IS NOT NULL"))
        await conn.execute(text(f"UPDATE installments SET paid_at = paid_at {move}, due_date = due_date {move}"))
        await scope(conn, None)

    await years_pass(13)
    assert (await api.get(REQUESTS + "expired", headers=manager)).json() == []  # Paid in 2017, kept to the end of 2027.
    await years_pass(1)
    person, = (await api.get(REQUESTS + "expired", headers=manager)).json()
    assert person["name"] == " ".join(NAME) and [part["part"] for part in person["parts"]] == ["money"]
    for reader in (student, await bearer(api, login, 3), await bearer(api, login, 0)):
        assert (await api.delete(f"{REQUESTS}expired/{ids[2]}", headers=reader)).status_code in (401, 403)
    assert (await api.delete(f"{REQUESTS}expired/{ids[2]}", headers=manager)).status_code == 204
    assert (await api.get(REQUESTS + "expired", headers=manager)).json() == []
    left = json.dumps(await rows_of(conn, tenant), ensure_ascii=False)
    assert "Nilüfer" not in left and "Şermin" not in left and ids[2] not in str((await rows_of(conn, tenant))["contracts"])


async def test_each_kind_of_record_follows_its_own_period(portal):
    """Nothing is listed without a decision. A kind without a period stays, and so does the name that explains it."""
    api, login, ids, conn = portal
    tenant, *_, manager = await records(api, login, ids, conn)
    await scope(conn, tenant)
    await conn.execute(text("DELETE FROM installments"))
    await conn.execute(text("DELETE FROM contracts"))
    await scope(conn, None)
    assert (await api.delete(f"/users/{ids[2]}", headers=manager)).status_code == 204

    async def left(days):
        await scope(conn, tenant)
        await conn.execute(text("UPDATE users SET left_at = now() - make_interval(days => :d) WHERE id=:u"), dict(d=days, u=ids[2]))
        await scope(conn, None)
        return [[part["part"] for part in person["parts"]] for person in (await api.get(REQUESTS + "expired", headers=manager)).json()]

    assert await left(9000) == []
    await rules(api, manager, lessons=dict(basis="contract", years=1), messages=dict(basis="contract", years=3), identity=dict(basis="contract", years=2))
    assert await left(360) == [] and await left(370) == [["lessons"]] and await left(800) == [["lessons", "identity"]]
    assert (await api.delete(f"{REQUESTS}expired/{ids[2]}", headers=manager)).status_code == 204
    rows = await rows_of(conn, tenant)
    assert ids[2] not in str(rows["study_sessions"]) and ids[2] in str(rows["practice_exams"]) and ids[2] in str(rows["notifications"])
    assert "Account 2" in str(rows["users"]) and ids[2] + "@" not in str(rows["users"])
    assert await left(800) == [] and await left(1200) == [["messages"]]
    await rules(api, manager, education=dict(basis="contract", years=0), messages=dict(basis="contract", years=3),
                family=dict(basis="contract", years=0), identity=dict(basis="contract", years=2))
    assert await left(1200) == [["education", "messages"]]
    assert (await api.delete(f"{REQUESTS}expired/{ids[2]}", headers=manager)).status_code == 204
    assert "Account 2" not in str((await rows_of(conn, tenant))["users"])
    # A returning student is not someone who left.
    assert (await api.delete(f"/users/{ids[6]}", headers=manager)).status_code == 204
    await scope(conn, tenant)
    await conn.execute(text("UPDATE users SET left_at = now() - interval '5 years' WHERE id=:u"), dict(u=ids[6]))
    await scope(conn, None)
    assert len((await api.get(REQUESTS + "expired", headers=manager)).json()) == 1
    assert (await api.patch(f"/users/{ids[6]}/reactivate", headers=manager)).status_code == 204
    assert (await api.get(REQUESTS + "expired", headers=manager)).json() == []


async def test_who_may_ask_and_who_may_answer(portal):
    api, login, ids, conn = portal
    manager = await bearer(api, login, 1)
    teacher, student, parent, other = [await bearer(api, login, index) for index in (0, 2, 3, 6)]
    people = lambda answer: [person["id"] for person in answer.json()["people"]]
    assert people(await api.get(REQUESTS + "mine", headers=parent)) == [ids[3], ids[2]]
    assert people(await api.get(REQUESTS + "mine", headers=student)) == [ids[2]]
    for who, person in ((student, ids[3]), (student, ids[6]), (other, ids[2]), (teacher, ids[2]), (parent, ids[6]), (manager, ids[2])):
        refused = await api.post(REQUESTS + "mine", headers=who, json=dict(person_id=person, kind="access"))
        assert refused.status_code == 404, refused.text
    key = await ask(api, parent, ids[2], "access")
    twice = await api.post(REQUESTS + "mine", headers=student, json=dict(person_id=ids[2], kind="access"))
    assert twice.status_code == 409 and "yanıt bekleyen" in twice.json()["detail"]
    assert (await api.get(REQUESTS + "mine", headers=student)).json()["items"] == []  # The parent's request is the parent's.
    short = await api.post(REQUESTS + "mine", headers=parent, json=dict(person_id=ids[2], kind="correct", detail="Yanlış"))
    assert short.status_code == 422 and short.json()["detail"][0]["msg"] == "Neyin düzeltilmesini veya neye itiraz edildiğini yazın."
    for who in (teacher, student, parent):
        for method, path, body in (("GET", "", None), ("POST", "", dict(person_id=ids[2], kind="access", received_on="2026-01-01")),
                                   ("GET", "expired", None), ("GET", key + "/plan", None), ("GET", key + "/copy", None),
                                   ("PUT", key + "/identity", dict(how="document")), ("PUT", key + "/conclusion", dict(accepted=False, answer="x" * 10))):
            assert (await api.request(method, REQUESTS + path, headers=who, json=body)).status_code == 403, (method, path)
    row, = (await api.get(REQUESTS, headers=manager)).json()
    assert row["requester"] == "Account 3 Test" and row["person"] == "Account 2 Test"
    assert (await conclude(api, key, manager)).status_code == 422  # An answer without words answers nothing.
    done = await conclude(api, key, manager, answer="Veri kopyasını elden teslim ettik.")
    assert done.status_code == 200, done.text
    item, = (await api.get(REQUESTS + "mine", headers=parent)).json()["items"]
    assert (item["state"], item["answer"]) == ("answered", "Veri kopyasını elden teslim ettik.")
    assert "Kişisel veri başvurunuz yanıtlandı" in (await api.get("/notifications/", headers=parent)).text
    # Without the right to the child's records a parent asks only about itself, and older answers close as well.
    link = dict(guardian=False, payer=True, confirmed=False)
    assert (await api.patch(f"/users/{ids[2]}/parents/{ids[3]}", headers=manager, json=link)).status_code == 204
    mine = await api.get(REQUESTS + "mine", headers=parent)
    assert people(mine) == [ids[3]] and mine.json()["items"] == []


async def test_a_request_on_paper_needs_an_identity_check(portal):
    api, login, ids, conn = portal
    manager = await bearer(api, login, 1)
    today = datetime.now(APP_TZ).date()
    paper = dict(person_id=ids[6], requester_name="Nuri Vekil", kind="erase", received_on=(today - timedelta(days=31)).isoformat())
    for wrong in (today + timedelta(days=1), today - timedelta(days=400)):
        assert (await api.post(REQUESTS, headers=manager, json=paper | dict(received_on=wrong.isoformat()))).status_code == 422
    row, = (await api.post(REQUESTS, headers=manager, json=paper)).json()
    key = row["id"]
    assert row["due_on"] < today.isoformat() and row["verified_at"] is None and row["requester"] == "Nuri Vekil"
    assert (await api.post(REQUESTS, headers=manager, json=paper)).status_code == 409
    for answer in (await api.get(f"{REQUESTS}{key}/plan", headers=manager), await conclude(api, key, manager)):
        assert answer.status_code == 409 and "kimliğini kontrol edin" in answer.json()["detail"]
    row, = (await api.put(f"{REQUESTS}{key}/identity", headers=manager, json=dict(how="document"))).json()
    assert row["verified_by"] == "Account 1 Test" and row["verified_how"] == "document"
    assert (await api.put(f"{REQUESTS}{key}/identity", headers=manager, json=dict(how="registered"))).status_code == 409
    assert (await conclude(api, key, manager, accepted=False)).status_code == 422
    row, = (await conclude(api, key, manager, accepted=False, answer="Öğrencinin eğitimi sürüyor.")).json()
    assert row["state"] == "refused" and row["closed_by"] == "Account 1 Test"
    # Somebody whose identity could not be checked is refused, never served.
    second = await api.post(REQUESTS, headers=manager, json=paper | dict(kind="access"))
    key = next(row["id"] for row in second.json() if row["state"] == "open")
    assert (await api.get(f"{REQUESTS}{key}/copy", headers=manager)).status_code == 409
    assert (await conclude(api, key, manager, accepted=False, answer="Kimliğinizi doğrulayamadık.")).status_code == 200


async def test_the_copy_holds_what_is_kept(portal):
    api, login, ids, conn = portal
    tenant, *_, manager = await records(api, login, ids, conn)
    await scope(conn, tenant)
    await conn.execute(text("UPDATE homeworks SET title='=1+1'"))
    await scope(conn, None)
    await rules(api, manager, money=LAW)
    await lesson_marks(api, conn, tenant, ids, manager)
    steps = dict(join=[dict(title="Sözleşme imzalandı")])
    assert (await api.patch("/tenants/me/settings", headers=manager, json=dict(enrolment=steps))).status_code == 200
    today = datetime.now(APP_TZ).date().isoformat()
    assert (await api.post(f"/enrolments/students/{ids[2]}", headers=manager, json=dict(kind="join", on_date=today))).status_code == 201
    asked = dict(first_name="Account 2", last_name="Aday", phone="0555 000 11 22", source="web")
    came = (await api.post("/candidates/", headers=manager, json=asked)).json()["id"]
    assert (await api.post(f"/candidates/{came}/steps", headers=manager, json=dict(kind="call", text="Anne arandı"))).status_code == 200
    await scope(conn, tenant)
    await conn.execute(text("UPDATE candidates SET state = 'won', closed_at = now(), student_id = :s WHERE id = :c"), dict(s=ids[2], c=came))
    await scope(conn, None)
    await scope(conn, tenant)
    await conn.execute(text("""INSERT INTO student_papers (id, tenant_id, student_id, kind, title, term, state, actor_id, decided_at)
        VALUES (gen_random_uuid(), :t, :s, '0a1b2c3d', 'Öğrenim belgesi', '', 'received', :m, now())"""), dict(t=tenant, s=ids[2], m=ids[1]))
    await conn.execute(text("""INSERT INTO class_stays (id, tenant_id, student_id, class_name, started_at, ended_at, outcome, actor_id)
        VALUES (gen_random_uuid(), :t, :s, '11-B', '2025-09-01', '2026-06-15', 'moved', :m)"""), dict(t=tenant, s=ids[2], m=ids[1]))
    await conn.execute(text("""INSERT INTO study_waits (id, tenant_id, student_id, teacher_id, subject, start_datetime, end_datetime, outcome)
        VALUES (gen_random_uuid(), :t, :s, :o, 'Optik', '2026-05-04 14:00+03', '2026-05-04 15:00+03', 'missed')"""), dict(t=tenant, s=ids[2], o=ids[0]))
    await conn.execute(text("""INSERT INTO study_plans (id, tenant_id, student_id, topic, topic_key, kind, note, actor_id)
        VALUES (gen_random_uuid(), :t, :s, 'Fizik · Optik', 'fizik · optik', 'study', 'Önce konu anlatımı', :o)"""), dict(t=tenant, s=ids[2], o=ids[0]))
    call = dict(k=UUID(int=7), t=tenant, s=ids[2], m=ids[1])
    await conn.execute(text("""INSERT INTO call_tasks (id, tenant_id, student_id, kind, events, state, due_on, opened_at)
        VALUES (:k, :t, :s, 'absence', '[{}, {}]', 'open', '2026-05-05', now())"""), call)
    await conn.execute(text("""INSERT INTO call_notes (id, tenant_id, task_id, actor_id, result, text)
        VALUES (gen_random_uuid(), :t, :k, :m, 'reached', 'Rapor getirecek')"""), call)
    await scope(conn, None)
    item = (await api.get("/api/v1/finance/contracts", headers=manager)).json()[0]["installments"][0]
    paid = dict(payment_method="BANK_TRANSFER", provider_ref="D-5")
    assert (await api.post(f"/api/v1/finance/installments/{item['id']}/manual-pay", headers=manager, json=paid)).status_code == 200
    key = await ask(api, await bearer(api, login, 2), ids[2], "access")
    answer = await api.get(f"{REQUESTS}{key}/copy", headers=manager)
    assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store"
    book = load_workbook(BytesIO(answer.content))
    sheets = {sheet.title: [[cell.value for cell in row] for row in sheet] for sheet in book}
    assert set(sheets) == {"Kimlik", "Neden tutuluyor", "Veli bağları", "Etüt ve yoklama", "Beklediği saatler", "Veli aramaları", "Önceki sınıflar", "Ders yoklaması", "Yoklama düzeltmeleri", "Ödevler",
                           "Denemeler", "Çalışma planı", "Öğretmen notları",
                           "Taksitler", "Tahsilatlar", "Aday görüşmeleri", "Belgeler", "Kayıt ve ayrılma dosyası", "Bildirimler", "Başvurular", "İşlemler", "Hesap olayları"}
    assert ["Ad soyad", "Account 2 Test"] in sheets["Kimlik"]
    assert sheets["Çalışma planı"][1][1:] == ["Fizik · Optik", "Etüt", "Önce konu anlatımı", "Sürüyor", None]
    assert sheets["Veli aramaları"][1][1:] == ["Görüşüldü", "Rapor getirecek", None, 2]
    assert [row[3:] for row in sheets["Beklediği saatler"]] == [["Konu", "Son durum"], ["Optik", "Ayrılan süre doldu"]]
    assert any(row[0] == "Sözleşme ve taksitler" and row[4:] == ["Kanun gereği", "Ayrıldıktan sonra 10 yıl"] for row in sheets["Neden tutuluyor"])
    assert sheets["Ödevler"][1][0] == "'=1+1" and sheets["Ödevler"][1][2] == "Eksik"
    assert sheets["Denemeler"][1][3:] == ["Fizik", 5, 1, 0] and "Yok" in sheets["Etüt ve yoklama"][1]
    assert sheets["Ders yoklaması"][1][2:] == ["Geometri", "İzinli", "Aranacak"]
    assert sheets["Yoklama düzeltmeleri"][1][2:] == ["Geometri", "Yok", "İzinli", "Rapor getirdi"]
    assert sheets["Tahsilatlar"][1][1:] == [1, float(item["amount"]), "Havale veya EFT", "D-5", None]
    assert [sheets["Önceki sınıflar"][1][i] for i in (0, 3)] == ["11-B", "Sınıf değiştirdi"]
    assert sheets["Belgeler"][1][:3] == ["Öğrenim belgesi", None, "Teslim alındı"]
    assert sheets["Aday görüşmeleri"][1][1:] == ["Anne arandı"]
    assert [sheets["Kayıt ve ayrılma dosyası"][1][i] for i in (0, 2, 3)] == ["Kayıt", "Sözleşme imzalandı", "Bekliyor"]
    words = {value for rows in sheets.values() for row in rows for value in row if isinstance(value, str)}
    assert not words & {"PENDING", "UNPAID", "MISSING", "absent", "approved", "POST"}
    assert "Kişinin veri kopyası indirildi" in (await api.get("/users/security-events", headers=manager)).text
    # Every kind of account can ask, whatever it has.
    for index in (0, 1, 3):
        key = await ask(api, await bearer(api, login, index), ids[index], "access")
        answer = await api.get(f"{REQUESTS}{key}/copy", headers=manager)
        assert answer.status_code == 200 and load_workbook(BytesIO(answer.content)).sheetnames[0] == "Kimlik"


async def test_staff_and_parents_are_erased_only_when_their_work_is_over(portal):
    api, login, ids, conn = portal
    tenant, *_, manager = await records(api, login, ids, conn)
    await rules(api, manager, money=LAW)
    teacher, parent = await ask(api, await bearer(api, login, 0), ids[0]), await ask(api, await bearer(api, login, 3), ids[3])
    lesson = await api.post("/study-sessions/assign", headers=manager, json=dict(
        teacher_id=ids[0], student_id=ids[6], subject="Gelecek", **interval("2030-06-03")))
    assert lesson.status_code == 201, lesson.text
    for key, reason in ((teacher, "gelecek etütlerinde"), (parent, "öğrenciye bağlı")):
        refused = await conclude(api, key, manager)
        assert refused.status_code == 409 and reason in refused.json()["detail"]
    own = await ask(api, manager, ids[1])
    assert "Müdür hesabının" in (await conclude(api, own, manager)).json()["detail"]
    assert (await api.delete(f"/study-sessions/{lesson.json()['id']}/cancel", headers=manager)).status_code == 200
    done = await conclude(api, teacher, manager)
    assert done.status_code == 200, done.text
    rows = await rows_of(conn, tenant)
    assert not rows["teacher_availabilities"] and "Account 0" not in str(rows["users"])
    assert ids[0] in str(rows["teacher_notes"]) and ids[0] in str(rows["homeworks"])  # Work done for students stays theirs.
    assert (await api.delete(f"/users/{ids[2]}/parents/{ids[3]}", headers=manager)).status_code == 204
    done = await conclude(api, parent, manager)
    assert done.status_code == 200 and "Sözleşme ve taksitler" in str(done.json())
    rows = await rows_of(conn, tenant)
    assert "Account 3" in str(rows["users"]) and ids[3] + "@" not in str(rows["users"])  # The payer of a contract that is kept.


async def test_a_restored_backup_forgets_the_same_people(portal, pdf_store):
    """The list from the backup folder erases again what the old copy brought back, with the same event, only once."""
    api, login, ids, conn = portal
    tenant, *_, manager = await records(api, login, ids, conn)
    await rename(conn, tenant, ids[2], NAME)
    entry = dict(id=str(uuid4()), tenant=str(tenant), person=ids[2], actor=ids[1], at="2026-12-01T10:00:00.5+00:00",
                 parts=",".join(sorted({*erasure.PARTS, erasure.IDENTITY})))

    async def reapply(entry):
        async with database.AsyncSessionLocal() as db:
            await database.bind_tenant(db, UUID(tenant))
            return await erasure.reapply(db, entry)

    # Still enrolled and in debt in that old copy. What was true later decides.
    assert await reapply(entry) is True and await reapply(entry) is False
    left = await rows_of(conn, tenant)
    assert "Nilüfer" not in json.dumps(left, ensure_ascii=False) and ids[2] not in str(left["contracts"])
    event, = [row for row in left["security_events"] if entry["id"] in row]
    assert ids[1] in event and "2026-12-01" in event
    assert await reapply(entry | dict(id=str(uuid4()), person=str(uuid4()))) is False
    assert await reapply(entry | dict(id=str(uuid4()), person=ids[3], actor=str(uuid4()), parts="contact,security")) is True


async def test_the_list_beside_the_backups_only_grows(tmp_path):
    backup = SimpleNamespace(**runpy.run_path(str(Path(__file__).parents[3] / "deploy" / "backup.py")))
    folders = [tmp_path / name for name in ("one", "two")]
    for folder in folders:
        folder.mkdir()

    def lines(*numbers):
        return "\n".join(json.dumps(dict(id=str(number), person="x")) for number in numbers)

    class Server:
        answer = ""

        def ask(self, sql):
            return self.answer if sql == backup.ERASED else "f" if "to_regclass" in sql else ""

    db = Server()
    for known in (lines(), lines(1, 2), lines(1), lines(1, 3)):  # The third one is a database restored from an old copy.
        db.answer = known
        backup.remember_erasures(db, folders)
    for folder in folders:
        assert (folder / backup.ERASED_LIST).read_text("utf-8") == lines(1, 2, 3) + "\n"
        assert [path.name for path in folder.iterdir()] == [backup.ERASED_LIST]
