"""Who got a message outside the application, what the manager sees when nobody did, and how a person gets in without e-mail."""
import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import text

from backend.app.services import notification_service, push_service
from backend.app.tests.test_attendance_accounts import email_for, open_push, scope
from backend.app.tests.test_calendar_portal import portal
from backend.app.tests.test_mail_delivery import mail_server
from backend.app.tests.test_smtp_tls import HOST

pytestmark = pytest.mark.asyncio
DELIVERIES, FORGOT, VERIFY = "/tenants/me/deliveries", "/auth/forgot-password", "/auth/password-reset/verify"


def system_account(monkeypatch, port):
    resolve = (loop := asyncio.get_running_loop()).getaddrinfo

    async def here(host, *args, **kwargs):
        return await resolve("127.0.0.1" if host == HOST else host, *args, **kwargs)

    monkeypatch.setattr(loop, "getaddrinfo", here)
    for name, value in dict(MAIL_SERVER=HOST, MAIL_PORT=str(port), MAIL_USERNAME="sistem@example.org",
                            MAIL_PASSWORD=uuid4().hex, MAIL_FROM="sistem@example.org").items():
        monkeypatch.setenv(name, value)


async def missing_homework(api, student):
    task = dict(title="Türev testi", description="Sayfa 12", student_ids=[student], due_date="2030-12-01T12:00:00+03:00")
    assert (await api.post("/homeworks/", json=task)).status_code == 201
    key = (await api.get("/homeworks/student/" + student)).json()[0]["submission_id"]
    assert (await api.patch("/homeworks/submissions/" + key, json=dict(status="MISSING"))).status_code == 200


async def home_of(api):
    return (await api.get("/users/me")).json()["tenant_id"]


async def test_mail_reaches_its_reader_and_a_refused_address_is_shown(portal, tmp_path, monkeypatch):
    api, login, ids, _ = portal
    async with mail_server(tmp_path, monkeypatch, unknown=[email_for(ids[3])]) as (messages, _, port):
        system_account(monkeypatch, port)
        await missing_homework(api, ids[2])
    assert [message["To"] for message in messages] == [email_for(ids[2])]
    assert messages[0]["Subject"] == "Ödev Teslim Edilmedi" and "Türev testi" in messages[0].get_content()
    state = (await api.get(DELIVERIES)).json()
    assert (state["mail"], state["codes"], state["push"], state["sent"]) == (True, True, "closed", 1)
    (lost,) = state["failed"]
    assert lost["person"] == "Account 3 Test" and lost["title"] == "Öğrenci Ödev Takibi: Eksik Ödev" and lost["channel"] == "mail"
    assert lost["reason"] == "Alıcının adresi kabul edilmedi. Kişinin e-posta adresini kontrol edin."
    assert "Türev" not in str(state) and "@example.com" not in str(state)
    await login(0)
    assert (await api.get(DELIVERIES)).status_code == 403
    await login(5)  # The manager of another institution.
    other = (await api.get(DELIVERIES)).json()
    assert other["sent"] == 0 and other["failed"] == []


async def test_a_lost_password_code_is_shown_to_the_manager_alone(portal, tmp_path, monkeypatch):
    api, _, ids, conn = portal
    tenant = await home_of(api)
    async with mail_server(tmp_path, monkeypatch) as (_, _, port):
        system_account(monkeypatch, port)
    answers = [await api.post(FORGOT, json=dict(email=email)) for email in (email_for(ids[2]), email_for(uuid4()))]
    assert [answer.status_code for answer in answers] == [202, 202] and answers[0].json() == answers[1].json()
    (lost,) = (await api.get(DELIVERIES)).json()["failed"]
    assert lost["person"] == "Account 2 Test" and lost["title"] == "Parola yenileme" and "gönderilemedi" in lost["reason"]
    # The record is for the present. It is not an archive.
    await scope(conn, tenant)
    await conn.execute(text("UPDATE deliveries SET created_at = created_at - interval '91 days'"))
    await scope(conn, None)
    assert (await api.get(DELIVERIES)).json()["failed"] == []
    assert (await api.post(FORGOT, json=dict(email=email_for(ids[6])))).status_code == 202
    await scope(conn, tenant)
    assert (await conn.scalars(text("SELECT user_id::text FROM deliveries"))).all() == [ids[6]]
    await scope(conn, None)


async def test_without_mail_the_manager_hands_over_a_code(portal, monkeypatch):
    api, login, ids, conn = portal
    tenant = await home_of(api)
    closed = [await api.post(FORGOT, json=dict(email=email)) for email in (email_for(ids[2]), email_for(uuid4()))]
    assert [answer.status_code for answer in closed] == [503, 503] and closed[0].json() == closed[1].json()
    state = (await api.get(DELIVERIES)).json()
    assert (state["mail"], state["codes"]) == (False, False)

    address = "/users/{}/login-code"
    first = await api.post(address.format(ids[2]))
    assert first.status_code == 201 and first.headers["cache-control"] == "no-store"
    given = (await api.post(address.format(ids[2]))).json()["code"]
    assert (await api.post(address.format(ids[1]))).status_code == 409  # Their own account.
    assert (await api.post(address.format(uuid4()))).status_code == 404
    assert (await api.delete("/users/" + ids[7])).status_code == 204
    assert (await api.post(address.format(ids[7]))).status_code == 409
    events = (await api.get("/users/security-events")).json()
    assert [(row["title"], row["subject"]) for row in events if "kodu verdi" in row["title"]] == [
        ("Müdür kişiye giriş kodu verdi", "Account 2 Test")] * 2
    for index in (0, 2, 3):
        await login(index)
        assert (await api.post(address.format(ids[6]))).status_code == 403
    await login(5)
    assert (await api.post(address.format(ids[2]))).status_code == 404

    api.headers.pop("Authorization")
    account = dict(email=email_for(ids[2]))
    if first.json()["code"] != given:  # A newer code replaces the earlier one.
        assert (await api.post(VERIFY, json=dict(account, code=first.json()["code"]))).status_code == 400
    assert (await api.post(VERIFY, json=dict(email=email_for(ids[6]), code=given))).status_code == 400
    ticket = await api.post(VERIFY, json=dict(account, code=given))
    assert ticket.status_code == 200
    assert (await api.post(VERIFY, json=dict(account, code=given))).status_code == 400
    chosen = uuid4().hex
    assert (await api.post("/auth/reset-password", json=dict(ticket.json(), password=chosen))).status_code == 204
    signed = await api.post("/auth/login", json=dict(account, password=chosen))
    assert signed.status_code == 200
    api.headers["Authorization"] = "Bearer " + signed.json()["access_token"]
    assert (await api.get("/notifications/")).json()[0]["title"] == "Giriş kodu verildi"

    await login(1)
    late = (await api.post(address.format(ids[6]))).json()["code"]
    await scope(conn, tenant)
    left = await conn.scalar(text("""UPDATE account_grants SET expires_at = clock_timestamp() WHERE purpose = 'reset'
        RETURNING (SELECT extract(epoch FROM g.expires_at - clock_timestamp()) FROM account_grants g WHERE g.digest = account_grants.digest)"""))
    await scope(conn, None)
    assert 23 * 3600 < left <= 24 * 3600
    assert (await api.post(VERIFY, json=dict(email=email_for(ids[6]), code=late))).status_code == 400


async def test_phones_get_nothing_until_the_institution_opens_the_channel(portal, monkeypatch):
    api, login, ids, conn = portal
    tenant, sent, reached = await home_of(api), [], [True]

    async def send(tokens, title, body, data=None):
        sent.append(tokens)
        return None if reached[0] else "Kişinin kayıtlı cihazlarından hiçbirine ulaşılamadı."

    monkeypatch.setattr(notification_service, "send_push_notification", send)
    monkeypatch.setattr(push_service, "ready", lambda: True)
    device = dict(fcm_token="telefon")
    await login(2)
    for method, path in (("POST", "/notifications/device-token"), ("PATCH", "/users/me/fcm-token")):
        refused = await api.request(method, path, json=device)
        assert refused.status_code == 409 and "mobil bildirim" in refused.json()["detail"]
    await scope(conn, tenant)
    await conn.execute(text("INSERT INTO device_tokens (id, tenant_id, user_id, fcm_token) VALUES (gen_random_uuid(), :t, :u, 'eski')"),
                       dict(t=tenant, u=ids[2]))
    await scope(conn, None)
    await login(1)
    await missing_homework(api, ids[2])
    assert sent == [] and (await api.get(DELIVERIES)).json()["push"] == "closed"

    await open_push(conn, tenant)
    assert (await api.get(DELIVERIES)).json()["push"] == "open"
    await missing_homework(api, ids[2])
    reached[0] = False
    await missing_homework(api, ids[2])
    assert sent == [["eski"]] * 2
    state = (await api.get(DELIVERIES)).json()
    assert state["sent"] == 1 and [(row["channel"], row["person"]) for row in state["failed"]] == [("push", "Account 2 Test")]
    monkeypatch.setattr(push_service, "ready", lambda: False)
    assert (await api.get(DELIVERIES)).json()["push"] == "unready"

    settings = (await api.get("/tenants/me/settings")).json()["data"]
    assert (await api.patch("/tenants/me/settings", json=dict(data=dict(settings, push="unused")))).status_code == 200
    await scope(conn, tenant)
    assert await conn.scalar(text("SELECT count(*) FROM device_tokens")) == 0  # A closed channel keeps no addresses.
    await scope(conn, None)
