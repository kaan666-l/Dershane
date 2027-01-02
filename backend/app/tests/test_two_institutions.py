"""Two institutions with the same name, the same people, the same e-mail addresses and the same passwords.

Nothing may pass between them. The published interface is read from the application itself, so an operation added later
is tried here without anyone remembering to add it.
"""
import json
import re
from datetime import datetime, timedelta
from io import BytesIO
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from PIL import Image
from sqlalchemy import text

from backend.app import database
from backend.app.core.config import APP_TZ
from backend.app.main import app
from backend.app.security import hash_password
from backend.app.services import finance_reminders, notification_service
from backend.app.tests.test_api_contract import FINANCE, GUIDANCE, operations
from backend.app.tests.test_attendance_accounts import account_fixture, open_push, scope
from backend.app.tests.test_calendar_portal import interval, pdf_file, pdf_store
from backend.app.tests.test_rls import ROWS
from backend.app.tests.test_staff_scope import HEADER, csv_file

pytestmark = pytest.mark.asyncio
ROLES = ("MUDUR", "OGRETMEN", "OGRENCI_KOCU", "REHBERLIKCI", "OGRENCI", "VELI")
ANY_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
DAY = "2024-06-03"  # A Monday.
LESSON_DAY = "2024-06-04"
FREE_DAY = "2031-02-17"  # A Monday that has not come.
NEXT_LESSON = (datetime.now(APP_TZ) + timedelta(days=8 - datetime.now(APP_TZ).weekday())).date().isoformat()  # Next Tuesday.
LAYOUT = dict(name="Yan yana dersler", plan=dict(line=0, student=0, lessons=[dict(name="TYT", correct=1, wrong=2, blank=3)]))
CANDIDATE = dict(first_name="Ece", last_name="Aday", phone="0555 000 11 22", source="web")
# These answers also tell when or how often something was asked, and the public search lists every institution that chose
# to be found. They are still searched for the other institution's ids.
MOVING = {"/users/audit", "/users/security-events", "/auth/sessions", "/dashboard/", "/dashboard/live", "/auth/institutions",
          "/data-requests/{key}/copy"}


class Own(dict):
    """The records of one institution by parameter name. Remembers which ones a request used."""
    def __init__(self, *args, **changes):
        super().__init__(*args, **changes)
        self.used = set()

    def __getitem__(self, key):
        self.used.add(key)
        return super().__getitem__(key)


class House:
    def __init__(self, api, conn, code, password):
        self.api, self.conn, self.code, self.password = api, conn, code, password
        self.tenant, self.people, self.keys, self.own = str(uuid4()), {}, {}, Own()

    async def open(self):
        await scope(self.conn, self.tenant)
        await self.conn.execute(text("INSERT INTO tenants (id, name, subdomain) VALUES (:t, 'İkiz Dershane', :c)"),
                                dict(t=self.tenant, c=self.code))
        digest = hash_password(self.password)
        for role in (*ROLES, "KARDES"):
            self.people[role] = str(uuid4())
            await self.conn.execute(text("""INSERT INTO users
                (id, tenant_id, first_name, last_name, email, password_hash, role, is_active)
                VALUES (:u, :t, 'Deniz', :last, :email, :digest, :role, true)"""), dict(
                u=self.people[role], t=self.tenant, last=role.title(), email=f"{role.lower()}@example.com", digest=digest,
                role="OGRENCI" if role == "KARDES" else role))
        await open_push(self.conn, self.tenant)
        for role in ROLES:
            app.state.limiter.reset()
            signed = await self.api.post("/auth/login", json=dict(
                email=f"{role.lower()}@example.com", password=self.password, subdomain=self.code))
            assert signed.status_code == 200, signed.text
            self.keys[role] = {"Authorization": "Bearer " + signed.json()["access_token"]}
        self.api.cookies.clear()

    async def do(self, role, method, path, **options):
        app.state.limiter.reset()
        answer = await self.api.request(method, path, headers=self.keys[role], **options)
        assert answer.status_code < 300, (method, path, answer.status_code, answer.text)
        return answer.json() if answer.content else None

    async def fill(self):
        """Every kind of record, made through the application by the people who would make it."""
        do, own, people = self.do, self.own, self.people
        student, teacher = people["OGRENCI"], people["OGRETMEN"]
        own.update(staff_id=people["REHBERLIKCI"], student_id=student, user_id=student, teacher_id=teacher, parent_id=people["VELI"], sibling=people["KARDES"])
        steps = [dict(title="Sisteme işlendi", official=True)]
        asked = await do("MUDUR", "PATCH", "/tenants/me/settings", json=dict(
            rules=dict(absences=1), enrolment=dict(join=steps, leave=steps), papers=dict(kinds=[dict(title="Öğrenim belgesi")])))
        own["kind"] = asked["papers"]["kinds"][0]["key"]
        own["paper_id"] = (await do("MUDUR", "PUT", f"/papers/students/{student}/{own['kind']}/file", files=pdf_file()))[0]["paper_id"]
        own["file_id"] = (await do("MUDUR", "POST", f"/enrolments/students/{student}", json=dict(kind="join", on_date=TODAY)))[0]["id"]
        own["candidate_id"] = (await do("MUDUR", "POST", "/candidates/", json=CANDIDATE))["id"]
        await do("MUDUR", "POST", f"/candidates/{own['candidate_id']}/steps", json=dict(kind="call", text="Anne arandı"))
        own["classroom_id"] = (await do("MUDUR", "POST", "/classrooms/", json=dict(name="12-A", capacity=20, grade_level=12)))["id"]
        await do("MUDUR", "POST", "/users/", json=dict(
            email="sinifli@example.com", password=self.password, first_name="Deniz", last_name="Sınıflı", role="OGRENCI",
            classroom_id=own["classroom_id"]))
        await do("MUDUR", "POST", "/users/", json=dict(
            email="bransli@example.com", password=self.password, first_name="Deniz", last_name="Branşlı", role="OGRETMEN", branch="Fizik"))
        await do("REHBERLIKCI", "POST", "/auth/second-step/start", json=dict(password=self.password))
        await do("MUDUR", "POST", "/users/link-parent", json=dict(student_id=student, parent_id=people["VELI"], confirmed=True))
        for role in ("OGRETMEN", "OGRENCI_KOCU", "REHBERLIKCI"):
            await do("MUDUR", "PUT", f"/users/{people[role]}/scope", json=dict(everyone=True))
        for role in ("OGRETMEN", "OGRENCI_KOCU"):
            window = await do("MUDUR", "POST", "/availability/", json=dict(
                teacher_id=people[role], day_of_week=0, start_time="09:00", end_time="17:00"))
        own["record_id"] = window["id"]
        own["lesson_id"] = (await do("MUDUR", "POST", "/class-schedules/", json=dict(
            teacher_id=teacher, classroom_id=own["classroom_id"], subject="Fizik", day_of_week=1, start_time="09:00", end_time="10:00")))["id"]
        await scope(self.conn, self.tenant)
        await self.conn.execute(text("INSERT INTO student_profiles (user_id, tenant_id, classroom_id) VALUES (:u, :t, :r)"),
                                dict(u=student, t=self.tenant, r=own["classroom_id"]))
        await scope(self.conn, None)
        for mark in (dict(status="absent"), dict(status="late", reason="Derse geç geldi")):
            await do("MUDUR", "PUT", "/class-schedules/attendance", json=[
                dict(mark, lesson_id=own["lesson_id"], day=LESSON_DAY, student_id=student)])
        await do("MUDUR", "PUT", f"/class-schedules/{own['lesson_id']}/days/{NEXT_LESSON}", json=dict(action="cancel"))
        await do("MUDUR", "POST", "/class-schedules/draft", json=dict(copy_of=NEXT_LESSON))
        taken = interval(FREE_DAY, "16:00", "17:00")
        await do("MUDUR", "POST", "/study-sessions/assign", json=dict(teacher_id=teacher, student_id=people["KARDES"], subject="Optik", **taken))
        await do("OGRENCI", "POST", "/study-sessions/waiting", json=dict(teacher_id=teacher, subject="Optik", start_datetime=taken["start_datetime"]))
        own["wait_id"] = (await do("OGRENCI", "GET", "/study-sessions/waiting"))[0]["id"]
        for action, room in (("paused", None), ("continue", own["classroom_id"])):
            await do("MUDUR", "POST", "/users/students/term", json=dict(student_ids=[people["KARDES"]], action=action, classroom_id=room))
        await do("MUDUR", "POST", "/holidays/", json=dict(name="Kapalı", **interval("2031-02-03")))
        await do("MUDUR", "POST", "/holidays/teacher-leaves", json=dict(teacher_id=teacher, **interval("2031-02-10")))
        closed = await do("MUDUR", "GET", "/holidays/")
        own["holiday_id"], own["leave_id"] = closed["holidays"][0]["id"], closed["leaves"][0]["id"]
        for role in ROLES:
            await do(role, "POST", "/notifications/device-token", json=dict(fcm_token=f"{self.code} {role}"))
        study = await do("MUDUR", "POST", "/study-sessions/assign", json=dict(
            teacher_id=teacher, student_id=student, subject="Fen", **interval(DAY)))
        own["session_id"] = study["id"]
        await do("MUDUR", "PUT", f"/study-sessions/{study['id']}/attendance", json=dict(student_id=student, status="absent"))
        own["task_id"] = (await do("MUDUR", "GET", "/calls/"))[0]["id"]
        await do("MUDUR", "PUT", f"/calls/{own['task_id']}/assignee", json=dict(staff_id=people["REHBERLIKCI"]))
        await do("REHBERLIKCI", "POST", f"/calls/{own['task_id']}/results", json=dict(result="missed", next_on=TODAY))
        await do("MUDUR", "POST", "/study-sessions/assign", json=dict(
            teacher_id=teacher, student_ids=[student, people["KARDES"]], subject="Fen", **interval(DAY, "15:00", "16:00")))
        form = json.dumps(dict(title="Ödev", description="Oku", due_date="2030-04-05T18:00:00+03:00", student_ids=[student]))
        own["homework_id"] = (await do("OGRETMEN", "POST", "/homeworks/with-attachment", data=dict(payload=form), files=pdf_file()))["id"]
        given, = await do("OGRENCI", "GET", f"/homeworks/student/{student}")
        own["submission_id"] = given["submission_id"]
        await do("OGRENCI", "PUT", f"/homeworks/submissions/{given['submission_id']}/file", files=pdf_file("Teslim.pdf"))
        for month, correct in ((1, 9), (2, 9), (3, 1)):
            await do("MUDUR", "POST", GUIDANCE + "/exams", json=dict(student_id=student, title=f"Deneme {month}",
                     exam_date=f"2024-0{month}-01", topics=[dict(topic="Fizik", correct=correct, wrong=10 - correct, blank=0)]))
        own["plan_id"] = (await do("OGRETMEN", "POST", f"{GUIDANCE}/exams/{student}/plan", json=dict(topic="Fizik", kind="study")))["id"]
        own["layout_id"] = (await do("MUDUR", "POST", GUIDANCE + "/exams/layouts", data=dict(payload=json.dumps(LAYOUT)),
                                     files=dict(file=("a.csv", csv_file(["Ad", "TYT D", "TYT Y", "TYT B"], ["Deniz Ogrenci", 5, 1, 4])))))["id"]
        own["upload_id"] = (await do("MUDUR", "GET", GUIDANCE + "/exams/uploads"))[-1]["id"]
        own["risk_id"] = (await do("MUDUR", "GET", GUIDANCE + "/risks"))[0]["id"]
        await do("OGRENCI", "POST", "/my-exams/", json=dict(title="Kendi denemem", exam_date="2024-01-01",
                 topics=[dict(topic="Fizik", correct=5, wrong=1, blank=0)]))
        draft = dict(student_id=student, tags=["Odaklanma"], body="Derse katılımı arttı.")
        for name in ("note_id", "returned"):
            own[name] = (await do("OGRETMEN", "POST", "/teacher-notes/", json=draft))["id"]
        await do("MUDUR", "POST", f"/teacher-notes/{own['note_id']}/approve", json=dict(version=1))
        await do("MUDUR", "POST", f"/teacher-notes/{own['returned']}/return", json=dict(version=1, reason="Eksik"))
        contract = await do("MUDUR", "POST", FINANCE + "/contracts", json=dict(
            student_id=student, total_amount="900.00", installment_count=3, first_due_date=datetime.now(APP_TZ).date().isoformat()))
        *_, paid = contract["installments"]  # The first one stays unpaid and is due today, so a reminder is written as well.
        await do("MUDUR", "POST", FINANCE + "/cash/counts", json=dict(previous=0, counted=5))
        await do("MUDUR", "POST", f"{FINANCE}/installments/{paid['id']}/manual-pay", json=dict(
            payment_method="CASH", request_id=own.setdefault("request_id", str(uuid4()))))
        await do("MUDUR", "POST", FINANCE + "/cash/counts", json=dict(previous=1, expected=305, counted=305))
        own["installment_id"] = paid["id"]
        own["payment_id"] = (await do("MUDUR", "GET", FINANCE + "/contracts"))[0]["installments"][-1]["payments"][0]["id"]
        image = BytesIO()
        Image.new("RGB", (4, 4), "teal").save(image, format="PNG")
        own["key"] = (await do("MUDUR", "PUT", "/tenants/me/logo", files=dict(file=("a.png", image.getvalue(), "image/png"))))["logo"]
        own["notification_id"] = (await do("VELI", "GET", "/notifications/"))[0]["id"]
        consent = dict(title="Fotoğraf", text="Fotoğrafımın paylaşılmasına izin veriyorum.")
        own["consent"] = (await do("MUDUR", "POST", "/consents/", json=consent))[0]["key"]
        await do("VELI", "PUT", f"/consents/{own['consent']}/answer", json=dict(student_id=student, given=True))
        own["person_id"] = student
        for kind in ("access", "erase"):
            await do("VELI", "POST", "/data-requests/mine", json=dict(person_id=student, kind=kind))
        own.update({row["kind"]: row["id"] for row in await do("MUDUR", "GET", "/data-requests/")})
        own["device"] = (await do("MUDUR", "GET", "/auth/sessions"))[0]["id"]
        await do("MUDUR", "PUT", f"/users/{student}/emergency-contact", json=dict(name="Deniz Yakın", phone="0555 000 00 00"))

    async def read(self):
        """Every row of this institution, table by table."""
        await scope(self.conn, self.tenant)
        found = {table: sorted(await self.conn.scalars(text(
            f"SELECT t::text FROM public.{table} t WHERE {'id' if table == 'tenants' else 'tenant_id'} = :t"), dict(t=self.tenant)))
            for table in ROWS}
        await scope(self.conn, None)
        return found

    async def ids(self):
        return {found for rows in (await self.read()).values() for row in rows for found in ANY_ID.findall(row)}


@pytest_asyncio.fixture
async def street(monkeypatch, pdf_store):
    """Opens houses on demand and records every push that would leave the server."""
    sent = []

    async def push(tokens, title, body, data=None):
        sent.append((tokens, title, body, data))

    monkeypatch.setattr(notification_service, "send_push_notification", push)
    finance_reminders.last_scan.clear()
    async with account_fixture(monkeypatch) as (_, conn, _, password, _, _):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            async def build(code):
                house = House(api, conn, code, password)
                await house.open()
                await house.fill()
                return house
            yield build, sent, pdf_store
    finance_reminders.last_scan.clear()


# The value of a parameter when it is not an id.
PLAIN = dict(day=DAY, start=DAY, starts_on=NEXT_LESSON, days=7, extension="csv", q="ikiz", number="0", count_number="2", start_datetime=f"{DAY}T11:00:00+03:00",
             end_datetime=f"{DAY}T12:00:00+03:00", expected_start=f"{DAY}T09:00:00+03:00")
# {user_id} is a student in most operations. These are about staff.
STAFF = {"/users/{user_id}/scope", "/users/{user_id}/role", "/users/{user_id}/second-step", "/users/{user_id}/sessions"}


def address(path, operation, own):
    """The address and query of one operation, built from own. Ids that it takes are remembered in own.used."""
    names = {"user_id": "teacher_id"} if path in STAFF else {"session_id": "device"} if path.startswith("/auth/") else \
        {"key": "consent"} if path.startswith("/consents/") else \
        {"key": "access" if path.endswith("/copy") else "erase"} if path.startswith("/data-requests/") else \
        {"note_id": "returned"} if path == "/teacher-notes/{note_id}" else {}  # Only a returned note can be written again.
    query, filled, plain = {}, path, PLAIN | (dict(day=NEXT_LESSON) if "/days/" in path else {})
    for item in operation.get("parameters", ()):
        name = item["name"]
        identity = '"uuid"' in json.dumps(item["schema"])
        if item["in"] == "path":
            filled = filled.replace("{" + name + "}", plain[name] if name in plain else own[names.get(name, name)])
        elif identity or item.get("required"):
            query[name] = own[names.get(name, name)] if identity else plain[name]
    return filled, query


# A class of the other institution looks like a class without students, its request like one that was never sent.
EMPTY = {("/study-sessions/assign", "classroom_id", 422), ("/homeworks/", "classroom_id", 400),
         (FINANCE + "/installments/{installment_id}/manual-pay", "request_id", 409)}
TOPICS = [dict(topic="Fizik", correct=5, wrong=1, blank=0)]
SLOT = interval(DAY, "13:00", "14:00")
NOTE = dict(tags=["Odaklanma"], body="Not")
TODAY = datetime.now(APP_TZ).date().isoformat()
# What each writing operation is sent. Operations without an id anywhere are not listed, they cannot name a record.
BODIES = {
    ("post", FINANCE + "/contracts"): [lambda o: dict(student_id=o["student_id"], total_amount=100, installment_count=1,
                                                      first_due_date=DAY)],
    ("post", FINANCE + "/installments/{installment_id}/manual-pay"): [lambda o: dict(payment_method="CASH", request_id=o["request_id"])],
    ("post", FINANCE + "/installments/{installment_id}/take-back"): [lambda o: dict(payment_id=o["payment_id"], reason="Yanlış kayıt")],
    ("patch", GUIDANCE + "/risks/{risk_id}/resolve"): [lambda o: dict(note="Görüşüldü")],
    ("post", GUIDANCE + "/exams/uploads/{upload_id}/take-back"): [lambda o: dict(reason="Yanlış dosya")],
    ("post", GUIDANCE + "/exams/{student_id}/plan"): [lambda o: dict(topic="Fizik", kind="study")],
    ("post", GUIDANCE + "/exams/plans/{plan_id}/close"): [lambda o: dict(outcome="done")],
    ("post", GUIDANCE + "/exams"): [lambda o: dict(student_id=o["student_id"], title="Deneme", exam_date=DAY, topics=TOPICS)],
    ("post", "/users/"): [lambda o: dict(email="yeni@example.com", password="Uzun-Parola-1", first_name="Yeni", last_name="Kişi",
                                         role="OGRENCI", classroom_id=o["classroom_id"])],
    ("put", "/users/{user_id}/scope"): [lambda o: dict(student_ids=[o["student_id"]], classroom_ids=[o["classroom_id"]])],
    ("patch", "/users/{user_id}/role"): [lambda o: dict(role="OGRENCI_KOCU")],
    ("post", "/users/link-parent"): [lambda o: dict(student_id=o["student_id"], parent_id=o["parent_id"], confirmed=True)],
    ("patch", "/users/{user_id}/parents/{parent_id}"): [lambda o: dict(relation="anne")],
    ("put", "/users/{user_id}/emergency-contact"): [lambda o: dict(name="Başka", phone="0555 000 00 01")],
    ("put", "/users/{user_id}/student-number"): [lambda o: dict(number="1")],
    ("post", "/study-sessions/book"): [lambda o: dict(teacher_id=o["teacher_id"], classroom_id=o["classroom_id"], subject="Fen",
                                                      **interval("2030-06-03", "13:00", "14:00"))],
    ("post", "/study-sessions/assign"): [
        lambda o: dict(teacher_id=o["teacher_id"], classroom_id=o["classroom_id"], student_id=o["student_id"], subject="Fen", **SLOT),
        lambda o: dict(teacher_id=o["teacher_id"], student_ids=[o["student_id"], o["sibling"]], subject="Fen", **SLOT),
        lambda o: dict(teacher_id=o["teacher_id"], target_classroom_id=o["classroom_id"], subject="Fen", **SLOT)],
    ("patch", "/study-sessions/{session_id}/move"): [lambda o: dict(expected_start=PLAIN["expected_start"],
                                                                    start_datetime=PLAIN["start_datetime"])],
    ("patch", "/study-sessions/{session_id}/attendance"): [lambda o: dict(status="COMPLETED")],
    ("put", "/study-sessions/{session_id}/attendance"): [lambda o: dict(student_id=o["student_id"], status="present")],
    ("put", "/study-sessions/attendance"): [lambda o: [dict(session_id=o["session_id"], student_id=o["student_id"], status="present")]],
    ("put", "/class-schedules/attendance"): [lambda o: [dict(lesson_id=o["lesson_id"], day=LESSON_DAY, student_id=o["student_id"],
                                                             status="present")]],
    ("put", "/class-schedules/{lesson_id}/days/{day}"): [lambda o: dict(action="change", teacher_id=o["teacher_id"])],
    ("post", "/calls/{task_id}/results"): [lambda o: dict(result="reached", text="Görüşüldü")],
    ("put", "/calls/{task_id}/assignee"): [lambda o: dict(staff_id=o["staff_id"])],
    ("post", "/study-sessions/waiting"): [lambda o: dict(teacher_id=o["teacher_id"], subject="Fen", start_datetime=f"{FREE_DAY}T16:00:00+03:00")],
    ("put", "/class-schedules/draft"): [lambda o: dict(version=1, lessons=[dict(
        lesson_id=o["lesson_id"], teacher_id=o["teacher_id"], classroom_id=o["classroom_id"], subject="Fen", day_of_week=1,
        start_time="09:00", end_time="10:00")])],
    ("post", "/availability/"): [lambda o: dict(teacher_id=o["teacher_id"], day_of_week=3, start_time="09:00", end_time="10:00")],
    ("post", "/holidays/teacher-leaves"): [lambda o: dict(teacher_id=o["teacher_id"], **interval("2031-03-03"))],
    ("post", "/class-schedules/"): [lambda o: dict(teacher_id=o["teacher_id"], classroom_id=o["classroom_id"], subject="Fen",
                                                   day_of_week=4, start_time="09:00", end_time="10:00")],
    ("post", "/homeworks/"): [
        lambda o: dict(title="Ödev", description="Oku", due_date="2030-04-05T18:00:00+03:00", student_ids=[o["student_id"]]),
        lambda o: dict(title="Ödev", description="Oku", due_date="2030-04-05T18:00:00+03:00", classroom_id=o["classroom_id"])],
    ("patch", "/homeworks/submissions/{submission_id}"): [lambda o: dict(status="MISSING")],
    ("put", "/consents/{key}/answer"): [lambda o: dict(student_id=o["student_id"], given=False)],
    ("post", "/data-requests/"): [lambda o: dict(person_id=o["person_id"], kind="object", detail="Yazılı başvuru", received_on=TODAY)],
    ("post", "/data-requests/mine"): [lambda o: dict(person_id=o["person_id"], kind="object", detail="İtiraz ediyorum")],
    ("put", "/data-requests/{key}/identity"): [lambda o: dict(how="document")],
    ("put", "/data-requests/{key}/conclusion"): [lambda o: dict(accepted=False, answer="Kabul edilmedi.")],
    ("post", "/enrolments/students/{student_id}"): [lambda o: dict(kind="leave", on_date=TODAY)],
    ("put", "/papers/students/{student_id}/{kind}"): [lambda o: dict(state="received")],
    ("post", "/users/students/term"): [lambda o: dict(student_ids=[o["student_id"]], action="continue", classroom_id=o["classroom_id"])],
    ("post", "/users/students/term/preview"): [lambda o: dict(student_ids=[o["student_id"]], action="continue", classroom_id=o["classroom_id"])],
    ("put", "/candidates/{candidate_id}"): [lambda o: CANDIDATE],
    ("post", "/candidates/{candidate_id}/steps"): [lambda o: dict(kind="call", text="Arandı")],
    ("put", "/candidates/{candidate_id}/permissions"): [lambda o: dict(call=True, message=False, email=False, how="verbal")],
    ("post", "/candidates/{candidate_id}/lost"): [lambda o: dict(reason="Vazgeçti")],
    ("post", "/candidates/{candidate_id}/register"): [lambda o: dict(email="aday@example.com", classroom_id=o["classroom_id"])],
    ("put", "/enrolments/{file_id}/date"): [lambda o: dict(on_date=TODAY)],
    ("put", "/enrolments/{file_id}/steps/{number}"): [lambda o: dict(state="done")],
    ("post", "/teacher-notes/"): [lambda o: dict(NOTE, student_id=o["student_id"])],
    ("put", "/teacher-notes/{note_id}"): [lambda o: dict(NOTE, student_id=o["student_id"])],
    ("put", "/teacher-notes/{note_id}/text"): [lambda o: dict(NOTE, version=1)],
    ("post", "/teacher-notes/{note_id}/approve"): [lambda o: dict(version=1)],
    ("post", "/teacher-notes/{note_id}/return"): [lambda o: dict(version=1, reason="Eksik")],
    ("post", "/teacher-notes/{note_id}/study-request"): [lambda o: dict(start_datetime="2030-06-03T13:00:00+03:00")],
}
# Sent as a form. The ids in "payload" are not visible in the published interface.
FORMS = {
    ("post", GUIDANCE + "/exams/preview"): lambda o: dict(student_id=o["student_id"]),
    ("post", "/homeworks/with-attachment"): lambda o: dict(payload=json.dumps(BODIES["post", "/homeworks/"][0](o))),
}


def id_fields(schema):
    """Names of the fields that hold ids, however deep they are."""
    if ref := schema.get("$ref"):
        return id_fields(app.openapi()["components"]["schemas"][ref.rsplit("/", 1)[1]])
    found = set().union(*(id_fields(option) for option in schema.get("anyOf", ())), id_fields(schema["items"]) if "items" in schema else ())
    for name, field in schema.get("properties", {}).items():
        found |= {name} if '"uuid"' in json.dumps(field) else id_fields(field)
    return found


def sent_ids(body):
    """The same names in a body that is sent."""
    found = set()
    for row in body if isinstance(body, list) else [body]:
        for name, value in row.items():
            deep = isinstance(value, list) and value and isinstance(value[0], dict)
            found |= sent_ids(value) if deep else {name} if ANY_ID.search(json.dumps(value)) else set()
    return found


def requests(method, path, operation):
    """Each way to call the operation, as a function of the records it should name."""
    content = operation.get("requestBody", {}).get("content", {})
    if "multipart/form-data" in content:
        form = FORMS.get((method, path), lambda o: {})
        return [lambda o: dict(data=form(o), files=pdf_file())]
    if not content:
        return [lambda o: {}]
    bodies = BODIES.get((method, path), ())
    wanted = id_fields(content["application/json"]["schema"])
    own = Own({name: str(uuid4()) for name in ("student_id", "parent_id", "teacher_id", "classroom_id", "session_id", "sibling", "person_id",
                                            "lesson_id", "payment_id", "request_id", "staff_id")})
    sent = [body(own) for body in bodies]
    named = set().union(*map(sent_ids, sent))
    assert named == wanted, f"{method} {path}: add a body with {wanted - named} to BODIES"
    return [lambda o, body=body: dict(json=body(o)) for body in bodies] or [lambda o: dict(json={})]


async def read_all(house):
    """Every reading operation as every role, with the institution's own records."""
    answers = {}
    for (method, path), operation in operations().items():
        if method == "get":
            filled, query = address(path, operation, house.own)
            for role, key in house.keys.items():
                app.state.limiter.reset()
                answers[path, role] = await house.api.get(filled, params=query, headers=key)
    return answers


async def test_a_twin_changes_no_answer(street):
    """Lists, searches, totals, files and downloads stay the same when the twin opens, and never hold one of its ids."""
    build, sent, _ = street
    first = await build("ikiz-a")
    alone = await read_all(first)
    silent = {path for path, _ in alone} - {path for (path, _), answer in alone.items() if answer.status_code == 200}
    assert not silent, f"Nobody could read these, so they prove nothing: {silent}"
    pushed = len(sent)
    assert pushed and all(token.startswith("ikiz-a ") for tokens, *_ in sent for token in tokens)
    second = await build("ikiz-b")
    assert len(sent) == 2 * pushed and all(token.startswith("ikiz-b ") for tokens, *_ in sent[pushed:] for token in tokens)
    foreign = await second.ids() - await first.ids()
    assert len(foreign) > 40
    together = await read_all(first)
    for (path, role), answer in together.items():
        before = alone[path, role]
        assert answer.status_code == before.status_code, (path, role)
        assert not foreign & set(ANY_ID.findall(answer.text)), (path, role)
        if path not in MOVING:
            assert answer.content == before.content, (path, role)


async def test_the_twins_ids_open_and_change_nothing(street):
    """Every id an operation takes is replaced by the twin's, one at a time, as every role."""
    build, _, files = street
    first, second = await build("ikiz-a"), await build("ikiz-b")
    foreign = await second.ids() - await first.ids()
    rows, stored = await second.read(), {path: path.read_bytes() for path in files.rglob("*") if path.is_file()}
    assert all(rows.values()), "Every table holds something of the twin."
    tried = 0
    for (method, path), operation in operations().items():
        for request in requests(method, path, operation):
            first.own.used.clear()
            address(path, operation, first.own)
            request(first.own)
            for name in sorted(first.own.used):
                reached = False
                for role, key in first.keys.items():
                    answers = []
                    twins = dict.get(second.own, name)
                    for value in (twins, str(uuid4())[:len(twins)]):  # The key of a paper is shorter than an id.
                        mixed = Own(first.own, **{name: value})
                        filled, query = address(path, operation, mixed)
                        app.state.limiter.reset()
                        answer = await first.api.request(method, filled, params=query, headers=key, **request(mixed))
                        answers.append((answer.status_code, answer.text.replace(value, "the id that was asked")))
                    (status, answer), invented = answers
                    where = (method, path, name, role, status, answer[:200])
                    assert (status, answer) == invented, where  # Not even that the record exists.
                    assert not foreign & set(ANY_ID.findall(answer)), where
                    assert status in (403, 404) or method == "get" and status == 200 or (path, name, status) in EMPTY, where
                    reached |= "Gerekli rol" not in answer
                    tried += 1
                assert reached, (method, path, name, "every role was stopped before its records were looked at")
    assert tried > 400
    assert await second.read() == rows
    assert {path: path.read_bytes() for path in files.rglob("*") if path.is_file()} == stored


async def test_what_one_institution_does_to_itself_stays_there(street):
    """Background reminders, bulk reading, ended sessions, a closed account and deleted files."""
    build, sent, files = street
    first, second = await build("ikiz-a"), await build("ikiz-b")
    rows, stored = await second.read(), {path for path in files.rglob("*") if path.is_file()}
    own, do = first.own, first.do
    sent.clear()
    foreign = await second.ids() - await first.ids()

    async with database.AsyncSessionLocal() as db:
        await database.bind_tenant(db, UUID(first.tenant))
        assert await finance_reminders.scan(db, UUID(first.tenant), datetime.now(APP_TZ).date() + timedelta(days=400)) > 0
        await db.commit()
    upload = dict(files=dict(file=("a.csv", csv_file(["Öğrenci Adı Soyadı", *HEADER], ["Deniz Ogrenci", "Fizik", "Optik", 4, 2, 1, 50]))))
    preview = await do("MUDUR", "POST", GUIDANCE + "/exams/bulk/preview", **upload)
    assert [row["status"] for row in preview["entries"]] == ["matched"] and not foreign & set(ANY_ID.findall(json.dumps(preview)))
    await do("OGRETMEN", "PATCH", f"/homeworks/submissions/{own['submission_id']}", json=dict(status="MISSING"))
    await do("OGRETMEN", "DELETE", f"/homeworks/{own['homework_id']}/attachment")
    await do("MUDUR", "DELETE", "/tenants/me/logo")
    await do("MUDUR", "DELETE", f"/users/{own['user_id']}/parents/{own['parent_id']}")
    await do("MUDUR", "DELETE", f"/users/{own['teacher_id']}/sessions")
    await do("MUDUR", "DELETE", f"/users/{own['user_id']}")
    await do("MUDUR", "PATCH", "/tenants/me/visibility", json=dict(search_visible=False))
    assert sent and all(token.startswith("ikiz-a ") for tokens, *_ in sent for token in tokens)

    assert await second.read() == rows
    assert len(stored - {path for path in files.rglob("*") if path.is_file()}) == 2  # Only its own homework sheet and logo.
    for role, key in second.keys.items():
        assert (await second.api.get("/users/me", headers=key)).json()["id"] == second.people[role]
    for role, status in (("OGRETMEN", 401), ("OGRENCI", 401), ("MUDUR", 200)):
        assert (await first.api.get("/users/me", headers=first.keys[role])).status_code == status


async def test_the_same_address_and_password_open_only_the_named_institution(street):
    build, _, _ = street
    first, second = await build("ikiz-a"), await build("ikiz-b")
    account = dict(email="mudur@example.com", password=first.password)
    app.state.limiter.reset()
    unnamed = await first.api.post("/auth/login", json=account)
    assert unnamed.status_code >= 400 and "access_token" not in unnamed.text and "ikiz" not in unnamed.text
    for house, other in ((first, second), (second, first)):
        key = house.keys["MUDUR"]
        assert (await house.api.get("/users/me", headers=key)).json()["id"] == house.people["MUDUR"]
        crossed = await house.api.get("/users/", headers=key | {"X-Tenant-ID": other.tenant})
        assert crossed.status_code == 403 and not await other.ids() & set(ANY_ID.findall(crossed.text))
