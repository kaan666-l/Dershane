"""The documented API and the bodies it really sends. A new operation must be added to the inventory below."""
import json
import re
from datetime import datetime, timezone
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi import routing
from fastapi.encoders import jsonable_encoder
from PIL import Image
from pydantic import TypeAdapter

from backend.app.main import app
from backend.app.schemas.responses import CSV, PDF, XLSX, InvalidRequest, Problem, Timestamp
from backend.app.services import notification_service
from backend.app.services.study_calendar import ISTANBUL
from backend.app.tests.test_attendance_accounts import open_push
from backend.app.tests.test_calendar_portal import interval, pdf_file, pdf_store, portal, reassign
from backend.app.tests.test_manager_calendar import add_room, assign, open_day

FINANCE = "/api/v1/finance"
GUIDANCE = "/api/v1/guidance"
SETTINGS = "/tenants/me/settings"
IMAGES = {"image/png", "image/jpeg", "image/webp"}

OPERATIONS = 224
EMPTY = {
    ("delete", "/auth/sessions"), ("delete", "/auth/sessions/{session_id}"),
    ("post", "/auth/second-step/disable"), ("delete", "/users/{user_id}/second-step"),
    ("delete", "/users/{user_id}/sessions"),
    ("post", "/auth/logout"), ("post", "/auth/reset-password"), ("post", "/auth/verify-email"),
    ("delete", "/availability/{record_id}"), ("delete", "/class-schedules/{lesson_id}"),
    ("put", "/class-schedules/{lesson_id}/days/{day}"), ("delete", "/class-schedules/{lesson_id}/days/{day}"),
    ("delete", "/class-schedules/draft"), ("delete", GUIDANCE + "/exams/layouts/{layout_id}"), ("post", "/study-sessions/waiting"), ("delete", "/study-sessions/waiting/{wait_id}"),
    ("delete", "/holidays/{holiday_id}"), ("delete", "/holidays/teacher-leaves/{leave_id}"),
    ("delete", "/users/{user_id}"), ("patch", "/users/{user_id}/reactivate"),
    ("patch", "/users/{user_id}/parents/{parent_id}"), ("delete", "/users/{user_id}/parents/{parent_id}"),
    ("put", "/users/{user_id}/emergency-contact"), ("put", "/users/{user_id}/student-number"), ("delete", "/consents/{key}"), ("delete", "/data-requests/expired/{person_id}"),
    ("delete", "/enrolments/{file_id}"), ("delete", "/candidates/{candidate_id}"),
}
FILES = {
    "/users/students/export": {CSV, XLSX},
    GUIDANCE + "/exams/template": {CSV, XLSX},
    GUIDANCE + "/exams/bulk-template": {CSV, XLSX},
    "/my-exams/template": {CSV, XLSX},
    "/data-requests/{key}/copy": {XLSX},
    "/homeworks/{homework_id}/attachment": {PDF},
    "/homeworks/submissions/{submission_id}/file": {PDF},
    "/papers/{paper_id}/file": {PDF},
    "/tenants/me/logo/{key}": IMAGES,
}
CLOSED = {("post", FINANCE + "/pay-installment/{installment_id}"), ("post", FINANCE + "/webhook/payment-callback")}
ACCEPTED = {("post", "/auth/forgot-password"), ("post", "/auth/request-verification")}
CREATED = {("post", path) for path in (
    "/auth/register", "/users/", "/users/students/import", "/users/link-parent", "/study-sessions/book",
    "/study-sessions/assign", "/study-sessions/waiting/{wait_id}/accept", "/availability/", "/availability/upload-document/{teacher_id}", "/holidays/",
    "/holidays/teacher-leaves", "/notifications/device-token", "/class-schedules/", "/class-schedules/draft", "/classrooms/", "/homeworks/",
    "/homeworks/with-attachment", "/my-exams/", "/teacher-notes/", "/teacher-notes/{note_id}/study-request", "/consents/",
    "/data-requests/", "/data-requests/mine", "/enrolments/students/{student_id}", "/users/{user_id}/login-code",
    "/candidates/", "/candidates/{candidate_id}/register",
    FINANCE + "/contracts", FINANCE + "/cash/counts", GUIDANCE + "/exams", GUIDANCE + "/exams/bulk", GUIDANCE + "/exams/layouts",
    GUIDANCE + "/exams/{student_id}/plan",
)}
UPLOADS = {("post", "/users/students/import"), ("post", "/users/students/import/preview"), ("put", "/tenants/me/logo"), ("post", "/my-exams/preview"),
           ("post", "/availability/upload-document/{teacher_id}"), ("post", "/homeworks/with-attachment"),
           ("put", "/homeworks/{homework_id}/attachment"), ("put", "/homeworks/submissions/{submission_id}/file"), ("put", "/papers/students/{student_id}/{kind}/file"),
           ("post", GUIDANCE + "/exams/preview"), ("post", GUIDANCE + "/exams/bulk/preview"), ("post", GUIDANCE + "/exams/bulk"),
           ("post", GUIDANCE + "/exams/bulk/columns"), ("post", GUIDANCE + "/exams/layouts")}
LIMITED = UPLOADS | {("get", "/"), ("get", "/auth/institutions"), ("post", "/tenants/me/test-email")} | {
    ("post", "/auth/" + name) for name in (
        "register", "login", "refresh", "forgot-password", "password-reset/verify", "reset-password",
        "request-verification", "verify-email", "second-step/start", "second-step/confirm", "second-step/recovery-codes",
        "second-step/disable")}


def operations():
    """Every operation once. test_api_versions.py compares the /api/v1 copies with these root addresses."""
    paths = app.openapi()["paths"]
    copies = {"/api/v1" + path for path in paths}
    return {(method, path): operation for path, methods in paths.items() if path not in copies
            for method, operation in methods.items()}


def body_schema(operation, status, kind="application/json"):
    return operation["responses"][status]["content"][kind]["schema"]


def walk(schema, names, seen):
    """Follow a schema to its scalars. An object without named fields or an empty schema fails."""
    if ref := schema.get("$ref"):
        name = ref.rsplit("/", 1)[1]
        if name not in seen:
            seen.add(name)
            walk(app.openapi()["components"]["schemas"][name], names, seen)
        return
    if options := schema.get("anyOf"):
        for option in options:
            walk(option, names, seen)
        return
    assert schema.get("type"), schema
    if schema["type"] == "object":
        assert schema.get("properties") and not schema.get("additionalProperties"), schema
        for name, field in schema["properties"].items():
            names.add(name)
            walk(field, names, seen)
    elif schema["type"] == "array":
        walk(schema["items"], names, seen)


def test_every_operation_documents_its_success():
    found = operations()
    assert len(found) == OPERATIONS
    assert EMPTY | CLOSED | ACCEPTED | CREATED | LIMITED | {("get", path) for path in FILES} <= found.keys()
    for key, operation in found.items():
        success = {code: entry for code, entry in operation["responses"].items() if code.startswith("2")}
        if key in CLOSED:
            assert not success and body_schema(operation, "503"), key
            continue
        expected = "204" if key in EMPTY else "202" if key in ACCEPTED else "201" if key in CREATED else "200"
        assert set(success) == {expected}, key
        content = success[expected].get("content", {})
        if key in EMPTY:
            assert not content, key
        elif key[0] == "get" and key[1] in FILES:
            assert set(content) == FILES[key[1]], key
            assert all(entry["schema"] == {"type": "string", "format": "binary"} for entry in content.values()), key
        else:
            kinds = {"application/json", CSV} if key == ("get", "/users/audit") else {"application/json"}
            assert set(content) == kinds, key
            names = set()
            walk(content["application/json"]["schema"], names, set())
            assert not names & {"password", "password_hash", "smtp_password", "tc_no", "tc_no_hash"}, key
            assert ("access_token" in names) == (key[1] in ("/auth/login", "/auth/refresh")), key
            assert ("reset_token" in names) == (key[1] == "/auth/password-reset/verify"), key


def test_errors_are_documented_where_they_happen():
    found = operations()
    for key, operation in found.items():
        codes = operation["responses"].keys()
        if operation.get("security"):
            assert "401" in codes and ("403" in codes or key[1].startswith("/auth/")), key
        assert ("429" in codes) == (key in LIMITED), key
        for code in codes - {"422"}:
            if code[0] in "45":
                assert body_schema(operation, code) == {"$ref": "#/components/schemas/Problem"}, (key, code)
    assert found["post", FINANCE + "/webhook/payment-callback"]["responses"].keys() == {"503"}
    assert "422" not in found["get", "/users/me"]["responses"]

    fields = body_schema(found["post", "/auth/login"], "422")
    assert fields == {"$ref": "#/components/schemas/HTTPValidationError"}
    for key in (("patch", SETTINGS), ("get", "/class-schedules/"), ("post", "/study-sessions/assign")):
        assert body_schema(found[key], "422") == {"$ref": "#/components/schemas/InvalidRequest"}
    detail = app.openapi()["components"]["schemas"]["InvalidRequest"]["properties"]["detail"]
    assert {option["type"] for option in detail["anyOf"]} == {"array", "string"}


def test_alternative_and_empty_bodies_are_documented():
    found = operations()
    openings = body_schema(found["get", "/availability/openings"], "200")
    assert [option.get("type", "object") for option in openings["anyOf"]] == ["array", "object"]
    assert body_schema(found["post", "/auth/request-verification"], "202")["type"] == "null"
    assert body_schema(found["get", "/users/audit"], "200", CSV) == {"type": "string", "format": "binary"}


def test_pagination_limits_are_documented():
    for path in ("/notifications/", "/teacher-notes/mine", "/teacher-notes/review"):
        params = {p["name"]: p for p in operations()["get", path]["parameters"]}
        limit, offset = params["limit"], params["offset"]
        assert not limit["required"] and not offset["required"]
        assert [limit["schema"][key] for key in ("minimum", "maximum", "default")] == [1, 100, 50]
        assert [offset["schema"][key] for key in ("minimum", "default")] == [0, 0] and "maximum" not in offset["schema"]


def test_timestamps_keep_their_offset():
    adapter = TypeAdapter(Timestamp)
    moment = datetime(2024, 6, 3, 6, tzinfo=timezone.utc)
    assert adapter.dump_json(moment) == b'"2024-06-03T06:00:00+00:00"'
    assert adapter.dump_json(moment.astimezone(ISTANBUL)) == b'"2024-06-03T09:00:00+03:00"'
    assert adapter.json_schema(mode="serialization") == {"type": "string", "format": "date-time"}


@pytest.fixture
def same(monkeypatch):
    """Send a request and compare the body with the plain encoding of what the endpoint returned.

    That encoding is what clients received before the endpoint had a response model.
    """
    returned = []
    original = routing.serialize_response

    async def remember(**options):
        returned.append(options["response_content"])
        return await original(**options)

    monkeypatch.setattr(routing, "serialize_response", remember)

    async def request(api, method, url, status=200, **options):
        returned.clear()
        response = await api.request(method, url, **options)
        assert response.status_code == status, response.text
        assert response.headers["content-type"] == "application/json"
        body = response.json()
        assert body == jsonable_encoder(returned.pop()), url
        return body

    return request


@pytest.mark.asyncio
async def test_calendar_bodies_are_unchanged(portal, same):
    api, login, ids, _ = portal
    day, room = "2024-06-03", await add_room(api, "A")  # Monday
    lesson = dict(teacher_id=ids[4], classroom_id=room, subject="Kimya", day_of_week=0, start_time="17:00", end_time="18:00")
    created = await same(api, "POST", "/class-schedules/", 201, json=lesson)
    row, = await same(api, "GET", "/class-schedules/")
    assert row == dict(lesson, id=created["id"], classroom="A", teacher="Account 4 Test",
                       start_time="17:00:00", end_time="18:00:00", starts_on=None, ends_on=None)

    holiday = dict(name="Gezi", **interval("2024-06-05"))
    assert (await same(api, "POST", "/holidays/", 201, json=holiday))["holiday_name"] == "Gezi"
    leave = dict(teacher_id=ids[0], **interval("2024-06-06"))
    await same(api, "POST", "/holidays/teacher-leaves", 201, json=leave)
    entries = await same(api, "GET", "/holidays/")
    assert entries["holidays"][0]["start_datetime"] == "2024-06-05T06:00:00+00:00"
    assert entries["leaves"][0]["reason"] is None

    single = dict(teacher_id=ids[0], student_id=ids[2], subject="Fen", notes="Optik", **interval(day))
    assert (await same(api, "POST", "/study-sessions/assign", 201, json=single))["student_count"] == 1
    await assign(api, teacher_id=ids[4], student_ids=[ids[2], ids[6]], classroom_id=room, **interval(day, "11:00", "12:00"))
    view = await same(api, "GET", "/study-sessions/calendar", params=dict(start=day))
    assert [(i["kind"], i["start"], i["people"]) for i in view["items"]] == [
        ("session", "09:00", 1), ("session", "11:00", 2), ("lesson", "17:00", 0)]
    assert view["items"][0]["start_datetime"] == "2024-06-03T09:00:00+03:00" and view["hours"] is None
    hours = dict(days=[0, 1, 2, 3, 4, 5, 6], start="08:00", end="20:00")
    assert (await api.patch(SETTINGS, json=dict(hours=hours))).status_code == 200
    assert (await same(api, "GET", "/study-sessions/calendar", params=dict(start=day)))["hours"] == hours
    options = await same(api, "GET", "/study-sessions/assignment-options")
    assert len(options["students"]) == 3 and options["students"][0]["classroom_id"] is None
    schedule = await same(api, "GET", "/study-sessions/schedule")
    assert [(s["classroom_name"], s["notes"]) for s in schedule] == [("A", None), (None, "Optik")]
    assert schedule[1]["start_datetime"] == "2024-06-03T06:00:00+00:00"

    free = dict(teacher_id=ids[0], day=day)
    slots = await same(api, "GET", "/availability/openings", params=free)
    assert slots[0] == dict(day=day, start="08:00", end="09:00")
    assert await same(api, "GET", "/availability/openings", params=dict(free, include_settings=True)) == dict(
        slots=slots, working_hours_configured=True)
    for hour, blocked in (("09:00", True), ("12:00", False)):
        check = dict(teacher_id=ids[0], **interval(day, hour, "13:00"))
        assert bool((await same(api, "GET", "/availability/check", params=check))["blocked_reason"]) == blocked

    await login(3)
    child = await same(api, "GET", "/parent/child-sessions/" + ids[2])
    assert child["student_id"] == ids[2]
    assert [(s["title"], s["status"], s["attendance_status"]) for s in child["sessions"]] == [
        ("Grup Etüdü", "CONFIRMED", None), ("Birebir Etüt", "CONFIRMED", None)]

    await login(2)
    assert len(await same(api, "GET", "/availability/teachers")) == 2
    booking = dict(teacher_id=ids[0], subject="Fizik", **interval(open_day()))
    assert (await api.post("/study-sessions/book", json=booking)).status_code == 201

    await login(1)
    await reassign(api, ids[4], "OGRENCI_KOCU")
    overview = await same(api, "GET", "/dashboard/")
    assert overview["updated_at"].endswith("+03:00") and len(overview["trend"]) == 7
    assert overview["pending"]["latest"][0]["created_at"].endswith("+00:00")
    assert await same(api, "GET", "/dashboard/live") == overview["live"]
    removed = await api.delete("/class-schedules/" + created["id"])
    assert removed.status_code == 204 and removed.content == b""

    await login(4)
    request, = await same(api, "GET", "/study-sessions/requests")
    assert request["student"] == "Account 2 Test" and "created_at" not in request


@pytest.mark.asyncio
async def test_institution_and_user_bodies_are_unchanged(portal, same, pdf_store):
    api, login, ids, conn = portal
    assert await same(api, "GET", "/") == {
        "status": "ok", "message": "Dershane SaaS API zırhlı bir şekilde çalışıyor."}
    settings = await same(api, "GET", SETTINGS)
    assert settings["logo"] is None and settings["identity"]["contact"] is None
    assert (await same(api, "PATCH", SETTINGS, json=dict(rules=dict(minutes=60))))["rules"]["minutes"] == 60
    image = BytesIO()
    Image.new("RGB", (4, 4), "teal").save(image, format="PNG")
    logo = await same(api, "PUT", "/tenants/me/logo", files={"file": ("a.png", image.getvalue(), "image/png")})
    served = await api.get("/tenants/me/logo/" + logo["logo"])
    assert served.status_code == 200 and served.headers["content-type"] in IMAGES
    assert (await same(api, "GET", "/tenants/me/usage"))["files"] == 1
    assert (await same(api, "GET", "/tenants/me/deliveries"))["push"] == "closed"
    assert await same(api, "DELETE", "/tenants/me/logo") == {"logo": None}
    link = dict(student_id=ids[6], parent_id=ids[3], confirmed=True)
    assert set(await same(api, "POST", "/users/link-parent", 201, json=link)) == {"message"}
    row = "Ad;Soyad;E-posta;Sınıf\nDeniz;Örnek;" + f"{uuid4().hex}@example.com" + ";11-B\n"
    assert await same(api, "POST", "/users/students/import", 201,
                      files={"file": ("liste.csv", row.encode("utf-8-sig"))}) == {"created": 1}

    await login(2)
    state = await same(api, "GET", "/users/me/privacy")
    assert state["effective"] is None and state["changed_at"] is None
    choice = dict(version=state["version"], accepted=True)
    assert (await same(api, "POST", "/users/me/privacy", json=choice))["changed_at"].endswith("+00:00")
    await open_push(conn, (await api.get("/users/me")).json()["tenant_id"])
    assert (await same(api, "PATCH", "/users/me/fcm-token", json={"fcm_token": "synthetic"}))["fcm_token"] == "synthetic"
    for _ in range(2):
        token = await same(api, "POST", "/notifications/device-token", 201, json={"fcm_token": "synthetic"})
        assert token["status"] == "success"

    await login(1)
    policy = dict(label="v1.1", notice="Yeni aydınlatma metni", effective="2024-01-01", retention="")
    assert (await same(api, "PATCH", SETTINGS, json=dict(privacy=policy)))["privacy"] == policy
    assert (await same(api, "GET", "/users/me/privacy"))["effective"] == "2024-01-01"
    history = await same(api, "GET", "/users/audit")
    assert {None, state["version"]} <= {entry["version"] for entry in history}
    assert all(entry["created_at"].endswith("+00:00") for entry in history)


@pytest.mark.asyncio
async def test_homework_and_payment_bodies_are_unchanged(portal, same, pdf_store):
    api, login, ids, _ = portal
    contract = dict(student_id=ids[2], total_amount="99.00", installment_count=1, first_due_date="2030-01-12")
    item = (await api.post(FINANCE + "/contracts", json=contract)).json()["installments"][0]["id"]
    for url in ("/pay-installment/" + item, "/webhook/payment-callback"):
        closed = await api.post(FINANCE + url)
        assert closed.status_code == 503 and Problem.model_validate(closed.json(), extra="forbid")
    paid = await same(api, "POST", f"{FINANCE}/installments/{item}/manual-pay", json={"payment_method": "CASH"})
    assert paid["installment_id"] == item

    await login(0)
    task = dict(title="Test", description="Test", due_date="2030-04-05T18:00:00+03:00", student_ids=[ids[2]])
    made = await api.post("/homeworks/with-attachment", data={"payload": json.dumps(task)}, files=pdf_file())
    base = "/homeworks/" + made.json()["id"]
    row, = await same(api, "GET", base + "/submissions")
    assert row["submitted_at"] is None and row["delivery"] is None
    submission = "/homeworks/submissions/" + row["submission_id"]
    await login(2)
    sent = await same(api, "PUT", submission + "/file", files=pdf_file())
    assert sent["submitted_at"].endswith("+00:00") and "student_id" not in sent
    for url in (base + "/attachment", submission + "/file"):
        file = await api.get(url)
        assert file.status_code == 200 and file.headers["content-type"] == PDF and file.content.startswith(b"%PDF-")
    # Bildirimler: tek kayıt ve hepsi.
    inbox = (await api.get("/notifications/")).json()
    assert set(await same(api, "PATCH", f"/notifications/{inbox[0]['id']}/read")) == {"message"}
    assert set(await same(api, "PATCH", "/notifications/read-all")) == {"message"}
    await login(0)
    row, = await same(api, "GET", base + "/submissions")
    assert row["delivery"] == sent["delivery"] and row["submitted_at"] == sent["submitted_at"]
    assert (await same(api, "PATCH", submission, json={"status": "MISSING"}))["new_status"] == "MISSING"


@pytest.mark.asyncio
async def test_public_account_bodies_are_unchanged(portal, same, monkeypatch):
    api, _, _, _ = portal
    sent = []

    async def deliver(*message):
        sent.append(message)

    monkeypatch.setattr(notification_service, "_send_real_email", deliver)
    monkeypatch.setenv("MAIL_USERNAME", "system@example.com")
    monkeypatch.setenv("MAIL_PASSWORD", uuid4().hex)
    email = (await api.get("/users/me")).json()["email"]
    assert await same(api, "POST", "/auth/request-verification", 202) is None
    api.headers.clear()
    code = uuid4().hex
    account = dict(tenant_name="Yeni Kurum", subdomain=code, first_name="Deniz", last_name="Örnek",
                   email=f"{code}@example.com", password=uuid4().hex)
    assert (await same(api, "POST", "/auth/register", 201, json=account))["subdomain"] == code
    assert {"code": code, "name": "Yeni Kurum"} in await same(api, "GET", "/auth/institutions?q=Yeni")
    assert set(await same(api, "POST", "/auth/forgot-password", 202, json={"email": email})) == {"message"}
    assert len(sent) == 2
    reset = dict(email=email, code=sent[1][2].splitlines()[-1])
    assert set(await same(api, "POST", "/auth/password-reset/verify", json=reset)) == {"reset_token"}
    used = await api.post("/auth/password-reset/verify", json=reset)
    assert used.status_code == 400 and Problem.model_validate(used.json(), extra="forbid")


@pytest.mark.asyncio
async def test_downloads_have_a_documented_type(portal):
    api, login, _, _ = portal

    async def check(path, params, kind):
        file = await api.get(path, params=params)
        assert file.status_code == 200 and file.content
        assert file.headers["content-type"].partition(";")[0] == kind
        assert "attachment" in file.headers["content-disposition"]
        assert kind in operations()["get", path]["responses"]["200"]["content"]

    for extension, kind in (("csv", CSV), ("xlsx", XLSX)):
        for path in ("/users/students/export", GUIDANCE + "/exams/template", GUIDANCE + "/exams/bulk-template"):
            await check(path, dict(extension=extension), kind)
    await check("/users/audit", dict(download=True), CSV)
    await login(2)
    for extension, kind in (("csv", CSV), ("xlsx", XLSX)):
        await check("/my-exams/template", dict(extension=extension), kind)


@pytest.mark.asyncio
async def test_error_bodies_match_the_document(portal):
    api, login, _, _ = portal

    async def refused(status, method, url, model=Problem, **options):
        response = await api.request(method, url, **options)
        assert response.status_code == status, response.text
        return model.model_validate(response.json(), extra="forbid").detail

    assert isinstance(await refused(422, "PATCH", SETTINGS, InvalidRequest, json={}), str)
    fields = await refused(422, "PATCH", SETTINGS, InvalidRequest, json=dict(rules=dict(minutes=1)))
    assert [field.loc for field in fields] == [["body", "rules", "minutes"]]
    await refused(404, "PATCH", f"/notifications/{uuid4()}/read")
    await refused(401, "GET", "/dashboard/", headers={"Authorization": "Bearer x", "X-Tenant-ID": str(uuid4())})
    manager_only = ("/dashboard/", "/dashboard/live", "/holidays/", SETTINGS, "/tenants/me/usage", "/users/audit",
                    "/users/students/export?extension=csv", "/study-sessions/calendar?start=2024-06-03")
    for index in (0, 2, 3):
        await login(index)
        for url in manager_only:
            await refused(403, "GET", url)


@pytest.mark.asyncio
async def test_refusals_use_documented_codes(portal):
    """Every refusal a client receives here must be listed for its operation."""
    api, login, ids, _ = portal
    found = operations()

    async def refused(status, method, path, item=None, **options):
        response = await api.request(method, re.sub(r"{\w+}", str(item or uuid4()), path), **options)
        assert response.status_code == status, (path, response.text)
        assert Problem.model_validate(response.json(), extra="forbid")
        assert str(status) in found[method.lower(), path]["responses"], (method, path, status)

    exam = dict(exam_date="2024-05-01", title="Deneme", topics=[dict(topic="Fizik", correct=5, wrong=1, blank=0)])
    slot, note = interval("2024-06-03"), dict(tags=["Odaklanma"], body="Not")
    mark = dict(student_id=ids[2], status="present")
    for path in ("/availability/{record_id}", "/class-schedules/{lesson_id}", "/holidays/{holiday_id}",
                 "/holidays/teacher-leaves/{leave_id}", "/homeworks/{homework_id}/attachment", "/users/{user_id}",
                 "/study-sessions/{session_id}/cancel"):
        await refused(404, "DELETE", path)
    await refused(404, "PUT", "/homeworks/{homework_id}/attachment", files=pdf_file())
    await refused(404, "PATCH", "/users/{user_id}/reactivate")
    await refused(404, "GET", "/users/{user_id}/parents")
    await refused(404, "PATCH", "/users/{user_id}/parents/{parent_id}", json={})
    await refused(404, "DELETE", "/users/{user_id}/parents/{parent_id}")
    await refused(404, "PUT", "/users/{user_id}/emergency-contact", json={})
    await refused(404, "PUT", "/users/{user_id}/student-number", json={})
    await refused(400, "POST", "/users/link-parent", json=dict(student_id=ids[7], parent_id=ids[3]))
    await refused(404, "PATCH", "/users/{user_id}/role", json=dict(role="OGRETMEN"))
    await refused(409, "DELETE", "/users/{user_id}", ids[1])
    await refused(409, "PATCH", "/users/{user_id}/reactivate", ids[0])
    await refused(404, "GET", "/study-sessions/{session_id}/attendance")
    await refused(404, "PUT", "/study-sessions/{session_id}/attendance", json=mark)
    await refused(404, "GET", "/study-sessions/{session_id}/move-check", params=dict(
        expected_start=slot["start_datetime"], start_datetime=slot["end_datetime"]))
    await refused(400, "GET", "/study-sessions/reports/attendance")
    await refused(400, "POST", "/homeworks/", json=dict(title="Test", description="Test", due_date=slot["end_datetime"]))
    await refused(404, "PATCH", GUIDANCE + "/risks/{risk_id}/resolve", json=dict(note="Görüşüldü"))
    await refused(404, "POST", GUIDANCE + "/exams", json=dict(exam, student_id=ids[1]))
    await refused(404, "POST", GUIDANCE + "/exams/{student_id}/plan", json=dict(topic="Fizik", kind="study"))
    await refused(409, "POST", GUIDANCE + "/exams/{student_id}/plan", ids[2], json=dict(topic="Fizik", kind="study"))
    await refused(404, "POST", GUIDANCE + "/exams/plans/{plan_id}/close", json=dict(outcome="done"))
    assert (await api.post(GUIDANCE + "/exams", json=dict(exam, student_id=ids[2]))).status_code == 201
    await refused(409, "POST", GUIDANCE + "/exams", json=dict(exam, student_id=ids[2]))
    await add_room(api, "A")
    await refused(400, "POST", "/classrooms/", json=dict(name="A", capacity=20))
    account = dict(email=(await api.get("/users/me")).json()["email"], password=uuid4().hex, first_name="A", last_name="B")
    await refused(400, "POST", "/users/", json=account)
    await refused(404, "PUT", "/teacher-notes/{note_id}/text", json=dict(note, version=1))
    await refused(404, "POST", "/teacher-notes/{note_id}/approve", json=dict(version=1))
    await refused(404, "POST", "/teacher-notes/{note_id}/return", json=dict(version=1, reason="Eksik"))
    await reassign(api, ids[4], "OGRENCI_KOCU")

    await login(0)
    await refused(404, "POST", "/teacher-notes/", json=dict(note, student_id=ids[1]))
    await refused(404, "PUT", "/teacher-notes/{note_id}", json=dict(note, student_id=ids[2]))
    await refused(404, "PATCH", "/study-sessions/{session_id}/attendance", json=dict(status="COMPLETED"))
    await login(4)
    await refused(404, "PATCH", "/study-sessions/{session_id}/approve")
    await login(3)
    await refused(404, "POST", "/teacher-notes/{note_id}/read")
    await refused(404, "POST", "/teacher-notes/{note_id}/thank")
    await refused(404, "GET", "/teacher-notes/{note_id}/openings", params=dict(day="2024-06-03"))
    await login(2)
    assert (await api.post("/my-exams/", json=exam)).status_code == 201
    await refused(409, "POST", "/my-exams/", json=exam)


@pytest.mark.asyncio
async def test_pages_follow_limit_and_offset(portal):
    api, login, ids, _ = portal
    for day in ("2024-06-03", "2024-06-04", "2024-06-05"):
        await assign(api, teacher_id=ids[4], student_id=ids[2], **interval(day))

    async def pages(path):
        whole = [row["id"] for row in (await api.get(path)).json()]
        assert len(whole) == 3
        parts = [(await api.get(path, params=dict(limit=2, offset=offset))).json() for offset in (0, 2, 4)]
        assert [[row["id"] for row in part] for part in parts] == [whole[:2], whole[2:], []]
        for wrong in (dict(limit=0), dict(limit=101), dict(offset=-1)):
            assert (await api.get(path, params=wrong)).status_code == 422

    await login(2)
    await pages("/notifications/")
    await login(0)
    for number in range(3):
        note = dict(student_id=ids[2], tags=["Odaklanma"], body=f"Not {number}")
        assert (await api.post("/teacher-notes/", json=note)).status_code == 201
    await pages("/teacher-notes/mine")
    await login(1)
    await pages("/teacher-notes/review")
