"""Manager settings against transaction-scoped PostgreSQL with private, temporary files."""
import asyncio
from datetime import datetime, timedelta
from io import BytesIO
from uuid import uuid4

import pytest
from PIL import Image
from openpyxl import Workbook
from sqlalchemy import text

from backend.app.services import homework_files, notification_service
from backend.app.services.study_calendar import ISTANBUL, official_days
from backend.app.tests.test_calendar_portal import interval, pdf_file, portal, reassign, scope

pytestmark = pytest.mark.asyncio
SETTINGS = "/tenants/me/settings"
MAIL = "/tenants/me/smtp-settings"
TEST = "/tenants/me/test-email"
LOGO = "/tenants/me/logo"
USAGE = "/tenants/me/usage"
EXAMS = "/api/v1/guidance/exams"
ASSIGN = "/study-sessions/assign"


@pytest.fixture(autouse=True)
def storage(monkeypatch, tmp_path):
    monkeypatch.setattr(homework_files, "ROOT", tmp_path)


async def test_settings_authorization_and_scope(portal):
    api, login, ids, _ = portal
    values = dict(identity=dict(name="Kurum A", term="2026-2027", search_visible=True,
                               contact="contact@example.org", phone="1234", address="Adres", support="Destek", support_phone="5678"),
                  rules=dict(minutes=60), hours=dict(days=[2], start="08:00", end="20:00"),
                  finance=dict(title="Okul", tax_number="1234567890"))
    assert (await api.patch(SETTINGS, json=values)).status_code == 200
    saved = (await api.get(SETTINGS)).json()
    assert saved["identity"] == values["identity"] and saved["finance"]["title"] == "Okul"
    for invalid in [dict(identity=dict(values["identity"], term="2026-2029")), dict(hours=dict(days=[])),
                    dict(hours=dict(start="12:00", end="11:00")), dict(finance=dict(iban="TR123")),
                    dict(rules=dict(high=26, critical=25)), dict(rules=dict(minutes=15))]:
        assert (await api.patch(SETTINGS, json=invalid)).status_code == 422

    for index, role in [(0, None), (2, None), (3, None), (4, "REHBERLIKCI"), (4, "OGRENCI_KOCU")]:
        if role:
            await login(1)
            await reassign(api, ids[4], role)
        await login(index)
        me = (await api.get("/users/me")).json()
        assert me["term"] == "2026-2027" and "finance" not in me
        for path in (SETTINGS, USAGE, MAIL, "/users/audit?download=true", "/tenants/me/visibility"):
            assert (await api.get(path)).status_code == 403
        for key in ("identity", "rules", "privacy", "hours", "finance"):
            assert (await api.patch(SETTINGS, json={key: saved[key]})).status_code == 403
        assert (await api.patch(MAIL, json={"events": {"risk": False}})).status_code == 403
        assert (await api.post(TEST)).status_code == 403
        assert (await api.delete(LOGO)).status_code == 403
        assert (await api.put(LOGO, files={"file": ("a.png", b"x", "image/png")})).status_code == 403
    await login(5)
    other = (await api.get(SETTINGS)).json()
    assert other["identity"]["name"] != "Kurum A" and other["rules"]["minutes"] == 45
    assert other["hours"]["days"] == list(range(7)) and not other["finance"]["title"]


async def test_logo_content_storage_cross_tenant_and_usage(portal):
    api, login, _, _ = portal
    old = None
    for kind in ("png", "jpeg", "webp"):
        image = BytesIO()
        Image.new("RGB", (10, 10), "teal").save(image, format=kind.upper())
        result = await api.put(LOGO, files={"file": ("name." + kind, image.getvalue(), "image/" + kind)})
        assert result.status_code == 200
        url = LOGO + "/" + result.json()["logo"]
        if old:
            assert (await api.get(old)).status_code == 404
        old = url
        logo = await api.get(url)
        assert logo.status_code == 200 and logo.headers["content-type"] == "image/" + kind
        assert (await api.get(USAGE)).json() == dict(students=3, staff=3, sessions=0, files=1,
                                                     homeworks=0, contracts=0, bytes=len(logo.content),
                                                     limit=10240 * 1024 ** 2, scanned=False)
    for file in [("a.svg", b"<svg/>", "image/svg+xml"), ("a.png", b"\x89PNG\r\n\x1a\ninvalid", "image/png"),
                 ("a.jpg", image.getvalue(), "image/jpeg"), ("a.webp", image.getvalue(), "image/png"),
                 ("../a.webp", image.getvalue(), "image/webp"), ("a.png", b"a" * 2097153, "image/png")]:
        assert (await api.put(LOGO, files={"file": file})).status_code in (413, 415)
    await login(2)
    assert (await api.get(url)).status_code == 200
    await login(5)
    assert (await api.get(url)).status_code == 404 and (await api.get(USAGE)).json()["files"] == 0
    await login(1)
    assert (await api.delete(LOGO)).json()["logo"] is None
    assert (await api.get(USAGE)).json()["files"] == 0


async def test_system_mail_capture_recipient_and_limits(portal, monkeypatch):
    api, login, _, _ = portal
    captured = []

    async def capture(message, **options):
        captured.append(message)

    monkeypatch.setattr(notification_service.aiosmtplib, "send", capture)
    monkeypatch.setenv("MAIL_USERNAME", "system@example.com")
    monkeypatch.setenv("MAIL_FROM", "system@example.com")
    monkeypatch.setenv("MAIL_PASSWORD", uuid4().hex)
    identity = dict(name="Örnek", search_visible=False, contact="office@example.org")
    assert (await api.patch(SETTINGS, json=dict(identity=identity))).status_code == 200
    assert (await api.patch(MAIL, json={"events": {"absence": False}})).json()["smtp_server"] is None
    me = (await api.get("/users/me")).json()
    assert (await api.post(TEST, json={"to": "other@example.com"})).status_code == 400
    for _ in range(3):
        assert (await api.post(TEST)).status_code == 200
    assert (await api.post(TEST)).status_code == 429
    await login(5)
    assert (await api.post(TEST)).status_code == 429
    assert len(captured) == 3 and all(m["To"] == me["email"] for m in captured)
    assert captured[0]["Reply-To"] == identity["contact"] and identity["name"] in captured[0]["From"]


async def test_provider_secrets_and_destination_validation(portal, monkeypatch):
    api, _, _, conn = portal
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    loop = asyncio.get_running_loop()
    address = "8.8.8.8"

    async def dns(host, port, **kwargs):
        return [(2, 1, 6, "", (address, port))]

    monkeypatch.setattr(loop, "getaddrinfo", dns)
    secret = uuid4().hex
    settings = dict(smtp_username="office@example.com", smtp_port=587, smtp_password=secret,
                    smtp_server="smtp.gmail.com", sender="Okul")
    for host, port in (("smtp.gmail.com", 587), ("smtp.yandex.com", 465), ("smtp.office365.com", 587)):
        saved = await api.patch(MAIL, json=dict(settings, smtp_server=host, smtp_port=port))
        assert saved.status_code == 200 and secret not in saved.text
        view = await api.get(MAIL)
        assert "smtp_password" not in view.json() and secret not in view.text
        assert view.json()["smtp_server"] == host and view.json()["smtp_port"] == port
    await scope(conn, tenant)
    encrypted = await conn.scalar(text("SELECT smtp_password FROM tenants WHERE id=:id"), {"id": tenant})
    assert encrypted and encrypted != secret
    await scope(conn, None)

    # Exercise the secure transport options without opening an external connection.
    destinations = []

    async def connect(sock, address):
        destinations.append(address)

    async def reject(message, **options):
        assert options["start_tls"] and options["validate_certs"] and options["sock"]
        raise notification_service.aiosmtplib.SMTPAuthenticationError(535, secret)

    monkeypatch.setattr(loop, "sock_connect", connect)
    monkeypatch.setattr(notification_service.aiosmtplib, "send", reject)
    denied = await api.post(TEST)
    assert denied.status_code == 502 and secret not in denied.text
    assert "uygulama şifresi" in denied.text and destinations == [(address, 587)]
    for host in ["localhost", "127.0.0.1", "192.168.1.3", "169.254.169.254", "10.0.0.2", "::1"]:
        address = host
        assert (await api.patch(MAIL, json=dict(settings, smtp_server=host))).status_code == 422
    address = "127.0.0.1"
    assert (await api.post(TEST)).status_code == 502 and len(destinations) == 1
    assert (await api.patch(MAIL, json=dict(settings, smtp_port=80))).status_code == 422
    clear = dict.fromkeys(("smtp_username", "smtp_port", "smtp_password", "smtp_server", "smtp_from_email"))
    assert (await api.patch(MAIL, json=clear)).json()["smtp_server"] is None


async def test_consent_versions_and_filtered_export(portal):
    api, login, ids, conn = portal
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    await scope(conn, tenant)
    await conn.execute(text("UPDATE users SET first_name='=SUM(1)' WHERE id=:id AND tenant_id=:tenant"),
                       {"id": ids[2], "tenant": tenant})
    await scope(conn, None)
    url = "/users/me/privacy"
    await login(2)
    old = (await api.get(url)).json()
    consent = dict(version=old["version"], accepted=True)
    assert (await api.post(url, json=consent)).json()["accepted"]
    await login(1)
    today = datetime.now(ISTANBUL).date()
    policy = dict(label="v1.1", notice="Yeni aydınlatma metni", retention="Kurum arşiv notu",
                  effective=today.isoformat())
    assert (await api.patch(SETTINGS, json={"privacy": policy})).status_code == 200
    assert (await api.patch(SETTINGS, json={"privacy": dict(policy, notice="Değişen metin")})).status_code == 409
    await login(2)
    new = (await api.get(url)).json()
    assert new["label"] == "v1.1" and not new["accepted"] and new["retention"] == policy["retention"]
    assert (await api.post(url, json=consent)).status_code == 409
    assert (await api.post(url, json=dict(version=new["version"], accepted=True))).json()["accepted"]
    await login(1)
    params = dict(day=today.isoformat(), role="OGRENCI", method="ACCEPT", person="sum")
    history = (await api.get("/users/audit", params=params)).json()
    assert {entry["version"] for entry in history} == {new["version"], old["version"]}
    assert all(entry["label"] == "Aydınlatma metni" for entry in history)
    for key, value in (("role", "MUDUR"), ("method", "DELETE"), ("person", "nobody"), ("day", "2000-01-01")):
        assert (await api.get("/users/audit", params={**params, key: value})).json() == []
    csv = await api.get("/users/audit", params=dict(params, download=True))
    assert csv.content.decode("utf-8-sig").count("\"'=SUM(1)") == 2 and "Öğrenci" in csv.text
    future = dict(policy, label="v1.2", effective=(today + timedelta(days=1)).isoformat())
    assert (await api.patch(SETTINGS, json=dict(privacy=future))).status_code == 200
    await login(2)
    assert (await api.get(url)).json()["accepted"]


async def test_unconfigured_hours_and_saved_program_limits(portal):
    api, login, ids, _ = portal
    day = "2024-06-03"  # Monday
    params = dict(teacher_id=ids[0], day=day, include_settings=True)
    url = "/availability/openings"
    initial = (await api.get(SETTINGS)).json()
    assert initial["working_hours_configured"] is False
    assert (await api.get(url, params=params)).json() == {
        "working_hours_configured": False, "slots": [dict(day=day, start="00:00", end="23:59")]}
    hours = dict(days=list(range(6)), start="09:00", end="19:00")
    assert (await api.patch(SETTINGS, json=dict(hours=hours))).status_code == 200
    assert (await api.get(SETTINGS)).json()["working_hours_configured"] is True
    book = Workbook()
    book.active.append(["Gün", "Başlangıç", "Bitiş"])
    book.active.append([0, "11:00", "12:00"])
    content = BytesIO()
    book.save(content)
    uploaded = await api.post("/availability/upload-document/" + ids[0],
                              files={"file": ("ders.xlsx", content.getvalue())})
    assert uploaded.status_code == 201
    windows = (await api.get("/availability/", params=dict(teacher_id=ids[0]))).json()
    assert {w["day_of_week"] for w in windows} == set(range(6))
    assert all("09:00:00" <= w["start_time"] < w["end_time"] <= "19:00:00" for w in windows)
    result = (await api.get(url, params=params)).json()
    assert result == {"working_hours_configured": True, "slots": [
        dict(day=day, start="09:00", end="11:00"), dict(day=day, start="12:00", end="19:00")]}
    assert not (await api.get(url, params=dict(params, day="2024-06-09"))).json()["slots"]
    target = dict(teacher_id=ids[0], student_id=ids[2], subject="Fen")
    assert (await api.post(ASSIGN, json=dict(target, **interval(day, "08:00", "09:00")))).status_code == 400
    assert (await api.post(ASSIGN, json=dict(target, **interval(day, "18:00", "19:00")))).status_code == 201
    await login(2)
    future = datetime.now(ISTANBUL).date() + timedelta(days=2)
    while future.weekday() == 6 or future in official_days(future.year, "public"):
        future += timedelta(days=1)
    booking = dict(teacher_id=ids[0], subject="Fen")
    assert (await api.post("/study-sessions/book", json=dict(booking, **interval(future, "18:01", "19:01")))).status_code == 400
    assert (await api.post("/study-sessions/book", json=dict(booking, **interval(future)))).status_code == 201
    await login(5)
    assert (await api.get(SETTINGS)).json()["working_hours_configured"] is False


async def test_scheduling_hours_duration_quota_and_attendance(portal):
    api, login, ids, _ = portal
    rules = dict(minutes=60, weekly=1, absences=1)
    hours = dict(days=[0], start="09:00", end="12:00")
    assert (await api.patch(SETTINGS, json=dict(rules=rules, hours=hours))).status_code == 200
    openings = "/availability/openings"
    params = dict(teacher_id=ids[0], day="2024-06-03")
    assert (await api.get(openings, params=params)).json() == [dict(day=params["day"], start="09:00", end="12:00")]
    assert (await api.get(openings, params=dict(params, day="2024-06-04"))).json() == []
    slot = dict(student_id=ids[2], teacher_id=ids[0], subject="Fen")
    for day, start in (("03", "08:59"), ("03", "11:01"), ("04", "09:00")):
        result = await api.post(ASSIGN, json=dict(slot, start_datetime=f"2024-06-{day}T{start}:00+03:00"))
        assert result.status_code == 400
    created = await api.post(ASSIGN, json=dict(slot, start_datetime="2024-06-03T09:00:00+03:00"))
    assert created.status_code == 201
    assert (await api.get(openings, params=params)).json()[0]["start"] == "10:00"
    other = dict(slot, **interval("2024-06-03", "10:00", "11:00"))
    assert "kota" in (await api.post(ASSIGN, json=other)).json()["detail"]
    mark = dict(student_id=ids[2], status="absent")
    for _ in range(2):
        assert (await api.put("/study-sessions/" + created.json()["id"] + "/attendance", json=mark)).status_code == 200
    assert len((await api.get("/notifications/")).json()) == 1
    await login(3)
    assert len((await api.get("/notifications/")).json()) == 1


async def test_cancellation_cutoff_and_muted_bookings(portal):
    api, login, ids, _ = portal
    assert (await api.patch(SETTINGS, json=dict(rules=dict(cancellation=168)))).status_code == 200
    assert (await api.patch(MAIL, json=dict(events=dict(session=False)))).status_code == 200
    today = datetime.now(ISTANBUL).date()
    days = (today + timedelta(days=i) for i in range(1, 7))
    day = next(d for d in days if d not in official_days(d.year, "public"))
    await login(2)
    booking = dict(teacher_id=ids[0], subject="Fen", **interval(day))
    result = await api.post("/study-sessions/book", json=booking)
    assert result.status_code == 201
    url = "/study-sessions/" + result.json()["id"] + "/cancel"
    assert (await api.delete(url)).status_code == 400
    await login(1)
    assert (await api.delete(url)).status_code == 200
    for account in (0, 2):
        await login(account)
        assert not (await api.get("/notifications/")).json()


@pytest.mark.parametrize("high,critical,level", [(21, 25, None), (10, 23, "HIGH"), (10, 19, "CRITICAL")])
async def test_exam_thresholds_and_historical_divisors(portal, high, critical, level):
    api, login, ids, _ = portal
    await reassign(api, ids[4], "REHBERLIKCI")
    assert (await api.patch(MAIL, json=dict(events=dict(risk=level != "HIGH")))).status_code == 200
    for day, divisor, correct, wrong, net in [(1, 4, 11, 4, 10), (2, 3, 11, 3, 10), (3, 3, 9, 3, 8)]:
        rules = dict(divisor=divisor, high=high, critical=critical)
        assert (await api.patch(SETTINGS, json=dict(rules=rules))).status_code == 200
        payload = dict(student_id=ids[2], exam_date=f"2024-01-0{day}", title="Fen",
                       topics=[dict(topic="Optik", correct=correct, wrong=wrong, blank=20-correct-wrong)])
        result = await api.post(EXAMS, json=payload)
        assert result.status_code == 201 and result.json()["net"] == net
    history = (await api.get(EXAMS + "/" + ids[2])).json()
    assert [(r["net"], r["divisor"]) for r in history] == [(8, 3), (10, 3), (10, 4)]
    await login(4)
    risks = (await api.get("/api/v1/guidance/risks")).json()
    assert [r["risk_level"] for r in risks] == ([level] if level else [])
    assert len((await api.get("/notifications/")).json()) == int(level == "CRITICAL")


async def test_finance_contract_and_real_counts(portal):
    api, _, ids, _ = portal
    url = "/api/v1/finance/contracts"
    info = dict(title="Kurum A", office="Merkez", tax_number="1234567890", billing_address="Adres",
                reminder_days=3, iban="TR" + "0" * 24)
    assert (await api.patch(SETTINGS, json=dict(finance=info))).status_code == 200
    due = datetime.now(ISTANBUL).date() + timedelta(days=3)
    payload = dict(student_id=ids[2], total_amount=200, installment_count=2, first_due_date=due.isoformat())
    assert (await api.post(url, json=payload)).status_code == 201
    contract, = (await api.get(url)).json()
    assert contract["issuer"] == info and sum(i["due_soon"] for i in contract["installments"]) == 1
    assert (await api.patch(SETTINGS, json=dict(finance=dict(info, reminder_days=2)))).status_code == 200
    assert not any(i["due_soon"] for i in (await api.get(url)).json()[0]["installments"])
    assert (await api.get(USAGE)).json()["contracts"] == 1


async def test_muted_assignment_absence_homework_and_submission(portal):
    api, login, ids, _ = portal
    events = dict(homework=False, submission=False, session=False, absence=False, missing=False)
    assert (await api.patch(MAIL, json=dict(events=events))).status_code == 200
    session = dict(teacher_id=ids[0], student_id=ids[2], subject="Fen", **interval("2024-06-03"))
    sid = (await api.post(ASSIGN, json=session)).json()["id"]
    mark = dict(student_id=ids[2], status="absent")
    assert (await api.put(f"/study-sessions/{sid}/attendance", json=mark)).status_code == 200
    await login(0)
    task = dict(title="Test", description="Test", student_ids=[ids[2]], due_date="2030-12-01T12:00:00+03:00")
    assert (await api.post("/homeworks/", json=task)).status_code == 201
    await login(2)
    submission = (await api.get("/homeworks/student/" + ids[2])).json()[0]["submission_id"]
    assert (await api.put("/homeworks/submissions/" + submission + "/file", files=pdf_file())).status_code == 200
    await login(0)
    assert (await api.patch("/homeworks/submissions/" + submission, json={"status": "MISSING"})).status_code == 200
    for account in (0, 2, 3):
        await login(account)
        assert (await api.get("/notifications/")).json() == []
    await login(1)
    stats = (await api.get(USAGE)).json()
    assert stats["homeworks"] == stats["sessions"] == stats["files"] == 1
