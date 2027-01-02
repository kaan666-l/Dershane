"""After an incident the manager must see who did what to whose account, and nobody may rewrite that record."""
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text

from backend.app.core.config import settings
from backend.app.main import app
from backend.app.routers import auth
from backend.app.services import notification_service, security_events
from backend.app.tests.test_attendance_accounts import email_for, scope
from backend.app.tests.test_calendar_portal import pdf_store, portal
from backend.app.tests.test_uploads import SCRIPT, VIRUS, pdf, scanner, task_of

pytestmark = pytest.mark.asyncio
EVENTS = "/users/security-events"
FINANCE = "/api/v1/finance"


async def attempt(api, person, password="yanlış-parola", times=1, **more):
    """Sign-in attempts from another device. The address limit is not the subject here."""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as device:
        for _ in range(times):
            app.state.limiter.reset()
            answer = await device.post("/auth/login", json=dict(email=email_for(person), password=password, **more))
    return answer


async def alerts(api):
    return [row["message"] for row in (await api.get("/notifications/")).json() if row["title"] == "Güvenlik uyarısı"]


async def rows(conn, tenant, columns="kind, actor_id, subject_id, related_id, detail"):
    await scope(conn, tenant)
    found = (await conn.execute(text(f"SELECT {columns} FROM security_events ORDER BY created_at"))).all()
    await scope(conn, None)
    return found


async def home_of(api):
    return (await api.get("/users/me")).json()["tenant_id"]


async def test_repeated_failures_raise_one_alarm_and_a_later_sign_in_another(portal):
    api, login, ids, conn = portal
    home = await home_of(api)
    unknown = await attempt(api, uuid4(), times=2)
    first = await attempt(api, ids[2], times=4)
    assert (first.status_code, first.json()) == (unknown.status_code, unknown.json())  # Accounts cannot be told apart.
    assert await alerts(api) == []
    await attempt(api, ids[2], times=3)
    message, = await alerts(api)
    assert "“Account 2 Test” hesabında" in message
    found = await rows(conn, home, "kind, subject_id::text, actor_id, detail")
    assert sorted(found) == sorted([("password_failed", ids[2], None, None)] * 7 + [("account_attacked", ids[2], None, None)])

    shown = (await api.get(EVENTS, params=dict(alarms=True))).json()
    assert [(row["title"], row["subject"], row["actor"], row["alarm"]) for row in shown] == [
        ("Bir hesapta art arda başarısız deneme", "Account 2 Test", None, True)]
    await login(2)  # Somebody knows the password now.
    await login(0)
    assert await alerts(api) == []  # Neither a colleague nor another student hears about it.
    await login(1)
    assert sorted("giriş yapıldı" in message for message in await alerts(api)) == [False, True]

    assert (await api.delete(f"/users/{ids[2]}/sessions")).status_code == 204
    assert (await api.delete(f"/users/{ids[1]}/sessions")).status_code == 409
    assert (await api.delete(f"/users/{ids[5]}/sessions")).status_code == 404  # Another institution's manager.
    last = (await api.get(EVENTS, params=dict(group="signin"))).json()[0]
    assert (last["title"], last["actor"], last["subject"]) == ("Açık oturumlar kapatıldı", "Account 1 Test", "Account 2 Test")


async def test_closing_a_session_stops_the_open_page(portal):
    api, login, ids, _ = portal
    manager = dict(api.headers)
    await login(2)
    student = api.headers["Authorization"]
    assert (await api.get("/users/me")).status_code == 200
    api.headers.update(manager)
    assert (await api.delete(f"/users/{ids[2]}/sessions")).status_code == 204
    api.headers["Authorization"] = student
    assert (await api.get("/users/me")).status_code == 401
    assert (await api.post("/auth/refresh")).status_code == 401


async def test_many_accounts_raise_one_alarm_for_the_institution(portal, monkeypatch):
    api, _, ids, conn = portal
    home = await home_of(api)
    monkeypatch.setattr(security_events, "OF_ACCOUNTS", 3)
    for person in (ids[2], ids[6], ids[7], ids[3], ids[0]):
        await attempt(api, person)
    await attempt(api, ids[2], times=6)
    assert ["ayrı hesapta" in message for message in await alerts(api)] == [True]
    assert [row.kind for row in await rows(conn, home)].count("password_failed") == 11
    monkeypatch.setattr(security_events, "KEPT", 7)
    await attempt(api, ids[2], times=3)  # A machine that keeps trying does not fill the table.
    assert [row.kind for row in await rows(conn, home)].count("password_failed") == 11


async def test_changes_of_authority_and_downloads_name_everyone_involved(portal):
    api, login, ids, conn = portal
    home = await home_of(api)
    secret = uuid4().hex
    new = dict(first_name="Ece", last_name="Yeni", email=f"{secret}@example.com", password=secret, role="MUDUR")
    created = (await api.post("/users/", json=new)).json()["id"]
    for role in ("OGRENCI_KOCU", "OGRENCI_KOCU", "OGRETMEN"):  # Saving the same duty again is not a change.
        assert (await api.patch(f"/users/{ids[4]}/role", json=dict(role=role))).status_code == 200
    scope_of = dict(everyone=False, classroom_ids=[], class_branches=[], student_ids=[ids[2]])
    assert (await api.put(f"/users/{ids[4]}/scope", json=scope_of)).status_code == 200
    assert (await api.post("/users/link-parent", json=dict(confirmed=True, student_id=ids[6], parent_id=ids[3]))).status_code == 201
    assert (await api.post("/users/link-parent", json=dict(confirmed=True, student_id=ids[6], parent_id=ids[3]))).status_code == 400
    assert (await api.delete(f"/users/{ids[7]}")).status_code == 204
    assert (await api.patch(f"/users/{ids[7]}/reactivate")).status_code == 204
    assert (await api.get("/users/students/export?extension=csv&template=true")).status_code == 200  # Holds no person.
    assert (await api.get("/users/students/export?extension=csv")).status_code == 200
    assert (await api.get("/users/audit?download=true")).status_code == 200
    contract = dict(student_id=ids[2], total_amount="99.00", installment_count=1, first_due_date="2030-01-12")
    item = (await api.post(FINANCE + "/contracts", json=contract)).json()["installments"][0]["id"]
    for status in (200, 409):
        paid = await api.post(f"{FINANCE}/installments/{item}/manual-pay", json=dict(payment_method="CASH"))
        assert paid.status_code == status
    me = ids[1]
    assert [tuple(str(value) if value else None for value in row) for row in await rows(conn, home)] == [
        ("staff_added", me, created, None, "MUDUR"),
        ("role_changed", me, ids[4], None, "OGRETMEN>OGRENCI_KOCU"),
        ("role_changed", me, ids[4], None, "OGRENCI_KOCU>OGRETMEN"),
        ("scope_changed", me, ids[4], None, None),
        ("parent_linked", me, ids[3], ids[6], "guardian,payer"),
        ("account_closed", me, ids[7], None, None),
        ("account_opened", me, ids[7], None, None),
        ("students_downloaded", me, None, None, None),
        ("history_downloaded", me, None, None, None),
        ("payment_recorded", me, ids[2], None, None),
    ]
    authority = (await api.get(EVENTS, params=dict(group="authority"))).json()
    assert [(row["title"], row["detail"]) for row in authority][-3:] == [
        ("Görev değişti", "Koç → Öğretmen"), ("Görev değişti", "Öğretmen → Koç"),
        ("Yeni personel veya müdür hesabı açıldı", "Müdür")]
    assert {(row["subject"], row["related"]) for row in authority if "Veli" in row["title"]} == {
        ("Account 3 Test", "Account 6 Test")}
    assert len((await api.get(EVENTS, params=dict(group="data"))).json()) == 3
    assert (await api.get(EVENTS, params=dict(day="2020-01-01"))).json() == []
    assert (await api.get(EVENTS, params=dict(group="nothing"))).status_code == 422


async def test_settings_that_weaken_protection_are_recorded(portal, monkeypatch):
    api, _, _, conn = portal
    home = await home_of(api)

    async def reachable(host, port):
        return None

    monkeypatch.setattr("backend.app.routers.tenant.validate_server", reachable)
    secret = uuid4().hex
    mail = dict(smtp_server="smtp.example.com", smtp_port=587, smtp_username="okul@example.com", smtp_password=secret)
    for _ in range(2):
        assert (await api.patch("/tenants/me/smtp-settings", json=mail)).status_code == 200
    assert (await api.patch("/tenants/me/smtp-settings", json=dict(events=dict(risk=False)))).status_code == 200
    assert (await api.patch("/tenants/me/settings", json=dict(security=dict(second_step=False)))).status_code == 200
    assert [row.kind for row in await rows(conn, home)] == ["mail_changed"]
    await scope(conn, home)
    await conn.execute(text("""UPDATE tenants SET preferences = preferences || '{"security": {"second_step": true}}'
                               WHERE id=:t"""), dict(t=home))
    await conn.execute(text("INSERT INTO second_factors(tenant_id, user_id, secret, confirmed_at) "
                            "SELECT tenant_id, id, 'x', now() FROM users WHERE role='MUDUR'"))
    await scope(conn, None)
    assert (await api.patch("/tenants/me/settings", json=dict(security=dict(second_step=False)))).status_code == 200
    assert [row.kind for row in await rows(conn, home)] == ["mail_changed", "rule_off"]
    assert secret not in str(await rows(conn, home, "*"))


async def test_refused_access_is_recorded_without_what_was_asked(portal, pdf_store, monkeypatch):
    api, login, ids, conn = portal
    home = await home_of(api)
    monkeypatch.setattr(settings, "FILE_SCANNER", "")
    await login(5)
    away = await home_of(api)
    await login(2)
    assert (await api.get("/users/students/export?extension=csv")).status_code == 403
    assert (await api.get(f"/study-sessions/calendar?start=2024-06-03&note={uuid4()}")).status_code == 403
    assert (await api.get("/users/me", headers={"X-Tenant-ID": away})).status_code == 403
    await login(1)
    script = {"file": ("Gizli ad.pdf", pdf(SCRIPT, catalog=b"/OpenAction 5 0 R"), "application/pdf")}
    assert (await api.post("/homeworks/with-attachment", data=await task_of(ids), files=script)).status_code == 415
    async with scanner(monkeypatch):
        sick = {"file": ("Gizli ad.pdf", pdf(b"(%s)" % VIRUS), "application/pdf")}
        for _ in range(2):
            assert (await api.post("/homeworks/with-attachment", data=await task_of(ids), files=sick)).status_code == 422
    found = [tuple(str(value) if value else None for value in row) for row in await rows(conn, home, "kind, actor_id, detail")]
    assert found == [
        ("access_refused", ids[2], "/users/students/export"), ("access_refused", ids[2], "/study-sessions/calendar"),
        ("other_institution", ids[2], None), ("file_refused", ids[1], None),
        ("file_infected", ids[1], None), ("file_infected", ids[1], None)]
    assert sorted("zararlı içerik" in message for message in await alerts(api)) == [False, True]
    shown = (await api.get(EVENTS, params=dict(group="access"))).json()
    assert shown[-1]["detail"] == "Öğrenci listesini indirme" and "Gizli" not in str(shown)
    for index in (0, 2, 3):
        await login(index)
        assert (await api.get(EVENTS)).status_code == 403
        assert (await api.delete(f"/users/{ids[6]}/sessions")).status_code == 403
    await login(5)  # The manager of the other institution.
    assert (await api.get(EVENTS)).json() == [] and await alerts(api) == []


async def test_events_cannot_be_changed_or_removed(portal):
    api, _, _, conn = portal
    home = await home_of(api)
    await api.get("/users/students/export?extension=csv")
    await scope(conn, home)
    with pytest.raises(Exception, match="row-level security"):
        async with conn.begin_nested():
            await conn.execute(text("UPDATE security_events SET actor_id=NULL"))
    assert (await conn.execute(text("DELETE FROM security_events"))).rowcount == 0
    assert await conn.scalar(text("SELECT count(*) FROM security_events")) == 1


async def test_alarm_leaves_the_application_too(portal, monkeypatch):
    """Managers also get it by e-mail when the institution has an account for sending."""
    api, _, ids, conn = portal
    home, sent = await home_of(api), []

    async def deliver(email, subject, message, config):
        sent.append((email, subject, message))

    monkeypatch.setattr(notification_service, "_send_real_email", deliver)
    monkeypatch.setattr(notification_service, "smtp_config", lambda tenant: object())
    await attempt(api, ids[2], times=8)
    assert [(email, subject) for email, subject, _ in sent] == [(email_for(ids[1]), "Güvenlik uyarısı")]
    assert "yanlış-parola" not in str(sent) + str(await rows(conn, home, "*"))


async def test_password_renewal_and_own_devices(portal, monkeypatch):
    api, login, ids, conn = portal
    home, sent = await home_of(api), []

    async def deliver(*message):
        sent.append(message[2].splitlines()[-1])

    monkeypatch.setattr(auth, "_send_real_email", deliver)
    monkeypatch.setenv("MAIL_USERNAME", "system@example.com")
    monkeypatch.setenv("MAIL_PASSWORD", uuid4().hex)
    person = dict(email=email_for(ids[2]))
    assert (await api.post("/auth/forgot-password", json=person)).status_code == 202
    for email in (person["email"], f"{uuid4()}@example.com"):  # Nothing is written for an unknown address.
        wrong = await api.post("/auth/password-reset/verify", json=dict(email=email, code=f"{home}.yanlış"))
        assert wrong.status_code == 400
    ticket = (await api.post("/auth/password-reset/verify", json=dict(person, code=sent[0]))).json()
    renewed = uuid4().hex
    assert (await api.post("/auth/reset-password", json=dict(ticket, password=renewed))).status_code == 204
    await login(1)  # The fixture signed in once already, so the first request closes that one and the second nothing.
    for _ in range(2):
        assert (await api.delete("/auth/sessions")).status_code == 204
    found = [(row.kind, str(row.subject_id)) for row in await rows(conn, home)]
    assert found == [("reset_failed", ids[2]), ("password_reset", ids[2]), ("sessions_closed", ids[1])]
    written = str(await rows(conn, home, "*"))
    assert not [secret for secret in (sent[0], renewed, ticket["reset_token"], person["email"]) if secret in written]
